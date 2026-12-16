from datetime import date, datetime

import pytest

from foraeldreintra.text import (
    TZ,
    clean,
    html_to_text,
    month_from_text,
    normalize_subject,
    parse_danish_date,
    parse_danish_datetime,
    year_from_text,
)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Onsdag, 16. dec. 2026", date(2026, 12, 16)),
        ("16. dec. 2026", date(2026, 12, 16)),
        ("16. december 2026", date(2026, 12, 16)),
        ("1. marts 2026", date(2026, 3, 1)),
        ("2026-12-16T00:00:00", date(2026, 12, 16)),
        ("Torsdag, 17. dec. 2026:", date(2026, 12, 17)),
        ("16. dec.", None),
        ("", None),
        (None, None),
        ("noget andet", None),
        ("31. feb. 2026", None),
        ("5. xyz 2026", None),
    ],
)
def test_parse_danish_date(text: str | None, expected: date | None) -> None:
    assert parse_danish_date(text) == expected


def test_parse_danish_date_default_year() -> None:
    assert parse_danish_date("16. december", default_year=2026) == date(2026, 12, 16)
    assert parse_danish_date("14. dec.", default_year=2026) == date(2026, 12, 14)


def test_parse_danish_datetime() -> None:
    assert parse_danish_datetime("Mandag, 30. nov. 2026 11:25") == datetime(
        2026, 11, 30, 11, 25, tzinfo=TZ
    )
    assert parse_danish_datetime("30. nov. 2026") == datetime(2026, 11, 30, 0, 0, tzinfo=TZ)
    assert parse_danish_datetime("ingen dato") is None
    assert parse_danish_datetime(None) is None


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Månedsplan december 2026", 12),
        ("SFO månedsplan DECEMBER", 12),
        ("plan for jan", 1),
        ("jul", None),
        ("Juleplan jul", None),
        ("juli", 7),
        ("jul og juli", 7),
        ("Jul i SFO - december", 12),
        ("Der er ingen måned her", None),
        (None, None),
    ],
)
def test_month_from_text(text: str | None, expected: int | None) -> None:
    assert month_from_text(text) == expected


def test_year_from_text() -> None:
    assert year_from_text("december 2026") == 2026
    assert year_from_text("plan 12345") is None
    assert year_from_text(None) is None


def test_html_to_text_inline_stays_on_one_line() -> None:
    assert html_to_text("<p>De skal på <b>tirsdag</b>.</p>") == "De skal på tirsdag."
    assert html_to_text("<span>a</span><span>b</span>") == "ab"


def test_html_to_text_block_elements_break_lines() -> None:
    assert html_to_text("<p>Første</p><p>Anden</p>") == "Første\nAnden"
    assert html_to_text("Linje 1<br/>Linje 2") == "Linje 1\nLinje 2"
    assert html_to_text("<ul><li>a</li><li>b</li></ul>") == "a\nb"


def test_html_to_text_skips_scripts_and_handles_none() -> None:
    assert html_to_text("<p>Hej</p><script>alert(1)</script><style>p{}</style>") == "Hej"
    assert html_to_text(None) == ""
    assert html_to_text("<p>a&nbsp;&nbsp;b</p>") == "a b"


def test_clean_and_normalize_subject() -> None:
    assert clean("  a \xa0 b\n c ") == "a b c"
    assert clean(None) == ""
    assert normalize_subject("MATEMATIK:") == "Matematik"
    assert normalize_subject(None) == ""
