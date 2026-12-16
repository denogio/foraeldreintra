import json
from datetime import date, datetime

import pytest
from conftest import BASE_URL, HOME_URL, fixture_text

from foraeldreintra import parsers
from foraeldreintra.exceptions import LayoutError
from foraeldreintra.models import Child
from foraeldreintra.text import TZ


def test_parse_children_menu_and_current_child() -> None:
    children = parsers.parse_children(fixture_text("home.html"), HOME_URL)
    assert [(c.id, c.name, c.class_name, c.slug) for c in children] == [
        ("1001", "Anna Bøgh", "1A", "Anna_B%C3%B8gh"),
        ("1002", "Jonas Bøgh", "4B", "Jonas_B%C3%B8gh"),
        ("1003", "Lars Bøgh", "6A", "Lars_B%C3%B8gh"),
    ]
    assert children[0].first_name == "Anna"
    assert children[0].path == "/parent/1001/Anna_B%C3%B8gh"


def test_parse_children_strips_item_suffix_from_slug() -> None:
    url = f"{BASE_URL}/parent/1001/Anna_B%C3%B8ghitem/weeklyplansandhomework/diary"
    children = parsers.parse_children(fixture_text("home.html"), url)
    assert children[0].slug == "Anna_B%C3%B8gh"


def test_parse_diary_id() -> None:
    assert parsers.parse_diary_id(fixture_text("diary_overview.html")) == "4242"
    assert parsers.parse_diary_id("<html></html>") is None


def test_parse_homework_table_entry(anna: Child) -> None:
    items = parsers.parse_homework_notes(fixture_text("diary_notes.html"), anna, BASE_URL)
    thursday = [i for i in items if i.date == date(2026, 12, 17)]
    assert [i.subject for i in thursday] == ["Dansk", "Matematik"]  # empty ENGELSK row is dropped
    dansk, matematik = thursday
    assert dansk.text == "Læs s. 22-23"
    assert dansk.raw_text == "Læs s. 22-23"
    assert dansk.date_text == "Torsdag, 17. dec. 2026"
    assert dansk.child_id == "1001"
    assert dansk.child_name == "Anna Bøgh"
    assert matematik.text == "Opgave 1\nOpgave 2"  # nested table flattened
    assert matematik.raw_text == "Opgave 1 Opgave 2"
    for item in thursday:
        assert [(a.title, a.url) for a in item.day_attachments] == [
            ("Ugens dyr.docx", f"{BASE_URL}/file/diary/123/Ugens%20dyr.docx")
        ]
        assert item.day_attachments[0].is_file


def test_parse_homework_freeform_entry(anna: Child) -> None:
    items = parsers.parse_homework_notes(fixture_text("diary_notes.html"), anna, BASE_URL)
    wednesday = [i for i in items if i.date == date(2026, 12, 16)]
    assert [(i.subject, i.text) for i in wednesday] == [
        ("Dansk", "Læs 20 min."),
        ("Natur/teknologi", "Medbring en planche."),
    ]
    assert all(not i.day_attachments for i in wednesday)
    # Sorted by date, then subject.
    assert [i.date for i in items] == [date(2026, 12, 16)] * 2 + [date(2026, 12, 17)] * 2


def test_parse_homework_notes_empty_page(anna: Child) -> None:
    assert parsers.parse_homework_notes("<html></html>", anna) == []


def test_parse_weekplan_list() -> None:
    result = parsers.parse_weekplan_list(fixture_text("weekplan_list.html"), BASE_URL)
    assert [(w, t) for w, t, _ in result] == [("51-2026", "Uge 51"), ("50-2026", "Uge 50")]
    assert result[0][2] == (
        f"{BASE_URL}/parent/1001/Anna_B%C3%B8ghitem/weeklyplansandhomework/item/class/51-2026"
    )
    assert parsers.parse_weekplan_list(fixture_text("weekplan_list_empty.html")) == []


def test_parse_weekplan(anna: Child) -> None:
    plan = parsers.parse_weekplan(fixture_text("weekplan_51.html"), anna, "u", BASE_URL)
    assert plan.week == "51-2026"
    assert plan.week_number == 51
    assert plan.year == 2026
    assert plan.class_name == "1A"
    assert plan.title == "Ugeplan for 1A – uge 51"
    assert [(g.subject, g.text) for g in plan.general] == [
        (
            "Matematik",
            "Matematikbogen s. 62-67 laves færdig.\n"
            "Mangler nogle sider må de gerne laves færdig hjemme :)",
        ),
        ("Dansk", "De får to legetimer på tirsdag. De må medbringe et brætspil."),
    ]
    assert [(a.title, a.url) for a in plan.general[1].attachments] == [
        ("Ordliste.pdf", f"{BASE_URL}/file/weekplan/501/Ordliste.pdf")
    ]
    assert [(d.weekday, d.date, d.formatted_date) for d in plan.days] == [
        ("Mandag", date(2026, 12, 14), "14. dec."),
        ("Tirsdag", date(2026, 12, 15), "15. dec."),
        ("Onsdag", date(2026, 12, 16), "16. dec."),
        ("Torsdag", date(2026, 12, 17), "17. dec."),
        ("Fredag", date(2026, 12, 18), "18. dec."),
    ]
    assert plan.days[0].lessons[0].text == "Vi synger Lucia-sange."
    assert plan.days[2].lessons[0].text == "Husk biblioteksbøger onsdag"
    assert [a.title for a in plan.attachments] == ["Ugebrev.pdf"]


def test_parse_weekplan_null_selected_plan(anna: Child) -> None:
    plan = parsers.parse_weekplan(
        fixture_text("weekplan_null.html"), anna, "u", BASE_URL, fallback_week="52-2026"
    )
    assert plan.week == "52-2026"
    assert plan.class_name is None
    assert plan.title == "Ugeplan – uge 52"
    assert plan.general == []
    assert plan.days == []


def test_parse_weekplan_without_settings_raises(anna: Child) -> None:
    with pytest.raises(LayoutError):
        parsers.parse_weekplan("<html></html>", anna, "u")


def test_parse_weekplan_invalid_json_raises(anna: Child) -> None:
    page = '<div data-clientlogic-settings-WeeklyPlansApp="{not json"></div>'
    with pytest.raises(LayoutError):
        parsers.parse_weekplan(page, anna, "u")


def test_parse_timetable(anna: Child) -> None:
    table = parsers.parse_timetable(
        fixture_text("timetable.html"), anna, "u", week_start=date(2026, 12, 14)
    )
    assert table.week_start == date(2026, 12, 14)
    assert len(table.lessons) == 5
    assert [(x.date, x.start, x.subject, x.teacher, x.room) for x in table.lessons] == [
        (date(2026, 12, 14), "08:05", "Dansk", "KH", "1.12"),
        (date(2026, 12, 14), "09:15", "Dansk", "KH", "1.12"),
        (date(2026, 12, 14), "10:30", "Idræt", "BL", "Hallen"),
        (date(2026, 12, 15), "08:05", "Matematik", "KH", "1.12"),
        (date(2026, 12, 15), "10:30", "Engelsk", "BL", "2.03"),
    ]
    substitute = table.lessons[1]
    assert substitute.end == "10:15"
    assert substitute.weekday == "Mandag"
    assert substitute.teacher_absent
    assert substitute.has_substitute
    assert substitute.substitute_teacher == "AB"
    assert substitute.absent_teacher == "KH"
    assert substitute.substitute_text == "AB er vikar for KH"
    assert not table.lessons[0].teacher_absent
    assert [x.start for x in table.for_day(date(2026, 12, 15))] == ["08:05", "10:30"]


def test_parse_timetable_without_grid(anna: Child) -> None:
    table = parsers.parse_timetable("<html></html>", anna, "u")
    assert table.week_start is None
    assert table.lessons == []


def test_parse_conversations() -> None:
    conversations = parsers.parse_conversations(fixture_text("inbox.html"))
    assert [c.thread_id for c in conversations] == ["9001", "9002", "9003"]
    first = conversations[0]
    assert first.subject == "Månedsplan fra SFO"
    assert first.latest_message_id == 5001
    assert first.date_text == "30. nov."
    assert first.sender == "Karen Holm"
    assert first.sender_initials == "KH"
    assert first.is_unread
    assert first.unread_count == 1
    assert first.has_attachments
    assert first.messages_count == 1
    assert first.preview == "Kære forældre, her er månedsplanen for december."
    assert conversations[1].messages_count == 2
    assert not conversations[2].has_attachments
    assert not conversations[2].is_unread


def test_parse_conversations_without_settings_raises() -> None:
    with pytest.raises(LayoutError):
        parsers.parse_conversations("<html></html>")


def test_parse_search() -> None:
    payload = json.loads(fixture_text("search.json"))
    assert [c.thread_id for c in parsers.parse_search(payload)] == ["9001", "9002"]
    with pytest.raises(LayoutError):
        parsers.parse_search({"unexpected": 1})


def test_parse_thread() -> None:
    payload = json.loads(fixture_text("thread.json"))
    (message,) = parsers.parse_thread(payload, "9001", BASE_URL)
    assert message.id == 5001
    assert message.thread_id == "9001"
    assert message.sender == "Karen Holm (KH)"
    assert message.sent_at == datetime(2026, 11, 30, 11, 25, tzinfo=TZ)
    assert message.body_text == "Kære forældre,\nHer er månedsplanen for december."
    assert [(a.title, a.url) for a in message.attachments] == [
        (
            "SFO månedsplan december 2026.pdf",
            f"{BASE_URL}/file/messageattach/7001/SFO%20m%C3%A5nedsplan%20december%202026.pdf",
        ),
        (
            "Julefest invitation.pdf",
            f"{BASE_URL}/file/messageattach/7002/Julefest%20invitation.pdf",
        ),
    ]
    assert message.recipients == ["Anna Bøgh 1A", "Bent Lund (BL)"]
    with pytest.raises(LayoutError):
        parsers.parse_thread({"not": "a list"}, "9001")


def test_parse_calendar_events() -> None:
    events = parsers.parse_calendar_events(json.loads(fixture_text("calendar.json")))
    assert [e.id for e in events] == ["evt2", "evt1"]  # sorted by start
    timed, all_day = events
    assert timed.title == "Julefest i hallen"
    assert not timed.all_day
    assert timed.start == datetime(2026, 12, 17, 9, 0, tzinfo=TZ)
    assert timed.end == datetime(2026, 12, 17, 11, 30, tzinfo=TZ)
    assert timed.location == "Hallen, Skolegården"
    assert timed.description == "Alle er velkomne.\nMedbring en kage."
    assert all_day.all_day
    assert all_day.start == datetime(2026, 12, 18, 0, 0, tzinfo=TZ)
    assert all_day.location is None
    with pytest.raises(LayoutError):
        parsers.parse_calendar_events({"x": 1})


def test_models_to_dict_is_json_serialisable(anna: Child) -> None:
    items = parsers.parse_homework_notes(fixture_text("diary_notes.html"), anna, BASE_URL)
    dumped = json.dumps([i.to_dict() for i in items], ensure_ascii=False)
    assert "2026-12-17" in dumped
    assert anna.to_dict() == {
        "id": "1001",
        "slug": "Anna_B%C3%B8gh",
        "name": "Anna Bøgh",
        "first_name": "Anna",
        "class_name": "1A",
    }


def test_parse_timetable_week_across_new_year(anna: Child) -> None:
    page = (
        fixture_text("timetable.html")
        .replace("14. dec.", "31. dec.")
        .replace("15. dec.", "1. jan.")
    )
    table = parsers.parse_timetable(page, anna, "u", week_start=date(2026, 12, 28))
    assert sorted({x.date for x in table.lessons if x.date}) == [
        date(2026, 12, 31),
        date(2027, 1, 1),
    ]
    assert table.week_start == date(2026, 12, 28)
