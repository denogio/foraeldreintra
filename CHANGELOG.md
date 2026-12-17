# Changelog

## 0.3.0 – 2026-12-17

- `reply(child, conversation, text)` answers the sender of a thread, like
  "Svar" on the web page, quoting the latest message the parent received.
- `send_message(child, recipients, subject, text)` writes a new message to
  staff or school management.
- `message_recipients(child)` and the `Recipient` model: who the parent can
  write to.
- Both post the web page's own form once, are never retried, and raise
  `CommunicationError` with the school's reason if it shows the form again.
- CLI: `foraeldreintra --child <name> recipients`. The CLI cannot send.

## 0.2.0 – 2026-12-16

- `mark_read(child, conversation, read=True)` marks a message thread as read
  (or unread with `read=False`) at the school. It is the only call that changes
  anything at the school, and it sends the same request as the web page.
- `Conversation.latest_inbox_message_id`, which the school expects in that request.
- CLI: `foraeldreintra --child <name> mark-read <thread_id> [--unread]`.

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
