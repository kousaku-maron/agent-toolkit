#!/usr/bin/env python3
"""The state of notion-ticket-broker, for the Automation agent.

    state.py [--home DIR] claim                                   pending.json -> processing.json, printed
    state.py [--home DIR] mark <id> in_progress|done|stopped [--item N]
    state.py [--home DIR] release                                 deletes processing.json
    state.py [--home DIR] ack-stop                                the owner has been told about stop.json
    state.py [--home DIR] unreported-stop                         exit 0 when stop.json is not reported yet
    state.py [--home DIR] show
"""
import json
import os
import sys

import ntb

USAGE = __doc__.split("\n\n", 1)[1]


def claim(state):
    try:
        os.replace(state.pending, state.processing)
    except FileNotFoundError:
        print("nothing pending", file=sys.stderr)
        return 1
    os.utime(state.processing)
    with open(state.processing, encoding="utf-8") as f:
        sys.stdout.write(f.read())
    return 0


def snapshot(state, ticket_id):
    """The ticket as processing.json has it, or None."""
    batch = ntb.read_json(state.processing) or {}
    candidates = batch.get("new", []) + [c["ticket"] for c in batch.get("changed", []) if c.get("ticket")]
    for t in candidates:
        if ntb.normalize_id(t.get("id", "")) == ticket_id:
            return ntb.Ticket.from_dict(t).to_dict()
    return None


def mark(state, args):
    item = None
    if "--item" in args:
        i = args.index("--item")
        value = args[i + 1] if i + 1 < len(args) else ""
        if not value.isdigit():
            return ntb.usage_exit("--item needs a number")
        item = int(value)
        args = args[:i] + args[i + 2:]
    if len(args) != 2 or args[1] not in ntb.OUTCOMES:
        return ntb.usage_exit(USAGE)
    ticket_id, outcome = ntb.normalize_id(args[0]), args[1]
    if not ticket_id:
        return ntb.usage_exit(f"{args[0]}: not a Notion page id or URL")
    processed = ntb.read_json(state.processed, {}) or {}
    record = processed.get(ticket_id, {})
    snap = snapshot(state, ticket_id)
    if snap is None and not record:
        print(f"{ticket_id} is neither in processing.json nor in processed.json", file=sys.stderr)
        return 1
    if snap:
        record = dict(record, **{k: snap[k] for k in ("title", "url", "status", "assignees")})
    record.update(outcome=outcome, item=item if item is not None else record.get("item"),
                  commented=bool(record.get("commented")), updated=ntb.now_iso())
    processed[ticket_id] = record
    ntb.write_json(state.processed, processed)
    print(f"{ticket_id}: {outcome}")
    return 0


def ack_stop(state):
    stop = ntb.read_json(state.stop)
    if not stop:
        print("no stop to acknowledge")
        return 0
    ntb.write_json(state.stop, dict(stop, reported=True))
    print(f"acknowledged: {stop.get('message')}")
    return 0


def main(argv):
    home, rest = ntb.home_arg(argv)
    if not rest:
        return ntb.usage_exit(USAGE)
    state = ntb.State(ntb.resolve_state_dir(home))
    cmd, args = rest[0], rest[1:]
    if cmd == "claim" and not args:
        return claim(state)
    if cmd == "mark":
        return mark(state, args)
    if cmd == "release" and not args:
        ntb.remove(state.processing)
        return 0
    if cmd == "ack-stop" and not args:
        return ack_stop(state)
    if cmd == "unreported-stop" and not args:
        stop = ntb.read_json(state.stop)
        return 0 if stop and not stop.get("reported") else 1
    if cmd == "show" and not args:
        print(json.dumps({name: ntb.read_json(getattr(state, name))
                          for name in ("processed", "pending", "processing", "stop")},
                         ensure_ascii=False, indent=2))
        return 0
    return ntb.usage_exit(USAGE)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
