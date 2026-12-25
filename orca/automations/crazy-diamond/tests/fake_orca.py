#!/usr/bin/env python3
"""A fake `orca` for the tests, first on PATH. It knows two commands. `orca bot item show <number> --json
[--after <event id>]` prints 50 events a call, oldest first, with the cursor of the rest, as Orca does. `orca orchestration
worker-show --dispatch <id> --json` prints the worker.

    FAKE_ORCA=orca.json orca bot item show 7 --json

The file, when there is one, holds "items" ({"7": {"item": {...}, "events": [...]}}, in the shape Orca prints them),
"workers" ({"ctx_1": {"state": "ready", "stage": "input_accepted", "liveness": "live"}}; an id it lacks was never known), and
"fail" ({"exit", "stdout"?, "stderr"?}, returned for every call). Each call is appended to <file>.log. A call while
someone holds $FAKE_ORCA_LOCK fails: the precheck waits for that lock.
"""
import fcntl
import json
import os
import sys


def main(argv):
    path = os.environ["FAKE_ORCA"]
    with open(f"{path}.log", "a", encoding="utf-8") as f:
        f.write(json.dumps(argv) + "\n")
    with open(os.environ["FAKE_ORCA_LOCK"], "a", encoding="utf-8") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            print("fake orca: called while state.lock is held", file=sys.stderr)
            return 3
    fx = {}
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            fx = json.load(f)
    if fx.get("fail"):
        sys.stdout.write(fx["fail"].get("stdout", ""))
        sys.stderr.write(fx["fail"].get("stderr", ""))
        return fx["fail"]["exit"]
    if argv[:3] == ["orchestration", "worker-show", "--dispatch"] and argv[4:] == ["--json"]:
        worker = fx.get("workers", {}).get(argv[3])
        if worker is None:
            print(json.dumps({"ok": False, "error": {"code": "dispatch_not_found",
                                                     "message": f"Worker Dispatch {argv[3]} was not found."}}))
            return 1
        print(json.dumps({"ok": True, "result": {"dispatchId": argv[3], **worker}}))
        return 0
    if argv[:3] != ["bot", "item", "show"] or argv[4:5] != ["--json"] or argv[5:6] not in ([], ["--after"]):
        print(f"fake orca: unsupported {argv}", file=sys.stderr)
        return 2
    found = fx.get("items", {}).get(argv[3])
    if found is None:
        print(json.dumps({"id": "1", "ok": False, "error": {
            "code": "not_found", "message": f"No item {argv[3]} on this computer. `orca bot item list --all` lists them."}}))
        return 1
    events = found["events"]
    if argv[5:]:
        events = events[1 + [event["id"] for event in events].index(argv[6]):]
    more = {"nextCursor": events[49]["id"]} if len(events) > 50 else {}
    print(json.dumps({"id": "1", "ok": True, "result": {**found, "events": events[:50], **more}}))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
