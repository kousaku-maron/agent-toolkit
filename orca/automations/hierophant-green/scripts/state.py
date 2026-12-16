#!/usr/bin/env python3
"""The run state of hierophant-green, for the agent. It never adds, extends, or stops a registration.

    state.py [--home DIR] show                   pending.json, progress.json, and the registrations
    state.py [--home DIR] handled <id>           nothing to post: the messages that woke you need no reply
    state.py [--home DIR] consult <id> [<hours>] do not wake for this thread while you wait on the consult
                                                 bot (default 2 hours); slack.py post or handled ends it
    state.py [--home DIR] ack-expired <id>       the owner has been told this registration expired
    state.py [--home DIR] ack-stopped <id>       the owner has been told why reading this thread stopped
    state.py [--home DIR] done                   deletes pending.json, and the attachments slack.py files saved,
                                                 at the end of a run
"""
import datetime
import json
import shutil
import sys
import time

import hierophant
from hierophant import Problem

USAGE = __doc__.split("\n\n", 1)[1]
CONSULT_HOURS = 2


def update_progress(home, reg_id, **fields):
    held = hierophant.lock(home, wait=True)
    try:
        return hierophant.update_progress(home, reg_id, **fields)
    finally:
        held.close()


def mark_handled(home, reg_id, posted_ts=None, text=""):
    """Everything up to the message that woke the agent is handled, and any consult wait ends. After a reply,
    its ts never wakes the agent. With a reply but no ts from the adapter, everything up to now is handled, and
    the reply's text is kept so that the precheck can tell the reply apart when it reads it (unmatched_reply)."""
    held = hierophant.lock(home, wait=True)
    try:
        p = hierophant.load_progress(home).get(reg_id, {})
        handled = max(float(p.get("woke_ts") or 0), float(p.get("handled_ts") or 0))
        fields = {"consult_until": None}
        if posted_ts:
            fields["posted"] = ((p.get("posted") or []) + [posted_ts])[-hierophant.POSTED_KEPT:]
        elif posted_ts == "":
            handled = max(handled, time.time())
            fields["unmatched_reply"] = {"text": text, "at": hierophant.iso(hierophant.now())}
        return hierophant.update_progress(home, reg_id, handled_ts=f"{handled:.6f}", **fields)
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
                              "progress": hierophant.load_progress(home),
                              "threads": hierophant.load_threads(home)}, ensure_ascii=False, indent=1))
            return 0
        if len(rest) == 2 and rest[0] == "handled":
            registration(home, rest[1])
            print(json.dumps(mark_handled(home, rest[1])))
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
        if len(rest) == 2 and rest[0] == "ack-stopped":
            registration(home, rest[1])
            stopped = hierophant.load_progress(home).get(rest[1], {}).get("stopped")
            if not stopped:
                raise Problem(f"{rest[1]}: not stopped; it was registered again")
            print(json.dumps(update_progress(home, rest[1], stop_reported=stopped["at"])))
            return 0
        if rest == ["done"]:
            shutil.rmtree(hierophant.files_dir(home), ignore_errors=True)
            hierophant.remove(hierophant.state_path(home, "pending.json"))
            return 0
    except (Problem, ValueError) as e:
        print(f"refused: {e}", file=sys.stderr)
        return 1
    return hierophant.usage_exit(USAGE)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
