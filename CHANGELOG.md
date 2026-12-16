# Changelog

## 0.1.1 – 2026-12-16

- `extract_tasks`: homework with a deadline in the text ("til torsdag",
  "inden fredag", "til i morgen") is dated by the deadline instead of the
  lesson day.

## 0.1.0 – 2026-12-16

First release.

- Async, read-only client for the parent role on `*.m.skoleintra.dk`
  (login with username/password, lazy login, one automatic re-login).
- Children, homework book (lektiebog), weekly plans, timetable (incl. substitutes),
  message threads and search, school calendar, attachments.
- Monthly plans: finds SFO/club/café plans in messages and parses the PDF into
  days, activities and birthdays (optional `pdf` extra, pdfminer.six).
- Homework and reminders from weekly plans by rules, plus prompt/answer helpers
  for an optional LLM.
- `foraeldreintra` command line tool.
- Typed models (`py.typed`) and exceptions that separate "empty",
  "not available" (`NotAvailableError`) and "markup changed" (`LayoutError`).
