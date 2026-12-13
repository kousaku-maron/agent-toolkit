#!/usr/bin/env python3
"""The state of notion-ticket-broker, for the Automation agent.

    state.py [--home DIR] claim                                   pending.json -> processing.json, printed
    state.py [--home DIR] mark <id> in_progress|done|stopped [--item N]
    state.py [--home DIR] ask <id> unclear_category|feature_request <question>
                                                                  the ticket waits for the owner's answer
    state.py [--home DIR] queue <id>                              a bug or performance ticket waits for a worker
    state.py [--home DIR] next                                    starts the oldest queued ticket if a slot is free
    state.py [--home DIR] skip <id> feature_request               a skipped scene: record the ticket, do nothing
    state.py [--home DIR] answered <id>                           the owner answered; the wait is over
    state.py [--home DIR] asks                                    open questions, each scene's mode, digest item
    state.py [--home DIR] digest-item <N>|--clear                 the one item that holds the digest questions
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


def split_item(args):
    """(item or None, the other args), or raises SystemExit on a bad --item."""
    if "--item" not in args:
        return None, args
    i = args.index("--item")
    value = args[i + 1] if i + 1 < len(args) else ""
    if not value.isdigit():
        raise SystemExit(ntb.usage_exit("--item needs a number"))
    return int(value), args[:i] + args[i + 2:]


def mark(state, args):
    item, args = split_item(args)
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
    if outcome != ntb.IN_PROGRESS:
        record.pop("ask", None)
        record.pop("worker", None)
    processed[ticket_id] = record
    ntb.write_json(state.processed, processed)
    print(f"{ticket_id}: {outcome}")
    return 0


def in_progress_record(processed, raw_id):
    """(id, record) of an in_progress ticket, or raises SystemExit."""
    ticket_id = ntb.normalize_id(raw_id)
    record = processed.get(ticket_id) if ticket_id else None
    if not record or record.get("outcome") != ntb.IN_PROGRESS:
        print(f"{raw_id} is not an in_progress ticket (state.py mark <id> in_progress first)", file=sys.stderr)
        raise SystemExit(1)
    return ticket_id, record


def scene_mode(home, scene):
    """The configured mode of an ask scene, or raises SystemExit 10 on a config error."""
    try:
        return ntb.load_config(home).ask[scene].mode
    except ntb.ConfigError as e:
        print(e, file=sys.stderr)
        raise SystemExit(10) from None


def ask(home, state, args):
    if len(args) != 3 or args[1] not in ntb.ASK_SCENES or not args[2].strip():
        return ntb.usage_exit(USAGE)
    if scene_mode(home, args[1]) == "skip":
        print(f"ask.{args[1]}.mode is skip: run state.py skip {args[0]} {args[1]} instead", file=sys.stderr)
        return 1
    processed = ntb.read_json(state.processed, {}) or {}
    ticket_id, record = in_progress_record(processed, args[0])
    record.update(ask={"scene": args[1], "question": args[2], "since": ntb.now_iso()}, updated=ntb.now_iso())
    ntb.write_json(state.processed, processed)
    print(f"{ticket_id}: waits for the owner ({args[1]})")
    return 0


def queue(state, args):
    if len(args) != 1:
        return ntb.usage_exit(USAGE)
    processed = ntb.read_json(state.processed, {}) or {}
    ticket_id, record = in_progress_record(processed, args[0])
    if record.get("worker"):
        print(f"{ticket_id}: already {record['worker']['state']}")
        return 0
    seq = 1 + max((r["worker"]["seq"] for r in processed.values() if r.get("worker")), default=0)
    record.update(worker={"state": ntb.QUEUED, "seq": seq, "queued_at": ntb.now_iso()}, updated=ntb.now_iso())
    ntb.write_json(state.processed, processed)
    print(f"{ticket_id}: queued for a worker")
    return 0


def next_worker(home, state):
    """Marks the oldest queued ticket running and prints it; exit 1 when none is queued or no slot is free."""
    try:
        limit = ntb.load_config(home).max_parallel_workers
    except ntb.ConfigError as e:
        print(e, file=sys.stderr)
        return 10
    processed = ntb.read_json(state.processed, {}) or {}
    running, queued = ntb.workers(processed, ntb.RUNNING), ntb.workers(processed, ntb.QUEUED)
    if not queued:
        print("no ticket is queued", file=sys.stderr)
        return 1
    if len(running) >= limit:
        print(f"all {limit} worker slots are busy; {len(queued)} queued", file=sys.stderr)
        return 1
    ticket_id, record = queued[0]
    record["worker"] = dict(record["worker"], state=ntb.RUNNING, started_at=ntb.now_iso())
    record["updated"] = ntb.now_iso()
    ntb.write_json(state.processed, processed)
    print(json.dumps({"id": ticket_id, "title": record.get("title", ""), "url": record.get("url", ""),
                      "item": record.get("item")}, ensure_ascii=False))
    return 0


def skip(home, state, args):
    if len(args) != 2 or args[1] not in ntb.ASK_SCENES:
        return ntb.usage_exit(USAGE)
    mode = scene_mode(home, args[1])
    if mode != "skip":
        print(f"ask.{args[1]}.mode is {mode}, not skip: ask the owner with state.py ask", file=sys.stderr)
        return 1
    processed = ntb.read_json(state.processed, {}) or {}
    ticket_id, record = in_progress_record(processed, args[0])
    record.pop("ask", None)
    record.update(outcome=ntb.SKIPPED, skipped_as=args[1], updated=ntb.now_iso())
    ntb.write_json(state.processed, processed)
    print(f"{ticket_id}: {args[1]} (skipped)")
    return 0


def answered(state, args):
    if len(args) != 1:
        return ntb.usage_exit(USAGE)
    processed = ntb.read_json(state.processed, {}) or {}
    ticket_id, record = in_progress_record(processed, args[0])
    record.pop("ask", None)
    record["updated"] = ntb.now_iso()
    ntb.write_json(state.processed, processed)
    print(f"{ticket_id}: answered")
    return 0


def asks(home, state):
    try:
        modes = {scene: a.mode for scene, a in ntb.load_config(home).ask.items()}
    except ntb.ConfigError as e:
        print(e, file=sys.stderr)
        return 10
    processed = ntb.read_json(state.processed, {}) or {}
    out = [{"id": tid, "title": r.get("title", ""), "url": r.get("url", ""), "item": r.get("item"),
            "scene": r["ask"]["scene"], "mode": modes[r["ask"]["scene"]], "question": r["ask"]["question"],
            "since": r["ask"]["since"]}
           for tid, r in sorted(processed.items(), key=lambda kv: kv[1].get("ask", {}).get("since", ""))
           if r.get("ask") and r.get("outcome") == ntb.IN_PROGRESS]
    digest = ntb.read_json(state.digest) or {}
    print(json.dumps({"digest_item": digest.get("item"), "asks": out}, ensure_ascii=False, indent=2))
    return 0


def digest_item(state, args):
    if args == ["--clear"]:
        ntb.remove(state.digest)
        return 0
    if len(args) != 1 or not args[0].isdigit():
        return ntb.usage_exit(USAGE)
    ntb.write_json(state.digest, {"item": int(args[0])})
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
    if cmd == "ask":
        return ask(home, state, args)
    if cmd == "queue":
        return queue(state, args)
    if cmd == "next" and not args:
        return next_worker(home, state)
    if cmd == "skip":
        return skip(home, state, args)
    if cmd == "answered":
        return answered(state, args)
    if cmd == "asks" and not args:
        return asks(home, state)
    if cmd == "digest-item":
        return digest_item(state, args)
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
                          for name in ("baseline", "processed", "pending", "processing", "stop", "digest")},
                         ensure_ascii=False, indent=2))
        return 0
    return ntb.usage_exit(USAGE)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
