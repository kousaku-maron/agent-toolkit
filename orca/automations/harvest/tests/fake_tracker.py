#!/usr/bin/env python3
"""A fake tracker adapter for the tests: `fake_tracker.py --home DIR <op>`, JSON in and out, from a fixture.

    FAKE_TRACKER_FIXTURE=fixture.json FAKE_TRACKER_LOG=calls.jsonl fake_tracker.py --home DIR list

The fixture holds "accounts", "schema" ({"properties", "status_options"}), "tickets" ([{id, title, status,
assignee?, urls?, body_urls?, updated_at?, in_data_source?}]), "find" ({url: [ids]}), "fail" ({op: {"kind",
"message"}} or {op: "crash"}), and "no_next_cursor" (true: a rows page that has more gives no cursor).
With a created_time property in the schema, tickets are taken as newest first.
Each op is appended to the log as {"op", "payload"}. `list` reads the tickets assigned to the payload's user,
one status at a time, through notion_codex's query_rows. A ticket's assignee defaults to ASSIGNEE.
"""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "lib"))
from notion_codex import QUERY, Failure, NotionSession, Truncated, emit_error  # noqa: E402

DATA_SOURCE = "Example DB"
ASSIGNEE = "0000000000000000000000000000000a"
URL_PATTERN = r"https://tracker\.example/t/(?P<id>[0-9a-f]{32})"


def ticket(t):
    return {"id": t["id"], "url": f"https://tracker.example/t/{t['id']}", "title": t["title"],
            "status": t["status"], "urls": t.get("urls", []), "updated_at": t.get("updated_at", "1"),
            "in_data_source": t.get("in_data_source", True)}


class Rows:
    """Codex's notion.query-data-sources in rows mode: `limit` rows a page, then next_cursor while there are more."""

    def __init__(self, rows, no_next_cursor):
        self.rows, self.no_next_cursor = rows, no_next_cursor

    def links(self, app):
        return [{"link_name": "Example", "link_id": "L1"}]

    def call_tool(self, tool, args):
        start = int(args["data"].get("start_cursor") or 0)
        end = start + args["data"]["limit"]
        out = {"results": self.rows[start:end], "has_more": end < len(self.rows)}
        if out["has_more"] and not self.no_next_cursor:
            out["next_cursor"] = str(end)
        return json.dumps(out)


def listed(fx, tickets, payload):
    """Like notion_adapter's list. Tickets are in fixture order, newest first; a status Notion cannot page keeps
    its newest rows when the schema has a created_time property, and fails without one."""
    sorted_by_created = "created_time" in fx["schema"]["properties"].values()
    out, truncated = [], []
    for status in payload["statuses"]:
        rows = [ticket(t) for t in tickets if t.get("in_data_source", True) and t["status"] == status
                and t.get("assignee", ASSIGNEE) == payload["assignee"]["user_id"]]
        session = NotionSession(Rows(rows, fx.get("no_next_cursor")), "Example", DATA_SOURCE, {QUERY})
        try:
            out += session.query_rows({"mode": "rows", "limit": 100})
        except Truncated as e:
            if not sorted_by_created:
                raise Failure(e.kind, f"status {status!r}: {e}; the data source has no created_time property, "
                                      "so the newest rows cannot be chosen") from None
            out += e.rows
            truncated.append({"status": status, "read": len(e.rows)})
    return {"tickets": out, "truncated": truncated}


def main(argv):
    op = argv[-1]
    payload = json.loads(sys.stdin.read() or "{}")
    with open(os.environ["FAKE_TRACKER_FIXTURE"], encoding="utf-8") as f:
        fx = json.load(f)
    with open(os.environ["FAKE_TRACKER_LOG"], "a", encoding="utf-8") as f:
        f.write(json.dumps({"op": op, "payload": payload}) + "\n")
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
    else:
        print(json.dumps({"error": {"kind": "usage", "message": f"no op {op}"}}))
        return 1
    print(json.dumps(out))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
