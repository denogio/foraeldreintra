"""Pure parsers: HTML/JSON in, models out. No network access here."""

from __future__ import annotations

import html as html_lib
import json
import re
from datetime import date, datetime, timedelta
from typing import Any
from urllib.parse import unquote, urljoin

from bs4 import BeautifulSoup, Tag

from .exceptions import LayoutError
from .models import (
    CalendarEvent,
    Child,
    Conversation,
    HomeworkItem,
    Lesson,
    LessonPlan,
    Link,
    Message,
    Recipient,
    Timetable,
    WeekPlan,
    WeekPlanDay,
)
from .text import (
    TZ,
    clean,
    flat_text,
    html_to_text,
    normalize_subject,
    parse_danish_date,
    parse_danish_datetime,
)

_CHILD_HREF = re.compile(r"/parent/(\d+)/([^/?#]+)")


def _abs(base_url: str, href: str | None) -> str:
    href = (href or "").strip()
    if not href:
        return ""
    return urljoin(base_url.rstrip("/") + "/", href)


def _settings_json(soup: BeautifulSoup, name: str) -> Any:
    """Read the JSON in a ``data-clientlogic-settings-<name>`` attribute.

    BeautifulSoup lower-cases attribute names, so the lookup is case-insensitive.
    """
    attr = f"data-clientlogic-settings-{name}".lower()
    element = soup.find(lambda tag: tag.has_attr(attr))
    if element is None:
        return None
    raw = element.get(attr)
    if not isinstance(raw, str) or not raw:
        return None
    try:
        return json.loads(html_lib.unescape(raw))
    except json.JSONDecodeError as err:
        raise LayoutError(f"Invalid JSON in {name} settings") from err


# --------------------------------------------------------------------------- children


def _slug(segment: str) -> str:
    slug = segment.strip()
    # Homework/weekly-plan URLs glue "item" onto the slug: /parent/1/Anna_Bitem/...
    if slug.lower().endswith("item"):
        slug = slug[:-4]
    return slug


def parse_children(page_html: str, page_url: str) -> list[Child]:
    """Find the children from any parent page (personal menu + current URL)."""
    soup = BeautifulSoup(page_html, "html.parser")
    found: dict[str, Child] = {}
    order: list[str] = []

    def add(child_id: str, slug: str, class_name: str | None) -> None:
        existing = found.get(child_id)
        if existing is None:
            found[child_id] = Child(id=child_id, slug=slug, class_name=class_name)
            order.append(child_id)
        elif class_name and not existing.class_name:
            found[child_id] = Child(id=child_id, slug=existing.slug, class_name=class_name)

    menu = soup.find(id="sk-personal-menu-container")
    links = menu.find_all("a", href=True) if isinstance(menu, Tag) else []
    for link in links:
        href = str(link["href"])
        m = _CHILD_HREF.search(href)
        if not m or "settings" in href.lower() or "logout" in href.lower():
            continue
        slug = _slug(m.group(2))
        name = unquote(slug).replace("_", " ").strip()
        text = clean(link.get_text(" ", strip=True))
        class_name = None
        if text.startswith(name):
            class_name = text[len(name) :].strip() or None
        add(m.group(1), slug, class_name)

    m = _CHILD_HREF.search(page_url or "")
    if m:
        slug = _slug(m.group(2))
        name = unquote(slug).replace("_", " ").strip()
        button = soup.select_one(".sk-personal-menu-button-text")
        text = clean(button.get_text(" ", strip=True)) if button else ""
        class_name = text[len(name) :].strip() or None if text.startswith(name) else None
        add(m.group(1), slug, class_name)

    return sorted((found[i] for i in order), key=lambda c: c.name)


# --------------------------------------------------------------------------- homework


def parse_diary_id(page_html: str) -> str | None:
    m = re.search(r"weeklyplansandhomework/diary/(\d+)", page_html)
    if m:
        return m.group(1)
    m = re.search(r"diary/(\d+)(?:/|\"|'|\?)", page_html)
    return m.group(1) if m else None


def _direct_rows(table: Tag) -> list[Tag]:
    rows: list[Tag] = []
    for section in table.find_all(["tbody", "thead"], recursive=False) or [table]:
        rows.extend(r for r in section.find_all("tr", recursive=False))
    if not rows:
        rows = list(table.find_all("tr", recursive=False))
    return rows


def _cell_links(cell: Tag, base_url: str) -> list[Link]:
    links: list[Link] = []
    for a in cell.find_all("a", href=True):
        links.append(
            Link(
                title=clean(a.get_text(" ", strip=True)) or "link",
                url=_abs(base_url, str(a["href"])),
            )
        )
    return links


def _strip_links(cell: Tag) -> Tag:
    copy = BeautifulSoup(str(cell), "html.parser")
    for a in copy.find_all("a"):
        a.extract()
    return copy


_DROP_LINES = re.compile(r"^(ugeskema|lektier|fag)\s*:?$", re.IGNORECASE)


def _clean_homework_text(text: str) -> str:
    lines = [line for line in text.splitlines() if not _DROP_LINES.match(line.strip())]
    return "\n".join(lines).strip()


def parse_homework_notes(page_html: str, child: Child, base_url: str = "") -> list[HomeworkItem]:
    """Parse ``…/weeklyplansandhomework/diary/notes/<id>``."""
    soup = BeautifulSoup(page_html, "html.parser")
    items: list[HomeworkItem] = []

    for li in soup.select("ul.sk-list > li"):
        date_tag = li.select_one("div.sk-white-box > b")
        content = li.select_one("div.sk-user-input")
        if not date_tag or not content:
            continue
        date_text = clean(date_tag.get_text(" ", strip=True)).rstrip(":").strip()
        day = parse_danish_date(date_text)

        day_attachments: list[Link] = []
        box = li.select_one("div.sk-white-box")
        if box is not None:
            for a in box.find_all("a", href=True):
                if content in a.parents:
                    continue
                day_attachments.append(
                    Link(
                        title=clean(a.get_text(" ", strip=True)) or "bilag",
                        url=_abs(base_url, str(a["href"])),
                    )
                )

        table = content.find("table")
        day_items = (
            _parse_homework_table(table, child, day, date_text, base_url)
            if isinstance(table, Tag)
            else _parse_homework_freeform(content, child, day, date_text, base_url)
        )
        for item in day_items:
            if day_attachments:
                item = HomeworkItem(**{**_fields(item), "day_attachments": day_attachments})
            items.append(item)

    items.sort(key=lambda i: (i.date or date.max, i.subject))
    return items


def _fields(item: HomeworkItem) -> dict[str, Any]:
    return {f: getattr(item, f) for f in HomeworkItem.__dataclass_fields__}


def _parse_homework_table(
    table: Tag, child: Child, day: date | None, date_text: str, base_url: str
) -> list[HomeworkItem]:
    items: list[HomeworkItem] = []
    for row in _direct_rows(table):
        cells = row.find_all(["td", "th"], recursive=False)
        if len(cells) < 2:
            continue
        subject_raw = clean(cells[0].get_text(" ", strip=True))
        if cells[0].name == "th" or subject_raw.lower() in ("fag", "lektier", ""):
            continue
        cell = cells[1]
        links = _cell_links(cell, base_url)
        stripped = _strip_links(cell)
        raw_text = flat_text(stripped)
        text = _clean_homework_text(html_to_text(stripped))
        if not text and not links:
            continue
        items.append(
            HomeworkItem(
                child_id=child.id,
                child_name=child.name,
                date=day,
                date_text=date_text,
                subject=normalize_subject(subject_raw) or "Ukendt",
                text=text,
                raw_text=raw_text,
                links=links,
            )
        )
    return items


def _parse_homework_freeform(
    content: Tag, child: Child, day: date | None, date_text: str, base_url: str
) -> list[HomeworkItem]:
    """Free text where subjects are ``<strong>`` headings (or ``Fag: tekst`` lines)."""
    blocks: dict[str | None, dict[str, list[Any]]] = {}
    order: list[str | None] = []
    current: str | None = None

    def block(name: str | None) -> dict[str, list[Any]]:
        if name not in blocks:
            blocks[name] = {"lines": [], "links": []}
            order.append(name)
        return blocks[name]

    for node in content.children:
        if not isinstance(node, Tag):
            text = clean(str(node))
            if text:
                block(current)["lines"].append(text)
            continue
        strong = node if node.name in ("strong", "b") else node.find(["strong", "b"])
        if isinstance(strong, Tag):
            heading = normalize_subject(clean(strong.get_text(strip=True)))
            if heading:
                current = heading
                block(current)
            strong.extract()
        for a in node.find_all("a", href=True) if node.name != "a" else [node]:
            block(current)["links"].append(
                Link(
                    title=clean(a.get_text(strip=True)) or "link",
                    url=_abs(base_url, str(a["href"])),
                )
            )
            a.extract()
        text = html_to_text(node)
        if text:
            block(current)["lines"].append(text)

    items: list[HomeworkItem] = []
    for name in order:
        data = blocks[name]
        text = "\n".join(data["lines"]).strip()
        links: list[Link] = data["links"]
        if not text and not links:
            continue
        subject = name
        if not subject and text:
            first, *rest = text.splitlines()
            m = re.match(r"^([A-Za-zÆØÅæøå/ ]{2,30})\s*:\s*(.+)$", first)
            if m:
                subject = normalize_subject(m.group(1))
                text = "\n".join([m.group(2).strip(), *rest]).strip()
        items.append(
            HomeworkItem(
                child_id=child.id,
                child_name=child.name,
                date=day,
                date_text=date_text,
                subject=subject or "Ukendt",
                text=_clean_homework_text(text),
                raw_text=" ".join(text.split()),
                links=links,
            )
        )
    return items


# --------------------------------------------------------------------------- weekly plans


def parse_weekplan_list(page_html: str, base_url: str = "") -> list[tuple[str, str, str]]:
    """Return ``(week, title, url)`` for each published plan, newest first."""
    soup = BeautifulSoup(page_html, "html.parser")
    result: list[tuple[str, str, str]] = []
    for a in soup.select("a[href*='/weeklyplansandhomework/item/class/']"):
        href = str(a.get("href") or "")
        m = re.search(r"/item/class/(\d{1,2}-\d{4})", href)
        if not m:
            continue
        entry = (m.group(1), clean(a.get_text(" ", strip=True)), _abs(base_url, href))
        if entry not in result:
            result.append(entry)
    return result


def _attachment_links(raw: Any, base_url: str) -> list[Link]:
    links: list[Link] = []
    for att in raw or []:
        if not isinstance(att, dict):
            continue
        url = (
            att.get("HrefAttributeValue")
            or att.get("Url")
            or att.get("Link")
            or att.get("DownloadUrl")
            or ""
        )
        title = (
            att.get("Text") or att.get("Name") or att.get("FileName") or att.get("Title") or "bilag"
        )
        if url:
            links.append(Link(title=clean(str(title)), url=_abs(base_url, str(url))))
    return links


def _lesson_plan(raw: dict[str, Any], base_url: str) -> LessonPlan | None:
    subject_obj = raw.get("Subject") or {}
    subject = (
        clean(subject_obj.get("FormattedTitle") or subject_obj.get("Title") or "") or "Generelt"
    )
    text = html_to_text(raw.get("Content") or "")
    attachments = _attachment_links(raw.get("Attachments"), base_url)
    link = clean(raw.get("Link") or "")
    if link:
        attachments.append(Link(title=link, url=link))
    if not text and not attachments:
        return None
    return LessonPlan(subject=subject, text=text, attachments=attachments)


def parse_weekplan(
    page_html: str, child: Child, url: str, base_url: str = "", fallback_week: str = ""
) -> WeekPlan:
    soup = BeautifulSoup(page_html, "html.parser")
    data = _settings_json(soup, "WeeklyPlansApp")
    if not isinstance(data, dict):
        raise LayoutError("Weekly plan page has no WeeklyPlansApp settings")
    plan = data.get("SelectedPlan") or {}
    week = clean(plan.get("FormattedWeek") or fallback_week)
    class_name = clean(plan.get("ClassOrGroup") or "") or None
    year = int(week.split("-")[1]) if re.fullmatch(r"\d{1,2}-\d{4}", week) else None

    general = [
        lp
        for lp in (
            _lesson_plan(r, base_url)
            for r in (plan.get("GeneralPlan") or {}).get("LessonPlans") or []
        )
        if lp
    ]
    days: list[WeekPlanDay] = []
    for raw_day in plan.get("DailyPlans") or []:
        iso = clean(raw_day.get("Date") or "")[:10]
        try:
            day = date.fromisoformat(iso) if iso else None
        except ValueError:
            day = None
        formatted = clean(raw_day.get("FormattedDate") or "")
        if day is None:
            day = parse_danish_date(formatted, default_year=year)
        lessons = [
            lp for lp in (_lesson_plan(r, base_url) for r in raw_day.get("LessonPlans") or []) if lp
        ]
        days.append(
            WeekPlanDay(
                date=day,
                weekday=clean(raw_day.get("Day") or ""),
                formatted_date=formatted,
                lessons=lessons,
            )
        )

    if class_name and week:
        title = f"Ugeplan for {class_name} – uge {week.split('-')[0]}"
    elif week:
        title = f"Ugeplan – uge {week.split('-')[0]}"
    else:
        title = "Ugeplan"
    return WeekPlan(
        child_id=child.id,
        child_name=child.name,
        week=week,
        title=title,
        class_name=class_name,
        url=url,
        general=general,
        days=days,
        attachments=_attachment_links(plan.get("Attachments"), base_url),
    )


# --------------------------------------------------------------------------- timetable


def _grid_number(element: Tag, prefix: str) -> int | None:
    for class_name in element.get("class") or []:
        m = re.fullmatch(rf"{re.escape(prefix)}(\d+)", class_name)
        if m:
            return int(m.group(1))
    return None


def _split_lesson_label(text: str) -> tuple[str | None, str, str | None]:
    """``TEACHER SUBJECT ROOM`` → parts."""
    parts = clean(text).split()
    if not parts:
        return None, "", None
    if len(parts) == 1:
        return None, parts[0], None
    return parts[0], parts[1], " ".join(parts[2:]) or None


def _timetable_day(date_text: str, week_start: date | None) -> date | None:
    """Parse a header date such as ``14. dec.``; the year comes from ``week_start``."""
    day = parse_danish_date(date_text)
    if day is not None or week_start is None:
        return day
    day = parse_danish_date(date_text, default_year=week_start.year)
    if day is not None and day < week_start - timedelta(days=30):
        day = parse_danish_date(date_text, default_year=week_start.year + 1)
    return day


def parse_timetable(
    page_html: str, child: Child, url: str, week_start: date | None = None
) -> Timetable:
    """Parse the timetable grid. ``week_start`` supplies the year for dates like ``14. dec.``."""
    soup = BeautifulSoup(page_html, "html.parser")
    container = soup.select_one(".sk-schedule-table-container")
    if container is None:
        return Timetable(child_id=child.id, child_name=child.name, week_start=None, url=url)

    slots: dict[int, tuple[str, str]] = {}
    for cell in container.select(".sk-ws-secondary:not(.sk-ws-header)"):
        if "h-is-mobile" in (cell.get("class") or []):
            continue
        row = _grid_number(cell, "sk-rg-row-")
        m = re.search(
            r"(\d{1,2}:\d{2})\s*-\s*(\d{1,2}:\d{2})", clean(cell.get_text(" ", strip=True))
        )
        if row is not None and m:
            slots[row] = (m.group(1).zfill(5), m.group(2).zfill(5))

    days: dict[int, tuple[str, date | None]] = {}
    for header in container.select(".sk-ws-primary.sk-ws-header"):
        column = _grid_number(header, "sk-rg-col-")
        if column is None:
            continue
        spans = header.find_all("span")
        weekday = clean(spans[0].get_text(" ", strip=True)) if spans else ""
        date_text = clean(spans[1].get_text(" ", strip=True)) if len(spans) > 1 else ""
        days[column] = (weekday, _timetable_day(date_text, week_start))

    lessons: list[Lesson] = []
    for cell in container.select(".sk-ws-primary:not(.sk-ws-header)"):
        row = _grid_number(cell, "sk-rg-row-")
        column = _grid_number(cell, "sk-rg-col-")
        if row is None or column is None or row not in slots or column not in days:
            continue
        contents = [
            clean(s.get_text(" ", strip=True))
            for s in cell.select(".sk-schedule-table-lesson-content span")
        ]
        contents = [c for c in contents if c]
        if not contents:
            fallback = cell.select_one(".sk-schedule-table-lesson-content")
            text = clean(fallback.get_text(" ", strip=True)) if fallback else ""
            contents = [text] if text else []
        if not contents:
            continue
        raw = " ".join(contents)
        teacher, subject, room = _split_lesson_label(raw)
        sub_block = cell.select_one(".sk-schedule-absent-teacher-block")
        sub_text = clean(sub_block.get_text(" ", strip=True)) if sub_block else ""
        sub_teacher = absent = None
        m = re.match(r"^(.+?)\s+er\s+vikar\s+for\s+(.+)$", sub_text, re.IGNORECASE)
        if m:
            sub_teacher, absent = m.group(1).strip(), m.group(2).strip()
        weekday, day = days[column]
        start, end = slots[row]
        lessons.append(
            Lesson(
                date=day,
                weekday=weekday,
                start=start,
                end=end,
                subject=subject,
                teacher=teacher,
                room=room,
                raw=raw,
                teacher_absent=bool(sub_text),
                has_substitute=bool(re.search(r"\bvikar\b", sub_text, re.IGNORECASE)),
                substitute_text=sub_text or None,
                substitute_teacher=sub_teacher,
                absent_teacher=absent,
            )
        )

    lessons.sort(key=lambda lesson: (lesson.date or date.max, lesson.start))
    dated = sorted(d for _, d in days.values() if d)
    week_start = dated[0] - timedelta(days=dated[0].weekday()) if dated else None
    return Timetable(
        child_id=child.id, child_name=child.name, week_start=week_start, url=url, lessons=lessons
    )


# --------------------------------------------------------------------------- messages


def _conversation(raw: dict[str, Any]) -> Conversation:
    profile = raw.get("ProfileImageViewModel") or {}
    headers = raw.get("HeadersOfThreadedMessages") or []
    preview = None
    if headers and isinstance(headers[0], dict):
        preview = clean(headers[0].get("BodyPreview") or "") or None
    return Conversation(
        thread_id=str(raw.get("ThreadId") or ""),
        subject=clean(raw.get("Subject") or ""),
        latest_message_id=int(raw.get("LatestMessageId") or 0),
        date_text=clean(raw.get("Date") or ""),
        sender=clean(profile.get("Name") or raw.get("ThreadParticipantsString") or ""),
        sender_initials=clean(profile.get("Initials") or "") or None,
        participants=clean(raw.get("ThreadParticipantsString") or ""),
        messages_count=int(raw.get("MessagesCount") or 1),
        unread_count=int(raw.get("UnreadMessagesCount") or 0),
        is_unread=bool(raw.get("IsUnread")),
        has_attachments=bool(raw.get("HasAttachments")),
        preview=preview,
        latest_inbox_message_id=int(raw.get("LatestInboxMessageId") or 0),
    )


def parse_conversations(page_html: str) -> list[Conversation]:
    """Parse ``…/messages/conversations`` (the newest page of threads)."""
    soup = BeautifulSoup(page_html, "html.parser")
    data = _settings_json(soup, "MessageConversationsWithArchiveFunctionality")
    if data is None:
        data = _settings_json(soup, "MessageConversations")
    if not isinstance(data, dict) or "Conversations" not in data:
        raise LayoutError("Messages page has no conversation settings")
    return [_conversation(c) for c in data.get("Conversations") or [] if isinstance(c, dict)]


def parse_search(payload: Any) -> list[Conversation]:
    if not isinstance(payload, dict) or "Messages" not in payload:
        raise LayoutError("Unexpected message search response")
    return [_conversation(c) for c in payload.get("Messages") or [] if isinstance(c, dict)]


def _recipients(raw: Any) -> list[str]:
    names: list[str] = []
    if isinstance(raw, dict):
        for values in raw.values():
            for value in values or []:
                if isinstance(value, str):
                    names.append(clean(value))
                elif isinstance(value, dict):
                    names.append(clean(value.get("Name") or value.get("Text") or ""))
    return [n for n in names if n]


def parse_recipients(payload: Any, group: str) -> list[Recipient]:
    """Parse ``…/messages/Recipients/<group>``: the people the "+" picker offers."""
    if not isinstance(payload, list):
        raise LayoutError(f"Unexpected recipients response for {group}")
    recipients: list[Recipient] = []
    for raw in payload:
        if not isinstance(raw, dict) or raw.get("IsActive") is False:
            continue
        rid = str(raw.get("EncodedId") or "").strip()
        name = clean(html_lib.unescape(str(raw.get("Name") or "")))
        if rid and name:
            recipients.append(Recipient(id=rid, name=name, group=group))
    return recipients


COMPOSE_BODY = "ComposeMessage.MessageBody"
_SKIPPED_INPUTS = {"submit", "button", "image", "reset", "file"}
_REJECTION_SELECTORS = (
    ".validation-summary-errors",
    ".field-validation-error",
    ".ccl-feedback-error",
)


def parse_compose_form(page_html: str, page_url: str) -> tuple[str, list[tuple[str, str]]]:
    """The message form on a "new message" or "reply" page, as the browser would submit it.

    Returns the absolute form action and the fields in document order. Names can
    repeat (the page has three recipient pickers), so the fields are pairs.
    """
    soup = BeautifulSoup(page_html, "html.parser")
    form = next(
        (f for f in soup.find_all("form") if f.find("textarea", {"name": COMPOSE_BODY})), None
    )
    if form is None:
        raise LayoutError("Page has no message form")
    fields: list[tuple[str, str]] = []
    for control in form.find_all(["input", "select", "textarea"]):
        name = control.get("name")
        if not name or control.has_attr("disabled"):
            continue
        if control.name == "input":
            kind = str(control.get("type") or "text").lower()
            if kind in _SKIPPED_INPUTS:
                continue
            checkable = kind in ("checkbox", "radio")
            if checkable and not control.has_attr("checked"):
                continue
            fields.append((str(name), str(control.get("value", "on" if checkable else ""))))
        elif control.name == "select":
            options = control.find_all("option")
            chosen = [o for o in options if o.has_attr("selected")] or options[:1]
            for option in chosen:
                value = option.get("value")
                fields.append((str(name), str(value if value is not None else option.get_text())))
        else:
            # Like a browser, drop the one newline right after <textarea>.
            text = control.get_text()
            fields.append((str(name), text[1:] if text.startswith("\n") else text))
    return urljoin(page_url, str(form.get("action") or page_url)), fields


def compose_rejection(page_html: str) -> str | None:
    """Why the school showed the message form again after a send, or ``None`` if it did not."""
    soup = BeautifulSoup(page_html, "html.parser")
    if soup.find("textarea", {"name": COMPOSE_BODY}) is None:
        return None
    for selector in _REJECTION_SELECTORS:
        element = soup.select_one(selector)
        if element is not None and clean(element.get_text(" ")):
            return clean(element.get_text(" "))
    return "the message form came back without an explanation"


def parse_thread(payload: Any, thread_id: str, base_url: str = "") -> list[Message]:
    if not isinstance(payload, list):
        raise LayoutError("Unexpected thread response")
    messages: list[Message] = []
    for raw in payload:
        if not isinstance(raw, dict):
            continue
        body_html = raw.get("BaseText") or ""
        sent_text = clean(raw.get("SentReceivedDateText") or "")
        messages.append(
            Message(
                id=int(raw.get("Id") or 0),
                thread_id=thread_id,
                subject=clean(raw.get("Subject") or ""),
                sender=clean(raw.get("SenderName") or ""),
                sent_text=sent_text,
                sent_at=parse_danish_datetime(sent_text),
                body_html=body_html,
                body_text=html_to_text(body_html),
                attachments=_attachment_links(raw.get("AttachmentsLinks"), base_url),
                recipients=_recipients(raw.get("Recipients")),
            )
        )
    return messages


# --------------------------------------------------------------------------- calendar


def _event_time(raw: dict[str, Any], key: str) -> datetime | None:
    stamp = raw.get(f"{key}Timestamp")
    value = raw.get(key)
    if isinstance(value, str) and re.match(r"\d{4}-\d{2}-\d{2}T", value):
        try:
            parsed = datetime.fromisoformat(value[:19])
            return parsed.replace(tzinfo=TZ) if parsed.tzinfo is None else parsed
        except ValueError:
            pass
    legacy = raw.get(f"{key}Date")
    m = re.search(r"/Date\((\d+)\)/", str(legacy or ""))
    if m:
        return datetime.fromtimestamp(int(m.group(1)) / 1000, TZ)
    if isinstance(stamp, int | float):
        return datetime.fromtimestamp(stamp, TZ)
    return None


def parse_calendar_events(payload: Any) -> list[CalendarEvent]:
    if not isinstance(payload, list):
        raise LayoutError("Unexpected calendar response")
    events: list[CalendarEvent] = []
    for raw in payload:
        if not isinstance(raw, dict):
            continue
        start = _event_time(raw, "start")
        end = _event_time(raw, "end") or start
        if start is None or end is None:
            continue
        locations = raw.get("location") or []
        location = (
            ", ".join(clean(str(x.get("Name") if isinstance(x, dict) else x)) for x in locations)
            or None
        )
        events.append(
            CalendarEvent(
                id=str(raw.get("id") or raw.get("originalId") or ""),
                title=clean(raw.get("title") or raw.get("titleForDialog") or ""),
                start=start,
                end=end,
                all_day=bool(raw.get("allDay")),
                description=html_to_text(raw.get("description") or ""),
                author=clean(raw.get("authorName") or "") or None,
                location=location,
                invitees=[clean(str(i)) for i in raw.get("invitees") or []],
            )
        )
    events.sort(key=lambda e: e.start)
    return events
