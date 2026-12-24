#!/usr/bin/env python3
"""A fake `orca` for the tests, first on PATH: `orca orchestration worker-show --dispatch <id> --json`.

$FAKE_ORCA names a JSON file {"<dispatch>": {"state", "stage", "liveness"}}. An id it lacks was never known. Each call is
appended to <file>.log.
"""
import json
import os
import sys


def main(argv):
    path = os.environ["FAKE_ORCA"]
    with open(f"{path}.log", "a", encoding="utf-8") as f:
        f.write(json.dumps(argv) + "\n")
    if argv[:3] != ["orchestration", "worker-show", "--dispatch"] or argv[4:] != ["--json"]:
        print(f"fake orca: unsupported {argv}", file=sys.stderr)
        return 2
    with open(path, encoding="utf-8") as f:
        worker = json.load(f).get(argv[3])
    if worker is None:
        print(json.dumps({"ok": False, "error": {"code": "dispatch_not_found"}}))
        return 1
    print(json.dumps({"ok": True, "result": {"dispatchId": argv[3], **worker}}))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
