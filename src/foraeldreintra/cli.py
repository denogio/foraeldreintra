"""Command line interface: ``foraeldreintra <command>``.

Credentials come from the environment (``FORAELDREINTRA_SCHOOL``,
``FORAELDREINTRA_USERNAME``, ``FORAELDREINTRA_PASSWORD``) or are asked for.
The password is never printed. Every command is read-only except ``mark-read``.
The command line cannot send messages; use the client for that.
"""

from __future__ import annotations

import argparse
import asyncio
import getpass
import json
import os
import sys
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from . import __version__
from .client import ForaeldreIntraClient
from .exceptions import ForaeldreIntraError
from .models import Child
from .text import TZ
from .weekplan_tasks import extract_tasks


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="foraeldreintra",
        description="Read data from ForældreIntra (and mark messages as read).",
    )
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    p.add_argument(
        "--school",
        default=os.environ.get("FORAELDREINTRA_SCHOOL"),
        help="school host or subdomain, e.g. minskole (env FORAELDREINTRA_SCHOOL)",
    )
    p.add_argument("--username", default=os.environ.get("FORAELDREINTRA_USERNAME"))
    p.add_argument("--child", help="first name, full name or id (default: all children)")
    p.add_argument("--json", action="store_true", help="print JSON instead of text")
    p.add_argument(
        "--interval", type=float, default=1.0, help="seconds between requests (default 1)"
    )
    sub = p.add_subparsers(dest="command", required=True)
    sub.add_parser("children", help="list children")
    sub.add_parser("homework", help="homework book")
    w = sub.add_parser("weekplan", help="newest weekly plan, with extracted tasks")
    w.add_argument("--week", help="WW-YYYY, e.g. 51-2026")
    t = sub.add_parser("timetable", help="timetable for a week")
    t.add_argument("--date", type=date.fromisoformat, help="any day in the week (YYYY-MM-DD)")
    m = sub.add_parser("messages", help="newest message threads")
    m.add_argument("--search", help="search text instead of the inbox")
    m.add_argument("--open", action="store_true", help="also fetch each thread's messages")
    mr = sub.add_parser(
        "mark-read", help="mark a thread as read at the school (the only command that writes)"
    )
    mr.add_argument("thread_id", help="thread id, as shown by the messages command")
    mr.add_argument("--unread", action="store_true", help="mark as unread instead")
    sub.add_parser("recipients", help="staff and school management you can write to")
    c = sub.add_parser("calendar", help="school calendar")
    c.add_argument("--days", type=int, default=30)
    mp = sub.add_parser("monthly-plans", help="monthly plans (PDF attachments in messages)")
    mp.add_argument("--parse", action="store_true", help="download and parse the PDFs")
    mp.add_argument("--save", type=Path, help="save the PDFs in this folder")
    return p


def _pick(children: list[Child], wanted: str | None) -> list[Child]:
    if not wanted:
        return children
    key = wanted.lower()
    chosen = [c for c in children if key in (c.id, c.name.lower(), c.first_name.lower())]
    if not chosen:
        raise SystemExit(f"No child matches {wanted!r}")
    return chosen


async def _run(args: argparse.Namespace) -> Any:
    school = args.school or input("School (e.g. minskole): ").strip()
    username = args.username or input("Username: ").strip()
    password = os.environ.get("FORAELDREINTRA_PASSWORD") or getpass.getpass("Password: ")

    async with ForaeldreIntraClient(
        school, username, password, request_interval=args.interval
    ) as client:
        children = _pick(await client.children(), args.child)
        if args.command == "children":
            return [c.to_dict() for c in children]
        out: dict[str, Any] = {}
        for child in children:
            out[child.name] = await _command(client, child, args)
        return out


async def _command(client: ForaeldreIntraClient, child: Child, args: argparse.Namespace) -> Any:
    cmd = args.command
    if cmd == "homework":
        return [h.to_dict() for h in await client.homework(child)]
    if cmd == "weekplan":
        plan = await client.weekplan(child, args.week)
        if plan is None:
            return None
        return {"plan": plan.to_dict(), "tasks": [t.to_dict() for t in extract_tasks(plan)]}
    if cmd == "timetable":
        return (await client.timetable(child, args.date)).to_dict()
    if cmd == "messages":
        conversations = (
            await client.search_messages(child, args.search)
            if args.search
            else await client.conversations(child)
        )
        result = []
        for conv in conversations:
            item = conv.to_dict()
            if args.open:
                item["messages"] = [m.to_dict() for m in await client.thread(child, conv)]
            result.append(item)
        return result
    if cmd == "mark-read":
        conversation = next(
            (c for c in await client.conversations(child) if c.thread_id == args.thread_id), None
        )
        if conversation is None:
            return None
        await client.mark_read(child, conversation, read=not args.unread)
        after = next(
            (c for c in await client.conversations(child) if c.thread_id == args.thread_id), None
        )
        return {"thread_id": args.thread_id, "is_unread": after.is_unread if after else None}
    if cmd == "recipients":
        return [r.to_dict() for r in await client.message_recipients(child)]
    if cmd == "calendar":
        today = datetime.now(TZ).date()
        events = await client.calendar_events(child, today, today + timedelta(days=args.days))
        return [e.to_dict() for e in events]
    if cmd == "monthly-plans":
        result = []
        for ref in await client.monthly_plans(child):
            item = ref.to_dict()
            if args.save:
                args.save.mkdir(parents=True, exist_ok=True)
                target = args.save / Path(ref.attachment.title).name
                target.write_bytes(await client.download(ref.attachment))
                item["saved_as"] = str(target)
            if args.parse:
                item["plan"] = (await client.monthly_plan(ref)).to_dict()
            result.append(item)
        return result
    raise SystemExit(f"Unknown command {cmd}")


def _print_text(command: str, data: Any) -> None:
    if command == "children":
        for c in data:
            print(f"{c['id']:>6}  {c['name']}  {c['class_name'] or ''}")
        return
    for child, value in data.items():
        print(f"== {child}")
        if command == "homework":
            for h in value:
                print(f"  {h['date']}  {h['subject']}: {h['text'].replace(chr(10), ' / ')}")
        elif command == "weekplan":
            if not value:
                print("  (ingen ugeplan)")
                continue
            print(f"  {value['plan']['title']}")
            for t in value["tasks"]:
                print(f"  [{t['kind']}] {t['date'] or 'ugen'} {t['subject']}: {t['text']}")
        elif command == "timetable":
            for les in value["lessons"]:
                print(
                    f"  {les['date']} {les['start']}-{les['end']} "
                    f"{les['subject']} {les['teacher'] or ''}"
                )
        elif command == "messages":
            for m in value:
                flag = "*" if m["is_unread"] else " "
                clip = " [bilag]" if m["has_attachments"] else ""
                print(f" {flag}{m['date_text']:>12}  {m['sender']}: {m['subject']}{clip}")
        elif command == "recipients":
            for r in value:
                print(f"  {r['id']:>6}  {r['name']}")
        elif command == "calendar":
            for e in value:
                print(f"  {e['start'][:16]}  {e['title']}")
        elif command == "monthly-plans":
            for r in value:
                print(f"  {r['year']}-{r['month']:02d} {r['kind']}: {r['attachment']['title']}")
                for d in (r.get("plan") or {}).get("days", []):
                    if d["text"]:
                        print(f"     {d['date']} {d['text']}")


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        data = asyncio.run(_run(args))
    except ForaeldreIntraError as err:
        print(f"error: {err}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
    if args.json:
        json.dump(data, sys.stdout, ensure_ascii=False, indent=2, default=str)
        print()
    else:
        _print_text(args.command, data)
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
