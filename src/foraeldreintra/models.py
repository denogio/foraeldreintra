"""Typed models returned by the client.

Every model is a frozen dataclass with a :meth:`to_dict` that returns plain,
JSON-serialisable data (dates as ISO strings), which makes them easy to store
in Home Assistant state attributes or to print from the CLI.
"""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass, field
from datetime import date, datetime, time
from typing import Any
from urllib.parse import unquote


def _jsonable(value: Any) -> Any:
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return {f.name: _jsonable(getattr(value, f.name)) for f in dataclasses.fields(value)}
    if isinstance(value, datetime | date | time):
        return value.isoformat()
    if isinstance(value, list | tuple):
        return [_jsonable(v) for v in value]
    if isinstance(value, dict):
        return {k: _jsonable(v) for k, v in value.items()}
    return value


class _Model:
    def to_dict(self) -> dict[str, Any]:
        """Return the model as JSON-serialisable data."""
        result = _jsonable(self)
        assert isinstance(result, dict)
        return result


@dataclass(frozen=True, slots=True)
class Child(_Model):
    """A child on the parent account."""

    id: str
    slug: str
    """URL path segment, e.g. ``Anna_B%C3%B8gh`` (kept encoded)."""
    class_name: str | None = None

    @property
    def name(self) -> str:
        """Readable name, e.g. ``Anna Bøgh``."""
        return unquote(self.slug).replace("_", " ").strip()

    @property
    def first_name(self) -> str:
        return self.name.split(" ", 1)[0]

    @property
    def path(self) -> str:
        """Base path for the child's pages, without trailing slash."""
        return f"/parent/{self.id}/{self.slug}"

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "slug": self.slug,
            "name": self.name,
            "first_name": self.first_name,
            "class_name": self.class_name,
        }


@dataclass(frozen=True, slots=True)
class Link(_Model):
    """A link or a file attachment."""

    title: str
    url: str

    @property
    def is_file(self) -> bool:
        return "/file/" in self.url or "/Faelles/" in self.url


@dataclass(frozen=True, slots=True)
class HomeworkItem(_Model):
    """One subject's homework for one day in the homework book (lektiebog)."""

    child_id: str
    child_name: str
    date: date | None
    date_text: str
    subject: str
    text: str
    """Cleaned text with line breaks kept."""
    raw_text: str
    """Text flattened the way ForældreIntra integration <= 2.x did (stable ids)."""
    links: list[Link] = field(default_factory=list)
    """Links inside this subject's text."""
    day_attachments: list[Link] = field(default_factory=list)
    """Files attached to the whole day's entry (not tied to one subject)."""
    source: str = "diary"


@dataclass(frozen=True, slots=True)
class LessonPlan(_Model):
    subject: str
    text: str
    attachments: list[Link] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class WeekPlanDay(_Model):
    date: date | None
    weekday: str
    formatted_date: str
    lessons: list[LessonPlan] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class WeekPlan(_Model):
    child_id: str
    child_name: str
    week: str
    """``WW-YYYY`` as SkoleIntra formats it, e.g. ``51-2026``."""
    title: str
    class_name: str | None
    url: str
    general: list[LessonPlan] = field(default_factory=list)
    days: list[WeekPlanDay] = field(default_factory=list)
    attachments: list[Link] = field(default_factory=list)

    @property
    def week_number(self) -> int | None:
        try:
            return int(self.week.split("-", 1)[0])
        except ValueError:
            return None

    @property
    def year(self) -> int | None:
        try:
            return int(self.week.split("-", 1)[1])
        except (IndexError, ValueError):
            return None


@dataclass(frozen=True, slots=True)
class WeekPlanTask(_Model):
    """Homework or a reminder extracted from a weekly plan by rules (or an LLM)."""

    child_id: str
    child_name: str
    kind: str
    """``homework`` or ``reminder``."""
    subject: str
    text: str
    date: date | None
    """The day the task belongs to, if the plan names one."""
    week: str
    source_line: str


@dataclass(frozen=True, slots=True)
class Lesson(_Model):
    date: date | None
    weekday: str
    start: str
    end: str
    subject: str
    teacher: str | None = None
    room: str | None = None
    raw: str = ""
    teacher_absent: bool = False
    has_substitute: bool = False
    substitute_text: str | None = None
    substitute_teacher: str | None = None
    absent_teacher: str | None = None


@dataclass(frozen=True, slots=True)
class Timetable(_Model):
    child_id: str
    child_name: str
    week_start: date | None
    url: str
    lessons: list[Lesson] = field(default_factory=list)

    def for_day(self, day: date) -> list[Lesson]:
        return [lesson for lesson in self.lessons if lesson.date == day]


@dataclass(frozen=True, slots=True)
class Conversation(_Model):
    """A message thread as listed in the inbox or search results."""

    thread_id: str
    subject: str
    latest_message_id: int
    date_text: str
    sender: str
    sender_initials: str | None = None
    participants: str = ""
    messages_count: int = 1
    unread_count: int = 0
    is_unread: bool = False
    has_attachments: bool = False
    preview: str | None = None
    latest_inbox_message_id: int = 0


@dataclass(frozen=True, slots=True)
class Recipient(_Model):
    """Someone at the school a parent can write to."""

    id: str
    """The school's encoded id, e.g. a teacher's initials."""
    name: str
    group: str
    """``Staff`` or ``SchoolManagement``."""


@dataclass(frozen=True, slots=True)
class Message(_Model):
    id: int
    thread_id: str
    subject: str
    sender: str
    sent_text: str
    sent_at: datetime | None
    body_html: str
    body_text: str
    attachments: list[Link] = field(default_factory=list)
    recipients: list[str] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class CalendarEvent(_Model):
    id: str
    title: str
    start: datetime
    end: datetime
    all_day: bool
    description: str = ""
    author: str | None = None
    location: str | None = None
    invitees: list[str] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class MonthlyPlanRef(_Model):
    """A monthly-plan attachment found in a message."""

    child_id: str
    child_name: str
    attachment: Link
    message_id: int
    thread_id: str
    subject: str
    sender: str
    sent_text: str
    sent_at: datetime | None
    year: int | None
    month: int | None
    kind: str
    """Best guess of who made the plan, e.g. ``SFO`` or ``Café Inside`` (from the
    subject/file name), or ``Månedsplan`` when unknown."""


@dataclass(frozen=True, slots=True)
class MonthlyPlanDay(_Model):
    date: date
    weekday: str
    text: str
    activities: list[str] = field(default_factory=list)
    extra: list[str] = field(default_factory=list)
    """Text from a narrow column between the date and the activities (often birthdays)."""


@dataclass(frozen=True, slots=True)
class MonthlyPlan(_Model):
    title: str
    year: int
    month: int
    kind: str = "Månedsplan"
    """``SFO``, ``Café <navn>``, ``Klub`` … guessed from the title (see :func:`plan_kind`)."""
    days: list[MonthlyPlanDay] = field(default_factory=list)
    side_text: str = ""
    """Text from a side column next to the calendar, e.g. practical info."""
    other_pages: list[str] = field(default_factory=list)
    """Plain text of pages without a day calendar (letters to parents etc.)."""

    def day(self, value: date) -> MonthlyPlanDay | None:
        return next((d for d in self.days if d.date == value), None)
