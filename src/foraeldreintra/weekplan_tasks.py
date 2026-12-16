"""Find homework and reminders in a weekly plan (ugeplan).

Weekly plans are free text written by teachers. :func:`extract_tasks` uses
simple, predictable rules; when they are not enough, build a prompt with
:func:`llm_prompt`, send it to any LLM, and turn the JSON answer into tasks
with :func:`tasks_from_llm`. The library itself never calls an LLM.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable
from datetime import date, timedelta
from typing import Any

from .models import LessonPlan, WeekPlan, WeekPlanTask
from .text import WEEKDAYS, clean

HOMEWORK_PATTERNS: tuple[str, ...] = (
    r"\blektie",
    r"\bhjemme(?:arbejde)?\b",
    r"\bderhjemme\b",
    r"\bfærdig(?:e|gøre)?\b.*\bhjem",
    r"\bøv(?:e|er)?\b",
    r"\bdiktat",
    r"\bskal\s+(?:have\s+)?(?:læst|læse|lave|lavet|øve|øvet|skrive|skrevet|forberede)\b",
    r"\blæs(?:e)?\s+(?:i\s+)?(?:\d+\s*min|bog|side|s\.|kapitel|højt)",
    r"\b(?:afleveres|aflevering|deadline)\b",
)

REMINDER_PATTERNS: tuple[str, ...] = (
    r"\bhusk\b",
    r"\bmedbring",
    r"\bmå\s+(?:gerne\s+)?(?:have|tage)\s+.*\bmed\b",
    r"\b(?:skal|må)\s+have\s+.+\s+med\b",
    r"\btag(?:e)?\s+.+\s+med\b",
    r"\bidrætstøj\b|\bskiftetøj\b|\bmadpakke\b|\bcykelhjelm\b|\bregntøj\b|\bgummistøvler\b",
    r"\budflugt\b|\btur\s+til\b",
)

_SENTENCE_SPLIT = re.compile(
    r"(?<!\bs\.)(?<!\bca\.)(?<!\bkl\.)(?<!\bnr\.)(?<!\bd\.)(?<!\bf\.eks\.)(?<=[.!?])\s+(?=[A-ZÆØÅ])"
)
_WEEKDAY_WORD = re.compile(
    r"\b(?:på|til|om|næste|på\s+næste)?\s*(mandag|tirsdag|onsdag|torsdag|fredag|lørdag|søndag)\b",
    re.IGNORECASE,
)
_DEADLINE = re.compile(
    r"\b(?:til|inden|senest|før)\s+(?:på\s+|næste\s+)?"
    r"(mandag|tirsdag|onsdag|torsdag|fredag|lørdag|søndag|i\s*morgen)\b",
    re.IGNORECASE,
)
_NEEDS_CONTEXT = r"^(?:mangle[rs]?|de[tn]?|dem|disse|resten|hvis)\b"
_PAGE_REF = r"\b(?:s|side|sider)\.?\s*\d|\bkapitel\b"
_GENERIC_SUBJECTS = {"(uden angivelse af fag)", "generelt", "uden fag", ""}


def _sentences(text: str) -> list[str]:
    result: list[str] = []
    for line in text.splitlines():
        result.extend(s.strip() for s in _SENTENCE_SPLIT.split(line) if s.strip())
    return result


def _match(patterns: Iterable[str], text: str) -> bool:
    return any(re.search(p, text, re.IGNORECASE) for p in patterns)


def _week_dates(plan: WeekPlan) -> dict[int, date]:
    known = {d.date.weekday(): d.date for d in plan.days if d.date}
    if known:
        any_day = next(iter(known.values()))
        monday = any_day - timedelta(days=any_day.weekday())
    elif plan.week_number and plan.year:
        monday = date.fromisocalendar(plan.year, plan.week_number, 1)
    else:
        return {}
    return {i: monday + timedelta(days=i) for i in range(7)}


def _deadline(text: str, day: date | None, dates: dict[int, date]) -> date | None:
    """Due date from "til torsdag", "inden fredag", "til i morgen" in homework text.

    Relative to the lesson ``day`` when known (the next such weekday after it),
    otherwise the weekday in the plan's own week.
    """
    m = _DEADLINE.search(text)
    if not m:
        return None
    word = re.sub(r"\s+", "", m.group(1).lower())
    if word == "imorgen":
        return day + timedelta(days=1) if day else None
    weekday = WEEKDAYS[word]
    if day is None:
        return dates.get(weekday)
    ahead = (weekday - day.weekday()) % 7 or 7
    return day + timedelta(days=ahead)


def _subject(lesson: LessonPlan) -> str:
    return "" if lesson.subject.strip().lower() in _GENERIC_SUBJECTS else lesson.subject


def extract_tasks(
    plan: WeekPlan,
    *,
    extra_homework_words: Iterable[str] = (),
    extra_reminder_words: Iterable[str] = (),
) -> list[WeekPlanTask]:
    """Return homework and reminders found in ``plan`` by the built-in rules.

    ``extra_*_words`` are plain words (case-insensitive) added to the rules,
    e.g. a teacher's own phrase such as ``"ugens ord"``.
    """
    homework = (
        *HOMEWORK_PATTERNS,
        *(re.escape(w.strip()) for w in extra_homework_words if w.strip()),
    )
    reminder = (
        *REMINDER_PATTERNS,
        *(re.escape(w.strip()) for w in extra_reminder_words if w.strip()),
    )
    dates = _week_dates(plan)
    tasks: list[WeekPlanTask] = []
    seen: set[tuple[str, str, date | None]] = set()

    def add(kind: str, subject: str, text: str, day: date | None, source: str) -> None:
        key = (kind, text.lower(), day)
        if key in seen:
            return
        seen.add(key)
        tasks.append(
            WeekPlanTask(
                child_id=plan.child_id,
                child_name=plan.child_name,
                kind=kind,
                subject=subject,
                text=text,
                date=day,
                week=plan.week,
                source_line=source,
            )
        )

    def scan(lesson: LessonPlan, day: date | None) -> None:
        sentences = _sentences(lesson.text)
        for index, sentence in enumerate(sentences):
            is_homework = _match(homework, sentence)
            is_reminder = not is_homework and _match(reminder, sentence)
            if not (is_homework or is_reminder):
                continue
            text = sentence
            # "Mangler nogle sider, må de laves hjemme" needs the line before it.
            if index and re.match(_NEEDS_CONTEXT, sentence, re.I):
                earlier = sentences[max(0, index - 3) : index]
                ref = next((s for s in reversed(earlier) if re.search(_PAGE_REF, s, re.I)), None)
                text = f"{ref or sentences[index - 1]} {sentence}"
            target = day
            if is_homework and (due := _deadline(text, day, dates)):
                target = due
            elif target is None:
                m = _WEEKDAY_WORD.search(text)
                if m:
                    target = dates.get(WEEKDAYS[m.group(1).lower()])
            add(
                "homework" if is_homework else "reminder",
                _subject(lesson),
                clean(text),
                target,
                lesson.text,
            )

    for lesson in plan.general:
        scan(lesson, None)
    for day in plan.days:
        for lesson in day.lessons:
            scan(lesson, day.date)
    return tasks


def llm_prompt(plan: WeekPlan) -> str:
    """A Danish prompt asking an LLM for homework/reminders as JSON."""
    lines = [f"Ugeplan {plan.title} ({plan.week})."]
    for lesson in plan.general:
        lines.append(f"[Hele ugen] {lesson.subject}: {lesson.text}")
    for day in plan.days:
        for lesson in day.lessons:
            when = day.date.isoformat() if day.date else day.weekday
            lines.append(f"[{when}] {lesson.subject}: {lesson.text}")
    plan_text = "\n".join(lines)
    return (
        "Du læser en ugeplan fra en dansk skole. Find KUN ting forældre/barn skal gøre "
        "hjemme (lektier) eller huske (ting der skal medbringes, ture, frister). "
        "Undervisning der foregår på skolen er ikke en opgave.\n"
        'Svar med JSON: {"tasks": [{"kind": "homework"|"reminder", "subject": str, '
        '"text": str, "date": "YYYY-MM-DD"|null}]}. Brug datoen for den dag, opgaven '
        "skal være klar eller huskes. Skriv kort på dansk. Svar med tom liste hvis intet.\n\n"
        + plan_text
    )


def tasks_from_llm(plan: WeekPlan, answer: str | dict[str, Any]) -> list[WeekPlanTask]:
    """Turn an LLM answer (JSON text or a parsed dict) into tasks; invalid items are skipped."""
    if isinstance(answer, str):
        m = re.search(r"\{.*\}", answer, re.DOTALL)
        try:
            answer = json.loads(m.group(0)) if m else {}
        except json.JSONDecodeError:
            return []
    raw_tasks = answer.get("tasks") if isinstance(answer, dict) else None
    tasks: list[WeekPlanTask] = []
    for raw in raw_tasks or []:
        if not isinstance(raw, dict):
            continue
        text = clean(str(raw.get("text") or ""))
        kind = "reminder" if raw.get("kind") == "reminder" else "homework"
        if not text:
            continue
        day = None
        try:
            day = date.fromisoformat(str(raw.get("date"))[:10]) if raw.get("date") else None
        except ValueError:
            day = None
        tasks.append(
            WeekPlanTask(
                child_id=plan.child_id,
                child_name=plan.child_name,
                kind=kind,
                subject=clean(str(raw.get("subject") or "")),
                text=text,
                date=day,
                week=plan.week,
                source_line="llm",
            )
        )
    return tasks
