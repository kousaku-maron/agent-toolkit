#!/usr/bin/env python3
"""The run state of hierophant-green, for the agent. It never adds, extends, or stops a registration.

    state.py [--home DIR] show                   pending.json, progress.json, and the registrations
    state.py [--home DIR] consult <id> [<hours>] do not wake for this thread while you wait on the consult
                                                 bot (default 2 hours); slack.py post ends it
    state.py [--home DIR] ack-expired <id>       the owner has been told this registration expired
    state.py [--home DIR] done                   deletes pending.json at the end of a run
"""
import datetime
import json
import sys
import time

import hierophant
from hierophant import Problem

USAGE = __doc__.split("\n\n", 1)[1]
CONSULT_HOURS = 2
POSTED_KEPT = 20  # the ts of the latest replies posted, which never wake the agent


def update_progress(home, reg_id, **fields):
    held = hierophant.lock(home, wait=True)
    try:
        return hierophant.update_progress(home, reg_id, **fields)
    finally:
        held.close()


def mark_answered(home, reg_id, posted_ts):
    """After a reply: everything up to the message that woke the agent is handled, the reply's ts never wakes
    it, and any consult wait ends. With no ts from the adapter, everything up to now is handled instead."""
    held = hierophant.lock(home, wait=True)
    try:
        p = hierophant.read_json(hierophant.state_path(home, "progress.json"), {}).get(reg_id, {})
        handled = p.get("woke_ts") or p.get("handled_ts")
        if not posted_ts:
            handled = f"{max(float(handled or 0), time.time()):.6f}"
        posted = ((p.get("posted") or []) + ([posted_ts] if posted_ts else []))[-POSTED_KEPT:]
        return hierophant.update_progress(home, reg_id, handled_ts=handled, posted=posted or None,
                                          consult_until=None)
    finally:
        held.close()


def registration(home, reg_id):
    reg = hierophant.find(hierophant.load_threads(home), reg_id)
    if reg is None:
        raise Problem(f"{reg_id}: no such registration")
    return reg


def main(argv):
    home, rest = hierophant.home_arg(argv)
    try:
        if rest == ["show"]:
            print(json.dumps({"pending": hierophant.read_json(hierophant.state_path(home, "pending.json")),
                              "progress": hierophant.read_json(hierophant.state_path(home, "progress.json"), {}),
                              "threads": hierophant.load_threads(home)}, ensure_ascii=False, indent=1))
            return 0
        if len(rest) in (2, 3) and rest[0] == "consult":
            registration(home, rest[1])
            hours = float(rest[2]) if len(rest) == 3 else CONSULT_HOURS
            until = hierophant.now() + datetime.timedelta(hours=hours)
            print(json.dumps(update_progress(home, rest[1], consult_until=hierophant.iso(until))))
            return 0
        if len(rest) == 2 and rest[0] == "ack-expired":
            reg = registration(home, rest[1])
            print(json.dumps(update_progress(home, rest[1], expiry_reported=reg["expires_at"])))
            return 0
        if rest == ["done"]:
            hierophant.remove(hierophant.state_path(home, "pending.json"))
            return 0
    except (Problem, ValueError) as e:
        print(f"refused: {e}", file=sys.stderr)
        return 1
    return hierophant.usage_exit(USAGE)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
