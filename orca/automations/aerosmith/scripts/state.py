#!/usr/bin/env python3
"""The state of aerosmith, for the Automation agent: tickets, their tasks, and the bundles workers settle.

    state.py [--home DIR] claim                          pending.json -> processing.json, printed
    state.py [--home DIR] label <task> [<label>]         labels an unlabeled task: fix and improve open it for a
                                                         bundle, skip records it skipped. <label> only when Jev
                                                         left it unlabeled
    state.py [--home DIR] stop-task <task> <reason>      a task not to work on (a stop condition holds)
    state.py [--home DIR] reopen-task <task>             a stopped task, open again (the owner asked)
    state.py [--home DIR] target <task> <N|none> --source candidates|inferred|owner --evidence TEXT [--before N]...
                                                         the task's goal: the PR #N that caused it, or none (its
                                                         ticket); --before names a PR this one must merge before
    state.py [--home DIR] ask-target <task> [N]...       records that the owner was asked for the task's goal
    state.py [--home DIR] route                          puts every goal's open tasks in a bundle; prints where
    state.py [--home DIR] answer <goal> merge|new        the owner's answer to a route's ask (goal: pr#N, or the
                                                         ticket id): join that PR, or make a new bundle and PR
    state.py [--home DIR] next [--agent ID]              starts the oldest queued bundle if a slot is free
    state.py [--home DIR] started <bundle> --item N --dispatch D   records the worker of a bundle `next` started
    state.py [--home DIR] done <bundle> --report FILE    the worker's report: {"pr", "handled", "left", "reason",
                                                         "retarget": {task: why its goal is wrong}}
    state.py [--home DIR] stop <bundle> <reason>         stops a bundle and its tasks
    state.py [--home DIR] release                        deletes processing.json
    state.py [--home DIR] ack-stop                       the owner has been told about stop.json
    state.py [--home DIR] unreported-stop                exit 0 when stop.json is not reported yet
    state.py [--home DIR] show
"""
import json
import os
import sys

import aerosmith

USAGE = __doc__.split("\n\n", 1)[1]


def emit(data):
    print(json.dumps(data, ensure_ascii=False))
    return 0


def fail(message):
    print(message, file=sys.stderr)
    return 1


def claim(state):
    try:
        os.replace(state.pending, state.processing)
    except FileNotFoundError:
        return fail("nothing pending")
    os.utime(state.processing)
    with open(state.processing, encoding="utf-8") as f:
        sys.stdout.write(f.read())
    return 0


def task_of(ledger, raw):
    """(id, task) or raises SystemExit."""
    for key in (raw, raw.lower()):
        if key in ledger["tasks"]:
            return key, ledger["tasks"][key]
    raise SystemExit(fail(f"{raw} is not a task (state.py show lists them)"))


def bundle_of(ledger, bid, *states):
    b = ledger["bundles"].get(bid)
    if b is None:
        raise SystemExit(fail(f"{bid} is not a bundle"))
    if states and b["state"] not in states:
        raise SystemExit(fail(f"{bid} is {b['state']}, not {' or '.join(states)}"))
    return b


def label(home, state, ledger, args):
    if len(args) not in (1, 2):
        return aerosmith.usage_exit(USAGE)
    cfg = aerosmith.load_config(home)
    tid, task = task_of(ledger, args[0])
    given = args[1] if len(args) == 2 else None
    if task["state"] != aerosmith.UNLABELED:
        return fail(f"{tid} is {task['state']}" + (f" and labeled {task['label']}" if task.get("label") else "")
                    + "; only an unlabeled task takes a label")
    lab = cfg.label(given) if given else None
    if lab is None:
        names = ", ".join(lab.name for lab in cfg.labels)
        return fail(f"{tid}: pick one of the labels: {names}" if not given else f"{given} is not a label ({names})")
    task.update(label=lab.name, action=lab.action,
                state=aerosmith.SKIPPED if lab.action == aerosmith.SKIP else aerosmith.OPEN)
    aerosmith.write_json(state.ledger, ledger)
    return emit({"id": tid, "label": lab.name, "action": lab.action, "state": task["state"]})


def stop_task(state, ledger, args):
    if len(args) != 2:
        return aerosmith.usage_exit(USAGE)
    tid, task = task_of(ledger, args[0])
    if task["state"] not in (aerosmith.UNLABELED, aerosmith.OPEN):
        return fail(f"{tid} is {task['state']}; stop its bundle instead (state.py stop <bundle> <reason>)")
    task.update(state=aerosmith.STOPPED, reason=args[1])
    aerosmith.write_json(state.ledger, ledger)
    return emit({"id": tid, "state": task["state"]})


def reopen_task(state, ledger, args):
    if len(args) != 1:
        return aerosmith.usage_exit(USAGE)
    tid, task = task_of(ledger, args[0])
    if task["state"] != aerosmith.STOPPED:
        return fail(f"{tid} is {task['state']}; only a stopped task opens again")
    task.update(state=aerosmith.OPEN if task.get("label") else aerosmith.UNLABELED, bundle=None, reason=None)
    aerosmith.write_json(state.ledger, ledger)
    return emit({"id": tid, "state": task["state"]})


def goal_arg(raw):
    """A goal from the command line: pr#N, or a ticket id (which is the ticket's goal)."""
    if aerosmith.goal_pr(raw.lower()) is not None:
        return raw.lower()
    return aerosmith.normalize_id(raw)


def target(home, state, ledger, args):
    if len(args) < 6 or args[2] != "--source" or args[4] != "--evidence":
        return aerosmith.usage_exit(USAGE)
    rest, before = args[6:], []
    while rest:
        if len(rest) < 2 or rest[0] != "--before" or not rest[1].lstrip("#").isdigit():
            return aerosmith.usage_exit(USAGE)
        before.append(int(rest[1].lstrip("#")))
        rest = rest[2:]
    tid, task = task_of(ledger, args[0])
    source, evidence = args[3], args[5].strip()
    if task["kind"] != aerosmith.ISSUE or task["state"] not in (aerosmith.UNLABELED, aerosmith.OPEN):
        return fail(f"{tid} is a {task['kind']} task that is {task['state']}; only an issue task not yet in a bundle "
                    "takes a goal")
    if source not in (aerosmith.CANDIDATES, aerosmith.INFERRED, aerosmith.OWNER_SOURCE):
        return fail(f"--source must be candidates, inferred, or owner, not {source}")
    if task.get("retarget") and source != aerosmith.OWNER_SOURCE:
        return fail(f"{tid}: a worker found its goal wrong ({task['retarget']}); ask the owner (ask-target), "
                    "and record the answer with --source owner")
    if not evidence:
        return fail("--evidence must say why")
    cfg = aerosmith.load_config(home)
    if args[1].lower() == "none":
        key = task["ticket"]
    elif args[1].lstrip("#").isdigit():
        number = int(args[1].lstrip("#"))
        own = next((b for b in ledger["bundles"].values()
                    if aerosmith.pr_number((b.get("pr") or {}).get("url")) == number), None)
        key = own["goal"] if own else aerosmith.pr_goal(number)
        if own is None:
            try:
                told = ledger["targets"].get(str(number), {}).get("told_closed")
                ledger["targets"][str(number)] = dict(
                    aerosmith.read_target(cfg.repository, number, aerosmith.gh_user()), told_closed=told)
            except aerosmith.GhError as e:
                return fail(f"cannot read #{number}: {e}")
    else:
        return aerosmith.usage_exit(USAGE)
    try:
        not_prs = [n for n in before if not aerosmith.is_pr(ledger, cfg.repository, n)]
    except aerosmith.GhError as e:
        return fail(f"cannot read --before: {e}")
    if not_prs:
        return fail(f"--before must name PRs; not a PR: {', '.join(f'#{n}' for n in not_prs)}")
    task.update(goal={"key": key, "source": source, "evidence": evidence, "at": aerosmith.now_iso()},
                before=before, goal_question=None, retarget=None)
    aerosmith.write_json(state.ledger, ledger)
    return emit({"id": tid, "goal": task["goal"], "before": before,
                 "target": ledger["targets"].get(str(aerosmith.goal_pr(key)))})


def ask_target(state, ledger, args):
    if not args or not all(a.lstrip("#").isdigit() for a in args[1:]):
        return aerosmith.usage_exit(USAGE)
    tid, task = task_of(ledger, args[0])
    if task["kind"] != aerosmith.ISSUE or task.get("goal") or task["state"] not in (aerosmith.UNLABELED,
                                                                                      aerosmith.OPEN):
        return fail(f"{tid} has a goal or is {task['state']}; nothing to ask")
    task["goal_question"] = {"candidates": [int(a.lstrip("#")) for a in args[1:]], "asked_at": aerosmith.now_iso()}
    aerosmith.write_json(state.ledger, ledger)
    return emit({"id": tid, "goal_question": task["goal_question"]})


def route(home, state, ledger):
    """Puts each goal's open tasks where route_plan says; prints one entry per goal with open tasks, then one per
    ticket whose open tasks wait for a goal. A worker entry carries the running worker's dispatch, to hand it the
    tasks; an ask entry records the question."""
    cfg = aerosmith.load_config(home)
    now = aerosmith.now_iso()
    out = []
    for plan in aerosmith.route_plans(cfg, ledger):
        to = plan["to"]
        if to == aerosmith.AWAITING_TARGET:
            out.append(plan)
            continue
        goal = plan["goal"]
        if to == aerosmith.NEW:
            pr = ({"url": plan["pr"], "state": plan["pr_state"]} if plan["mode"] == aerosmith.JOIN_TARGET
                  else None)
            plan["bundle"] = aerosmith.new_bundle(ledger, goal, plan["tasks"], now, plan["mode"], plan["base"], pr)
        elif to in (aerosmith.QUEUE, aerosmith.WORKER):
            aerosmith.join_bundle(ledger, plan["bundle"], plan["tasks"])
        elif to == aerosmith.REOPEN:
            b = ledger["bundles"][plan["bundle"]]
            b.update(state=aerosmith.QUEUED, run=b["run"] + 1, dispatch=None, queued_at=now)
            aerosmith.join_bundle(ledger, plan["bundle"], plan["tasks"])
        elif to == aerosmith.ASK_OWNER:
            ledger["questions"][goal] = {"bundle": plan.get("bundle"), "pr": plan.get("pr"),
                                         "pr_state": plan["pr_state"], "own": plan["own"], "tasks": plan["tasks"],
                                         "asked_at": now, "answer": None}
        if to not in aerosmith.QUIET_ROUTES and to != aerosmith.ASK_OWNER:
            ledger["questions"].pop(goal, None)
        if to == aerosmith.WORKER:
            plan["dispatch"] = ledger["bundles"][plan["bundle"]]["dispatch"]
        b = ledger["bundles"].get(plan.get("bundle") or "")
        tickets = b["tickets"] if b else sorted({ledger["tasks"][t]["ticket"] for t in plan["tasks"]})
        plan.update(ticket=tickets[0], tickets=tickets, item=ledger["tickets"][tickets[0]].get("item"))
        out.append(plan)
    aerosmith.write_json(state.ledger, ledger)
    return emit({"routes": out})


def answer(state, ledger, args):
    if len(args) != 2 or args[1] not in (aerosmith.MERGE, aerosmith.SEPARATE):
        return aerosmith.usage_exit(USAGE)
    goal = goal_arg(args[0])
    q = aerosmith.merge_question(ledger, goal) if goal else None
    if q is None:
        return fail(f"{args[0]} has no open question; its PR may have merged or closed, and route goes on without one")
    q.update(answer=args[1], answered_at=aerosmith.now_iso())
    aerosmith.write_json(state.ledger, ledger)
    return emit({"goal": goal, "bundle": q["bundle"], "pr": q["pr"], "answer": args[1]})


def bundle_view(ledger, bid):
    b = ledger["bundles"][bid]
    lead = aerosmith.lead_ticket(b)
    ticket = ledger["tickets"][lead]
    tasks = [dict({k: ledger["tasks"][t][k] for k in ("ticket", "kind", "ref", "title", "label", "action", "goal",
                                                      "before")}, id=t)
             for t in b["tasks"] if ledger["tasks"][t]["state"] == aerosmith.BUNDLED]
    return {"bundle": bid, "goal": b["goal"], "mode": b["mode"], "base": b["base"], "before": b["before"],
            "target": ledger["targets"].get(str(aerosmith.goal_pr(b["goal"]))),
            "ticket": lead, "url": ticket.get("url", ""), "title": ticket.get("title", ""), "item": ticket.get("item"),
            "tickets": {t: {"url": ledger["tickets"][t].get("url", ""), "item": ledger["tickets"][t].get("item")}
                        for t in b["tickets"]},
            "run": b["run"], "pr": b["pr"], "tasks": tasks}


def next_bundle(home, state, agent=None):
    """Marks the oldest queued bundle running and prints it; exit 1 when none is queued or no slot is free."""
    cfg = aerosmith.load_config(home)
    worker_launch = aerosmith.resolve_worker_launch(cfg, home, agent=agent)
    ledger = aerosmith.read_ledger(state)  # after the resolve: agy takes seconds, and others write meanwhile
    limit = cfg.max_parallel_workers
    running, queued = (aerosmith.bundles(ledger, (aerosmith.RUNNING,)),
                       aerosmith.bundles(ledger, (aerosmith.QUEUED,)))
    if not queued:
        return fail("no bundle is queued")
    if len(running) >= limit:
        return fail(f"all {limit} worker slots are busy; {len(queued)} queued")
    bid, b = queued[0]
    b.update(state=aerosmith.RUNNING, dispatch=None, started_at=aerosmith.now_iso())
    aerosmith.write_json(state.ledger, ledger)
    return emit(dict(bundle_view(ledger, bid), **worker_launch))


def next_cmd(home, state, args):
    agent, args = aerosmith.agent_arg(args)
    if args:
        return aerosmith.usage_exit(USAGE)
    return next_bundle(home, state, agent=agent)


def started(state, ledger, args):
    if len(args) != 5 or args[1] != "--item" or not args[2].isdigit() or args[3] != "--dispatch" or not args[4]:
        return aerosmith.usage_exit(USAGE)
    b = bundle_of(ledger, args[0], aerosmith.RUNNING)
    b["dispatch"] = args[4]
    ledger["tickets"][aerosmith.lead_ticket(b)]["item"] = int(args[2])
    aerosmith.write_json(state.ledger, ledger)
    return emit({"bundle": args[0], "item": int(args[2]), "dispatch": args[4]})


def read_report(path):
    try:
        with open(path, encoding="utf-8") as f:
            report = json.load(f)
    except (OSError, ValueError) as e:
        raise SystemExit(fail(f"cannot read the report {path}: {e}")) from None
    if not isinstance(report, dict):
        raise SystemExit(fail("the report must be a JSON object"))
    return report


def done(state, ledger, args):
    """With a PR (the report's, or the one an earlier run of the bundle opened): the handled tasks are in it, and
    every other task of the run is open again for a later bundle, but one left out MAX_ATTEMPTS times, which
    stops. Without one: the bundle stopped, and its tasks with it, but those the report lists as left. A task in
    the report's retarget opens again with no goal, for the owner to name one."""
    if len(args) != 3 or args[1] != "--report":
        return aerosmith.usage_exit(USAGE)
    bid = args[0]
    b = bundle_of(ledger, bid, aerosmith.RUNNING)
    report = read_report(args[2])
    handled, left = set(report.get("handled") or []), set(report.get("left") or [])
    retarget = report.get("retarget") or {}
    if not isinstance(retarget, dict):
        return fail("the report's retarget must map a task id to why its goal is wrong")
    pr = report.get("pr") or (b.get("pr") or {}).get("url")
    reason = report.get("reason") or "the worker opened no PR"
    kept = []
    for tid in b["tasks"]:
        task = ledger["tasks"][tid]
        if task["state"] not in (aerosmith.BUNDLED, aerosmith.IN_PR):
            continue
        if tid in retarget and task["state"] == aerosmith.BUNDLED and task["kind"] == aerosmith.ISSUE:
            task.update(state=aerosmith.OPEN, bundle=None, goal=None, retarget=str(retarget[tid]) or "goal is wrong")
        elif pr and (tid in handled or task["state"] == aerosmith.IN_PR):
            task["state"] = aerosmith.IN_PR
            kept.append(tid)
        elif tid in left or (pr and task.get("attempts", 0) < aerosmith.MAX_ATTEMPTS):
            task.update(state=aerosmith.OPEN, bundle=None)
        else:
            task.update(state=aerosmith.STOPPED, reason=reason if not pr else
                        f"the worker left it out of the PR {task.get('attempts', 0)} times")
            kept.append(tid)
    b["tasks"] = kept
    if pr:
        b.update(state=aerosmith.PR_OPEN, pr=dict(b.get("pr") or {}, url=pr, state=(b.get("pr") or {}).get("state")),
                 dispatch=None)
    else:
        b.update(state=aerosmith.BUNDLE_STOPPED, reason=reason, dispatch=None)
    aerosmith.write_json(state.ledger, ledger)
    return emit({"bundle": bid, "state": b["state"], "item": ledger["tickets"][aerosmith.lead_ticket(b)].get("item"),
                 "items": {t: ledger["tickets"][t].get("item") for t in b["tickets"]},
                 "tasks": {t: ledger["tasks"][t]["state"] for t in sorted(handled | left | set(kept) | set(retarget))
                           if t in ledger["tasks"]}})


def stop(state, ledger, args):
    if len(args) != 2:
        return aerosmith.usage_exit(USAGE)
    b = bundle_of(ledger, args[0], *aerosmith.OPEN_BUNDLE_STATES)
    for tid in b["tasks"]:
        if ledger["tasks"][tid]["state"] in (aerosmith.BUNDLED, aerosmith.IN_PR):
            ledger["tasks"][tid].update(state=aerosmith.STOPPED, reason=args[1])
    b.update(state=aerosmith.BUNDLE_STOPPED, reason=args[1], dispatch=None)
    aerosmith.write_json(state.ledger, ledger)
    return emit({"bundle": args[0], "state": b["state"]})


def ack_stop(state):
    stop_file = aerosmith.read_json(state.stop)
    if not stop_file:
        print("no stop to acknowledge")
        return 0
    aerosmith.write_json(state.stop, dict(stop_file, reported=True))
    print(f"acknowledged: {stop_file.get('message')}")
    return 0


def main(argv):
    home, rest = aerosmith.home_arg(argv)
    if not rest:
        return aerosmith.usage_exit(USAGE)
    state = aerosmith.State(aerosmith.resolve_state_dir(home))
    cmd, args = rest[0], rest[1:]
    if cmd == "claim" and not args:
        return claim(state)
    if cmd == "release" and not args:
        aerosmith.remove(state.processing)
        return 0
    if cmd == "ack-stop" and not args:
        return ack_stop(state)
    if cmd == "unreported-stop" and not args:
        stop_file = aerosmith.read_json(state.stop)
        return 0 if stop_file and not stop_file.get("reported") else 1
    if cmd == "show" and not args:
        print(json.dumps({name: aerosmith.read_json(getattr(state, name))
                          for name in ("ledger", "pending", "processing", "stop")}, ensure_ascii=False, indent=2))
        return 0
    commands = {"label": lambda: label(home, state, ledger, args),
                "route": lambda: route(home, state, ledger) if not args else aerosmith.usage_exit(USAGE),
                "next": lambda: next_cmd(home, state, args),
                "answer": lambda: answer(state, ledger, args),
                "target": lambda: target(home, state, ledger, args),
                "ask-target": lambda: ask_target(state, ledger, args),
                "stop-task": lambda: stop_task(state, ledger, args),
                "reopen-task": lambda: reopen_task(state, ledger, args),
                "started": lambda: started(state, ledger, args),
                "done": lambda: done(state, ledger, args),
                "stop": lambda: stop(state, ledger, args)}
    if cmd not in commands:
        return aerosmith.usage_exit(USAGE)
    ledger = aerosmith.read_ledger(state)
    if ledger is None:
        return fail("no state.json yet; record the baseline first (precheck.py --baseline)")
    try:
        return commands[cmd]()
    except aerosmith.ConfigError as e:
        print(e, file=sys.stderr)
        return 10

if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
