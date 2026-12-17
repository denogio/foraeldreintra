"""Async client for ForældreIntra / SkoleIntra (the parent role)."""

from __future__ import annotations

import asyncio
import dataclasses
import json
import logging
import re
import time
from collections.abc import Iterable, Sequence
from datetime import date, datetime, timedelta
from html import escape
from types import TracebackType
from typing import Any, Self
from urllib.parse import quote, unquote, urljoin, urlsplit

import aiohttp
from bs4 import BeautifulSoup

from . import parsers
from .exceptions import (
    AuthenticationError,
    CommunicationError,
    ForaeldreIntraError,
    InvalidCredentialsError,
    LayoutError,
)
from .models import (
    CalendarEvent,
    Child,
    Conversation,
    HomeworkItem,
    Link,
    Message,
    MonthlyPlan,
    MonthlyPlanRef,
    Recipient,
    Timetable,
    WeekPlan,
)
from .text import TZ, month_from_text, parse_danish_datetime, year_from_text

_LOGGER = logging.getLogger(__name__)

DEFAULT_USER_AGENT = "Mozilla/5.0 (compatible; foraeldreintra-python)"
_MAX_HEADER = 64 * 1024  # SkoleIntra sends very large Set-Cookie/CSP headers.
_PLAN_WORDS = ("månedsplan", "maanedsplan", "manedsplan", "måneds plan", "monthly plan")
_NOT_PLAN_WORDS = ("fed fredag", "invitation", "indbydelse", "tilmelding")


def normalize_school_url(value: str) -> str:
    """Accept ``minskole``, ``minskole.m.skoleintra.dk`` or a full URL."""
    value = (value or "").strip().rstrip("/")
    if not value:
        raise ValueError("school_url is required")
    if "://" not in value:
        value = "https://" + (value if "." in value else f"{value}.m.skoleintra.dk")
    parts = urlsplit(value)
    return f"{parts.scheme}://{parts.netloc}"


class ForaeldreIntraClient:
    """Client for one parent login.

    Everything is read-only except :meth:`mark_read`, :meth:`reply` and
    :meth:`send_message`, the only calls that change anything at the school.
    The client logs in lazily and renews an expired session once per request;
    a message is never sent twice.
    Use it as an async context manager when it owns its HTTP session::

        async with ForaeldreIntraClient("minskole", "user", "pass") as client:
            for child in await client.children():
                print(child.name, await client.homework(child))
    """

    def __init__(
        self,
        school_url: str,
        username: str,
        password: str,
        *,
        session: aiohttp.ClientSession | None = None,
        request_interval: float = 0.0,
        user_agent: str = DEFAULT_USER_AGENT,
        timeout: float = 30.0,
    ) -> None:
        if not username or not password:
            raise ValueError("username and password are required")
        self.base_url = normalize_school_url(school_url)
        self._username = username
        self._password = password
        self._session = session
        self._owns_session = session is None
        self._interval = max(0.0, request_interval)
        self._last_request = 0.0
        self._throttle = asyncio.Lock()
        self._login_lock = asyncio.Lock()
        self._headers = {
            "User-Agent": user_agent,
            "Accept": "text/html,application/xhtml+xml,application/json;q=0.9,*/*;q=0.8",
            "Accept-Language": "da-DK,da;q=0.9",
        }
        self._timeout = aiohttp.ClientTimeout(total=timeout)
        self._logged_in = False
        self._home: tuple[str, str] | None = None
        self._children: list[Child] | None = None

    # ------------------------------------------------------------------ lifecycle

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        await self.close()

    async def close(self) -> None:
        if self._owns_session and self._session is not None:
            await self._session.close()
            self._session = None

    def _http(self) -> aiohttp.ClientSession:
        if self._session is None:
            self._session = aiohttp.ClientSession(cookie_jar=aiohttp.CookieJar())
            self._owns_session = True
        return self._session

    # ------------------------------------------------------------------ http

    async def _wait_turn(self) -> None:
        if not self._interval:
            return
        async with self._throttle:
            delay = self._last_request + self._interval - time.monotonic()
            if delay > 0:
                await asyncio.sleep(delay)
            self._last_request = time.monotonic()

    async def _send(
        self,
        method: str,
        url: str,
        *,
        data: dict[str, str] | list[tuple[str, str]] | None = None,
        headers: dict[str, str] | None = None,
    ) -> tuple[int, str, str, bytes]:
        await self._wait_turn()
        try:
            async with self._http().request(
                method,
                url,
                data=data,
                headers={**self._headers, **(headers or {})},
                allow_redirects=True,
                timeout=self._timeout,
                max_line_size=_MAX_HEADER,
                max_field_size=_MAX_HEADER,
            ) as resp:
                body = await resp.read()
                return resp.status, str(resp.url), resp.headers.get("Content-Type", ""), body
        except (aiohttp.ClientError, TimeoutError) as err:
            raise CommunicationError(f"{method} {urlsplit(url).path} failed: {err}") from err

    @staticmethod
    def _decode(body: bytes) -> str:
        return body.decode("utf-8", errors="replace")

    @staticmethod
    def _is_login_page(final_url: str, content_type: str, body: bytes) -> bool:
        path = urlsplit(final_url).path.lower()
        if "/account/" in path or "idplogin" in path or path.endswith("/login"):
            return True
        return "html" in content_type and b'name="Password"' in body[:200_000]

    async def login(self) -> None:
        """Log in (or log in again). Raises :class:`InvalidCredentialsError` on bad credentials."""
        async with self._login_lock:
            await self._login()

    async def _login(self) -> None:
        self._logged_in = False
        self._home = None
        login_url = f"{self.base_url}/Account/IdpLogin"
        status, _, _, body = await self._send("GET", login_url)
        if status >= 400:
            raise CommunicationError(f"Login page returned HTTP {status}")
        soup = BeautifulSoup(self._decode(body), "html.parser")
        token = soup.find("input", {"name": "__RequestVerificationToken"})
        if token is None or not token.get("value"):
            raise LayoutError("Login page has no __RequestVerificationToken (UNI-Login only?)")

        status, url, _, body = await self._send(
            "POST",
            login_url,
            data={
                "__RequestVerificationToken": str(token["value"]),
                "RoleType": "Parent",
                "UserName": self._username,
                "Password": self._password,
            },
        )
        if status >= 400:
            raise CommunicationError(f"Login returned HTTP {status}")
        soup = BeautifulSoup(self._decode(body), "html.parser")
        if soup.find("input", {"name": "Password"}) is not None:
            raise InvalidCredentialsError("The school rejected the username or password")
        form = soup.find("form")
        if form is None or not form.get("action"):
            raise AuthenticationError("No SAML form after login")
        fields = {
            str(i["name"]): str(i.get("value", "")) for i in form.find_all("input") if i.get("name")
        }
        status, url, _, body = await self._send(
            "POST", urljoin(url, str(form["action"])), data=fields
        )
        if status >= 400:
            raise CommunicationError(f"SAML step returned HTTP {status}")
        if "/parent/" not in urlsplit(url).path:
            raise AuthenticationError("Login did not end on a parent page")
        self._home = (self._decode(body), url)
        self._logged_in = True
        _LOGGER.debug("Logged in to %s", urlsplit(self.base_url).netloc)

    async def _ensure_login(self) -> None:
        if not self._logged_in:
            async with self._login_lock:
                if not self._logged_in:
                    await self._login()

    async def _get(self, path_or_url: str, *, expect_json: bool = False) -> tuple[bytes, str]:
        """GET with one automatic re-login when the session has expired."""
        url = path_or_url if "://" in path_or_url else self.base_url + path_or_url
        await self._ensure_login()
        for attempt in (1, 2):
            status, final_url, content_type, body = await self._send("GET", url)
            expired = status in (401, 403) or self._is_login_page(final_url, content_type, body)
            if (
                not expired
                and "/parent/" in url
                and "/parent/" not in final_url
                and "/file/" not in url
            ):
                expired = True
            if expired and expect_json and "json" in content_type:
                expired = False
            if not expired:
                if status >= 400:
                    raise CommunicationError(f"HTTP {status} for {urlsplit(url).path}")
                return body, content_type
            if attempt == 1:
                _LOGGER.debug("Session expired, logging in again")
                self._logged_in = False
                await self._ensure_login()
        raise AuthenticationError("Session could not be renewed")

    async def _post_ajax(self, path: str, data: dict[str, str]) -> bytes:
        """POST like the web page's own jQuery calls, with one re-login on an expired session."""
        url = self.base_url + path
        await self._ensure_login()
        for attempt in (1, 2):
            status, final_url, content_type, body = await self._send(
                "POST", url, data=data, headers={"X-Requested-With": "XMLHttpRequest"}
            )
            expired = status in (401, 403) or self._is_login_page(final_url, content_type, body)
            if not expired:
                if status >= 400:
                    raise CommunicationError(f"HTTP {status} for {urlsplit(url).path}")
                return body
            if attempt == 1:
                _LOGGER.debug("Session expired, logging in again")
                self._logged_in = False
                await self._ensure_login()
        raise AuthenticationError("Session could not be renewed")

    async def _get_html(self, path: str) -> str:
        body, _ = await self._get(path)
        return self._decode(body)

    async def _get_json(self, path: str) -> Any:
        body, content_type = await self._get(path, expect_json=True)
        try:
            return json.loads(self._decode(body))
        except json.JSONDecodeError as err:
            raise LayoutError(
                f"Expected JSON from {urlsplit(path).path}, got {content_type}"
            ) from err

    # ------------------------------------------------------------------ children

    async def children(self, *, refresh: bool = False) -> list[Child]:
        """The children on the account (cached after the first call)."""
        if self._children is not None and not refresh:
            return self._children
        await self._ensure_login()
        if self._home is None:
            html = await self._get_html("/")
            home = (html, self.base_url)
        else:
            home = self._home
        children = parsers.parse_children(*home)
        if not children:
            raise LayoutError("No children found on the parent page")
        self._children = children
        return children

    # ------------------------------------------------------------------ homework

    async def homework(self, child: Child) -> list[HomeworkItem]:
        """Homework book (lektiebog) entries, as listed on the school's page."""
        base = f"{child.path}item/weeklyplansandhomework/diary"
        diary_id = parsers.parse_diary_id(await self._get_html(base))
        if not diary_id:
            return []
        html = await self._get_html(f"{base}/notes/{diary_id}")
        return parsers.parse_homework_notes(html, child, self.base_url)

    # ------------------------------------------------------------------ weekly plans

    async def weekplans(self, child: Child) -> list[tuple[str, str, str]]:
        """Published weekly plans as ``(week, title, url)``, newest first."""
        html = await self._get_html(f"{child.path}item/weeklyplansandhomework/list")
        return parsers.parse_weekplan_list(html, self.base_url)

    async def weekplan(self, child: Child, week: str | date | None = None) -> WeekPlan | None:
        """A weekly plan for a week (``51-2026`` or a date), or the newest one.

        Without ``week`` the newest plan on the list page is used. Some schools
        render that list in the browser only; then the current week (or next
        week from Saturday) is tried directly. Returns ``None`` when there is
        no plan.
        """
        if isinstance(week, date):
            iso = week.isocalendar()
            week = f"{iso.week:02d}-{iso.year}"
        if week is not None:
            return await self._weekplan_at(child, week)
        listed = await self.weekplans(child)
        if listed:
            return await self._weekplan_at(child, listed[0][0], listed[0][2])
        today = datetime.now(TZ).date()
        candidates = [today + timedelta(days=7), today] if today.weekday() >= 5 else [today]
        for day in candidates:
            iso = day.isocalendar()
            plan = await self._weekplan_at(child, f"{iso.week:02d}-{iso.year}")
            if plan is not None:
                return plan
        return None

    async def _weekplan_at(
        self, child: Child, week: str, url: str | None = None
    ) -> WeekPlan | None:
        url = url or f"{self.base_url}{child.path}item/weeklyplansandhomework/item/class/{week}"
        html = await self._get_html(url)
        try:
            plan = parsers.parse_weekplan(html, child, url, self.base_url, fallback_week=week)
        except LayoutError:
            if "weeklyplansapp" in html.lower():
                raise
            return None
        if not plan.general and not plan.days and not plan.attachments:
            return None
        return plan

    # ------------------------------------------------------------------ timetable

    async def timetable(self, child: Child, week_of: date | None = None) -> Timetable:
        """The timetable (skema) for the week containing ``week_of`` (default: today)."""
        day = week_of or datetime.now(TZ).date()
        monday = day - timedelta(days=day.weekday())
        url = (
            f"{self.base_url}{child.path}/schedules/schedule/scheme"
            f"?weekStartDate={monday.isoformat()}"
        )
        return parsers.parse_timetable(await self._get_html(url), child, url, monday)

    # ------------------------------------------------------------------ messages

    async def conversations(self, child: Child) -> list[Conversation]:
        """The newest message threads (one page, typically 20)."""
        return parsers.parse_conversations(
            await self._get_html(f"{child.path}/messages/conversations")
        )

    async def search_messages(self, child: Child, query: str) -> list[Conversation]:
        """Search the child's messages (same search as the web page)."""
        payload = await self._get_json(
            f"{child.path}/messages/conversations/search?searchRequest={quote(query)}"
        )
        return parsers.parse_search(payload)

    async def thread(self, child: Child, conversation: Conversation) -> list[Message]:
        """All messages in a thread. Reading does not change the unread state on the server;
        use :meth:`mark_read` for that."""
        path = (
            f"{child.path}/messages/conversations/loadmessagesforselectedconversation"
            f"?threadId={conversation.thread_id}"
            f"&takeFromRootMessageId={conversation.latest_message_id}"
            "&takeToMessageId=0&searchRequest="
        )
        return parsers.parse_thread(
            await self._get_json(path), conversation.thread_id, self.base_url
        )

    async def mark_read(
        self, child: Child, conversation: Conversation, *, read: bool = True
    ) -> None:
        """Mark a whole thread as read at the school, or as unread with ``read=False``.

        This is the only call that changes anything at the school. It sends the
        same request as "Markér som læst" on the web page. Pass a conversation
        from :meth:`conversations` or :meth:`search_messages`, which carries the
        message ids the school expects.
        """
        data: dict[str, str]
        if conversation.thread_id:
            data = {
                "selectionState[ThreadIds][]": conversation.thread_id,
                "selectionState[LatestMessageId]": str(conversation.latest_message_id),
                "selectionState[LatestInboxMessageId]": str(
                    conversation.latest_inbox_message_id or conversation.latest_message_id
                ),
            }
        else:
            message_id = conversation.latest_inbox_message_id or conversation.latest_message_id
            if not message_id:
                raise ValueError("The conversation has neither a thread id nor a message id")
            data = {"selectionState[MessageIds][]": str(message_id)}
        data["isRead"] = "true" if read else "false"
        await self._post_ajax(f"{child.path}/messages/UpdateMessagesReadState", data)

    async def message_recipients(self, child: Child) -> list[Recipient]:
        """Staff and school management the parent can write to, as the "+" picker lists them."""
        recipients: dict[str, Recipient] = {}
        for group in ("Staff", "SchoolManagement"):
            payload = await self._get_json(f"{child.path}/messages/Recipients/{group}")
            for recipient in parsers.parse_recipients(payload, group):
                recipients.setdefault(recipient.id, recipient)
        return list(recipients.values())

    async def reply(self, child: Child, conversation: Conversation, text: str) -> None:
        """Reply to the sender of a thread, like "Svar" on the web page.

        This sends a message to the school. The reply goes to the sender of the
        latest message the parent received, never to everyone in the thread, and
        quotes that message below the text like the web page does. Opening the
        reply form marks the thread as read at the school.
        """
        message_id = conversation.latest_inbox_message_id or conversation.latest_message_id
        if not conversation.thread_id or not message_id:
            raise ValueError("The conversation has no thread id or message id")
        page = (
            f"{self.base_url}{child.path}/messages/conversations/replyall"
            f"?threadId={quote(conversation.thread_id)}"
            f"&messageId={message_id}&all=false"
        )
        action, fields = parsers.parse_compose_form(await self._get_html(page), page)
        await self._submit_message(action, _with_message(fields, text=text))

    async def send_message(
        self,
        child: Child,
        recipients: Sequence[Recipient],
        subject: str,
        text: str,
    ) -> None:
        """Write a new message, like "Ny besked" on the web page.

        This sends a message to the school. ``recipients`` come from
        :meth:`message_recipients` for the same child.
        """
        subject = subject.strip()
        if not recipients:
            raise ValueError("A message needs at least one recipient")
        if not subject:
            raise ValueError("A message needs a subject")
        if len(subject) > SUBJECT_MAX_LENGTH:
            raise ValueError(f"The subject is longer than {SUBJECT_MAX_LENGTH} characters")
        page = f"{self.base_url}{child.path}/messages/create/message?type=Conversations&pageIndex=1"
        action, fields = parsers.parse_compose_form(await self._get_html(page), page)
        # Comma separated ids, the same format the reply page fills in. (The
        # page's own picker posts JSON, which the draft endpoint rejects.)
        ids = ",".join(dict.fromkeys(r.id for r in recipients))
        fields = _with_message(fields, text=text, subject=subject, recipients=ids)
        await self._submit_message(action, fields)

    async def _submit_message(self, action: str, fields: list[tuple[str, str]]) -> None:
        """Post a filled-in message form once. Never retried, so a message is not sent twice."""
        status, final_url, content_type, body = await self._send("POST", action, data=fields)
        if status >= 400:
            raise CommunicationError(f"HTTP {status} when sending the message")
        if self._is_login_page(final_url, content_type, body):
            self._logged_in = False
            raise AuthenticationError("The session expired before the message was sent")
        reason = parsers.compose_rejection(self._decode(body))
        if reason:
            raise CommunicationError(f"The school did not accept the message: {reason}")

    async def download(self, attachment: Link | str) -> bytes:
        """Download a school file (message attachment, homework file …)."""
        url = attachment.url if isinstance(attachment, Link) else attachment
        url = urljoin(self.base_url + "/", url)
        parts = urlsplit(url)
        if f"{parts.scheme}://{parts.netloc}" != self.base_url:
            raise ValueError("Only files on the school's own host can be downloaded")
        if not parts.path.startswith(("/file/", "/Faelles/")):
            raise ValueError("Only /file/ and /Faelles/ paths can be downloaded")
        body, content_type = await self._get(url)
        if "html" in content_type and body.lstrip()[:15].lower().startswith(
            (b"<!doctype", b"<html")
        ):
            raise LayoutError("Expected a file but got an HTML page")
        return body

    # ------------------------------------------------------------------ calendar

    async def calendar_events(self, child: Child, start: date, end: date) -> list[CalendarEvent]:
        """School calendar events (skolekalender) between two dates."""
        s = int(datetime(start.year, start.month, start.day, tzinfo=TZ).timestamp())
        e = int(datetime(end.year, end.month, end.day, tzinfo=TZ).timestamp())
        payload = await self._get_json(
            f"{child.path}/calendareventsource/SchoolEvents?departmentIds=%5B0%5D&start={s}&end={e}"
        )
        return parsers.parse_calendar_events(payload)

    # ------------------------------------------------------------------ monthly plans

    async def monthly_plans(
        self, child: Child, *, query: str = "månedsplan", max_threads: int = 4
    ) -> list[MonthlyPlanRef]:
        """Find monthly-plan attachments (SFO, club …) in the child's messages, newest first.

        Searches the messages for ``query`` and opens the newest ``max_threads``
        threads that have attachments. Only one plan per kind and month is kept.
        """
        found: list[MonthlyPlanRef] = []
        seen: set[tuple[str, int | None, int | None]] = set()
        threads = [c for c in await self.search_messages(child, query) if c.has_attachments]
        for conversation in threads[:max_threads]:
            for message in await self.thread(child, conversation):
                for attachment in pick_plan_attachments(message.attachments, message.subject):
                    ref = _plan_ref(child, conversation, message, attachment)
                    key = (ref.kind, ref.year, ref.month)
                    if key in seen:
                        continue
                    seen.add(key)
                    found.append(ref)
        found.sort(
            key=lambda r: (r.year or 0, r.month or 0, r.sent_at or datetime.min.replace(tzinfo=TZ)),
            reverse=True,
        )
        return found

    async def monthly_plan(self, ref: MonthlyPlanRef) -> MonthlyPlan:
        """Download and parse a monthly plan PDF (needs the ``pdf`` extra)."""
        from .monthly_plan import parse_monthly_plan_pdf

        data = await self.download(ref.attachment)
        plan = parse_monthly_plan_pdf(data, year=ref.year, month=ref.month, title_hint=ref.subject)
        kind = plan_kind(plan.title)
        if kind == "Månedsplan":
            kind = ref.kind
        return dataclasses.replace(plan, kind=kind)


_EMPTY_FIRST_LINE = re.compile(r"^\s*<p>(?:\s|&nbsp;|<br\s*/?>)*</p>")
SUBJECT_MAX_LENGTH = 50
"""The web page's limit for a message subject."""


def message_html(text: str) -> str:
    """Plain text as the HTML the web page's editor sends: paragraphs and line breaks."""
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", text.replace("\r\n", "\n"))]
    return "".join(
        "<p>" + "<br />".join(escape(line) for line in p.split("\n")) + "</p>"
        for p in paragraphs
        if p
    )


def _with_message(
    fields: list[tuple[str, str]],
    *,
    text: str,
    subject: str | None = None,
    recipients: str | None = None,
) -> list[tuple[str, str]]:
    if not text.strip():
        raise ValueError("The message is empty")
    prefilled = next((value for name, value in fields if name == parsers.COMPOSE_BODY), "")
    values = {
        # The text goes where the cursor starts: above what the page filled in
        # (on a reply, the quoted message after one empty paragraph).
        parsers.COMPOSE_BODY: message_html(text) + _EMPTY_FIRST_LINE.sub("", prefilled, count=1),
        "ComposeMessage.MessagePostAction": "Send",
    }
    if subject is not None:
        values["ComposeMessage.Subject"] = subject
    if recipients is not None:
        values["ComposeMessage.RecipientsEncodedIds"] = recipients
    result = [(name, values.pop(name, value)) for name, value in fields]
    return result + list(values.items())


def pick_plan_attachments(attachments: Iterable[Link], subject: str = "") -> list[Link]:
    """Choose the monthly-plan PDFs among a message's attachments."""
    pdfs = [a for a in attachments if a.title.lower().endswith(".pdf") or ".pdf" in a.url.lower()]
    named = [a for a in pdfs if any(w in a.title.lower() for w in _PLAN_WORDS)]
    if named:
        return named
    if any(w in subject.lower() for w in _PLAN_WORDS):
        candidates = [a for a in pdfs if not any(w in a.title.lower() for w in _NOT_PLAN_WORDS)]
        if len(candidates) == 1:
            return candidates
    return []


def plan_kind(*texts: str) -> str:
    joined = " ".join(texts)
    lowered = joined.lower()
    m = re.search(r"\b(caf[eé])\s+([A-ZÆØÅ][\wæøå]+)", joined, re.IGNORECASE)
    if m:
        return f"Café {m.group(2).capitalize()}"
    if "café" in lowered or "cafe" in lowered:
        return "Café"
    if re.search(r"\bsfo\b", lowered):
        return "SFO"
    if "klub" in lowered:
        return "Klub"
    return "Månedsplan"


def _plan_ref(
    child: Child, conversation: Conversation, message: Message, attachment: Link
) -> MonthlyPlanRef:
    name = unquote(attachment.title)
    month = month_from_text(name) or month_from_text(message.subject)
    year = year_from_text(name) or year_from_text(message.subject)
    sent = message.sent_at or parse_danish_datetime(message.sent_text)
    if month is None and sent is not None:
        month = sent.month % 12 + 1 if sent.day >= 20 else sent.month
    if year is None and sent is not None and month is not None:
        year = sent.year + 1 if (month == 1 and sent.month == 12) else sent.year
    return MonthlyPlanRef(
        child_id=child.id,
        child_name=child.name,
        attachment=attachment,
        message_id=message.id,
        thread_id=conversation.thread_id,
        subject=message.subject,
        sender=message.sender,
        sent_text=message.sent_text,
        sent_at=sent,
        year=year,
        month=month,
        kind=plan_kind(message.subject, name),
    )


__all__ = [
    "DEFAULT_USER_AGENT",
    "ForaeldreIntraClient",
    "ForaeldreIntraError",
    "normalize_school_url",
    "pick_plan_attachments",
    "plan_kind",
]
