#!/usr/bin/env python3
"""A fake tracker adapter for the tests: `fake_tracker.py --home DIR <op>`, JSON in and out, from a fixture.

    FAKE_TRACKER_FIXTURE=fixture.json FAKE_TRACKER_LOG=calls.jsonl fake_tracker.py --home DIR list

The fixture holds "accounts", "schema" ({"properties", "status_options"}), "tickets" ([{id, title, status,
urls?, body_urls?, updated_at?, in_data_source?, in_view?}]), "find" ({url: [ids]}), "self" (the
owner's user id), "moved" ({id: status}: what set_status reads again just before writing, when it differs
from the listed status), "edits" ([{id, at, by, from?, status?}]: the version history of people's property edits,
with the status before and after for a status edit), "history_from" (the earliest time `history` reads back to;
a `since` before it gets that as "since"), "history_unreadable" (a reason: `history` gives no changes), "fail"
({op: {"kind", "message"}} or {op: "crash"}), "no_next_cursor" (true: a view page that has more gives no cursor),
"budget_pages" (the time budget runs out after this many pages: `list` returns complete false),
"kill_after_write" (true: a set_status that writes kills the process that called it, as a crash would),
"write_lost" (true: a set_status that writes leaves nothing in the version history, as a write Notion never took),
"late_edit" ({"id", "by", "status", "late"}: a person sets the status after the view was read, as the first
`history` call sees it, once for each value of "late"; the listed status stays, so pair it with "moved"), and "edit_at_write" ({"by", "status", "when"}: a person
sets the status of the ticket a set_status writes, "before" its write and after its read again, or "after" its write
and before it returns).
`append` answers {"ok": true} and changes no fixture: a test that wants the URLs in the body sets body_urls.
Each op is appended to the log as {"op", "payload", "at"}, a set_status that writes as {"op": "wrote"} too:
the owner's edit in the version history, and the edit of a late_edit or an edit_at_write as {"op": "edited"}.
A write never changes a listed status; a test does that.
`list` reads the tickets in the view (in_view defaults to true) through notion_codex's query_rows, page_size rows at
a time.
"""
import datetime
import json
import signal
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "lib"))
from notion_codex import QUERY, Failure, NotionSession, emit_error  # noqa: E402

DATA_SOURCE = "Example DB"
URL_PATTERN = r"https://tracker\.example/t/(?P<id>[0-9a-f]{32})"


def ticket(t):
    return {"id": t["id"], "url": f"https://tracker.example/t/{t['id']}", "title": t["title"],
            "status": t["status"], "urls": t.get("urls", []), "updated_at": t.get("updated_at", "1"),
            "in_data_source": t.get("in_data_source", True)}


class View:
    """Codex's notion.query-data-sources in view mode: page_size rows a page, then next_cursor while there are more."""

    def __init__(self, rows, no_next_cursor):
        self.rows, self.no_next_cursor = rows, no_next_cursor

    def links(self, app):
        return [{"link_name": "Example", "link_id": "L1"}]

    def call_tool(self, tool, args):
        start = int(args["data"].get("start_cursor") or 0)
        end = start + args["data"]["page_size"]
        out = {"results": self.rows[start:end], "has_more": end < len(self.rows)}
        if out["has_more"] and not self.no_next_cursor:
            out["next_cursor"] = str(end)
        return json.dumps(out)


def listed(fx, tickets, payload):
    """Like notion_adapter's list: the tickets in the view, read with the cursor until done or out of budget."""
    rows = [ticket(t) for t in tickets if t.get("in_view", True) and t.get("in_data_source", True)]
    session = NotionSession(View(rows, fx.get("no_next_cursor")), "Example", DATA_SOURCE, {QUERY})
    out, pages = [], 0
    for page, more in session.query_pages({"mode": "view", "view_url": payload["view_url"], "page_size": 100}):
        out += page
        pages += 1
        if more and pages == fx.get("budget_pages"):
            return {"tickets": out, "complete": False}
    return {"tickets": out, "complete": True}


def stamp():
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="microseconds")


def when(value):
    return datetime.datetime.fromisoformat(value.replace("Z", "+00:00"))


def history(fx, since):
    """Like notion_adapter's history: each ticket with an edit after `since`, the status it ended with when that
    differs from the status it began with, and its editors. harvest's writes are the owner's edits."""
    if fx.get("history_unreadable"):
        return {"since": "", "reason": fx["history_unreadable"]}
    start = max(when(since), when(fx.get("history_from") or since))
    edits = list(fx.get("edits", []))
    with open(os.environ["FAKE_TRACKER_LOG"], encoding="utf-8") as f:
        calls = [json.loads(line) for line in f]
    late = fx.get("late_edit")
    if late and not any(c["op"] == "edited" and c["payload"].get("late") == late["late"] for c in calls):
        listed = next(t["status"] for t in fx["tickets"] if t["id"] == late["id"])
        call = {"op": "edited", "payload": dict(late, **{"from": listed}), "at": stamp()}
        calls.append(call)
        with open(os.environ["FAKE_TRACKER_LOG"], "a", encoding="utf-8") as f:
            f.write(json.dumps(call) + "\n")
    for call in calls:
        p = call["payload"]
        if call["op"] == "wrote":
            edits.append({"id": p["id"], "at": call["at"], "by": fx.get("self", ""), "from": p["from"],
                          "status": p["status"]})
        elif call["op"] == "edited":
            edits.append({"id": p["id"], "at": call["at"], "by": p["by"], "from": p["from"], "status": p["status"]})
    tickets = {}
    for e in sorted((e for e in edits if when(e["at"]) > start), key=lambda e: when(e["at"])):
        row = tickets.setdefault(e["id"], {"began": None, "status": None, "editors": set()})
        row["editors"].add(e["by"])
        if "status" in e:
            row["began"] = e["from"] if row["began"] is None else row["began"]
            row["status"] = e["status"]
    return {"since": start.isoformat(),
            "tickets": {i: {"status": r["status"] if r["status"] != r["began"] else None,
                            "editors": sorted(r["editors"])} for i, r in tickets.items()}}


def main(argv):
    op = argv[-1]
    payload = json.loads(sys.stdin.read() or "{}")
    with open(os.environ["FAKE_TRACKER_FIXTURE"], encoding="utf-8") as f:
        fx = json.load(f)
    with open(os.environ["FAKE_TRACKER_LOG"], "a", encoding="utf-8") as f:
        f.write(json.dumps({"op": op, "payload": payload, "at": stamp()}) + "\n")
    fail = fx.get("fail", {}).get(op)
    if fail == "crash":
        print("Traceback: boom", file=sys.stderr)
        return 1
    if fail:
        print(json.dumps({"error": fail}))
        return 1
    tickets = {t["id"]: t for t in fx.get("tickets", [])}
    if op == "accounts":
        out = {"accounts": fx.get("accounts", [])}
    elif op == "schema":
        out = dict(fx["schema"], url_pattern=URL_PATTERN)
    elif op == "list":
        try:
            out = listed(fx, list(tickets.values()), payload)
        except Failure as e:
            return emit_error(e.kind, str(e), 1)
    elif op == "get":
        out = {"tickets": [ticket(tickets[i]) if i in tickets else {"id": i, "missing": True} for i in payload["ids"]]}
    elif op == "body":
        out = {"bodies": {i: {"text": "", "urls": tickets[i].get("urls", []) + tickets[i].get("body_urls", [])}
                          for i in payload["ids"] if i in tickets}}
    elif op == "find_by_url":
        out = {"ids": {u: fx.get("find", {}).get(u, []) for u in payload["urls"]}}
    elif op == "self":
        out = {"user_id": fx.get("self", "")}
    elif op == "history":
        out = history(fx, payload["since"])
    elif op == "set_status":
        now = fx.get("moved", {}).get(payload["id"], tickets[payload["id"]]["status"])
        out = {"ok": True} if now == payload["from"] else {"ok": False, "status": now}
        if out["ok"] and not fx.get("write_lost"):
            edit = fx.get("edit_at_write")
            person = edit and {"id": payload["id"], "by": edit["by"], "status": edit["status"]}
            steps = [{"op": "wrote", "payload": payload}]
            if edit and edit["when"] == "before":
                steps.insert(0, {"op": "edited", "payload": dict(person, **{"from": payload["from"]})})
            elif edit:
                steps.append({"op": "edited", "payload": dict(person, **{"from": payload["status"]})})
            with open(os.environ["FAKE_TRACKER_LOG"], "a", encoding="utf-8") as f:
                for step in steps:
                    f.write(json.dumps(dict(step, at=stamp())) + "\n")
        if out["ok"] and fx.get("kill_after_write"):
            os.kill(os.getppid(), signal.SIGKILL)
    elif op == "append":
        out = {"ok": True}
    else:
        print(json.dumps({"error": {"kind": "usage", "message": f"no op {op}"}}))
        return 1
    print(json.dumps(out))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
