#!/usr/bin/env python3
"""Finds work without running a model: new tasks on the owner's tickets, labels to give, bundles to route or
start, and PRs that landed or closed. Writes <state>/state.json and <state>/pending.json.

    precheck.py [--home DIR] [--agent ID]   detect changes and write pending.json when there is work
    precheck.py [--home DIR] --baseline     record every ticket there now, with its issues, as never to be worked

Detection reads the whole list of the owner's tickets every run, with each ticket's last_edited_time column.
Only a ticket that is new, or whose edit time differs from the one recorded, has its body read; an edit time
that equals the one recorded right after aerosmith's own append is skipped. A body is judged changed by its
fingerprint (the body without aerosmith's own sections, and the URL properties), so a status or assignee edit
starts nothing. Each issue URL of the configured repository in the body or the URL properties that is not a
task yet becomes an unlabeled task (its id is OWNER/REPO#N); a new ticket also gets one task for its body.

With jev.enabled, a new ticket's body task goes to Jev for a label; a label whose action is skip records the
task as skipped. When Jev fails or times out, that task and the rest of the run's stay unlabeled for the agent.

Exit codes: 0 wrote pending.json (or recorded the baseline); 1 nothing to do or busy; 2 usage;
10 config, 11 account, 12 schema, 13 adapter, connector, or gh, 14 no baseline yet, 15 Jev enabled with no
API key, 16 the data source has no last_edited_time property. A stop (10 and up) is printed as
`stopped (<code> <kind>): <message>` and written to <state>/stop.json.
"""
import os
import sys
import time

import jev
import aerosmith

BUSY_PROCESSING_SECONDS = 60 * 60
BUSY_PENDING_SECONDS = 15 * 60

STOP_CODES = {"config": 10, "account": 11, "schema": 12, "baseline": 14, "jev_key": 15, "edited_column": 16}
ADAPTER_CODE = 13
REQUIRED_TYPES = (("title_property", "title"), ("status_property", "status"), ("assignee_property", "person"))
PR_CLOSED_REASON = "the PR was closed without merging"


class Stop(Exception):
    def __init__(self, kind, message):
        super().__init__(message)
        self.kind = kind
        self.code = STOP_CODES.get(kind, ADAPTER_CODE)
        self.message = message


def adapter(home, cfg, op, payload=None):
    try:
        return aerosmith.run_adapter(home, cfg, op, payload)
    except aerosmith.AdapterError as e:
        raise Stop("account" if e.kind == "account" else "adapter", f"{op}: {e.message}") from None


def gh(args):
    try:
        return aerosmith.gh_json(args)
    except aerosmith.GhError as e:
        raise Stop("github", str(e)) from None


def check_account(cfg, accounts):
    where = f"CODEX_HOME={cfg.codex_home}" if cfg.codex_home else "Codex's default CODEX_HOME"
    if not accounts:
        raise Stop("account", f"Codex has no Notion link; log in to Codex with {where} and connect Notion")
    named = [a for a in accounts if str(a.get("name", "")).lower() == cfg.link_name.lower()]
    if not named:
        found = ", ".join(str(a.get("name")) for a in accounts)
        raise Stop("account", f"no Notion link named {cfg.link_name!r} in {where} (found: {found})")
    workspace = named[0].get("workspace")
    if cfg.workspace_name and workspace != cfg.workspace_name:
        raise Stop("account", f"Notion link {cfg.link_name!r} is in workspace {workspace!r}, "
                              f"not {cfg.workspace_name!r}")


def check_schema(cfg, properties):
    """The name of the data source's last_edited_time property, or raises Stop."""
    problems = []
    for key, want in REQUIRED_TYPES:
        name = getattr(cfg, key)
        got = properties.get(name)
        if got is None:
            problems.append(f"notion.{key} {name!r} is not a property of the data source "
                            f"(has: {', '.join(sorted(properties))})")
        elif got != want:
            problems.append(f"notion.{key} {name!r} is a {got} property, not {want}")
    for name in aerosmith.filter_properties(cfg):
        if name not in properties:
            problems.append(f"notion.include/exclude {name!r} is not a property of the data source")
    for name in cfg.url_properties:
        if name not in properties:
            problems.append(f"notion.url_properties {name!r} is not a property of the data source")
    if problems:
        raise Stop("schema", "; ".join(problems))
    edited = next((name for name, kind in sorted(properties.items()) if kind == "last_edited_time"), None)
    if not edited:
        raise Stop("edited_column", "the data source has no last_edited_time property; add a \"Last edited time\" "
                                    "property to it (it may stay hidden in every view), and the bot starts on its own")
    return edited


def is_assigned(cfg, ticket):
    return cfg.assignee_user_id.replace("-", "") in {a.replace("-", "") for a in ticket.assignees}


def needs_body(ledger, ticket):
    """Whether the ticket is new, or was edited since the time recorded and not only by aerosmith's own append."""
    record = ledger["tickets"].get(ticket.id)
    if record is None:
        return True
    if ticket.edited_at and ticket.edited_at == record.get("edited_at"):
        return False
    own = [w.get("at") for w in record.get("own_writes", [])]
    return not (ticket.edited_at and own and ticket.edited_at == own[-1])


def absorb(cfg, ledger, ticket, body, origin, now):
    """Records the ticket as read now; returns the ids of the tasks it gained. A ticket seen for the first time
    gets a body task and a task per issue; one seen before gains a task per issue not yet a task anywhere.
    Issues are read from the whole body, so a person's line below aerosmith's own section still counts; the
    fingerprint, which leaves those sections out, records the body as a person last left it. At the baseline,
    every task is recorded as baseline. Pure: changes only `ledger`."""
    record = ledger["tickets"].get(ticket.id)
    headings = [w["heading"] for w in (record or {}).get("own_writes", [])]
    fp = aerosmith.fingerprint(body, headings, ticket.urls)
    view = {"url": ticket.url, "title": ticket.title, "status": ticket.status, "assignees": list(ticket.assignees),
            "edited_at": ticket.edited_at}
    if record is not None:
        record.update(edited_at=ticket.edited_at)
    refs = aerosmith.issue_keys([body] + list(ticket.urls), cfg.repository)
    added = []
    state = aerosmith.BASELINE if origin == aerosmith.BASELINE else aerosmith.UNLABELED
    if record is None:
        record = ledger["tickets"][ticket.id] = dict(view, origin=origin, own_writes=[], item=None)
        aerosmith.add_task(ledger, aerosmith.body_task_id(ticket.id), ticket.id, aerosmith.BODY, ticket.url,
                           ticket.title, state, now)
        added.append(aerosmith.body_task_id(ticket.id))
    for key, url in sorted(refs.items()):
        if key not in ledger["tasks"]:
            aerosmith.add_task(ledger, key, ticket.id, aerosmith.ISSUE, url, key, state, now)
            added.append(key)
    record.update(fingerprint=fp, refs=sorted(refs))
    return added


def read_changed(home, cfg, ledger, tickets, origin, now):
    """Reads the bodies of the tickets that need it and absorbs them; returns ({ticket id: body}, new task ids)."""
    ids = [t.id for t in tickets if needs_body(ledger, t)]
    bodies = adapter(home, cfg, "bodies", {"ids": ids}).get("bodies", {}) if ids else {}
    added = []
    for t in tickets:
        if t.id in ids:
            added += absorb(cfg, ledger, t, bodies.get(t.id, ""), origin, now)
        elif t.id in ledger["tickets"]:
            ledger["tickets"][t.id]["edited_at"] = t.edited_at
    return bodies, added


def changed_tickets(cfg, ledger, now_seen, fetched):
    """Status, assignee, or membership changes of tickets with an open bundle, as `changed` entries; updates the
    ticket records so each change is told once. Pure but for `ledger`."""
    current = {t.id: (t, True) for t in now_seen}
    for entry in fetched:
        tid = aerosmith.normalize_id(entry["id"]) or entry["id"]
        current[tid] = None if entry.get("missing") else (aerosmith.Ticket.from_dict(entry),
                                                          entry.get("in_data_source", True))
    out = []
    for tid in sorted({t for _, b in aerosmith.bundles(ledger, aerosmith.OPEN_BUNDLE_STATES) for t in b["tickets"]}):
        record = ledger["tickets"][tid]
        before = {"status": record.get("status", ""), "assignees": sorted(record.get("assignees", []))}
        now = current.get(tid)
        reasons, ticket = [], None
        if now is None or not now[1]:
            if not record.get("gone"):
                reasons.append("missing" if now is None else "left the data source")
            record["gone"] = True
            ticket = now[0] if now else None
        else:
            ticket = now[0]
            record["gone"] = False
            was_assigned = cfg.assignee_user_id.replace("-", "") in {a.replace("-", "") for a in before["assignees"]}
            if was_assigned and not is_assigned(cfg, ticket):
                reasons.append("assignee removed")
            elif list(ticket.assignees) != before["assignees"]:
                reasons.append("assignees changed")
            if ticket.status != before["status"]:
                reasons.append(f"status is now {ticket.status}" if ticket.status in cfg.exclude_statuses
                               else "status changed")
            record.update(status=ticket.status, assignees=list(ticket.assignees), title=ticket.title)
        if reasons:
            out.append({"id": tid, "ticket": ticket.to_dict() if ticket else None, "before": before,
                        "bundles": [bid for bid, _ in aerosmith.bundles(ledger, aerosmith.OPEN_BUNDLE_STATES, tid)],
                        "reason": ", ".join(reasons)})
    return out


def check_issues(cfg, ledger):
    """Closes the unworked issue tasks whose issue is closed, and gathers the candidate goal PRs of those that
    have no goal yet."""
    for tid, task in sorted(ledger["tasks"].items()):
        if task["kind"] != aerosmith.ISSUE or task["state"] not in (aerosmith.UNLABELED, aerosmith.OPEN):
            continue
        needs_goal = not task.get("goal")
        fields = "state,body,comments,closedByPullRequestsReferences" if needs_goal else "state"
        view = gh(["issue", "view", task["ref"], "--json", fields])
        if view.get("state") != "OPEN":
            task.update(state=aerosmith.CLOSED, reason="the issue is closed")
        elif needs_goal:
            try:
                task["candidates"] = aerosmith.issue_candidates(ledger, cfg.repository, int(tid.rsplit("#", 1)[1]),
                                                                view)
            except aerosmith.GhError as e:
                raise Stop("github", str(e)) from None


def refresh_targets(cfg, ledger):
    """Reads again the goal PR of every goal with open tasks or a queued join_target bundle, so route sees it as it
    is now. A queued join_target bundle whose goal PR merged meanwhile opens a new PR on the branch it landed on
    instead; one whose goal PR closed stops, and its tasks open again for the owner to name another goal."""
    queued = aerosmith.bundles(ledger, (aerosmith.QUEUED,))
    numbers = sorted(({aerosmith.goal_pr(t["goal"]["key"]) for t in ledger["tasks"].values()
                       if t["state"] == aerosmith.OPEN and t.get("goal")}
                      | {aerosmith.goal_pr(b["goal"]) for _, b in queued if b["mode"] == aerosmith.JOIN_TARGET})
                     - {None})
    if not numbers:
        return
    try:
        me = aerosmith.gh_user()
        for n in numbers:
            told = ledger["targets"].get(str(n), {}).get("told_closed")
            ledger["targets"][str(n)] = dict(aerosmith.read_target(cfg.repository, n, me), told_closed=told)
    except aerosmith.GhError as e:
        raise Stop("github", str(e)) from None
    for _, b in queued:
        target = ledger["targets"].get(str(aerosmith.goal_pr(b["goal"])), {})
        if b["mode"] != aerosmith.JOIN_TARGET or target.get("state") not in ("merged", "closed"):
            continue
        if target["state"] == "merged":
            b.update(mode=aerosmith.NEW_PR, pr=None, base=target.get("landing"))
            continue
        for tid in b["tasks"]:
            if ledger["tasks"][tid]["state"] == aerosmith.BUNDLED:
                ledger["tasks"][tid].update(state=aerosmith.OPEN, bundle=None)
        b.update(state=aerosmith.BUNDLE_STOPPED, reason="the goal PR closed without merging before work started")


def bundle_event(ledger, kind, bid, b, **extra):
    lead = aerosmith.lead_ticket(b)
    return dict({"id": f"{kind}:{bid}", "kind": kind, "bundle": bid, "ticket": lead, "tickets": list(b["tickets"]),
                 "pr": (b.get("pr") or {}).get("url"), "item": ledger["tickets"][lead].get("item"),
                 "tasks": list(b["tasks"])}, **extra)


def check_prs(cfg, ledger):
    """Records the state of each open bundle's PR, and moves a bundle whose PR is open and whose worker is done
    forward when the PR merged or closed; returns the events the owner is told of: a PR closed without merging,
    and, once per PR, a PR a bundle's PR had to merge before that merged first."""
    events = []
    for bid, b in aerosmith.bundles(ledger, (aerosmith.PR_OPEN, aerosmith.RUNNING)):
        if not (b.get("pr") or {}).get("url"):
            continue
        state = aerosmith.pr_state(gh(["pr", "view", b["pr"]["url"], "--json", "state,isDraft,reviewDecision"]))
        b["pr"]["state"] = state
        if b["state"] == aerosmith.PR_OPEN and state in ("merged", "closed"):
            b["state"] = aerosmith.PR_MERGED if state == "merged" else aerosmith.PR_CLOSED
            for tid in b["tasks"]:
                task = ledger["tasks"][tid]
                if task["state"] == aerosmith.IN_PR:
                    task.update(state=aerosmith.MERGED) if state == "merged" else task.update(
                        state=aerosmith.STOPPED, reason=PR_CLOSED_REASON)
            if state == "closed":
                events.append(bundle_event(ledger, "pr_closed", bid, b))
        if state == "merged":
            continue
        for n in [n for n in b["before"] if n not in b.get("order_told", [])]:
            url = aerosmith.pr_url(cfg.repository, n)
            if aerosmith.pr_state(gh(["pr", "view", url, "--json", "state,isDraft,reviewDecision"])) == "merged":
                b["order_told"] = b.get("order_told", []) + [n]
                event = bundle_event(ledger, "order_broken", bid, b, before=url)
                events.append(dict(event, id=f"order_broken:{bid}:{n}"))
    return events


def closed_targets(ledger):
    """Once per goal PR, the goals whose PR closed without merging while tasks of theirs wait to be bundled."""
    events = []
    for n, target in sorted(ledger["targets"].items()):
        goal = aerosmith.pr_goal(n)
        tasks = sorted(t for t, task in ledger["tasks"].items()
                       if task["state"] == aerosmith.OPEN and (task.get("goal") or {}).get("key") == goal)
        if target["state"] != "closed" or target.get("told_closed") or not tasks:
            continue
        target["told_closed"] = True
        tickets = sorted({ledger["tasks"][t]["ticket"] for t in tasks})
        events.append({"id": f"target_closed:{goal}", "kind": "target_closed", "goal": goal, "pr": target["url"],
                       "ticket": tickets[0], "tickets": tickets, "item": ledger["tickets"][tickets[0]].get("item"),
                       "tasks": tasks})
    return events


def requeue_unstarted(ledger):
    """A bundle `next` marked running whose run died before `started` recorded a worker goes back to the queue."""
    for _, b in aerosmith.bundles(ledger, (aerosmith.RUNNING,)):
        if not b.get("dispatch"):
            b["state"] = aerosmith.QUEUED


def age(path):
    try:
        return time.time() - os.path.getmtime(path)
    except FileNotFoundError:
        return None


def busy(state):
    """True while a run holds processing.json or is about to claim pending.json; drops stale files."""
    processing = age(state.processing)
    if processing is not None:
        if processing < BUSY_PROCESSING_SECONDS:
            return True
        aerosmith.remove(state.processing)
    pending = age(state.pending)
    return pending is not None and pending < BUSY_PENDING_SECONDS


def label_body_tasks(home, cfg, key, ledger, added, bodies):
    """Asks Jev for the label of each new body task; from Jev's first error or timeout on, leaves the rest
    unlabeled, so one outage costs one timeout per run."""
    if not cfg.jev.enabled:
        return
    for tid in [t for t in added if ledger["tasks"][t]["kind"] == aerosmith.BODY]:
        task = ledger["tasks"][tid]
        try:
            name = jev.classify(cfg, key, task["title"], bodies.get(task["ticket"], ""))
        except jev.JevError as e:
            print(f"jev: {e}; the agent labels the body tasks left")
            return
        lab = cfg.label(name)
        task.update(label=lab.name, action=lab.action,
                    state=aerosmith.SKIPPED if lab.action == aerosmith.SKIP else aerosmith.OPEN)
        print(f"labeled: {tid} {lab.name}")


def needs(task):
    """What the agent still owes a task before it can be bundled: a label, a goal, or both."""
    out = ["label"] if task["state"] == aerosmith.UNLABELED else []
    if (task["kind"] == aerosmith.ISSUE and task["state"] in (aerosmith.UNLABELED, aerosmith.OPEN)
            and not task.get("goal") and not task.get("goal_question")):
        out.append("target")
    return out


def triage_view(ledger):
    """[{ticket, tasks}] of the tickets that have tasks needing a label or a goal. An issue task carries the
    candidate goal PRs the precheck found, and the worker's reason when it sent the task back."""
    out = {}
    for tid, task in sorted(ledger["tasks"].items()):
        owed = needs(task)
        if owed and ledger["tickets"][task["ticket"]].get("active"):
            entry = {"id": tid, "kind": task["kind"], "ref": task["ref"], "title": task["title"], "needs": owed}
            if task["kind"] == aerosmith.ISSUE:
                entry.update(candidates=task.get("candidates") or [], retarget=task.get("retarget"))
            out.setdefault(task["ticket"], []).append(entry)
    return [{"ticket": dict(ledger["tickets"][t], id=t), "tasks": tasks} for t, tasks in sorted(out.items())]


def carried(state, key, fresh, id_key):
    """Entries of the pending.json this run replaces that no run claimed, before this run's new ones."""
    old = (aerosmith.read_json(state.pending) or {}).get(key, [])
    ids = {e[id_key] for e in fresh}
    return [e for e in old if e.get(id_key) not in ids] + fresh


def baseline(home, cfg, state, ledger, wanted, now):
    ledger = ledger or aerosmith.empty_ledger()
    new = [t for t in wanted if t.id not in ledger["tickets"]]
    read_changed(home, cfg, ledger, new, aerosmith.BASELINE, now)
    aerosmith.write_json(state.ledger, ledger)
    print(f"baseline: recorded {len(new)} tickets; only tickets and issues that appear from now on are worked")
    return 0


def run(home, cfg, state, take_baseline=False, agent=None):
    """Returns 0 or 1, or raises Stop."""
    worker_launch = {}
    if not take_baseline:
        try:
            worker_launch = aerosmith.resolve_worker_launch(cfg, home, agent=agent)
        except aerosmith.ConfigError as e:
            raise Stop("config", str(e)) from None
    key = None
    if cfg.jev.enabled and not take_baseline:
        try:
            key = jev.read_key(cfg.jev.api_key_file)
        except jev.MissingKey as e:
            raise Stop("jev_key", str(e)) from None
    check_account(cfg, adapter(home, cfg, "accounts").get("accounts", []))
    edited = check_schema(cfg, adapter(home, cfg, "schema").get("properties", {}))
    ledger = aerosmith.read_ledger(state)
    if ledger is None and not take_baseline:
        raise Stop("baseline", "no baseline yet; run `precheck.py --home <bot home> --baseline` first, so the "
                               "tickets already assigned are not all picked at once")
    if busy(state):
        print("busy: a run is in progress or about to start")
        return 1
    now = aerosmith.now_iso()
    queried = [aerosmith.Ticket.from_dict(t)
               for t in adapter(home, cfg, "query", {"edited_property": edited}).get("tickets", [])]
    wanted = [t for t in queried if aerosmith.is_wanted(cfg, t)]
    if take_baseline:
        return baseline(home, cfg, state, ledger, wanted, now)
    bodies, added = read_changed(home, cfg, ledger, wanted, "new", now)
    wanted_ids = {t.id for t in wanted}
    for tid, record in ledger["tickets"].items():
        record["active"] = tid in wanted_ids
    seen = {t.id for t in queried}
    gone = sorted({t for _, b in aerosmith.bundles(ledger, aerosmith.OPEN_BUNDLE_STATES) for t in b["tickets"]}
                  - seen)
    fetched = adapter(home, cfg, "get", {"ids": gone}).get("tickets", []) if gone else []
    changed = changed_tickets(cfg, ledger, queried, fetched)
    check_issues(cfg, ledger)
    refresh_targets(cfg, ledger)
    events = check_prs(cfg, ledger) + closed_targets(ledger)
    requeue_unstarted(ledger)
    label_body_tasks(home, cfg, key, ledger, added, bodies)
    aerosmith.write_json(state.ledger, ledger)

    triage = triage_view(ledger)
    route = [p["goal"] for p in aerosmith.route_plans(cfg, ledger) if p["to"] not in aerosmith.QUIET_ROUTES]
    changed = carried(state, "changed", changed, "id")
    events = carried(state, "events", events, "id")
    running = len(aerosmith.bundles(ledger, (aerosmith.RUNNING,)))
    queued = len(aerosmith.bundles(ledger, (aerosmith.QUEUED,)))
    startable = min(queued, max(0, cfg.max_parallel_workers - running))
    if not (triage or route or changed or events or startable):
        aerosmith.remove(state.pending)
        print("nothing to do")
        return 1
    labels = [{"name": lab.name, "description": lab.description, "action": lab.action} for lab in cfg.labels]
    aerosmith.write_json(state.pending, {
        "generated_at": now, "triage": triage, "route": route, "changed": changed, "events": events,
        "workers": {"running": running, "queued": queued, "max": cfg.max_parallel_workers, "startable": startable},
        "labels": labels, **worker_launch})
    print(f"pending: {sum(len(t['tasks']) for t in triage)} tasks to triage, {len(route)} goals to route, "
          f"{len(changed)} changed, {len(events)} events, {startable} bundles to start -> {state.pending}")
    return 0


def record_stop(state, stop):
    previous = aerosmith.read_json(state.stop) or {}
    same = previous.get("code") == stop.code and previous.get("message") == stop.message
    aerosmith.write_json(state.stop, {"code": stop.code, "kind": stop.kind, "message": stop.message,
                                      "since": previous["since"] if same else aerosmith.now_iso(),
                                      "reported": bool(previous.get("reported")) if same else False})


def main(argv):
    home, rest = aerosmith.home_arg(argv)
    agent, rest = aerosmith.agent_arg(rest)
    take_baseline = rest == ["--baseline"]
    if rest and not take_baseline:
        return aerosmith.usage_exit("usage: precheck.py [--home DIR] [--baseline] [--agent ID]")
    state = aerosmith.State(os.path.join(home, aerosmith.DEFAULT_STATE_DIR))
    try:
        try:
            cfg = aerosmith.load_config(home)
        except aerosmith.ConfigError as e:
            raise Stop("config", str(e)) from None
        state = aerosmith.State(cfg.state_dir)
        code = run(home, cfg, state, take_baseline, agent=agent)
    except Stop as e:
        record_stop(state, e)
        line = f"stopped ({e.code} {e.kind}): {e.message}"
        print(line)
        print(line, file=sys.stderr)
        return e.code
    aerosmith.remove(state.stop)
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
