import json
from datetime import date

import pytest
from conftest import BASE_URL, fixture_text

from foraeldreintra import parsers
from foraeldreintra.models import Child, WeekPlan
from foraeldreintra.weekplan_tasks import extract_tasks, llm_prompt, tasks_from_llm


@pytest.fixture
def plan(anna: Child) -> WeekPlan:
    return parsers.parse_weekplan(fixture_text("weekplan_51.html"), anna, "u", BASE_URL)


def test_extract_tasks_homework_includes_page_reference(plan: WeekPlan) -> None:
    homework = [t for t in extract_tasks(plan) if t.kind == "homework"]
    assert len(homework) == 1
    task = homework[0]
    assert task.subject == "Matematik"
    assert "s. 62-67" in task.text
    assert task.text.endswith("må de gerne laves færdig hjemme :)")
    assert task.date is None
    assert task.week == "51-2026"
    assert task.child_name == "Anna Bøgh"


def test_extract_tasks_reminder_dated_from_weekday_word(plan: WeekPlan) -> None:
    reminders = {t.text: t for t in extract_tasks(plan) if t.kind == "reminder"}
    game = reminders["De får to legetimer på tirsdag. De må medbringe et brætspil."]
    assert game.date == date(2026, 12, 15)
    assert game.subject == "Dansk"


def test_extract_tasks_reminder_in_daily_plan_uses_day_date(plan: WeekPlan) -> None:
    library = [t for t in extract_tasks(plan) if "biblioteksbøger" in t.text]
    assert len(library) == 1
    assert library[0].kind == "reminder"
    assert library[0].date == date(2026, 12, 16)
    assert library[0].subject == "Dansk"
    assert len(extract_tasks(plan)) == 3


def test_extract_tasks_extra_words(plan: WeekPlan) -> None:
    tasks = extract_tasks(plan, extra_reminder_words=["julepynt"])
    assert any(t.date == date(2026, 12, 17) and "julepynt" in t.text for t in tasks)


def test_llm_prompt_contains_lessons(plan: WeekPlan) -> None:
    prompt = llm_prompt(plan)
    assert "Mangler nogle sider må de gerne laves færdig hjemme :)" in prompt
    assert "[2026-12-16] Dansk: Husk biblioteksbøger onsdag" in prompt
    assert "[Hele ugen] Dansk:" in prompt
    assert "51-2026" in prompt
    assert "JSON" in prompt


def test_tasks_from_llm_valid_json(plan: WeekPlan) -> None:
    answer = json.dumps(
        {
            "tasks": [
                {
                    "kind": "reminder",
                    "subject": "Dansk",
                    "text": "Husk biblioteksbøger",
                    "date": "2026-12-16",
                },
                {"kind": "bogus", "subject": "", "text": "Læs", "date": "ikke en dato"},
                {"kind": "homework", "text": "   "},
                "not a dict",
            ]
        }
    )
    tasks = tasks_from_llm(plan, answer)
    assert [(t.kind, t.subject, t.text, t.date) for t in tasks] == [
        ("reminder", "Dansk", "Husk biblioteksbøger", date(2026, 12, 16)),
        ("homework", "", "Læs", None),
    ]
    assert all(t.source_line == "llm" and t.week == "51-2026" for t in tasks)


def test_tasks_from_llm_json_wrapped_in_prose(plan: WeekPlan) -> None:
    answer = (
        'Her er svaret:\n```json\n{"tasks": [{"kind": "homework", "text": "Øv gloser"}]}\n```\nTak!'
    )
    tasks = tasks_from_llm(plan, answer)
    assert [t.text for t in tasks] == ["Øv gloser"]


def test_tasks_from_llm_accepts_dict(plan: WeekPlan) -> None:
    assert len(tasks_from_llm(plan, {"tasks": [{"kind": "reminder", "text": "Husk hjelm"}]})) == 1


@pytest.mark.parametrize(
    "answer", ["det er ikke json", "{broken json", "", '{"tasks": null}', '{"other": 1}']
)
def test_tasks_from_llm_invalid_returns_empty(plan: WeekPlan, answer: str) -> None:
    assert tasks_from_llm(plan, answer) == []


def _one_day_plan(text: str, weekday: int = 1) -> WeekPlan:
    from datetime import date, timedelta

    from foraeldreintra.models import LessonPlan, WeekPlanDay

    monday = date(2026, 12, 14)
    return WeekPlan(
        child_id="1",
        child_name="Anna Bøgh",
        week="51-2026",
        title="Ugeplan",
        class_name="1A",
        url="",
        days=[
            WeekPlanDay(
                date=monday + timedelta(days=i),
                weekday="",
                formatted_date="",
                lessons=[LessonPlan("Matematik", text)] if i == weekday else [],
            )
            for i in range(5)
        ],
    )


@pytest.mark.parametrize(
    ("text", "weekday", "expected"),
    [
        ("Lektie: Øv tælleremsen til torsdag.", 1, "2026-12-17"),
        ("Lektie: Læs s. 4 inden fredag.", 0, "2026-12-18"),
        ("Lektie: Læs s. 4 til i morgen.", 2, "2026-12-17"),
        ("Lektie: Læs s. 4 til mandag.", 3, "2026-12-21"),
        ("Lektie: Læs s. 4 til tirsdag.", 1, "2026-12-22"),
        ("Lektie: Læs s. 4.", 2, "2026-12-16"),
    ],
)
def test_extract_tasks_homework_deadline(text: str, weekday: int, expected: str) -> None:
    tasks = extract_tasks(_one_day_plan(text, weekday))
    assert [t.date.isoformat() for t in tasks if t.date] == [expected]
