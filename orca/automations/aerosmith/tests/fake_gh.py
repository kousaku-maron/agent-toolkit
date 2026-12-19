#!/usr/bin/env python3
"""A fake `gh` for the tests: `issue view <url> --json ...` and `pr view <url> --json ...` from a JSON fixture.

    FAKE_GH_FIXTURE=gh.json fake_gh.py issue view <url> --json state

The fixture holds "issues" {url: "OPEN" | "CLOSED"} (an unlisted issue is open) and "prs" {url: {"state",
"isDraft", "reviewDecision"}}. Each call is appended to FAKE_GH_LOG as one JSON line.
"""
import json
import os
import sys


def main(argv):
    path = os.environ["FAKE_GH_FIXTURE"]
    fx = {}
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            fx = json.load(f)
    log = os.environ.get("FAKE_GH_LOG")
    if log:
        with open(log, "a", encoding="utf-8") as f:
            f.write(json.dumps(argv) + "\n")
    if argv[:2] == ["issue", "view"]:
        print(json.dumps({"state": fx.get("issues", {}).get(argv[2], "OPEN")}))
        return 0
    if argv[:2] == ["pr", "view"] and argv[2] in fx.get("prs", {}):
        print(json.dumps(fx["prs"][argv[2]]))
        return 0
    print(f"fake gh: no answer for {' '.join(argv)}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
