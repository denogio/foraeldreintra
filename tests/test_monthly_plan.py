from datetime import date

import pytest
from pdf_factory import make_cafe_plan_pdf, make_sfo_plan_pdf

from foraeldreintra.exceptions import LayoutError
from foraeldreintra.monthly_plan import parse_monthly_plan_pdf


def test_sfo_plan_days_and_title() -> None:
    plan = parse_monthly_plan_pdf(make_sfo_plan_pdf(), year=2026, month=12)
    assert plan.title == "Månedsplan - December Det sker i SFO'en"
    assert (plan.year, plan.month) == (2026, 12)
    assert len(plan.days) == 31
    assert plan.days[0].date == date(2026, 12, 1)
    assert plan.days[-1].date == date(2026, 12, 31)
    assert plan.days[0].weekday == "Ti"
    assert plan.days[6].weekday == "Ma"
    assert plan.side_text == ""


def test_sfo_plan_day_text() -> None:
    plan = parse_monthly_plan_pdf(make_sfo_plan_pdf(), year=2026, month=12)
    first = plan.day(date(2026, 12, 1))
    assert first is not None
    assert first.text == "Fri leg, Bage julebrød"
    assert first.activities == ["Fri leg", "Bage julebrød"]
    assert first.extra == []
    assert plan.day(date(2026, 12, 2)).text == ""  # type: ignore[union-attr]
    assert plan.day(date(2027, 1, 1)) is None


def test_sfo_plan_wrapped_line_is_joined() -> None:
    plan = parse_monthly_plan_pdf(make_sfo_plan_pdf(), year=2026, month=12)
    day = plan.day(date(2026, 12, 3))
    assert day is not None
    assert day.text == "Julehygge med film og popcorn i fællesrummet, medbring hjemmesko"
    assert day.activities == ["Julehygge med film og popcorn i fællesrummet", "medbring hjemmesko"]


def test_sfo_plan_extra_column_holds_birthdays() -> None:
    plan = parse_monthly_plan_pdf(make_sfo_plan_pdf(), year=2026, month=12)
    assert plan.day(date(2026, 12, 3)).extra == ["Ida 0A"]  # type: ignore[union-attr]
    assert plan.day(date(2026, 12, 10)).extra == ["Emil 2B"]  # type: ignore[union-attr]
    assert plan.day(date(2026, 12, 10)).text == "Fælles julefrokost"  # type: ignore[union-attr]


def test_sfo_plan_week_numbers_are_dropped() -> None:
    plan = parse_monthly_plan_pdf(make_sfo_plan_pdf(), year=2026, month=12)
    monday = plan.day(date(2026, 12, 7))
    assert monday is not None
    assert monday.text == "Kreativt værksted"  # not "Kreativt værksted 50"
    assert plan.day(date(2026, 12, 14)).text == ""  # type: ignore[union-attr]
    assert plan.day(date(2026, 12, 28)).text == ""  # type: ignore[union-attr]


def test_sfo_plan_other_pages() -> None:
    plan = parse_monthly_plan_pdf(make_sfo_plan_pdf(), year=2026, month=12)
    assert len(plan.other_pages) == 1
    letter = plan.other_pages[0]
    assert letter.startswith("Forældrebrev fra SFO'en")
    assert "Husk at sende skiftetøj med til alle børn." in letter


def test_cafe_plan() -> None:
    plan = parse_monthly_plan_pdf(make_cafe_plan_pdf(), year=2026, month=12)
    assert plan.title == "Det sker i Café Solsikke i december"
    assert len(plan.days) == 31
    assert plan.days[0].weekday == "Tir"
    assert plan.day(date(2026, 12, 1)).text == "Pizzabagning"  # type: ignore[union-attr]
    assert plan.day(date(2026, 12, 8)).text == "Pebernødder"  # type: ignore[union-attr]
    assert plan.day(date(2026, 12, 6)).weekday == "Søn"  # type: ignore[union-attr]
    assert all(not d.extra for d in plan.days)
    assert plan.other_pages == []


def test_cafe_plan_side_text() -> None:
    plan = parse_monthly_plan_pdf(make_cafe_plan_pdf(), year=2026, month=12)
    assert plan.side_text.startswith("Vigtigt info: Husk cykel og hjelm")
    assert "Madpakke skal altid medbringes på turdage." in plan.side_text
    assert plan.side_text.endswith("Vi glæder os til december!")
    # Side-column text must not leak into the day texts.
    assert all("cykel" not in d.text for d in plan.days)


def test_month_and_year_come_from_arguments_when_pdf_is_silent() -> None:
    plan = parse_monthly_plan_pdf(make_cafe_plan_pdf(), year=2026, month=12, title_hint="")
    assert (plan.year, plan.month) == (2026, 12)
    with pytest.raises(LayoutError):
        parse_monthly_plan_pdf(make_sfo_plan_pdf())  # title names the month but no year anywhere


@pytest.mark.parametrize("data", [b"", b"not a pdf at all", b"%PDF-1.4\ngarbage"])
def test_invalid_bytes_raise_layout_error(data: bytes) -> None:
    with pytest.raises(LayoutError):
        parse_monthly_plan_pdf(data, year=2026, month=12)
