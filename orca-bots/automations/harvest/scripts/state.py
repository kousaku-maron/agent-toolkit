#!/usr/bin/env python3
"""The run state of harvest, for the Automation agent.

    state.py [--home DIR] claim             pending.json -> processing.json, printed
    state.py [--home DIR] release           deletes processing.json
    state.py [--home DIR] ack-stop          the owner has been told about stop.json
    state.py [--home DIR] unreported-stop   exit 0 when stop.json is not reported yet
    state.py [--home DIR] show
"""
import json
import os
import sys

import harvest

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


def ack_stop(state):
    stop = harvest.read_json(state.stop)
    if not stop:
        print("no stop to acknowledge")
        return 0
    harvest.write_json(state.stop, dict(stop, reported=True))
    print(f"acknowledged: {stop.get('message')}")
    return 0


def main(argv):
    home, rest = harvest.home_arg(argv)
    state = harvest.State(harvest.resolve_state_dir(home))
    if rest == ["claim"]:
        return claim(state)
    if rest == ["release"]:
        harvest.remove(state.processing)
        return 0
    if rest == ["ack-stop"]:
        return ack_stop(state)
    if rest == ["unreported-stop"]:
        stop = harvest.read_json(state.stop)
        return 0 if stop and not stop.get("reported") else 1
    if rest == ["show"]:
        print(json.dumps({name: harvest.read_json(getattr(state, name.replace("-", "_")))
                          for name in ("pending", "processing", "stop", "last-run")}, ensure_ascii=False, indent=2))
        return 0
    return harvest.usage_exit(USAGE)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
