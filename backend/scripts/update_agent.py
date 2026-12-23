"""Update agent: finds new central and State Acts and Supreme Court and High Court rulings, and proposes law records. You approve each one.

Usage (from backend/):
    python -m scripts.update_agent find                      # free: look for new documents (safe to stop and rerun)
    python -m scripts.update_agent read                      # Gemini: draft records (a paid call per document)
    python -m scripts.update_agent read --file order.pdf --url https://... --title "A v. B" --kind ruling --day 2026-12-18
    python -m scripts.update_agent read --file order.pdf --url https://... --title "A v. B" --state Karnataka --day 2026-12-18
                                                             # --state: a High Court ruling, or a State Act with --kind act
    python -m scripts.update_agent list                      # what is waiting for you
    python -m scripts.update_agent approve ID --by "Name"    # add to the law data (still unverified)
    python -m scripts.update_agent reject ID --by "Name" --why "..."
"""
from __future__ import annotations

import argparse
import logging
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import updates  # noqa: E402
from app.data_store import load_csv, state_code  # noqa: E402
from app.extract import document_text  # noqa: E402
from app.gemini_client import is_configured  # noqa: E402

SAVE_EVERY = 10  # documents: the most a stopped `find` has to read again
AFTER_APPROVAL = ("Next: run pytest and the evaluation, ask a lawyer to sign the record off, raise CACHE_VERSION and re-warm the cache, "
                  "then reload BigQuery and deploy.")


def say(text: str = "") -> None:
    """Print text that may come from a web page or a model: control characters could drive the terminal, so drop them."""
    print("".join(ch for ch in str(text) if ch.isprintable() or ch == "\n"))


def show(pid: str, p: dict) -> None:
    e = p["event"]
    say(f"\n[{pid}] {e['act']} {e['section']}: {e['event_type']}, {e['event_date'] or 'date unknown'}  ({p['status']})")
    say(f"  Change:   {e['key_delta']}\n  Evidence: \"{e['quote']}\"\n  Source:   {p['url']}")
    for problem in p["problems"]:
        say(f"  Blocked:  {problem}")


def waiting(queue: updates.Queue) -> int:
    """Documents that may change a tracked Act and have not been read, including those an earlier, stopped `find` came across."""
    return sum(d["effect"] == updates.CHANGES and not d["read"] for d in queue.documents.values())


def cmd_find(args: argparse.Namespace, queue: updates.Queue) -> int:
    def progress(done: int, total: int) -> None:
        if done % SAVE_EVERY == 0 or done == total:
            updates.save_queue(queue)
            say(f"{done} of {total} documents read")

    say("Opening the official lists...")
    try:
        added, failed = updates.find(queue, args.since, progress)
    except KeyboardInterrupt:
        updates.save_queue(queue)
        say("Stopped. What was read is saved; run find again to carry on from there.")
        return 130
    for effect, label in ((updates.CHANGES, "May change a tracked Act (next: read)"),
                          (updates.UNREADABLE, "Could not be read: open by hand"),
                          (updates.MENTIONS, "Only mention a tracked Act")):
        if group := [a for a in added if a["effect"] == effect]:
            say(f"\n{label}: {len(group)}")
            for a in group:
                say(f"  {updates.issuer(a)}: {a['title'][:110]}\n    {a['url']}")
    say(f"\n{len(added)} new documents; {sum(a['effect'] == updates.NOTHING for a in added)} have nothing to do with a tracked Act.")
    say(f"{waiting(queue)} document(s) in all waiting for: read")
    for page in failed:
        say(f"WARNING: nothing found on {page}. The site may be down, or its layout may have changed.")
    return 1 if failed else 0


def cmd_read(args: argparse.Namespace, queue: updates.Queue) -> int:
    if not is_configured():
        say("Needs GEMINI_API_KEY (in .env or the environment).")
        return 2
    if args.file:
        if not (args.url and args.title) or (args.kind == "ruling" and not args.day):
            say("With --file, also give --url and --title (and --day for a ruling).")
            return 2
        state = state_code(args.state) or ""
        if args.state and not state:
            say(f"'{args.state}' is not a state LexDiff knows.")
            return 2
        doc = {"url": args.url, "kind": args.kind, "title": args.title, "day": args.day or "", "state": state,
               "effect": updates.CHANGES, "read": False}
        todo = [(doc, document_text(args.file.name, args.file.read_bytes()))]
    else:
        todo = [(d, None) for d in queue.documents.values() if d["effect"] == updates.CHANGES and not d["read"]][:args.limit]
    rulings: dict[str, str] = {}
    if any(d["kind"] == "ruling" and not d.get("state") and t is None for d, t in todo):  # the Supreme Court's page holds summaries
        page = updates.fetch(updates.RULINGS_PAGE).decode("utf-8", errors="ignore")
        rulings = {d.url: d.text for d in updates.parse_rulings(page, 0)}
    index, failures = load_csv(), 0
    for doc, text in todo:
        try:
            text = text or rulings.get(doc["url"]) or updates.document_body(updates.Document(doc["url"], doc["kind"], doc["title"]))
            added = updates.read(queue, doc, text, index)
        except Exception as err:  # noqa: BLE001 - keep what the other documents gave; this one stays unread
            say(f"\nFailed: {doc['title'][:100]} ({err})")
            failures += 1
            continue
        updates.save_queue(queue)
        say(f"\n{doc['title'][:110]}: {len(added)} proposal(s)")
        for a in added:
            show(a["id"], a)
    return 1 if failures else 0


def cmd_list(args: argparse.Namespace, queue: updates.Queue) -> int:
    shown = {k: p for k, p in queue.proposals.items() if args.all or p["status"] == "pending"}
    for pid, p in shown.items():
        show(pid, p)
    say(f"\n{len(shown)} proposal(s); {waiting(queue)} document(s) waiting to be read.")
    return 0


def cmd_approve(args: argparse.Namespace, queue: updates.Queue) -> int:
    row = updates.approve(queue, args.id, args.by, args.date)
    updates.save_queue(queue)
    say(f"Added {row['event_id']} to data/law_events.csv, awaiting lawyer sign-off.\n{AFTER_APPROVAL}")
    return 0


def cmd_reject(args: argparse.Namespace, queue: updates.Queue) -> int:
    updates.reject(queue, args.id, args.by, args.why)
    updates.save_queue(queue)
    say(f"Rejected {args.id}. It will not be proposed again.")
    return 0


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Find legal changes and propose records for approval")
    sub = parser.add_subparsers(required=True)
    p = sub.add_parser("find", help="look for new documents (free)")
    p.add_argument("--since", type=int, default=date.today().year, help="earliest year (default: this year)")
    p.set_defaults(run=cmd_find)
    p = sub.add_parser("read", help="draft records with Gemini (paid)")
    p.add_argument("--limit", type=int, default=5, help="most documents to read in one go")
    p.add_argument("--file", type=Path, help="a judgment or Act you downloaded yourself")
    p.add_argument("--url", help="with --file: its official address")
    p.add_argument("--title", help="with --file: the name of the Act or case")
    p.add_argument("--kind", choices=("act", "ruling"), default="ruling")
    p.add_argument("--day", help="with --file: the ruling's date, YYYY-MM-DD")
    p.add_argument("--state", help="with --file: the state whose High Court decided it, or whose Act it is (leave out for "
                                   "the Supreme Court and Parliament)")
    p.set_defaults(run=cmd_read)
    p = sub.add_parser("list", help="show what is waiting")
    p.add_argument("--all", action="store_true", help="include decided proposals")
    p.set_defaults(run=cmd_list)
    p = sub.add_parser("approve", help="add one proposal to the law data")
    p.add_argument("id")
    p.add_argument("--by", required=True, help="your name")
    p.add_argument("--date", help="start date you confirmed yourself, YYYY-MM-DD")
    p.set_defaults(run=cmd_approve)
    p = sub.add_parser("reject", help="turn one proposal down")
    p.add_argument("id")
    p.add_argument("--by", required=True, help="your name")
    p.add_argument("--why", required=True)
    p.set_defaults(run=cmd_reject)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.WARNING, format="%(message)s")
    args = parse_args(argv)
    try:
        return args.run(args, updates.load_queue())
    except ValueError as err:
        say(f"Not done: {err}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
