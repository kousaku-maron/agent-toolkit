#!/usr/bin/env python3
"""Finds tickets to work on without running a model, and writes <state>/pending.json.

    precheck.py [--home DIR]              pick new tickets, changes, and free worker slots for queued tickets
    precheck.py [--home DIR] --baseline   record every ticket there now as baseline, never to be picked

With jev.enabled, each new ticket's title and body go to Jev for one of the configured labels. A ticket
whose label's action is skip is recorded as skipped here and never reaches the agent; the others go to
pending.json with their label and action. When Jev fails or times out, that ticket and the rest of the
run go unlabeled ("label": null) and the agent picks a label.

Exit codes: 0 wrote pending.json (or recorded the baseline); 1 nothing to do or busy; 2 usage;
10 config, 11 account, 12 schema, 13 adapter or connector, 14 no baseline yet, 15 Jev enabled with no
API key. A stop (10 and up) is printed as `stopped (<code> <kind>): <message>` and written to
<state>/stop.json.
"""
import os
import sys
import time

import jev
import caporegime

BUSY_PROCESSING_SECONDS = 60 * 60
BUSY_PENDING_SECONDS = 15 * 60

STOP_CODES = {"config": 10, "account": 11, "schema": 12, "baseline": 14, "jev_key": 15}
ADAPTER_CODE = 13
REQUIRED_TYPES = (("title_property", "title"), ("status_property", "status"), ("assignee_property", "person"))


class Stop(Exception):
    def __init__(self, kind, message):
        super().__init__(message)
        self.kind = kind
        self.code = STOP_CODES.get(kind, ADAPTER_CODE)
        self.message = message


def adapter(home, cfg, op, payload=None):
    try:
        return caporegime.run_adapter(home, cfg, op, payload)
    except caporegime.AdapterError as e:
        raise Stop("account" if e.kind == "account" else "adapter", f"{op}: {e.message}") from None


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
    problems = []
    for key, want in REQUIRED_TYPES:
        name = getattr(cfg, key)
        got = properties.get(name)
        if got is None:
            problems.append(f"notion.{key} {name!r} is not a property of the data source "
                            f"(has: {', '.join(sorted(properties))})")
        elif got != want:
            problems.append(f"notion.{key} {name!r} is a {got} property, not {want}")
    for name in caporegime.filter_properties(cfg):
        if name not in properties:
            problems.append(f"notion.include/exclude {name!r} is not a property of the data source")
    if problems:
        raise Stop("schema", "; ".join(problems))


def is_assigned(cfg, ticket):
    return cfg.assignee_user_id.replace("-", "") in {a.replace("-", "") for a in ticket.assignees}


def unfinished(record):
    """An in_progress ticket that a run claimed but left with neither an item nor a worker."""
    return record.get("outcome") == caporegime.IN_PROGRESS and not record.get("item") and not record.get("worker")


def plan(cfg, processed, queried, fetched):
    """(new, changed) from the processed records, the query result, and `get` results for
    in_progress tickets the query did not return. Pure: no I/O."""
    new = [t for t in queried if caporegime.is_wanted(cfg, t) and (t.id not in processed or unfinished(processed[t.id]))]
    picked = {t.id for t in new}
    now = {t.id: (t, True) for t in queried}
    for entry in fetched:
        tid = caporegime.normalize_id(entry["id"]) or entry["id"]
        now[tid] = None if entry.get("missing") else (caporegime.Ticket.from_dict(entry), entry.get("in_data_source", True))
    changed = []
    for tid, record in sorted(processed.items()):
        if record.get("outcome") != caporegime.IN_PROGRESS or tid in picked:
            continue
        before = {"status": record.get("status", ""), "assignees": sorted(record.get("assignees", []))}
        current = now.get(tid)
        reasons = []
        ticket = None
        if current is None:
            reasons.append("missing")
        else:
            ticket, inside = current
            if not inside:
                reasons.append("left the data source")
            if not is_assigned(cfg, ticket):
                reasons.append("assignee removed")
            elif list(ticket.assignees) != before["assignees"]:
                reasons.append("assignees changed")
            if ticket.status in cfg.exclude_statuses:
                reasons.append(f"status is now {ticket.status}")
            elif ticket.status != before["status"]:
                reasons.append("status changed")
        if reasons:
            changed.append({"ticket": ticket.to_dict() if ticket else None, "id": tid, "before": before,
                            "reason": ", ".join(reasons)})
    return new, changed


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
        caporegime.remove(state.processing)
    pending = age(state.pending)
    return pending is not None and pending < BUSY_PENDING_SECONDS


def baseline(cfg, state, processed, queried):
    """Records every wanted ticket not yet in processed.json as baseline. Safe to run again."""
    added = 0
    for t in queried:
        if caporegime.is_wanted(cfg, t) and t.id not in processed:
            processed[t.id] = dict(t.to_dict(), outcome=caporegime.BASELINE, item=None, updated=caporegime.now_iso())
            added += 1
    caporegime.write_json(state.processed, processed)
    caporegime.write_json(state.baseline, {"at": caporegime.now_iso(), "added": added})
    print(f"baseline: recorded {added} tickets; only tickets that appear from now on are picked")
    return 0


def label_tickets(home, cfg, key, new):
    """[(ticket, label name or None)]. None for every ticket when Jev is off, and from Jev's first error or
    timeout on, so one outage costs one timeout per run."""
    if not cfg.jev.enabled or not new:
        return [(t, None) for t in new]
    bodies = adapter(home, cfg, "bodies", {"ids": [t.id for t in new]}).get("bodies", {})
    out, failed = [], False
    for t in new:
        label = None
        if not failed:
            try:
                label = jev.classify(cfg, key, t.title, bodies.get(t.id, ""))
            except jev.JevError as e:
                failed = True
                print(f"jev: {e}; the agent labels the {len(new) - len(out)} unlabeled tickets")
        out.append((t, label))
    return out


def record_skipped(state, skipped):
    """Records tickets whose label's action is skip, re-reading processed.json just before the write."""
    processed = caporegime.read_json(state.processed, {}) or {}
    for t, label in skipped:
        processed[t.id] = dict(t.to_dict(), outcome=caporegime.SKIPPED, label=label, action=caporegime.SKIP, item=None,
                               updated=caporegime.now_iso())
        print(f"skipped: {t.id} ({label})")
    caporegime.write_json(state.processed, processed)


def run(home, cfg, state, take_baseline=False):
    """Returns 0 or 1, or raises Stop."""
    key = None
    if cfg.jev.enabled and not take_baseline:
        try:
            key = jev.read_key(cfg.jev.api_key_file)
        except jev.MissingKey as e:
            raise Stop("jev_key", str(e)) from None
    check_account(cfg, adapter(home, cfg, "accounts").get("accounts", []))
    check_schema(cfg, adapter(home, cfg, "schema").get("properties", {}))
    processed = caporegime.read_json(state.processed, {}) or {}
    if not take_baseline and not processed and not os.path.exists(state.baseline):
        raise Stop("baseline", "no baseline yet; run `precheck.py --home <bot home> --baseline` first, so the "
                               "tickets already assigned are not all picked at once")
    if busy(state):
        print("busy: a run is in progress or about to start")
        return 1
    queried = [caporegime.Ticket.from_dict(t) for t in adapter(home, cfg, "query").get("tickets", [])]
    if take_baseline:
        return baseline(cfg, state, processed, queried)
    seen = {t.id for t in queried}
    gone = [tid for tid, r in processed.items() if r.get("outcome") == caporegime.IN_PROGRESS and tid not in seen]
    fetched = adapter(home, cfg, "get", {"ids": gone}).get("tickets", []) if gone else []
    new, changed = plan(cfg, processed, queried, fetched)
    labeled = label_tickets(home, cfg, key, new)
    skipped = [(t, label) for t, label in labeled if label and cfg.label(label).action == caporegime.SKIP]
    if skipped:
        record_skipped(state, skipped)
    new = [dict(t.to_dict(), label=label, action=cfg.label(label).action if label else None)
           for t, label in labeled if (t, label) not in skipped]
    running, queued = len(caporegime.workers(processed, caporegime.RUNNING)), len(caporegime.workers(processed, caporegime.QUEUED))
    startable = min(queued, max(0, cfg.max_parallel_workers - running))
    if not new and not changed and not startable:
        caporegime.remove(state.pending)
        print("nothing to do")
        return 1
    workers = {"running": running, "queued": queued, "max": cfg.max_parallel_workers, "startable": startable}
    labels = [{"name": lab.name, "description": lab.description, "action": lab.action} for lab in cfg.labels]
    caporegime.write_json(state.pending, {"generated_at": caporegime.now_iso(), "new": new, "changed": changed,
                                   "workers": workers, "labels": labels})
    print(f"pending: {len(new)} new, {len(changed)} changed, {startable} queued to start -> {state.pending}")
    return 0


def record_stop(state, stop):
    previous = caporegime.read_json(state.stop) or {}
    same = previous.get("code") == stop.code and previous.get("message") == stop.message
    caporegime.write_json(state.stop, {"code": stop.code, "kind": stop.kind, "message": stop.message,
                                "since": previous["since"] if same else caporegime.now_iso(),
                                "reported": bool(previous.get("reported")) if same else False})


def main(argv):
    home, rest = caporegime.home_arg(argv)
    take_baseline = rest == ["--baseline"]
    if rest and not take_baseline:
        return caporegime.usage_exit("usage: precheck.py [--home DIR] [--baseline]")
    state = caporegime.State(os.path.join(home, caporegime.DEFAULT_STATE_DIR))
    try:
        try:
            cfg = caporegime.load_config(home)
        except caporegime.ConfigError as e:
            raise Stop("config", str(e)) from None
        state = caporegime.State(cfg.state_dir)
        code = run(home, cfg, state, take_baseline)
    except Stop as e:
        record_stop(state, e)
        line = f"stopped ({e.code} {e.kind}): {e.message}"
        print(line)
        print(line, file=sys.stderr)
        return e.code
    caporegime.remove(state.stop)
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
