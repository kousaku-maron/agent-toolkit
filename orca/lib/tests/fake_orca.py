#!/usr/bin/env python3
"""A stand-in for the orca CLI, first on PATH in tests: bot list, automations list, create and edit.

State lives in the JSON file $FAKE_ORCA_STATE ({"bots": [...], "automations": [...]}), shaped as
`orca bot list --json` and `orca automations list --json` print it. Each call is appended to
$FAKE_ORCA_LOG as one JSON array of its arguments. A flag the real command does not take exits 2.
"""
import json
import os
import sys

CREATE_FLAGS = {"--bot", "--name", "--trigger", "--on", "--timezone", "--precheck", "--precheck-timeout",
                "--runs-in", "--results-to", "--prompt"}
EDIT_FLAGS = CREATE_FLAGS - {"--bot"}
SWITCHES = {"--enabled", "--disabled", "--json"}
PRESETS = {"hourly": "FREQ=HOURLY;BYMINUTE=0", "daily": "FREQ=DAILY;BYHOUR=9;BYMINUTE=0"}


def load():
    with open(os.environ["FAKE_ORCA_STATE"]) as f:
        return json.load(f)


def save(state):
    with open(os.environ["FAKE_ORCA_STATE"], "w") as f:
        json.dump(state, f, indent=1)


def fail(message, code=1):
    print(message, file=sys.stderr)
    sys.exit(code)


def parse(args, flags):
    opts, rest, i = {}, [], 0
    while i < len(args):
        a = args[i]
        if a in SWITCHES:
            opts[a] = True
        elif a in flags:
            if i + 1 >= len(args):
                fail(f"{a} needs a value", 2)
            opts.setdefault(a, []).append(args[i + 1])
            i += 1
        elif a.startswith("-"):
            fail(f"unknown flag {a}", 2)
        else:
            rest.append(a)
        i += 1
    return opts, rest


def one(opts, flag):
    values = opts.get(flag)
    if values and len(values) > 1:
        fail(f"{flag} given twice", 2)
    return values[0] if values else None


def apply(record, opts):
    if one(opts, "--name") is not None:
        record["name"] = one(opts, "--name")
    if one(opts, "--prompt") is not None:
        record["prompt"] = one(opts, "--prompt")
    if one(opts, "--trigger") is not None:
        trigger = one(opts, "--trigger")
        # Orca stores a preset as an RRULE and upper-cases an RRULE; a cron string stays as given.
        record["rrule"] = PRESETS.get(trigger, trigger.upper() if trigger.upper().startswith("FREQ=") else trigger)
    if "--on" in opts:
        record["on"] = [{"rule": r} for r in opts["--on"]]
    if one(opts, "--timezone") is not None:
        record["timezone"] = one(opts, "--timezone")
    if one(opts, "--precheck") is not None:
        record["precheck"] = {"command": one(opts, "--precheck"),
                              "timeoutSeconds": (record.get("precheck") or {}).get("timeoutSeconds", 60)}
    if one(opts, "--precheck-timeout") is not None:
        if not record.get("precheck"):
            fail("--precheck-timeout needs a precheck", 2)
        record["precheck"]["timeoutSeconds"] = int(one(opts, "--precheck-timeout"))
    if one(opts, "--runs-in") is not None:
        record["bot"]["runsIn"] = one(opts, "--runs-in")
    if one(opts, "--results-to") is not None:
        record["bot"]["resultsTo"] = one(opts, "--results-to")
    if opts.get("--enabled") and opts.get("--disabled"):
        fail("--enabled and --disabled together", 2)
    if opts.get("--enabled"):
        record["enabled"] = True
    if opts.get("--disabled"):
        record["enabled"] = False


def main(args):
    with open(os.environ["FAKE_ORCA_LOG"], "a") as f:
        f.write(json.dumps(args) + "\n")
    state = load()
    if args[:2] == ["bot", "list"]:
        out = {"bots": state["bots"], "unreachable": [], "clients": []}
    elif args[:2] == ["automations", "list"]:
        out = {"automations": state["automations"]}
    elif args[:2] == ["automations", "create"]:
        opts, rest = parse(args[2:], CREATE_FLAGS)
        if rest:
            fail(f"unexpected arguments {rest}", 2)
        bots = [b for b in state["bots"] if b["name"] == one(opts, "--bot")]
        if not bots:
            fail(f"no bot {one(opts, '--bot')}")
        if not one(opts, "--name") or not one(opts, "--prompt"):
            fail("--name and --prompt are required", 2)
        if bool(one(opts, "--trigger")) == bool(opts.get("--on")):
            fail("give --trigger or --on", 2)
        record = {"id": f"auto-{len(state['automations']) + 1}", "name": None, "prompt": None, "precheck": None,
                  "bot": {"botId": bots[0]["id"], "runsIn": "new", "resultsTo": "chat"}, "rrule": None,
                  "timezone": "UTC", "enabled": True}
        apply(record, opts)
        state["automations"].append(record)
        out = {"automation": record}
    elif args[:2] == ["automations", "edit"]:
        opts, rest = parse(args[2:], EDIT_FLAGS)
        if len(rest) != 1:
            fail("edit takes one id", 2)
        records = [r for r in state["automations"] if r["id"] == rest[0]]
        if not records:
            fail(f"no automation {rest[0]}")
        apply(records[0], opts)
        out = {"automation": records[0]}
    else:
        fail(f"fake orca does not know {args}", 2)
    save(state)
    print(json.dumps({"id": "1", "ok": True, "result": out}))


if __name__ == "__main__":
    main(sys.argv[1:])
