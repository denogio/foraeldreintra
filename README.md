# foraeldreintra

Async Python client for **ForældreIntra** (SkoleIntra, the parent role on
`<school>.m.skoleintra.dk`). Read-only, with three deliberate exceptions that
you call explicitly: `mark_read()` marks a message thread as read (or unread),
and `reply()` and `send_message()` write to the school. Each sends the same
request as the web page. Nothing else changes data at the school.

It powers the Home Assistant integration
[ha-foraeldreintra](https://github.com/denogio/ha-foraeldreintra), but has no
Home Assistant dependency.

| Area | Method | Returns |
|---|---|---|
| Children | `children()` | `list[Child]` |
| Homework book (lektiebog) | `homework(child)` | `list[HomeworkItem]` |
| Weekly plan (ugeplan) | `weekplan(child, week=None)` | `WeekPlan \| None` |
| Timetable (skema) incl. substitutes | `timetable(child, week_of=None)` | `Timetable` |
| Messages | `conversations(child)`, `search_messages(child, q)`, `thread(child, c)` | `Conversation` / `Message` |
| Mark a thread as read/unread (writes) | `mark_read(child, c, read=True)` | `None` |
| Who you can write to | `message_recipients(child)` | `list[Recipient]` |
| Reply to a thread (sends) | `reply(child, c, text)` | `None` |
| Write a new message (sends) | `send_message(child, recipients, subject, text)` | `None` |
| School calendar | `calendar_events(child, start, end)` | `list[CalendarEvent]` |
| Monthly plans (SFO, club, café) | `monthly_plans(child)`, `monthly_plan(ref)` | `MonthlyPlanRef` / `MonthlyPlan` |
| Attachments | `download(link)` | `bytes` |
| Homework/reminders from the weekly plan | `extract_tasks(plan)` | `list[WeekPlanTask]` |

## Install

```bash
pip install foraeldreintra          # core
pip install "foraeldreintra[pdf]"   # + monthly-plan PDF parsing (pdfminer.six)
```

Python 3.12+. Dependencies: `aiohttp`, `beautifulsoup4`.

## Use

```python
import asyncio
from foraeldreintra import ForaeldreIntraClient, extract_tasks

async def main() -> None:
    async with ForaeldreIntraClient("minskole", "brugernavn", "kodeord") as fi:
        for child in await fi.children():
            print(child.name, child.class_name)
            for hw in await fi.homework(child):
                print(" ", hw.date, hw.subject, hw.text)
            plan = await fi.weekplan(child)
            if plan:
                for task in extract_tasks(plan):
                    print("  ugeplan:", task.kind, task.date, task.subject, task.text)
            for ref in await fi.monthly_plans(child):
                month = await fi.monthly_plan(ref)       # needs the pdf extra
                for day in month.days:
                    print(" ", ref.kind, day.date, day.activities, day.extra)

asyncio.run(main())
```

`"minskole"`, `"minskole.m.skoleintra.dk"` and the full URL all work.
Pass `session=` to reuse your own `aiohttp.ClientSession` (give it its own
cookie jar) and `request_interval=1.0` to be gentle with the school.

Every model is a frozen dataclass with `to_dict()` (JSON-safe, ISO dates).

### Errors

| Exception | Meaning |
|---|---|
| `InvalidCredentialsError` | the school rejected username/password |
| `AuthenticationError` | login flow failed or the session could not be renewed |
| `CommunicationError` | network error or HTTP error |
| `NotAvailableError` | the module is not enabled for this school/child |
| `LayoutError` | the page changed and could not be parsed (please open an issue) |
| `PdfSupportMissingError` | `monthly_plan()` without the `pdf` extra |

All inherit from `ForaeldreIntraError`. An empty, valid page returns `[]`.

### Homework from the weekly plan

Teachers often write homework into the weekly plan instead of the homework
book. `extract_tasks()` finds sentences like *"Læs s. 12-15 til torsdag"*
(homework) or *"Husk idrætstøj"* (reminder) by rules and resolves weekday
words to dates. For harder plans, send `llm_prompt(plan)` to any LLM and turn
the JSON answer into tasks with `tasks_from_llm(plan, answer)`. The library
never calls an LLM itself.

### Writing to the school

`reply()` answers the sender of a thread, like "Svar" on the web page: the
text goes above a quote of the latest message the parent received. Opening the
reply form marks the thread as read. `send_message()` writes a new message to
staff or school management from `message_recipients()`; the subject is limited
to 50 characters. The text is plain text; blank lines become paragraphs.

A message is posted once and never retried, so it cannot be sent twice. If
the school shows the form again, the call raises `CommunicationError` with the
school's reason. Attachments are not supported.

```python
teachers = await fi.message_recipients(child)
karen = next(r for r in teachers if r.name == "Karen Holm")
await fi.send_message(child, [karen], "Syg i dag", "Anna er syg i dag.\n\nHilsen Bøgh")
await fi.reply(child, (await fi.conversations(child))[0], "Tak, det når vi.")
```

### Monthly plans

SFOs and clubs typically send a monthly plan as a PDF attachment.
`monthly_plans()` searches the child's messages for "månedsplan" and returns
one reference per kind and month, newest first. `monthly_plan()` downloads and
parses it: one `MonthlyPlanDay` per date with activities and an `extra`
column (birthdays), plus the side column (`side_text`) and the remaining pages
(the letter to parents) as text.

## Command line

```bash
export FORAELDREINTRA_SCHOOL=minskole FORAELDREINTRA_USERNAME=... # password is prompted
foraeldreintra children
foraeldreintra --child Anna homework
foraeldreintra --json weekplan
foraeldreintra timetable
foraeldreintra messages
foraeldreintra --child Anna recipients
foraeldreintra --child Anna mark-read <thread_id>   # the only command that writes
foraeldreintra calendar --days 60
foraeldreintra monthly-plans --parse --save ./planer
```

## Notes

- Only the parent role with username/password (not UNI-Login/MitID) is supported.
- Requests use GET only after login. The exceptions are `mark_read()`,
  `reply()` and `send_message()`, which you call explicitly; reading a thread
  with `thread()` never marks it as read. The command line cannot send messages.
- The data model is documented in [docs/interface-map.md](docs/interface-map.md).
- Development: `uv sync --extra pdf --group dev && uv run pytest`.
  Test fixtures are synthetic (the invented Bøgh family at `demo.m.skoleintra.dk`);
  never commit real pages or PDFs.

Inspired by [pyskoleintra](https://github.com/fezdk/pyskoleintra),
[fskintra-mcp](https://github.com/emilhorlyck/fskintra-mcp) and
[skolekit](https://github.com/mhovgaard/skolekit).

Not affiliated with Skoleintra/Ministry of Children and Education. MIT licensed.
