import re
from collections.abc import AsyncIterator, Iterator
from dataclasses import replace
from datetime import date, datetime

import pytest
from aioresponses import aioresponses
from conftest import BASE_URL, HOME_URL, fixture_text
from pdf_factory import make_sfo_plan_pdf

from foraeldreintra import client as client_module
from foraeldreintra import parsers
from foraeldreintra.client import (
    ForaeldreIntraClient,
    message_html,
    normalize_school_url,
    pick_plan_attachments,
    plan_kind,
)
from foraeldreintra.exceptions import (
    AuthenticationError,
    CommunicationError,
    InvalidCredentialsError,
    LayoutError,
)
from foraeldreintra.models import Child, Link, Recipient
from foraeldreintra.text import TZ

CHILD_PATH = f"{BASE_URL}/parent/1001/Anna_B%C3%B8gh"
ITEM_PATH = f"{BASE_URL}/parent/1001/Anna_B%C3%B8ghitem/weeklyplansandhomework"
LOGIN_URL = f"{BASE_URL}/Account/IdpLogin"
SAML_URL = f"{BASE_URL}/saml/acs"
PLAN_PDF_URL = f"{BASE_URL}/file/messageattach/7001/SFO%20m%C3%A5nedsplan%20december%202026.pdf"


def mock_login(mocked: aioresponses, *, times: int = 1) -> None:
    """Register the whole login flow (login page, credentials POST, SAML POST, redirect home)."""
    for _ in range(times):
        mocked.get(LOGIN_URL, body=fixture_text("login.html"), content_type="text/html")
        mocked.post(LOGIN_URL, body=fixture_text("saml_form.html"), content_type="text/html")
        mocked.post(SAML_URL, status=302, headers={"Location": "/parent/1001/Anna_B%C3%B8gh/Index"})
        mocked.get(HOME_URL, body=fixture_text("home.html"), content_type="text/html")


def mock_html(
    mocked: aioresponses, url: str | re.Pattern[str], name: str, **kwargs: object
) -> None:
    mocked.get(url, body=fixture_text(name), content_type="text/html", **kwargs)


def mock_json(
    mocked: aioresponses, url: str | re.Pattern[str], name: str, **kwargs: object
) -> None:
    mocked.get(url, body=fixture_text(name), content_type="application/json", **kwargs)


@pytest.fixture
async def client() -> AsyncIterator[ForaeldreIntraClient]:
    async with ForaeldreIntraClient("demo", "forælder", "hemmeligt", request_interval=0) as c:
        yield c


@pytest.fixture
def mocked() -> Iterator[aioresponses]:
    with aioresponses() as m:
        yield m


class FrozenSaturday(datetime):
    @classmethod
    def now(cls, tz=None):  # type: ignore[no-untyped-def]
        return cls(2026, 12, 19, 10, 0, tzinfo=tz)


class FrozenWednesday(datetime):
    @classmethod
    def now(cls, tz=None):  # type: ignore[no-untyped-def]
        return cls(2026, 12, 16, 10, 0, tzinfo=tz)


# ----------------------------------------------------------------------------- helpers


def test_normalize_school_url() -> None:
    assert normalize_school_url("demo") == "https://demo.m.skoleintra.dk"
    assert normalize_school_url("demo.m.skoleintra.dk/") == "https://demo.m.skoleintra.dk"
    assert normalize_school_url("https://demo.m.skoleintra.dk/Account/x") == BASE_URL
    with pytest.raises(ValueError):
        normalize_school_url(" ")


def test_constructor_requires_credentials() -> None:
    with pytest.raises(ValueError):
        ForaeldreIntraClient("demo", "", "x")


def test_plan_kind() -> None:
    assert plan_kind("Det sker i Café Solsikke i december") == "Café Solsikke"
    assert plan_kind("Månedsplan fra SFO") == "SFO"
    assert plan_kind("Klubben i december") == "Klub"
    assert plan_kind("Månedsplan") == "Månedsplan"
    assert plan_kind("café") == "Café"


def test_pick_plan_attachments() -> None:
    plan = Link("SFO månedsplan december 2026.pdf", "/file/a.pdf")
    invitation = Link("Julefest invitation.pdf", "/file/b.pdf")
    other = Link("Plan.pdf", "/file/c.pdf")
    assert pick_plan_attachments([invitation, plan]) == [plan]
    assert pick_plan_attachments([invitation, other], "Månedsplan") == [other]
    assert pick_plan_attachments([other, Link("Plan2.pdf", "/file/d.pdf")], "Månedsplan") == []
    assert pick_plan_attachments([other], "Noget andet") == []
    assert pick_plan_attachments([Link("månedsplan.docx", "/file/e.docx")]) == []


# ----------------------------------------------------------------------------- login


async def test_login_flow_and_children(client: ForaeldreIntraClient, mocked: aioresponses) -> None:
    mock_login(mocked)
    children = await client.children()
    assert [(c.id, c.name, c.class_name) for c in children] == [
        ("1001", "Anna Bøgh", "1A"),
        ("1002", "Jonas Bøgh", "4B"),
        ("1003", "Lars Bøgh", "6A"),
    ]
    assert await client.children() is children  # cached
    posts = [k for k in mocked.requests if k[0] == "POST"]
    assert len(posts) == 2
    credentials = mocked.requests[posts[0]][0].kwargs["data"]
    assert credentials["__RequestVerificationToken"] == "demo-token-123"
    assert credentials["RoleType"] == "Parent"
    assert credentials["UserName"] == "forælder"


async def test_wrong_password_raises(client: ForaeldreIntraClient, mocked: aioresponses) -> None:
    mocked.get(LOGIN_URL, body=fixture_text("login.html"), content_type="text/html")
    mocked.post(LOGIN_URL, body=fixture_text("login.html"), content_type="text/html")
    with pytest.raises(InvalidCredentialsError):
        await client.children()


async def test_login_page_without_token_raises_layout_error(
    client: ForaeldreIntraClient, mocked: aioresponses
) -> None:
    mocked.get(LOGIN_URL, body="<html></html>", content_type="text/html")
    with pytest.raises(LayoutError):
        await client.login()


async def test_login_not_ending_on_parent_page_raises(
    client: ForaeldreIntraClient, mocked: aioresponses
) -> None:
    mocked.get(LOGIN_URL, body=fixture_text("login.html"), content_type="text/html")
    mocked.post(LOGIN_URL, body=fixture_text("saml_form.html"), content_type="text/html")
    mocked.post(SAML_URL, body="<html>hej</html>", content_type="text/html")
    with pytest.raises(AuthenticationError):
        await client.login()


async def test_http_error_raises_communication_error(
    client: ForaeldreIntraClient, mocked: aioresponses, anna: Child
) -> None:
    mock_login(mocked)
    mocked.get(f"{CHILD_PATH}/messages/conversations", status=500, body="fejl")
    with pytest.raises(CommunicationError):
        await client.conversations(anna)


async def test_session_expiry_logs_in_again_once(
    client: ForaeldreIntraClient, mocked: aioresponses, anna: Child
) -> None:
    mock_login(mocked)
    diary_url = f"{ITEM_PATH}/diary"
    mocked.get(diary_url, status=302, headers={"Location": "/Account/IdpLogin"})
    # The redirect target is fetched once, then the client logs in again.
    mocked.get(LOGIN_URL, body=fixture_text("login.html"), content_type="text/html")
    mock_login(mocked)
    mock_html(mocked, diary_url, "diary_overview.html")
    mock_html(mocked, f"{ITEM_PATH}/diary/notes/4242", "diary_notes.html")
    items = await client.homework(anna)
    assert len(items) == 4
    login_posts = [
        k for k in mocked.requests if k[0] == "POST" and k[1].path == "/Account/IdpLogin"
    ]
    assert len(mocked.requests[login_posts[0]]) == 2  # logged in twice in total


async def test_session_expiry_twice_gives_up(
    client: ForaeldreIntraClient, mocked: aioresponses, anna: Child
) -> None:
    mock_login(mocked)
    diary_url = f"{ITEM_PATH}/diary"
    for _ in range(2):
        mocked.get(diary_url, status=302, headers={"Location": "/Account/IdpLogin"})
    mocked.get(LOGIN_URL, body=fixture_text("login.html"), content_type="text/html")
    mock_login(mocked)
    mocked.get(LOGIN_URL, body=fixture_text("login.html"), content_type="text/html")
    with pytest.raises(AuthenticationError):
        await client.homework(anna)


# ----------------------------------------------------------------------------- pages


async def test_homework(client: ForaeldreIntraClient, mocked: aioresponses, anna: Child) -> None:
    mock_login(mocked)
    mock_html(mocked, f"{ITEM_PATH}/diary", "diary_overview.html")
    mock_html(mocked, f"{ITEM_PATH}/diary/notes/4242", "diary_notes.html")
    items = await client.homework(anna)
    assert [(i.date, i.subject) for i in items] == [
        (date(2026, 12, 16), "Dansk"),
        (date(2026, 12, 16), "Natur/teknologi"),
        (date(2026, 12, 17), "Dansk"),
        (date(2026, 12, 17), "Matematik"),
    ]
    assert items[2].day_attachments[0].url == f"{BASE_URL}/file/diary/123/Ugens%20dyr.docx"


async def test_homework_without_diary_returns_empty(
    client: ForaeldreIntraClient, mocked: aioresponses, anna: Child
) -> None:
    mock_login(mocked)
    mocked.get(f"{ITEM_PATH}/diary", body="<html></html>", content_type="text/html")
    assert await client.homework(anna) == []


async def test_weekplan_for_given_week(
    client: ForaeldreIntraClient, mocked: aioresponses, anna: Child
) -> None:
    mock_login(mocked)
    mock_html(mocked, f"{ITEM_PATH}/item/class/51-2026", "weekplan_51.html")
    plan = await client.weekplan(anna, week="51-2026")
    assert plan is not None
    assert plan.week == "51-2026"
    assert len(plan.days) == 5


async def test_weekplan_for_date(
    client: ForaeldreIntraClient, mocked: aioresponses, anna: Child
) -> None:
    mock_login(mocked)
    mock_html(mocked, f"{ITEM_PATH}/item/class/51-2026", "weekplan_51.html")
    plan = await client.weekplan(anna, week=date(2026, 12, 17))
    assert plan is not None
    assert plan.week == "51-2026"


async def test_weekplan_without_plan_returns_none(
    client: ForaeldreIntraClient, mocked: aioresponses, anna: Child
) -> None:
    mock_login(mocked)
    mock_html(mocked, f"{ITEM_PATH}/item/class/52-2026", "weekplan_null.html")
    assert await client.weekplan(anna, week="52-2026") is None


async def test_weekplan_newest_from_list(
    client: ForaeldreIntraClient, mocked: aioresponses, anna: Child
) -> None:
    mock_login(mocked)
    mock_html(mocked, f"{ITEM_PATH}/list", "weekplan_list.html")
    mock_html(mocked, f"{ITEM_PATH}/item/class/51-2026", "weekplan_51.html")
    plan = await client.weekplan(anna)
    assert plan is not None
    assert plan.week == "51-2026"


async def test_weekplan_fallback_to_current_week(
    client: ForaeldreIntraClient, mocked: aioresponses, anna: Child, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(client_module, "datetime", FrozenWednesday)
    mock_login(mocked)
    mock_html(mocked, f"{ITEM_PATH}/list", "weekplan_list_empty.html")
    mock_html(mocked, f"{ITEM_PATH}/item/class/51-2026", "weekplan_51.html")
    plan = await client.weekplan(anna)
    assert plan is not None
    assert plan.week == "51-2026"


async def test_weekplan_fallback_tries_next_week_on_saturday(
    client: ForaeldreIntraClient, mocked: aioresponses, anna: Child, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(client_module, "datetime", FrozenSaturday)
    mock_login(mocked)
    mock_html(mocked, f"{ITEM_PATH}/list", "weekplan_list_empty.html")
    mock_html(mocked, f"{ITEM_PATH}/item/class/52-2026", "weekplan_null.html")
    mock_html(mocked, f"{ITEM_PATH}/item/class/51-2026", "weekplan_51.html")
    plan = await client.weekplan(anna)
    assert plan is not None
    assert plan.week == "51-2026"


async def test_weekplan_page_without_app_returns_none(
    client: ForaeldreIntraClient, mocked: aioresponses, anna: Child
) -> None:
    mock_login(mocked)
    mocked.get(f"{ITEM_PATH}/item/class/49-2026", body="<html></html>", content_type="text/html")
    assert await client.weekplan(anna, week="49-2026") is None


async def test_timetable(client: ForaeldreIntraClient, mocked: aioresponses, anna: Child) -> None:
    mock_login(mocked)
    mock_html(
        mocked, f"{CHILD_PATH}/schedules/schedule/scheme?weekStartDate=2026-12-14", "timetable.html"
    )
    table = await client.timetable(anna, date(2026, 12, 16))
    assert table.week_start == date(2026, 12, 14)
    assert len(table.lessons) == 5
    assert table.lessons[1].substitute_text == "AB er vikar for KH"


async def test_timetable_defaults_to_this_week(
    client: ForaeldreIntraClient, mocked: aioresponses, anna: Child, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(client_module, "datetime", FrozenWednesday)
    mock_login(mocked)
    mock_html(
        mocked, f"{CHILD_PATH}/schedules/schedule/scheme?weekStartDate=2026-12-14", "timetable.html"
    )
    assert (await client.timetable(anna)).week_start == date(2026, 12, 14)


async def test_conversations(
    client: ForaeldreIntraClient, mocked: aioresponses, anna: Child
) -> None:
    mock_login(mocked)
    mock_html(mocked, f"{CHILD_PATH}/messages/conversations", "inbox.html")
    conversations = await client.conversations(anna)
    assert [c.thread_id for c in conversations] == ["9001", "9002", "9003"]


async def test_search_messages(
    client: ForaeldreIntraClient, mocked: aioresponses, anna: Child
) -> None:
    mock_login(mocked)
    mock_json(
        mocked,
        re.compile(r".*/messages/conversations/search\?searchRequest=m%C3%A5nedsplan$"),
        "search.json",
    )
    found = await client.search_messages(anna, "månedsplan")
    assert [c.thread_id for c in found] == ["9001", "9002"]


async def test_search_messages_non_json_raises(
    client: ForaeldreIntraClient, mocked: aioresponses, anna: Child
) -> None:
    mock_login(mocked)
    mocked.get(re.compile(r".*/search\?.*"), body="<html>nej</html>", content_type="text/html")
    with pytest.raises(LayoutError):
        await client.search_messages(anna, "x")


async def test_thread(client: ForaeldreIntraClient, mocked: aioresponses, anna: Child) -> None:
    mock_login(mocked)
    mock_json(mocked, re.compile(r".*/loadmessagesforselectedconversation\?.*"), "thread.json")
    conversation = (await _inbox(client, mocked, anna))[0]
    (message,) = await client.thread(anna, conversation)
    (url,) = [k[1] for k in mocked.requests if "loadmessages" in str(k[1])]
    assert dict(url.query) == {
        "threadId": "9001",
        "takeFromRootMessageId": "5001",
        "takeToMessageId": "0",
        "searchRequest": "",
    }
    assert message.sender == "Karen Holm (KH)"
    assert len(message.attachments) == 2


def _posted(mocked: aioresponses, path_end: str) -> list[dict[str, object]]:
    return [
        call.kwargs
        for (method, url), calls in mocked.requests.items()
        if method == "POST" and url.path.endswith(path_end)
        for call in calls
    ]


async def test_inbox_carries_latest_inbox_message_id(
    client: ForaeldreIntraClient, mocked: aioresponses, anna: Child
) -> None:
    mock_login(mocked)
    first, second, _ = await _inbox(client, mocked, anna)
    assert (first.latest_inbox_message_id, second.latest_inbox_message_id) == (0, 4999)


async def test_mark_read_posts_the_web_pages_request(
    client: ForaeldreIntraClient, mocked: aioresponses, anna: Child
) -> None:
    mock_login(mocked)
    conversation = (await _inbox(client, mocked, anna))[1]
    mocked.post(f"{CHILD_PATH}/messages/UpdateMessagesReadState", body="")
    await client.mark_read(anna, conversation)
    (sent,) = _posted(mocked, "/messages/UpdateMessagesReadState")
    assert sent["data"] == {
        "selectionState[ThreadIds][]": "9002",
        "selectionState[LatestMessageId]": "5002",
        "selectionState[LatestInboxMessageId]": "4999",
        "isRead": "true",
    }
    assert sent["headers"]["X-Requested-With"] == "XMLHttpRequest"  # type: ignore[index]


async def test_mark_unread_and_inbox_id_fallback(
    client: ForaeldreIntraClient, mocked: aioresponses, anna: Child
) -> None:
    mock_login(mocked)
    conversation = (await _inbox(client, mocked, anna))[0]
    mocked.post(f"{CHILD_PATH}/messages/UpdateMessagesReadState", body="")
    await client.mark_read(anna, conversation, read=False)
    (sent,) = _posted(mocked, "/messages/UpdateMessagesReadState")
    assert sent["data"]["selectionState[LatestInboxMessageId]"] == "5001"  # type: ignore[index]
    assert sent["data"]["isRead"] == "false"  # type: ignore[index]


async def test_mark_read_without_thread_uses_the_message_id(
    client: ForaeldreIntraClient, mocked: aioresponses, anna: Child
) -> None:
    mock_login(mocked)
    conversation = replace((await _inbox(client, mocked, anna))[1], thread_id="")
    mocked.post(f"{CHILD_PATH}/messages/UpdateMessagesReadState", body="")
    await client.mark_read(anna, conversation)
    (sent,) = _posted(mocked, "/messages/UpdateMessagesReadState")
    assert sent["data"] == {"selectionState[MessageIds][]": "4999", "isRead": "true"}


async def test_mark_read_logs_in_again_when_the_session_expired(
    client: ForaeldreIntraClient, mocked: aioresponses, anna: Child
) -> None:
    mock_login(mocked)
    conversation = (await _inbox(client, mocked, anna))[0]
    url = f"{CHILD_PATH}/messages/UpdateMessagesReadState"
    mocked.post(url, status=302, headers={"Location": "/Account/IdpLogin"})
    # The redirect target is fetched once, then the client logs in again.
    mocked.get(LOGIN_URL, body=fixture_text("login.html"), content_type="text/html")
    mock_login(mocked)
    mocked.post(url, body="")
    await client.mark_read(anna, conversation)
    assert len(_posted(mocked, "/messages/UpdateMessagesReadState")) == 2


async def test_mark_read_http_error_raises(
    client: ForaeldreIntraClient, mocked: aioresponses, anna: Child
) -> None:
    mock_login(mocked)
    conversation = (await _inbox(client, mocked, anna))[0]
    mocked.post(f"{CHILD_PATH}/messages/UpdateMessagesReadState", status=500)
    with pytest.raises(CommunicationError):
        await client.mark_read(anna, conversation)


async def _inbox(client: ForaeldreIntraClient, mocked: aioresponses, anna: Child) -> list:  # type: ignore[type-arg]
    mock_html(mocked, f"{CHILD_PATH}/messages/conversations", "inbox.html")
    return await client.conversations(anna)


# ----------------------------------------------------------------------------- writing messages

REPLY_PAGE = re.compile(r".*/messages/conversations/replyall\?.*all=false.*")
REPLY_ACTION = f"{CHILD_PATH}/messages/conversations/replyall?threadId=9002&messageId=4999"
QUOTE = "<div style='color:#545454;'><b>Bent Lund</b> skrev:<br/>Invitation til julefest.</div>"
NEW_PAGE = f"{CHILD_PATH}/messages/create/message?type=Conversations&pageIndex=1"
KAREN = Recipient(id="KH", name="Karen Holm", group="Staff")
SOREN = Recipient(id="SK", name="Søren Kjær", group="Staff")


def _sent_back_to_inbox(mocked: aioresponses, action: str) -> None:
    inbox = "/parent/1001/Anna_B%C3%B8gh/messages/conversations"
    mocked.post(action, status=302, headers={"Location": inbox})
    mock_html(mocked, f"{CHILD_PATH}/messages/conversations", "inbox.html")


def _form_posts(mocked: aioresponses) -> list[list[tuple[str, str]]]:
    return [
        call.kwargs["data"]
        for (method, url), calls in mocked.requests.items()
        if method == "POST" and "/messages/" in url.path
        for call in calls
    ]


def test_message_html() -> None:
    assert message_html("Hej Karen\r\n\r\nAnna er syg <i dag> & i morgen.\nHilsen\n\n\n") == (
        "<p>Hej Karen</p><p>Anna er syg &lt;i dag&gt; &amp; i morgen.<br />Hilsen</p>"
    )


def test_compose_form_reads_a_textarea_like_a_browser() -> None:
    page = (
        '<form action="send" method="post"><textarea name="ComposeMessage.MessageBody">\n'
        "Hej\n</textarea></form>"
    )
    action, fields = parsers.parse_compose_form(page, f"{CHILD_PATH}/messages/x")
    assert action == f"{CHILD_PATH}/messages/send"
    assert fields == [("ComposeMessage.MessageBody", "Hej\n")]


async def test_message_recipients(
    client: ForaeldreIntraClient, mocked: aioresponses, anna: Child
) -> None:
    mock_login(mocked)
    mock_json(mocked, f"{CHILD_PATH}/messages/Recipients/Staff", "recipients_staff.json")
    mock_json(
        mocked, f"{CHILD_PATH}/messages/Recipients/SchoolManagement", "recipients_management.json"
    )
    recipients = await client.message_recipients(anna)
    assert [(r.id, r.name, r.group) for r in recipients] == [
        ("KH", "Karen Holm", "Staff"),
        ("MM", "Mette Madsen", "Staff"),
        ("SK", "Søren Kjær", "Staff"),
        ("LL", "Lise Leder", "SchoolManagement"),
    ]


async def test_reply_posts_the_web_pages_form(
    client: ForaeldreIntraClient, mocked: aioresponses, anna: Child
) -> None:
    mock_login(mocked)
    conversation = (await _inbox(client, mocked, anna))[1]
    mock_html(mocked, REPLY_PAGE, "compose_reply.html")
    _sent_back_to_inbox(mocked, REPLY_ACTION)
    await client.reply(anna, conversation, "Tak, vi har styr på det.\nHilsen Bøgh")
    (page_url,) = [u for (m, u) in mocked.requests if m == "GET" and "replyall" in u.path]
    # The latest message the parent received, not the parent's own latest message.
    assert dict(page_url.query) == {"threadId": "9002", "messageId": "4999", "all": "false"}
    (fields,) = _form_posts(mocked)
    picker = [
        ("RecipientsGroup", "Empty"),
        ("RecipientsSubGroup", ""),
        ("RecipientsSubGroup", ""),
        ("ShowInactiveUsers", "false"),
    ]
    assert fields == [
        *picker,
        ("ComposeMessage.RecipientsEncodedIds", "!4711"),
        *picker,
        ("ComposeMessage.CcRecipientsEncodedIds", ""),
        *picker,
        ("ComposeMessage.BccRecipientsEncodedIds", ""),
        ("ComposeMessage.DraftMessageId", "0"),
        ("NewMessageType", "Reply"),
        ("MessageTabType", "Conversations"),
        ("ForwardOrReplyMessageId", "4999"),
        ("ComposeMessage.Subject", "Pakkeliste til lejrskolen"),
        ("ComposeMessage.MessageBody", "<p>Tak, vi har styr på det.<br />Hilsen Bøgh</p>" + QUOTE),
        ("ComposeMessage.AttachmentsJson", ""),
        ("UploadResultsJson", ""),
        ("ComposeMessage.MessagePostAction", "Send"),
    ]


async def test_send_message_fills_in_recipients_and_subject(
    client: ForaeldreIntraClient, mocked: aioresponses, anna: Child
) -> None:
    mock_login(mocked)
    mock_html(mocked, NEW_PAGE, "compose_new.html")
    _sent_back_to_inbox(mocked, NEW_PAGE)
    await client.send_message(anna, [KAREN, SOREN, KAREN], "  Syg i dag ", "Anna er syg i dag.")
    (fields,) = _form_posts(mocked)
    sent = dict(fields)
    assert sent["ComposeMessage.RecipientsEncodedIds"] == "KH,SK"
    assert sent["ComposeMessage.CcRecipientsEncodedIds"] == ""
    assert sent["ComposeMessage.Subject"] == "Syg i dag"
    assert sent["ComposeMessage.MessageBody"] == "<p>Anna er syg i dag.</p>"
    assert sent["NewMessageType"] == "New"
    assert fields[-1] == ("ComposeMessage.MessagePostAction", "Send")
    assert [name for name, _ in fields].count("ComposeMessage.MessagePostAction") == 1


@pytest.mark.parametrize(
    ("recipients", "subject", "text"),
    [
        ([], "Syg", "Anna er syg."),
        ([KAREN], "   ", "Anna er syg."),
        ([KAREN], "x" * 51, "Anna er syg."),
        ([KAREN], "Syg", " \n "),
    ],
)
async def test_send_message_refuses_incomplete_messages(
    client: ForaeldreIntraClient,
    mocked: aioresponses,
    anna: Child,
    recipients: list[Recipient],
    subject: str,
    text: str,
) -> None:
    mock_login(mocked)
    mock_html(mocked, NEW_PAGE, "compose_new.html")
    with pytest.raises(ValueError):
        await client.send_message(anna, recipients, subject, text)
    assert _form_posts(mocked) == []


async def test_reply_falls_back_to_the_latest_message(
    client: ForaeldreIntraClient, mocked: aioresponses, anna: Child
) -> None:
    mock_login(mocked)
    conversation = replace((await _inbox(client, mocked, anna))[1], latest_inbox_message_id=0)
    mock_html(mocked, REPLY_PAGE, "compose_reply.html")
    _sent_back_to_inbox(mocked, REPLY_ACTION)
    await client.reply(anna, conversation, "Tak")
    (page_url,) = [u for (m, u) in mocked.requests if m == "GET" and "replyall" in u.path]
    assert page_url.query["messageId"] == "5002"


async def test_reply_needs_a_thread(
    client: ForaeldreIntraClient, mocked: aioresponses, anna: Child
) -> None:
    mock_login(mocked)
    conversation = replace((await _inbox(client, mocked, anna))[1], thread_id="")
    with pytest.raises(ValueError):
        await client.reply(anna, conversation, "Tak")


async def test_rejected_message_raises_with_the_schools_reason(
    client: ForaeldreIntraClient, mocked: aioresponses, anna: Child
) -> None:
    mock_login(mocked)
    mock_html(mocked, NEW_PAGE, "compose_new.html")
    mocked.post(NEW_PAGE, body=fixture_text("compose_rejected.html"), content_type="text/html")
    with pytest.raises(CommunicationError, match="mindst én modtager"):
        await client.send_message(anna, [KAREN], "Syg", "Anna er syg.")


async def test_form_shown_again_without_a_reason_raises(
    client: ForaeldreIntraClient, mocked: aioresponses, anna: Child
) -> None:
    mock_login(mocked)
    mock_html(mocked, NEW_PAGE, "compose_new.html")
    mocked.post(NEW_PAGE, body=fixture_text("compose_new.html"), content_type="text/html")
    with pytest.raises(CommunicationError, match="did not accept"):
        await client.send_message(anna, [KAREN], "Syg", "Anna er syg.")


async def test_message_is_not_sent_twice_when_the_session_expired(
    client: ForaeldreIntraClient, mocked: aioresponses, anna: Child
) -> None:
    mock_login(mocked)
    mock_html(mocked, NEW_PAGE, "compose_new.html")
    mocked.post(NEW_PAGE, status=302, headers={"Location": "/Account/IdpLogin"})
    mocked.get(LOGIN_URL, body=fixture_text("login.html"), content_type="text/html")
    with pytest.raises(AuthenticationError):
        await client.send_message(anna, [KAREN], "Syg", "Anna er syg.")
    assert len(_form_posts(mocked)) == 1


async def test_send_http_error_raises(
    client: ForaeldreIntraClient, mocked: aioresponses, anna: Child
) -> None:
    mock_login(mocked)
    mock_html(mocked, NEW_PAGE, "compose_new.html")
    mocked.post(NEW_PAGE, status=500)
    with pytest.raises(CommunicationError):
        await client.send_message(anna, [KAREN], "Syg", "Anna er syg.")


async def test_page_without_a_message_form_raises_layout_error(
    client: ForaeldreIntraClient, mocked: aioresponses, anna: Child
) -> None:
    mock_login(mocked)
    mock_html(mocked, NEW_PAGE, "inbox.html")
    with pytest.raises(LayoutError):
        await client.send_message(anna, [KAREN], "Syg", "Anna er syg.")
    assert _form_posts(mocked) == []


async def test_calendar_events(
    client: ForaeldreIntraClient, mocked: aioresponses, anna: Child
) -> None:
    mock_login(mocked)
    mock_json(mocked, re.compile(r".*/calendareventsource/SchoolEvents\?.*"), "calendar.json")
    events = await client.calendar_events(anna, date(2026, 12, 14), date(2026, 12, 21))
    assert [e.title for e in events] == ["Julefest i hallen", "Juleferie begynder"]
    (url,) = [k[1] for k in mocked.requests if "SchoolEvents" in str(k[1])]
    assert url.query["departmentIds"] == "[0]"
    assert int(url.query["start"]) == int(datetime(2026, 12, 14, tzinfo=TZ).timestamp())
    assert int(url.query["end"]) == int(datetime(2026, 12, 21, tzinfo=TZ).timestamp())


# ----------------------------------------------------------------------------- monthly plans


def mock_plan_threads(mocked: aioresponses) -> None:
    mock_json(mocked, re.compile(r".*/messages/conversations/search\?.*"), "search.json")
    mock_json(
        mocked,
        re.compile(r".*/loadmessagesforselectedconversation\?.*"),
        "thread.json",
        repeat=True,
    )


async def test_monthly_plans_picks_only_the_plan_pdf(
    client: ForaeldreIntraClient, mocked: aioresponses, anna: Child
) -> None:
    mock_login(mocked)
    mock_plan_threads(mocked)
    refs = await client.monthly_plans(anna)
    assert len(refs) == 1  # the invitation PDF is skipped, the second thread is a duplicate
    ref = refs[0]
    assert ref.attachment.title == "SFO månedsplan december 2026.pdf"
    assert ref.kind == "SFO"
    assert (ref.year, ref.month) == (2026, 12)
    assert ref.thread_id == "9001"
    assert ref.message_id == 5001
    assert ref.sent_at == datetime(2026, 11, 30, 11, 25, tzinfo=TZ)
    assert ref.child_name == "Anna Bøgh"


async def test_monthly_plan_end_to_end(
    client: ForaeldreIntraClient, mocked: aioresponses, anna: Child
) -> None:
    mock_login(mocked)
    mock_plan_threads(mocked)
    mocked.get(PLAN_PDF_URL, body=make_sfo_plan_pdf(), content_type="application/pdf")
    (ref,) = await client.monthly_plans(anna)
    plan = await client.monthly_plan(ref)
    assert plan.kind == "SFO"
    assert (plan.year, plan.month) == (2026, 12)
    assert len(plan.days) == 31
    assert plan.day(date(2026, 12, 3)).text.startswith("Julehygge")  # type: ignore[union-attr]
    assert len(plan.other_pages) == 1


# ----------------------------------------------------------------------------- download


async def test_download_returns_bytes(client: ForaeldreIntraClient, mocked: aioresponses) -> None:
    mock_login(mocked)
    mocked.get(
        f"{BASE_URL}/file/diary/123/Ugens%20dyr.docx",
        body=b"DOCX-BYTES",
        content_type="application/octet-stream",
    )
    link = Link("Ugens dyr.docx", f"{BASE_URL}/file/diary/123/Ugens%20dyr.docx")
    assert await client.download(link) == b"DOCX-BYTES"


async def test_download_accepts_relative_path(
    client: ForaeldreIntraClient, mocked: aioresponses
) -> None:
    mock_login(mocked)
    mocked.get(f"{BASE_URL}/file/x/a.pdf", body=b"%PDF", content_type="application/pdf")
    assert await client.download("/file/x/a.pdf") == b"%PDF"


@pytest.mark.parametrize(
    "url",
    [
        "https://other.example.org/file/a.pdf",
        "https://demo.m.skoleintra.dk.evil.example/file/a.pdf",
        "/parent/1001/Anna_B%C3%B8gh/Index",
        f"{BASE_URL}/Account/IdpLogin",
    ],
)
async def test_download_refuses_foreign_hosts_and_other_paths(
    client: ForaeldreIntraClient, mocked: aioresponses, url: str
) -> None:
    with pytest.raises(ValueError, match="Only"):
        await client.download(url)
    assert not mocked.requests  # nothing was fetched, not even the login page


async def test_download_html_page_raises(
    client: ForaeldreIntraClient, mocked: aioresponses
) -> None:
    mock_login(mocked)
    mocked.get(
        f"{BASE_URL}/file/x/a.pdf", body="<!DOCTYPE html><html></html>", content_type="text/html"
    )
    with pytest.raises(LayoutError):
        await client.download("/file/x/a.pdf")
