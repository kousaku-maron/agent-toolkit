#!/usr/bin/env python3
"""A fake hierophant-green Slack adapter for the tests: `fake_slack.py --home DIR <op>`, JSON in and out.

    FAKE_SLACK_FIXTURE=fixture.json FAKE_SLACK_LOG=calls.jsonl fake_slack.py --home DIR read_thread

The fixture holds "threads" ({"<channel>-<thread_ts>": [{"ts", "user", "text"}]}) and "fail" ({op: {"kind",
"message", "skip", "times"}}: after `skip` more calls succeed, the op fails `times` times, or always). Each
call is appended to the log as {"op", "payload"}. own_user returns the fixture's "owner" (default "UOWNER").
read_thread returns up to `limit` messages newer than `cursor`, as Slack pages, and list_files the same page as
[{"ts", "files"}], from each message's "files". post_reply appends the reply to the
thread as "UOWNER", as the owner's account posts, and returns its ts unless "no_ts" is true. read_file writes the
fixture's "files" ({"<file id>": "<content>"}) entry to `path`, or fails with "too_large" when it is over `max_bytes`.
"""
import json
import os
import sys


def main(argv):
    op = argv[-1]
    payload = json.loads(sys.stdin.read() or "{}")
    with open(os.environ["FAKE_SLACK_LOG"], "a", encoding="utf-8") as f:
        f.write(json.dumps({"op": op, "payload": payload}) + "\n")
    path = os.environ["FAKE_SLACK_FIXTURE"]
    with open(path, encoding="utf-8") as f:
        fx = json.load(f)
    fail = fx.get("fail", {}).get(op)
    if fail and fail.get("skip"):
        fail["skip"] -= 1
        with open(path, "w", encoding="utf-8") as f:
            json.dump(fx, f)
    elif fail:
        if "times" in fail:
            fail["times"] -= 1
            if fail["times"] <= 0:
                del fx["fail"][op]
            with open(path, "w", encoding="utf-8") as f:
                json.dump(fx, f)
        print(json.dumps({"error": {"kind": fail["kind"], "message": fail["message"]}}))
        return 1
    if op == "own_user":
        print(json.dumps({"user": fx.get("owner", "UOWNER")}))
        return 0
    if op == "read_file":
        content = fx["files"][payload["file_id"]].encode("utf-8")
        if len(content) > payload["max_bytes"]:
            print(json.dumps({"error": {"kind": "too_large", "message": f"over {payload['max_bytes']} bytes"}}))
            return 1
        os.makedirs(os.path.dirname(payload["path"]), exist_ok=True)
        with open(payload["path"], "wb") as f:
            f.write(content)
        print(json.dumps({"name": payload["file_id"], "mime_type": "", "size": len(content)}))
        return 0
    key = f"{payload['channel']}-{payload['thread_ts']}"
    if op in ("read_thread", "list_files"):
        newer = [m for m in fx["threads"].get(key, []) if float(m["ts"]) > float(payload["cursor"] or 0)]
        page = newer[:payload["limit"]]
        more = len(newer) > len(page)
        if op == "list_files":
            page = [{"ts": m["ts"], "files": m.get("files", [])} for m in page]
        print(json.dumps({"messages": page, "next_cursor": page[-1]["ts"] if more else ""}))
        return 0
    if op == "post_reply":
        thread = fx["threads"].setdefault(key, [])
        last = max((float(m["ts"]) for m in thread), default=float(payload["thread_ts"]))
        ts = f"{last + 1:.6f}"
        thread.append({"ts": ts, "user": "UOWNER", "text": payload["text"]})
        with open(path, "w", encoding="utf-8") as f:
            json.dump(fx, f)
        print(json.dumps({"ok": True, "ts": "" if fx.get("no_ts") else ts}))
        return 0
    print(json.dumps({"error": {"kind": "usage", "message": f"no op {op}"}}))
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
