import json
from typing import Any

import pytest

from foraeldreintra import cli
from foraeldreintra.exceptions import AuthenticationError
from foraeldreintra.models import Child


def test_help_exits_cleanly(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        cli.main(["--help"])
    assert exc.value.code == 0
    out = capsys.readouterr().out
    assert "foraeldreintra" in out
    for command in (
        "children",
        "homework",
        "weekplan",
        "timetable",
        "messages",
        "calendar",
        "monthly-plans",
    ):
        assert command in out


def test_command_is_required() -> None:
    with pytest.raises(SystemExit) as exc:
        cli.main([])
    assert exc.value.code == 2


def test_pick_child_by_id_name_and_first_name() -> None:
    children = [
        Child("1001", "Anna_B%C3%B8gh", "1A"),
        Child("1002", "Jonas_B%C3%B8gh", "4B"),
    ]
    assert cli._pick(children, None) == children
    assert cli._pick(children, "1002") == [children[1]]
    assert cli._pick(children, "anna") == [children[0]]
    assert cli._pick(children, "Jonas Bøgh") == [children[1]]
    with pytest.raises(SystemExit):
        cli._pick(children, "Ukendt")


def test_print_children(capsys: pytest.CaptureFixture[str]) -> None:
    cli._print_text(
        "children",
        [
            {"id": "1001", "name": "Anna Bøgh", "class_name": "1A"},
            {"id": "1002", "name": "Jonas Bøgh", "class_name": None},
        ],
    )
    assert capsys.readouterr().out.splitlines() == [
        "  1001  Anna Bøgh  1A",
        "  1002  Jonas Bøgh  ",
    ]


def test_print_homework(capsys: pytest.CaptureFixture[str]) -> None:
    data = {
        "Anna Bøgh": [{"date": "2026-12-17", "subject": "Matematik", "text": "Opgave 1\nOpgave 2"}]
    }
    cli._print_text("homework", data)
    assert capsys.readouterr().out.splitlines() == [
        "== Anna Bøgh",
        "  2026-12-17  Matematik: Opgave 1 / Opgave 2",
    ]


def test_print_weekplan(capsys: pytest.CaptureFixture[str]) -> None:
    data = {
        "Anna Bøgh": {
            "plan": {"title": "Ugeplan for 1A – uge 51"},
            "tasks": [
                {
                    "kind": "reminder",
                    "date": "2026-12-16",
                    "subject": "Dansk",
                    "text": "Husk bøger",
                },
                {"kind": "homework", "date": None, "subject": "Matematik", "text": "s. 62-67"},
            ],
        },
        "Jonas Bøgh": None,
    }
    cli._print_text("weekplan", data)
    assert capsys.readouterr().out.splitlines() == [
        "== Anna Bøgh",
        "  Ugeplan for 1A – uge 51",
        "  [reminder] 2026-12-16 Dansk: Husk bøger",
        "  [homework] ugen Matematik: s. 62-67",
        "== Jonas Bøgh",
        "  (ingen ugeplan)",
    ]


def test_print_timetable(capsys: pytest.CaptureFixture[str]) -> None:
    data = {
        "Anna Bøgh": {
            "lessons": [
                {
                    "date": "2026-12-14",
                    "start": "08:05",
                    "end": "09:05",
                    "subject": "Dansk",
                    "teacher": "KH",
                },
                {
                    "date": "2026-12-14",
                    "start": "09:15",
                    "end": "10:15",
                    "subject": "Idræt",
                    "teacher": None,
                },
            ]
        }
    }
    cli._print_text("timetable", data)
    assert capsys.readouterr().out.splitlines() == [
        "== Anna Bøgh",
        "  2026-12-14 08:05-09:05 Dansk KH",
        "  2026-12-14 09:15-10:15 Idræt ",
    ]


def test_print_messages(capsys: pytest.CaptureFixture[str]) -> None:
    data = {
        "Anna Bøgh": [
            {
                "is_unread": True,
                "date_text": "30. nov.",
                "sender": "Karen Holm",
                "subject": "Månedsplan",
                "has_attachments": True,
            },
            {
                "is_unread": False,
                "date_text": "1. dec.",
                "sender": "Bent Lund",
                "subject": "Møde",
                "has_attachments": False,
            },
        ]
    }
    cli._print_text("messages", data)
    lines = capsys.readouterr().out.splitlines()
    assert lines[1] == " *    30. nov.  Karen Holm: Månedsplan [bilag]"
    assert lines[2] == "       1. dec.  Bent Lund: Møde"


def test_print_calendar(capsys: pytest.CaptureFixture[str]) -> None:
    data = {"Anna Bøgh": [{"start": "2026-12-17T09:00:00+01:00", "title": "Julefest i hallen"}]}
    cli._print_text("calendar", data)
    assert capsys.readouterr().out.splitlines() == [
        "== Anna Bøgh",
        "  2026-12-17T09:00  Julefest i hallen",
    ]


def test_print_monthly_plans(capsys: pytest.CaptureFixture[str]) -> None:
    data = {
        "Anna Bøgh": [
            {
                "year": 2026,
                "month": 12,
                "kind": "SFO",
                "attachment": {"title": "SFO månedsplan december 2026.pdf"},
                "plan": {
                    "days": [
                        {"date": "2026-12-01", "text": "Fri leg"},
                        {"date": "2026-12-02", "text": ""},
                    ]
                },
            },
            {
                "year": 2026,
                "month": 11,
                "kind": "Klub",
                "attachment": {"title": "Klub.pdf"},
            },
        ]
    }
    cli._print_text("monthly-plans", data)
    assert capsys.readouterr().out.splitlines() == [
        "== Anna Bøgh",
        "  2026-12 SFO: SFO månedsplan december 2026.pdf",
        "     2026-12-01 Fri leg",
        "  2026-11 Klub: Klub.pdf",
    ]


def _patch_run(
    monkeypatch: pytest.MonkeyPatch, result: Any = None, error: Exception | None = None
) -> None:
    async def fake_run(args: Any) -> Any:
        if error:
            raise error
        return result

    monkeypatch.setattr(cli, "_run", fake_run)


def test_main_prints_json(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _patch_run(monkeypatch, [{"id": "1001", "name": "Anna Bøgh", "class_name": "1A"}])
    assert cli.main(["--json", "children"]) == 0
    assert json.loads(capsys.readouterr().out)[0]["name"] == "Anna Bøgh"


def test_main_prints_text(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _patch_run(monkeypatch, [{"id": "1001", "name": "Anna Bøgh", "class_name": "1A"}])
    assert cli.main(["children"]) == 0
    assert "Anna Bøgh" in capsys.readouterr().out


def test_main_reports_library_errors(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _patch_run(monkeypatch, error=AuthenticationError("nej"))
    assert cli.main(["children"]) == 1
    assert "error: nej" in capsys.readouterr().err
