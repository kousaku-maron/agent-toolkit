#!/usr/bin/env python3
"""The owner's and the agent's links between GitHub items and tickets, the owner's answers on fixing a ticket's
status, and the hook runs the owner chose. The only writer of decisions.json.

    ledger.py [--home DIR] link <item> <ticket>              the owner: this item belongs to this ticket
    ledger.py [--home DIR] none <item>                       the owner: this item has no ticket, on purpose
    ledger.py [--home DIR] unlink <item>                     drop the owner's or AI's record; URLs decide again
    ledger.py [--home DIR] ai-link <item> <ticket> <reason>  the agent: clearly the same work
    ledger.py [--home DIR] reject-ai <item>                  the owner: the AI link is wrong; never offer it again
    ledger.py [--home DIR] import <normalized.jsonl>        another bot's owner and AI links (normalized.py)
    ledger.py [--home DIR] fix <event key>                   the owner: fix this status drift; the next run writes
                                                             set_to if the status is still the one asked about
    ledger.py [--home DIR] keep <event key>                  the owner: leave the ticket's status as it is
    ledger.py [--home DIR] answer <event key> <hook> [note]  the owner: run this answer hook for this drift
    ledger.py [--home DIR] answer <run> <hook> [note]        the owner: run this after_hook hook after that run
    ledger.py [--home DIR] hook-start <run>                  the agent: starting the hook's skill; prints resume,
                                                             or done and the result when it already ended
    ledger.py [--home DIR] hook-done <run> <result JSON>     the agent: the skill ended with this result
    ledger.py [--home DIR] show

<item> is OWNER/REPO#N or a GitHub issue or PR URL. <ticket> is a ticket id or URL.
A link by the owner or the AI wins over what the precheck finds from URLs.
import adds the owner and ai links of the file and skips url links, which the precheck finds itself. Only an
owner link replaces a recorded AI link; it never adds an AI link the owner rejected. Running it again changes nothing.
answer records a hook run once: the same answer prints the same run, with the drift's subject (the link of the
case's Orca item). The precheck then tells the agent hook_due while the drift is still the one answered.
hook-start keeps the drift view of the run's hook_due event (from processing.json) as the run's view, which an
after_hook run is told, and marks processing.json as worked on from now. On a done run it prints the result.
An after_write run is told by the precheck that wrote and recorded by its first hook-start, from that event's
writes; an after_hook run after it carries those writes in place of a drift. A detect run is told by the precheck
that found its drift new and recorded by its first hook-start, with the drift and its occurrence.
<result JSON> is {"ok": bool, "summary"?, "link"?: {"item", "ticket"}, "draft"?, "error"?}; a link is recorded as
the owner's.
"""
import json
import os
import sys

import harvest
import normalized

USAGE = __doc__.split("\n\n", 1)[1]


def find(links, key):
    """The key decisions.json already uses for this item, compared without case, or key."""
    return next((k for k in links if k.lower() == key.lower()), key)


def import_links(state, decisions, path):
    try:
        snap = normalized.read(path)
    except normalized.FormatError as e:
        print(e, file=sys.stderr)
        return 2
    links, rejected = decisions["links"], decisions["rejected"]
    counts = {"imported": 0, "kept": 0, "differs": 0, "rejected": 0, "url": 0}
    now = harvest.now_iso()
    for link in snap.links:
        key = find(links, link.item)
        if link.by == "url":
            counts["url"] += 1
        elif key in links and not (link.by == "owner" and links[key].get("by") == "ai"):
            same = links[key].get("ticket") == link.ticket
            counts["kept" if same else "differs"] += 1
            if not same:
                print(f"kept {key} -> {links[key].get('ticket')} ({links[key].get('by')}); "
                      f"the file says {link.ticket} ({link.by})")
        elif link.by == "ai" and link.ticket in rejected.get(find(rejected, link.item), []):
            counts["rejected"] += 1
        else:
            links[key] = {"ticket": link.ticket, "by": link.by, "at": now}
            if link.by == "ai":
                links[key]["reason"] = link.reason or "imported"
            counts["imported"] += 1
    if counts["imported"]:
        harvest.write_json(state.decisions, decisions)
    print(json.dumps(counts))
    return 0


def answer_fix(state, decisions, answer, key):
    """Records the owner's answer to an ask event with the drift's occurrence and the status and set_to it asked about
    (from seen.json). The precheck writes on its next run only while that occurrence is there with that status and
    set_to."""
    seen = ((harvest.read_json(state.seen) or {}).get("drifts") or {}).get(key) or {}
    asked = seen.get("fix")
    if not asked or not asked.get("asked"):
        print(f"{key} is not an open {' or '.join(harvest.FIXABLE)} drift the owner was asked to fix", file=sys.stderr)
        return 2
    record = {"answer": answer, "status": asked["status"], "set_to": asked["set_to"], "occurrence": seen["occurrence"],
              "at": harvest.now_iso()}
    decisions.setdefault("fixes", {})[key] = record
    harvest.write_json(state.decisions, decisions)
    print(json.dumps(dict(record, key=key), ensure_ascii=False))
    return 0


def answer_hook(home, state, decisions, target, name, note=""):
    """Records the owner's choice of a hook: for an answer hook, on an open drift (target is its event key), with
    the drift's occurrence; for an after_hook hook, after the run (target) whose hook's `then` names it, once that
    run is done with ok."""
    try:
        cfg = harvest.load_config(home)
    except harvest.ConfigError as e:
        print(e, file=sys.stderr)
        return 10
    hook = cfg.hooks.get(name)
    if hook is None:
        print(f"{name} is not a hook in the config", file=sys.stderr)
        return 2
    if hook.when in (harvest.AFTER_WRITE, harvest.DETECT):
        print(f"{name} is a {hook.when} hook, which runs on its own; it is never answered", file=sys.stderr)
        return 2
    runs = decisions.setdefault("hooks", {})
    if hook.when == harvest.ANSWER:
        seen = ((harvest.read_json(state.seen) or {}).get("drifts") or {}).get(target)
        if target.split(":", 1)[0] not in hook.kinds:
            print(f"{name} is not offered for {target}", file=sys.stderr)
            return 2
        if not seen:
            print(f"{target} is not an open drift", file=sys.stderr)
            return 2
        rid = harvest.hook_run_id(name, target, seen["occurrence"])
        record = {"hook": name, "drift": target, "occurrence": seen["occurrence"], "subject": seen["subject"]}
    else:
        parent = runs.get(target)
        if parent is None or harvest.hook_phase(parent) != harvest.DONE or not parent["result"].get("ok"):
            print(f"{target} is not a hook run that is done with ok", file=sys.stderr)
            return 2
        then = getattr(cfg.hooks.get(parent["hook"]), "then", "")
        if then != name:
            print(f"{parent['hook']} is not followed by {name} (then: {then or 'none'})", file=sys.stderr)
            return 2
        rid = harvest.hook_run_id(name, target)
        record = dict({k: parent[k] for k in ("drift", "occurrence", "writes") if k in parent}, hook=name,
                      parent=target, subject=parent["subject"])
    if rid not in runs:
        runs[rid] = dict(record, at=harvest.now_iso(), **({"note": note} if note else {}))
        harvest.write_json(state.decisions, decisions)
    print(json.dumps(dict(runs[rid], run=rid), ensure_ascii=False))
    return 0


def parse_result(text):
    """(result, "") from hook-done's result JSON, or (None, why)."""
    try:
        result = json.loads(text)
    except ValueError as e:
        return None, f"the result is not JSON: {e}"
    if not isinstance(result, dict):
        return None, "the result must be a JSON object"
    unknown = sorted(set(result) - {"ok", "summary", "link", "draft", "error"})
    if unknown:
        return None, f"unknown result keys: {', '.join(unknown)}"
    if not isinstance(result.get("ok"), bool):
        return None, "the result needs ok: true or false"
    bad = [k for k in ("summary", "draft", "error") if k in result and not isinstance(result[k], str)]
    if bad:
        return None, f"{', '.join(bad)} must be strings"
    if "link" in result:
        link = result["link"]
        item = harvest.parse_item_ref(str(link.get("item", ""))) if isinstance(link, dict) else None
        ticket = link.get("ticket") if isinstance(link, dict) else None
        if not item or not isinstance(ticket, str) or not ticket.strip() or set(link) != {"item", "ticket"}:
            return None, "link must be {\"item\": OWNER/REPO#N or URL, \"ticket\": id or URL}"
        result["link"] = {"item": item, "ticket": harvest.ticket_ref(ticket)}
    return result, ""


def still_working(state):
    """Refreshes processing.json's mtime, so a skill that runs long does not look like an agent that died."""
    try:
        os.utime(state.processing)
    except FileNotFoundError:
        pass


def due_event(state, rid):
    """The run's hook_due event in processing.json, or {}."""
    events = (harvest.read_json(state.processing) or {}).get("events") or []
    return next((e for e in events if e.get("key") == f"hook_due:{rid}"), {})


def start_run(state, decisions, rid, run, resume):
    still_working(state)
    changed = not resume
    if changed:
        run["started_at"] = harvest.now_iso()
    view = None if "view" in run else due_event(state, rid).get("drift")
    if view is not None:
        run["view"] = view
        changed = True
    if changed:
        harvest.write_json(state.decisions, decisions)
    print(json.dumps({"run": rid, "resume": resume}))
    return 0


def report_done(state, decisions, rid, run):
    """An agent that died after hook-done gets the event again: it only updates the Orca item with the result."""
    still_working(state)
    print(json.dumps({"run": rid, "done": True, "result": run["result"]}, ensure_ascii=False))
    return 0


def finish_run(state, decisions, rid, run, text):
    result, why = parse_result(text)
    if result is None:
        print(why, file=sys.stderr)
        return 2
    now = harvest.now_iso()
    if "link" in result:
        links = decisions["links"]
        links[find(links, result["link"]["item"])] = {"ticket": result["link"]["ticket"], "by": "owner", "at": now}
    run.update(done_at=now, result=result)
    harvest.write_json(state.decisions, decisions)
    print(json.dumps(dict(run, run=rid), ensure_ascii=False))
    return 0


# What hook-start and hook-done do in each phase of a run: a step, or why they refuse (exit 1).
HOOK_STEPS = {
    "hook-start": {
        harvest.ANSWERED: lambda st, d, rid, run: start_run(st, d, rid, run, resume=False),
        harvest.STARTED: lambda st, d, rid, run: start_run(st, d, rid, run, resume=True),
        harvest.DONE: report_done,
    },
    "hook-done": {
        harvest.ANSWERED: "not started; run hook-start first",
        harvest.STARTED: finish_run,
        harvest.DONE: "already done",
    },
}


def told_run(state, rid):
    """The record of an after_write or a detect run from its hook_due event in processing.json, or None. The
    precheck tells such a run without recording it, so the agent's hook-start records it."""
    ev = due_event(state, rid)
    when = (ev.get("hook") or {}).get("when")
    if when == harvest.AFTER_WRITE:
        return {"hook": ev["hook"]["name"], "subject": ev["subject"], "writes": ev["writes"], "at": ev["written_at"]}
    if when == harvest.DETECT:
        return {"hook": ev["hook"]["name"], "subject": ev["subject"], "drift": ev["drift"]["key"],
                "occurrence": ev["occurrence"], "told_at": ev["told_at"], "at": ev["told_at"]}
    return None


def hook_step(state, decisions, cmd, rid, *rest):
    run = (decisions.get("hooks") or {}).get(rid)
    if run is None and cmd == "hook-start":
        run = told_run(state, rid)
        if run is not None:
            decisions.setdefault("hooks", {})[rid] = run
    if run is None:
        print(f"{rid} is not a hook run", file=sys.stderr)
        return 2
    step = HOOK_STEPS[cmd][harvest.hook_phase(run)]
    if isinstance(step, str):
        print(f"{rid}: {step}", file=sys.stderr)
        return 1
    return step(state, decisions, rid, run, *rest)


def main(argv):
    home, rest = harvest.home_arg(argv)
    if not rest:
        return harvest.usage_exit(USAGE)
    cmd, args = rest[0], rest[1:]
    state = harvest.State(harvest.resolve_state_dir(home))
    decisions = harvest.read_json(state.decisions) or {}
    links = decisions.setdefault("links", {})
    rejected = decisions.setdefault("rejected", {})
    if cmd == "show" and not args:
        print(json.dumps(decisions, ensure_ascii=False, indent=2))
        return 0
    if cmd == "import" and len(args) == 1:
        return import_links(state, decisions, args[0])
    if cmd in ("fix", "keep") and len(args) == 1:
        return answer_fix(state, decisions, cmd, args[0])
    if cmd == "answer" and len(args) in (2, 3):
        return answer_hook(home, state, decisions, *args)
    if (cmd, len(args)) in (("hook-start", 1), ("hook-done", 2)):
        return hook_step(state, decisions, cmd, *args)
    arity = {"link": 2, "none": 1, "unlink": 1, "ai-link": 3, "reject-ai": 1}
    if arity.get(cmd) != len(args):
        return harvest.usage_exit(USAGE)
    item = harvest.parse_item_ref(args[0])
    if not item:
        print(f"{args[0]} is not OWNER/REPO#N or a GitHub issue or PR URL", file=sys.stderr)
        return 2
    key = find(links, item)
    current = links.get(key)
    now = harvest.now_iso()

    if cmd == "link":
        links[key] = {"ticket": harvest.ticket_ref(args[1]), "by": "owner", "at": now}
    elif cmd == "none":
        links[key] = {"ticket": None, "by": "owner", "at": now}
    elif cmd == "unlink":
        if current is None:
            print(f"{key} has no recorded link", file=sys.stderr)
            return 1
        del links[key]
    elif cmd == "ai-link":
        ticket = harvest.ticket_ref(args[1])
        if current and current.get("by") == "owner":
            print(f"{key} is linked by the owner; an AI link does not replace it", file=sys.stderr)
            return 1
        if ticket in rejected.get(find(rejected, item), []):
            print(f"the owner rejected linking {key} to {ticket}", file=sys.stderr)
            return 1
        if not args[2].strip():
            print("ai-link needs a reason", file=sys.stderr)
            return 2
        links[key] = {"ticket": ticket, "by": "ai", "at": now, "reason": args[2].strip()}
    else:  # reject-ai
        if not current or current.get("by") != "ai":
            print(f"{key} has no AI link", file=sys.stderr)
            return 1
        del links[key]
        rkey = find(rejected, item)
        rejected[rkey] = sorted(set(rejected.get(rkey, [])) | {current["ticket"]})
    harvest.write_json(state.decisions, decisions)
    print(json.dumps({"item": key, "link": links.get(key)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
