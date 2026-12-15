#!/usr/bin/env python3
"""Reads and answers a registered thread through the configured adapter. The agent's only way to post.

    slack.py [--home DIR] read <id>                     the whole thread: {"messages": [{"ts", "user", "text"}],
                                                        "complete"}, from the thread's mirror after reading
                                                        into it what is newer, PAGE messages at a time
    slack.py [--home DIR] post <id> --text-file <path>  posts the file's text as one reply in that thread, then
                                                        marks it handled up to the messages that woke you

read prints "complete": false when Slack's rate limit stopped it; run it again a minute later and it goes on
where it stopped. post refuses unless hierophant.post_refusal allows the thread, and the adapter checks again right
before it sends. Exit 0 done; 1 refused or failed (nothing is marked handled); 2 usage.
"""
import json
import os
import sys

import hierophant
import state
from hierophant import AdapterError, Problem

USAGE = __doc__.split("\n\n", 1)[1]


def keep_alive(home):
    """Tells the precheck that the run answering pending.json is still working, so that it wakes no second run."""
    try:
        os.utime(hierophant.state_path(home, "pending.json"))
    except FileNotFoundError:
        pass
READ_PAGES = 100


def main(argv):
    home, rest = hierophant.home_arg(argv)
    if rest[:1] in (["read"], ["post"]):
        keep_alive(home)
    try:
        if len(rest) == 2 and rest[0] == "read":
            reg = state.registration(home, rest[1])
            held = hierophant.lock(home, wait=True)
            try:
                pages, added, done, error = hierophant.refresh(home, hierophant.load_config(home), reg, READ_PAGES)
                fields = hierophant.read_fields(hierophant.now(), pages, added, done)
                hierophant.update_progress(home, reg["id"], **fields)
            finally:
                held.close()
            print(json.dumps({"messages": hierophant.mirrored(home, reg["id"]), "complete": done}, ensure_ascii=False,
                             indent=1))
            if error:
                print(f"stopped reading: {error}" + ("; run it again in a minute" if error.kind ==
                                                     hierophant.RATE_LIMITED else ""), file=sys.stderr)
            return 0
        if len(rest) == 4 and rest[0] == "post" and rest[2] == "--text-file":
            reg = state.registration(home, rest[1])
            refusal = hierophant.post_refusal(home, reg["channel"], reg["thread_ts"])
            if refusal:
                raise Problem(refusal)
            with open(rest[3], encoding="utf-8") as f:
                text = f.read().strip()
            if not text:
                raise Problem(f"{rest[3]} is empty")
            out = hierophant.run_adapter(home, hierophant.load_config(home), "post_reply",
                                      dict(hierophant.thread_payload(reg), text=text))
            state.mark_handled(home, reg["id"], str(out.get("ts") or ""), text)
            print(json.dumps(out, ensure_ascii=False))
            return 0
    except (Problem, AdapterError, OSError) as e:
        print(f"refused: {e}", file=sys.stderr)
        return 1
    return hierophant.usage_exit(USAGE)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
