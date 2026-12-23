#!/usr/bin/env python3
"""A fake `orca` for the tests, first on PATH. It knows `orca bot item show <number> --json` only.

    FAKE_ORCA=orca.json orca bot item show 7 --json

The file, when there is one, holds "items" ({"7": {"item": {...}, "events": [...]}}, in the shape Orca prints them) and
"fail" ({"exit", "stdout"?, "stderr"?}, returned for every call). Each call is appended to <file>.log. A call while
someone holds $FAKE_ORCA_LOCK fails: Orca is slow, and the precheck waits for that lock.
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
    if argv[:3] != ["bot", "item", "show"] or argv[4:] != ["--json"]:
        print(f"fake orca: unsupported {argv}", file=sys.stderr)
        return 2
    found = fx.get("items", {}).get(argv[3])
    if found is None:
        print(json.dumps({"id": "1", "ok": False, "error": {
            "code": "not_found", "message": f"No item {argv[3]} on this computer. `orca bot item list --all` lists them."}}))
        return 1
    print(json.dumps({"id": "1", "ok": True, "result": found}))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
