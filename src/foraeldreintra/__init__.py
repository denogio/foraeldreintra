"""Async client for ForældreIntra / SkoleIntra."""

from .client import ForaeldreIntraClient, normalize_school_url, pick_plan_attachments, plan_kind
from .exceptions import (
    AuthenticationError,
    CommunicationError,
    ForaeldreIntraError,
    InvalidCredentialsError,
    LayoutError,
    NotAvailableError,
    PdfSupportMissingError,
)
from .models import (
    CalendarEvent,
    Child,
    Conversation,
    HomeworkItem,
    Lesson,
    LessonPlan,
    Link,
    Message,
    MonthlyPlan,
    MonthlyPlanDay,
    MonthlyPlanRef,
    Recipient,
    Timetable,
    WeekPlan,
    WeekPlanDay,
    WeekPlanTask,
)
from .weekplan_tasks import extract_tasks, llm_prompt, tasks_from_llm

__version__ = "0.3.0"

__all__ = [
    "AuthenticationError",
    "CalendarEvent",
    "Child",
    "CommunicationError",
    "Conversation",
    "ForaeldreIntraClient",
    "ForaeldreIntraError",
    "HomeworkItem",
    "InvalidCredentialsError",
    "LayoutError",
    "Lesson",
    "LessonPlan",
    "Link",
    "Message",
    "MonthlyPlan",
    "MonthlyPlanDay",
    "MonthlyPlanRef",
    "NotAvailableError",
    "PdfSupportMissingError",
    "Recipient",
    "Timetable",
    "WeekPlan",
    "WeekPlanDay",
    "WeekPlanTask",
    "__version__",
    "extract_tasks",
    "llm_prompt",
    "normalize_school_url",
    "pick_plan_attachments",
    "plan_kind",
    "tasks_from_llm",
]
