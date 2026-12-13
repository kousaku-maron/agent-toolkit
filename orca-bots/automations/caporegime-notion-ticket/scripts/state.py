#!/usr/bin/env python3
"""The state of caporegime-notion-ticket, for the Automation agent.

    state.py [--home DIR] claim                                   pending.json -> processing.json, printed
    state.py [--home DIR] mark <id> in_progress|done|stopped [--item N]
    state.py [--home DIR] label <id> [<label>]                    acts on the ticket's label: fix and improve
                                                                  queue it for a worker, skip records it skipped.
                                                                  <label> only when precheck left it unlabeled
    state.py [--home DIR] next                                    starts the oldest queued ticket if a slot is free
    state.py [--home DIR] release                                 deletes processing.json
    state.py [--home DIR] ack-stop                                the owner has been told about stop.json
    state.py [--home DIR] unreported-stop                         exit 0 when stop.json is not reported yet
    state.py [--home DIR] show
"""
import json
import os
import sys

import caporegime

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
    """The ticket as processing.json has it, with the label precheck gave a new ticket, or None."""
    batch = caporegime.read_json(state.processing) or {}
    candidates = batch.get("new", []) + [c["ticket"] for c in batch.get("changed", []) if c.get("ticket")]
    for t in candidates:
        if caporegime.normalize_id(t.get("id", "")) == ticket_id:
            return dict(caporegime.Ticket.from_dict(t).to_dict(), label=t.get("label"))
    return None


def split_item(args):
    """(item or None, the other args), or raises SystemExit on a bad --item."""
    if "--item" not in args:
        return None, args
    i = args.index("--item")
    value = args[i + 1] if i + 1 < len(args) else ""
    if not value.isdigit():
        raise SystemExit(caporegime.usage_exit("--item needs a number"))
    return int(value), args[:i] + args[i + 2:]


def mark(state, args):
    item, args = split_item(args)
    if len(args) != 2 or args[1] not in caporegime.OUTCOMES:
        return caporegime.usage_exit(USAGE)
    ticket_id, outcome = caporegime.normalize_id(args[0]), args[1]
    if not ticket_id:
        return caporegime.usage_exit(f"{args[0]}: not a Notion page id or URL")
    processed = caporegime.read_json(state.processed, {}) or {}
    record = processed.get(ticket_id, {})
    snap = snapshot(state, ticket_id)
    if snap is None and not record:
        print(f"{ticket_id} is neither in processing.json nor in processed.json", file=sys.stderr)
        return 1
    if snap:
        record = dict(record, **{k: snap[k] for k in ("title", "url", "status", "assignees")})
        if snap["label"]:
            record["label"] = snap["label"]
    record.update(outcome=outcome, item=item if item is not None else record.get("item"), updated=caporegime.now_iso())
    if outcome != caporegime.IN_PROGRESS:
        record.pop("worker", None)
    processed[ticket_id] = record
    caporegime.write_json(state.processed, processed)
    print(f"{ticket_id}: {outcome}")
    return 0


def in_progress_record(processed, raw_id):
    """(id, record) of an in_progress ticket, or raises SystemExit."""
    ticket_id = caporegime.normalize_id(raw_id)
    record = processed.get(ticket_id) if ticket_id else None
    if not record or record.get("outcome") != caporegime.IN_PROGRESS:
        print(f"{raw_id} is not an in_progress ticket (state.py mark <id> in_progress first)", file=sys.stderr)
        raise SystemExit(1)
    return ticket_id, record


def label(home, state, args):
    if len(args) not in (1, 2):
        return caporegime.usage_exit(USAGE)
    try:
        cfg = caporegime.load_config(home)
    except caporegime.ConfigError as e:
        print(e, file=sys.stderr)
        return 10
    processed = caporegime.read_json(state.processed, {}) or {}
    ticket_id, record = in_progress_record(processed, args[0])
    given = args[1] if len(args) == 2 else None
    name = record.get("label")
    if name and given and given != name:
        print(f"{ticket_id} is labeled {name}; only an unlabeled ticket takes a label from the agent", file=sys.stderr)
        return 1
    name = name or given
    lab = cfg.label(name) if name else None
    if lab is None:
        names = ", ".join(lab.name for lab in cfg.labels)
        print(f"{ticket_id}: pick one of the labels: {names}" if not name else f"{name} is not a label ({names})",
              file=sys.stderr)
        return 1
    if record.get("worker"):
        print(f"{ticket_id}: already {record['worker']['state']}", file=sys.stderr)
        return 1
    record.update(label=lab.name, action=lab.action, updated=caporegime.now_iso())
    if lab.action == caporegime.SKIP:
        record.update(outcome=caporegime.SKIPPED)
    else:
        seq = 1 + max((r["worker"]["seq"] for r in processed.values() if r.get("worker")), default=0)
        record["worker"] = {"state": caporegime.QUEUED, "seq": seq, "queued_at": caporegime.now_iso()}
    caporegime.write_json(state.processed, processed)
    print(json.dumps({"id": ticket_id, "label": lab.name, "action": lab.action,
                      "outcome": record["outcome"], "worker": (record.get("worker") or {}).get("state")}))
    return 0


def next_worker(home, state):
    """Marks the oldest queued ticket running and prints it; exit 1 when none is queued or no slot is free."""
    try:
        limit = caporegime.load_config(home).max_parallel_workers
    except caporegime.ConfigError as e:
        print(e, file=sys.stderr)
        return 10
    processed = caporegime.read_json(state.processed, {}) or {}
    running, queued = caporegime.workers(processed, caporegime.RUNNING), caporegime.workers(processed, caporegime.QUEUED)
    if not queued:
        print("no ticket is queued", file=sys.stderr)
        return 1
    if len(running) >= limit:
        print(f"all {limit} worker slots are busy; {len(queued)} queued", file=sys.stderr)
        return 1
    ticket_id, record = queued[0]
    record["worker"] = dict(record["worker"], state=caporegime.RUNNING, started_at=caporegime.now_iso())
    record["updated"] = caporegime.now_iso()
    caporegime.write_json(state.processed, processed)
    print(json.dumps({"id": ticket_id, "title": record.get("title", ""), "url": record.get("url", ""),
                      "item": record.get("item"), "label": record.get("label"), "action": record.get("action")},
                     ensure_ascii=False))
    return 0


def ack_stop(state):
    stop = caporegime.read_json(state.stop)
    if not stop:
        print("no stop to acknowledge")
        return 0
    caporegime.write_json(state.stop, dict(stop, reported=True))
    print(f"acknowledged: {stop.get('message')}")
    return 0


def main(argv):
    home, rest = caporegime.home_arg(argv)
    if not rest:
        return caporegime.usage_exit(USAGE)
    state = caporegime.State(caporegime.resolve_state_dir(home))
    cmd, args = rest[0], rest[1:]
    if cmd == "claim" and not args:
        return claim(state)
    if cmd == "mark":
        return mark(state, args)
    if cmd == "label":
        return label(home, state, args)
    if cmd == "next" and not args:
        return next_worker(home, state)
    if cmd == "release" and not args:
        caporegime.remove(state.processing)
        return 0
    if cmd == "ack-stop" and not args:
        return ack_stop(state)
    if cmd == "unreported-stop" and not args:
        stop = caporegime.read_json(state.stop)
        return 0 if stop and not stop.get("reported") else 1
    if cmd == "show" and not args:
        print(json.dumps({name: caporegime.read_json(getattr(state, name))
                          for name in ("baseline", "processed", "pending", "processing", "stop")},
                         ensure_ascii=False, indent=2))
        return 0
    return caporegime.usage_exit(USAGE)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
