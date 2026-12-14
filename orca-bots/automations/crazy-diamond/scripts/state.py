#!/usr/bin/env python3
"""The state of crazy-diamond, for the Automation agent. One worker per PR.

    state.py [--home DIR] claim                                   pending.json -> processing.json, printed
    state.py [--home DIR] route <event key>                       sends a claimed event to the owner, the PR's
                                                                  running worker, or the PR's queued record
    state.py [--home DIR] next                                    starts the oldest queued PR if a slot is free
    state.py [--home DIR] started <pr key> --item N --dispatch D  records a running worker's item and dispatch
    state.py [--home DIR] done <pr key>                           deletes the PR's worker record, frees its slot
    state.py [--home DIR] release                                 deletes processing.json
    state.py [--home DIR] ack-stop                                the owner has been told about stop.json
    state.py [--home DIR] unreported-stop                         exit 0 when stop.json is not reported yet
    state.py [--home DIR] show
"""
import json
import os
import sys

import crazy_diamond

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


def emit(data):
    print(json.dumps(data, ensure_ascii=False))
    return 0


def route(state, key):
    events = (crazy_diamond.read_json(state.processing) or {}).get("events", [])
    ev = next((e for e in events if e["key"] == key), None)
    if ev is None:
        print(f"{key} is not an event in processing.json", file=sys.stderr)
        return 1
    if ev["action"] == crazy_diamond.NOTIFY:
        return emit({"to": "owner", "event": ev})
    workers = crazy_diamond.read_json(state.workers, {}) or {}
    pr = ev["pr"]
    record = workers.get(pr["key"])
    if record is None:
        seq = 1 + max((r.get("seq", 0) for r in workers.values()), default=0)
        record = workers[pr["key"]] = {"state": crazy_diamond.QUEUED, "seq": seq, "url": pr["url"], "title": pr["title"],
                                       "head_ref": pr["head_ref"], "base_ref": pr["base_ref"], "events": [],
                                       "item": None, "dispatch": None, "queued_at": crazy_diamond.now_iso()}
    if all(e["key"] != key for e in record["events"]):
        record["events"].append(ev)
    crazy_diamond.write_json(state.workers, workers)
    if record["state"] == crazy_diamond.RUNNING:
        return emit({"to": "worker", "dispatch": record["dispatch"], "item": record["item"], "event": ev})
    return emit({"to": "queue", "key": pr["key"]})


def next_worker(cfg, state):
    """Marks the oldest queued PR running and prints its record; exit 1 when none is queued or no slot is free."""
    seen = (crazy_diamond.read_json(state.seen) or {}).get("prs") or {}
    workers = crazy_diamond.live_workers(crazy_diamond.read_json(state.workers, {}) or {}, seen)
    running = [k for k, r in workers.items() if r["state"] == crazy_diamond.RUNNING]
    queued = sorted((k for k, r in workers.items() if r["state"] == crazy_diamond.QUEUED), key=lambda k: workers[k]["seq"])
    if not queued:
        crazy_diamond.write_json(state.workers, workers)
        print("no PR is queued", file=sys.stderr)
        return 1
    if len(running) >= cfg.max_parallel_workers:
        crazy_diamond.write_json(state.workers, workers)
        print(f"all {cfg.max_parallel_workers} worker slots are busy; {len(queued)} queued", file=sys.stderr)
        return 1
    key = queued[0]
    workers[key].update(state=crazy_diamond.RUNNING, started_at=crazy_diamond.now_iso())
    crazy_diamond.write_json(state.workers, workers)
    return emit(dict(workers[key], key=key))


def started(state, args):
    if len(args) != 5 or args[1] != "--item" or not args[2].isdigit() or args[3] != "--dispatch" or not args[4]:
        return crazy_diamond.usage_exit(USAGE)
    workers = crazy_diamond.read_json(state.workers, {}) or {}
    record = workers.get(args[0])
    if not record or record["state"] != crazy_diamond.RUNNING:
        print(f"{args[0]} has no running worker (state.py next starts one)", file=sys.stderr)
        return 1
    record.update(item=int(args[2]), dispatch=args[4])
    crazy_diamond.write_json(state.workers, workers)
    return emit({"key": args[0], "item": record["item"], "dispatch": record["dispatch"]})


def done(state, key):
    workers = crazy_diamond.read_json(state.workers, {}) or {}
    record = workers.pop(key, None)
    if record is None:
        print(f"{key} has no worker record", file=sys.stderr)
        return 1
    crazy_diamond.write_json(state.workers, workers)
    return emit({"key": key, "item": record.get("item")})


def ack_stop(state):
    stop = crazy_diamond.read_json(state.stop)
    if not stop:
        print("no stop to acknowledge")
        return 0
    crazy_diamond.write_json(state.stop, dict(stop, reported=True))
    print(f"acknowledged: {stop.get('message')}")
    return 0


def main(argv):
    home, rest = crazy_diamond.home_arg(argv)
    if not rest:
        return crazy_diamond.usage_exit(USAGE)
    cmd, args = rest[0], rest[1:]
    if cmd == "next" and not args:
        try:
            cfg = crazy_diamond.load_config(home)
        except crazy_diamond.ConfigError as e:
            print(e, file=sys.stderr)
            return 10
        return next_worker(cfg, crazy_diamond.State(cfg.state_dir))
    state = crazy_diamond.State(crazy_diamond.resolve_state_dir(home))
    if cmd == "claim" and not args:
        return claim(state)
    if cmd == "route" and len(args) == 1:
        return route(state, args[0])
    if cmd == "started":
        return started(state, args)
    if cmd == "done" and len(args) == 1:
        return done(state, args[0])
    if cmd == "release" and not args:
        crazy_diamond.remove(state.processing)
        return 0
    if cmd == "ack-stop" and not args:
        return ack_stop(state)
    if cmd == "unreported-stop" and not args:
        stop = crazy_diamond.read_json(state.stop)
        return 0 if stop and not stop.get("reported") else 1
    if cmd == "show" and not args:
        print(json.dumps({name: crazy_diamond.read_json(getattr(state, name))
                          for name in ("seen", "workers", "pending", "processing", "stop")},
                         ensure_ascii=False, indent=2))
        return 0
    return crazy_diamond.usage_exit(USAGE)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
