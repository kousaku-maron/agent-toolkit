#!/usr/bin/env python3
"""Looks for work without an LLM, and wakes the agent only when there is some.

    precheck.py [--home DIR]   (default: the current directory)

Exit codes: 0 wrote <home>/state/my-automation/pending.json for the agent; 1 nothing to do; 2 usage; 10 config.
"""
import argparse
import json
import os
import sys

import my_automation


def find_work(_cfg):
    """TODO(template): return what the agent must handle, as a list of JSON values. Only read here."""
    return []


def main(argv):
    parser = argparse.ArgumentParser()
    parser.add_argument("--home", default=".")
    home = parser.parse_args(argv).home
    try:
        cfg = my_automation.load_config(home)
    except my_automation.ConfigError as e:
        print(f"stopped (10 config): {e}", file=sys.stderr)
        return 10
    items = find_work(cfg)
    if not items:
        print("nothing to do")
        return 1
    pending = os.path.join(home, my_automation.STATE_REL, "pending.json")
    os.makedirs(os.path.dirname(pending), exist_ok=True)
    with open(f"{pending}.tmp", "w", encoding="utf-8") as f:
        json.dump({"items": items}, f, ensure_ascii=False, indent=2)
    os.replace(f"{pending}.tmp", pending)
    print(f"pending: {len(items)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
