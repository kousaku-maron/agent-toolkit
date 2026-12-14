#!/usr/bin/env python3
"""A fake tracker adapter for the tests: `fake_tracker.py --home DIR <op>`, JSON in and out, from a fixture.

    FAKE_TRACKER_FIXTURE=fixture.json FAKE_TRACKER_LOG=calls.jsonl fake_tracker.py --home DIR list

The fixture holds "accounts", "schema" ({"properties", "status_options"}), "tickets" ([{id, title, status,
urls?, body_urls?, updated_at?, in_data_source?}]), "find" ({url: [ids]}), and "fail" ({op: {"kind",
"message"}} or {op: "crash"}). Each op is appended to the log as {"op", "payload"}.
"""
import json
import os
import sys

URL_PATTERN = r"https://tracker\.example/t/(?P<id>[0-9a-f]{32})"


def ticket(t):
    return {"id": t["id"], "url": f"https://tracker.example/t/{t['id']}", "title": t["title"],
            "status": t["status"], "urls": t.get("urls", []), "updated_at": t.get("updated_at", "1"),
            "in_data_source": t.get("in_data_source", True)}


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
        out = {"tickets": [ticket(t) for t in tickets.values() if t.get("in_data_source", True)
                           and t["status"] not in payload.get("exclude_statuses", [])]}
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
