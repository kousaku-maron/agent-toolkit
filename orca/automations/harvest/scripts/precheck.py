#!/usr/bin/env python3
"""Maps tracker tickets to GitHub issues and PRs, finds drift, and writes <state>/pending.json. No model.

    precheck.py [--home DIR] [--dry-run [--config FILE] | --shadow]

A live run also fixes status drift: it writes status_map[<ticket state>].set_to to the ticket when fix_status
says auto for the drift's cause, or when the owner answered fix (ledger.py fix). Each drift is written at most once.
It tells the agent once about each hook run the owner answered (ledger.py answer): hook_due to run its skill, or
hook_outdated when the drift went away first. A run that writes also tells hook_due once for each after_write hook,
with the writes of that run whose kinds it names. A new drift of a detect hook's kinds is told as hook_due for that
hook in place of the drift; the drift is told once more only if the hook ended ok and the drift is still there.
With tracker.append_links, a live run writes each owner link whose URL a listed ticket lacks into that ticket's
body, once (append_plan).
The first run after a hook run is done reads again the bodies of the tickets in its drift or writes (hook_rechecks),
and the first run after an append the bodies of the tickets it appended to.
--dry-run computes everything, prints one line per drift, per event, per answered hook run, and per write it would
make, and writes nothing. --config FILE dry-runs another config (such as the production one) in this home.
--shadow runs beside another bot: it keeps its own state, writes <state>/snapshot.jsonl (normalized.py),
never writes pending.json or stop.json, and never exits 0. A shadow and a live run refuse each other's state.
The first run records every drift there is as already reported and wakes nobody.

Exit codes: 0 wrote pending.json (with --dry-run: there are events); 1 nothing to do, busy, baseline
recorded, or a shadow run; 2 usage; 10 config or a repository; 11 gh auth; 12 gh or GitHub; 13 tracker account;
14 tracker schema; 15 adapter; 16 anything else, such as a corrupt state file. A stop (10 and up) is printed as `stopped (<code> <kind>): <message>`
and written to <state>/stop.json.
"""
import dataclasses
import datetime
import fcntl
import json
import os
import re
import sys
import time
import traceback
import uuid

import harvest
import model
import normalized

BUSY_PROCESSING_SECONDS = 60 * 60
BUSY_PENDING_SECONDS = 15 * 60
LIVE, DRY_RUN, SHADOW = "live", "dry-run", "shadow"  # run modes
STOP_CODES = {"config": 10, "auth": 11, "api": 12, "account": 13, "schema": 14, "adapter": 15, "internal": 16}
PAGE = 100         # search results per call, newest first
SEARCH_CAP = 1000  # GitHub returns no more results than this for one search
NOTION_LIST_SECONDS = 120  # for reading the scope view; the rest of the Automation's 300 s is GitHub and the run
UNREAD_SCOPE_KINDS = ("ticket_missing", "merged_without_ticket")  # an unread ticket could make these false
BATCH = 50         # aliases per by-number or parent query
PARENT_DEPTH = 3   # PRs stacked deeper than this are unknown
BODY_CHARS = 4000  # body copied into an event the agent judges (ai_try)
AI_KINDS = ("ticket_missing", "merged_without_ticket")

ISSUE_FIELDS = """__typename number url title state stateReason closedAt body author { login }
      repository { nameWithOwner }
      closedByPullRequestsReferences(first: 10, includeClosedPrs: true) {
        nodes { number state repository { nameWithOwner } } }"""
PR_FIELDS = """__typename number url title state isDraft baseRefName headRefName headRefOid mergedAt closedAt body
      author { login } repository { nameWithOwner }
      closingIssuesReferences(first: 10) { nodes { number repository { nameWithOwner } } }"""
ITEM_FIELDS = f"... on Issue {{ {ISSUE_FIELDS} }}\n      ... on PullRequest {{ {PR_FIELDS} }}"


def stamp():
    """Now to the millisecond, so a version history read from it holds every edit after it."""
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="milliseconds")


class Stop(Exception):
    def __init__(self, kind, message, adapter_kind=""):
        super().__init__(message)
        self.kind = kind
        self.code = STOP_CODES[kind]
        self.message = message
        self.adapter_kind = adapter_kind  # the error kind the tracker adapter gave, when it failed


class Reader:
    """GitHub and tracker reads for one run, with their counts."""

    def __init__(self, home, cfg):
        self.home, self.cfg = home, cfg
        self.github_calls = self.github_points = self.tracker_calls = 0
        self.notes = []  # what the owner should know about this run: printed, and kept in last-run.json
        self.id_pattern = None  # the tracker's ticket URL regex, from `schema`

    def note(self, text):
        print(f"note: {text}")
        self.notes.append(text)

    def graphql(self, query, variables=None, repo_aliases=None, missing_ok=False):
        self.github_calls += 1
        try:
            data = harvest.graphql(query, variables, repo_aliases, missing_ok)
        except harvest.GhError as e:
            raise Stop(e.kind, e.message) from None
        self.github_points += (data.get("rateLimit") or {}).get("cost") or 0
        return data

    def adapter(self, op, payload=None):
        self.tracker_calls += 1
        try:
            return harvest.run_adapter(self.home, self.cfg, op, payload)
        except harvest.AdapterError as e:
            kind = e.kind if e.kind in ("account", "schema") else "adapter"
            raise Stop(kind, f"{op}: {e.message}", e.kind) from None

    def ticket_ids(self, body):
        return [harvest.normalize_ticket_id(m.group("id")) for m in self.id_pattern.finditer(body or "")]

    def item(self, node, in_scope):
        return model.parse_item(node, self.ticket_ids(node.get("body")), in_scope)


# ---------------------------------------------------------------- tracker checks

def check_account(cfg, accounts):
    where = f"CODEX_HOME={cfg.codex_home}" if cfg.codex_home else "the tracker adapter"
    if not accounts:
        raise Stop("account", f"no tracker account in {where}; connect Notion to Codex")
    if not cfg.link_name:
        return
    named = [a for a in accounts if str(a.get("name", "")).lower() == cfg.link_name.lower()]
    if not named:
        found = ", ".join(str(a.get("name")) for a in accounts)
        raise Stop("account", f"no account named {cfg.link_name!r} in {where} (found: {found})")
    workspace = named[0].get("workspace")
    if cfg.workspace_name and workspace != cfg.workspace_name:
        raise Stop("account", f"account {cfg.link_name!r} is in workspace {workspace!r}, not {cfg.workspace_name!r}")


NO_EDITED_PROPERTY = ("the data source has no last edited time property; add one (type: Last edited time, it can "
                      "stay hidden in the view). harvest reads a ticket's body only when that time changes, and does "
                      "nothing until the property is there")


def check_schema(cfg, schema):
    """Raises Stop("schema") unless every configured property and status exists and the data source has a
    last_edited_time property; returns the URL regex."""
    props = schema.get("properties") or {}
    if "last_edited_time" not in props.values():
        raise Stop("schema", NO_EDITED_PROPERTY)
    problems = []
    wanted = [("title_property", cfg.title_property, "title"), ("status_property", cfg.status_property, "status")]
    wanted += [("url_properties", name, "url") for name in cfg.url_properties]
    for key, name, want in wanted:
        got = props.get(name)
        if got is None:
            problems.append(f"tracker.{key} {name!r} is not a property (has: {', '.join(sorted(props))})")
        elif got != want:
            problems.append(f"tracker.{key} {name!r} is a {got} property, not {want}")
    options = schema.get("status_options") or []
    if options:
        named = [("status_map", s) for rule in cfg.status_map.values() for s in rule.allowed]
        named += [("untracked_statuses", s) for s in cfg.untracked_statuses]
        named += [(f"ignored_setters.{i.label}.statuses", s) for i in cfg.ignored_setters for s in i.statuses]
        problems += [f"{where}: {s!r} is not a status of the data source" for where, s in named if s not in options]
    if problems:
        raise Stop("schema", "; ".join(problems))
    try:
        return re.compile(schema.get("url_pattern") or r"(?!)")
    except re.error as e:
        raise Stop("adapter", f"schema: url_pattern is not a regex: {e}") from None


def ticket_from(entry, listed):
    return model.Ticket(id=harvest.normalize_ticket_id(entry["id"]), url=entry.get("url", ""),
                        title=entry.get("title", ""), status=entry.get("status", ""),
                        urls=tuple(entry.get("urls") or ()), updated_at=entry.get("updated_at", ""), listed=listed,
                        in_data_source=entry.get("in_data_source", True), missing=bool(entry.get("missing")))


# ---------------------------------------------------------------- GitHub reads

def split_repo(repo):
    return repo.split("/", 1)


def repo_ref(repo):
    owner, name = split_repo(repo)
    return f'repository(owner: {json.dumps(owner)}, name: {json.dumps(name)})'


def searches(cfg, today):
    """{alias: search string} for the in-scope issues and PRs of every repository."""
    out = {}
    for i, r in enumerate(cfg.repositories):
        since = (datetime.date.fromisoformat(today) - datetime.timedelta(days=r.window_days)).isoformat()
        for kind, quals in (("issue", r.issues), ("pr", r.prs)):
            if not quals:
                continue
            base = f"repo:{r.name} is:{kind} {quals} archived:false sort:updated-desc"
            out[f"s{i}{kind}open"] = f"{base} is:open"
            out[f"s{i}{kind}closed"] = f"{base} is:closed closed:>={since}"
    return out


def search_query(qs, after, checks):
    """(query, variables) running each search in `qs` from its cursor in `after`, or from the first page."""
    params = [f"${a}: String!" for a in qs] + [f"${a}_after: String!" for a in qs if after.get(a)]
    found = "".join(f"\n  {a}: search(query: ${a}, type: ISSUE, first: {PAGE}"
                    f"{f', after: ${a}_after' if after.get(a) else ''}) "
                    f"{{ issueCount pageInfo {{ hasNextPage endCursor }} nodes {{ {ITEM_FIELDS} }} }}" for a in qs)
    variables = dict(qs, **{f"{a}_after": after[a] for a in qs if after.get(a)})
    head = "query(" + ", ".join(params) + ")" if params else "query"
    return f"{head} {{\n  rateLimit {{ cost }}{checks}{found}\n}}", variables


def read_scope(reader, cfg, today):
    """({key: Item}, {key: body}) of every issue and PR the configured searches return, page by page."""
    aliases = {f"r{i}": r.name for i, r in enumerate(cfg.repositories)}
    checks = "".join(f"\n  {a}: {repo_ref(r)} {{ nameWithOwner }}" for a, r in aliases.items())
    pending, after = searches(cfg, today), {}
    items, bodies = {}, {}
    while checks or pending:  # the first call also checks that each repository exists
        query, variables = search_query(pending, after, checks)
        data = reader.graphql(query, variables, repo_aliases=aliases if checks else None)
        checks, more = "", {}
        for alias, q in pending.items():
            result = data.get(alias) or {}
            if not after.get(alias) and (result.get("issueCount") or 0) > SEARCH_CAP:
                reader.note(f"{q!r} has {result['issueCount']} results; GitHub returns the {SEARCH_CAP} most recently "
                            "updated, so older ones were not read")
            for node in result.get("nodes") or []:
                if not node or "number" not in node or excluded(cfg, node):
                    continue
                it = reader.item(node, in_scope=True)
                items[it.key], bodies[it.key] = it, node.get("body") or ""
            page = result.get("pageInfo") or {}
            if page.get("hasNextPage"):
                if not page.get("endCursor"):
                    raise Stop("api", f"GitHub says {q!r} has more results but gives no endCursor to read them")
                more[alias], after[alias] = q, page["endCursor"]
        pending = more
    return items, bodies


def excluded(cfg, node):
    repo = cfg.repo(node["repository"]["nameWithOwner"])
    return node.get("__typename") == "PullRequest" and int(node["number"]) in repo.exclude_prs


def read_numbers(reader, cfg, keys):
    """{key: Item} for issue or PR keys, read by number; keys that do not exist are left out."""
    out = {}
    keys = sorted(keys)
    for start in range(0, len(keys), BATCH):
        chunk = keys[start:start + BATCH]
        fields = "".join(
            f"\n  n{j}: {repo_ref(k.rsplit('#', 1)[0])} {{ issueOrPullRequest(number: {k.rsplit('#', 1)[1]}) "
            f"{{ {ITEM_FIELDS} }} }}" for j, k in enumerate(chunk))
        data = reader.graphql(f"query {{\n  rateLimit {{ cost }}{fields}\n}}", missing_ok=True)
        for j in range(len(chunk)):
            node = ((data.get(f"n{j}") or {}).get("issueOrPullRequest"))
            if node and not excluded(cfg, node):
                it = reader.item(node, in_scope=False)
                out[it.key] = it
    return out


def read_parents(reader, cfg, items):
    """{(repo lowercased, head branch): [PR]} for every PR a merged PR went into, PARENT_DEPTH deep."""
    parents = {}
    for it in items.values():
        if it.is_pr:
            parents.setdefault((it.repo.lower(), it.head), []).append(it)
    if not cfg.follow_parent_pr:
        return parents
    asked, frontier = set(), [it for it in items.values() if it.is_pr]
    for _ in range(PARENT_DEPTH):
        need = sorted({(p.repo, p.base) for p in frontier if p.state == "MERGED"
                       and not model.is_landed_base(cfg, p.base) and (p.repo.lower(), p.base) not in parents
                       and (p.repo.lower(), p.base) not in asked})
        if not need:
            break
        asked.update((r.lower(), b) for r, b in need)
        frontier = []
        for start in range(0, len(need), BATCH):
            chunk = need[start:start + BATCH]
            fields = "".join(
                f"\n  p{j}: {repo_ref(repo)} {{ pullRequests(headRefName: {json.dumps(base)}, first: 5, "
                f"states: [OPEN, CLOSED, MERGED], orderBy: {{field: UPDATED_AT, direction: DESC}}) "
                f"{{ nodes {{ {PR_FIELDS} }} }} }}" for j, (repo, base) in enumerate(chunk))
            data = reader.graphql(f"query {{\n  rateLimit {{ cost }}{fields}\n}}", missing_ok=True)
            for j in range(len(chunk)):
                for node in ((data.get(f"p{j}") or {}).get("pullRequests") or {}).get("nodes") or []:
                    pr = reader.item(node, in_scope=False)
                    parents.setdefault((pr.repo.lower(), pr.head), []).append(pr)
                    frontier.append(pr)
    return parents


# ---------------------------------------------------------------- one run

def age(path):
    try:
        return time.time() - os.path.getmtime(path)
    except FileNotFoundError:
        return None


def busy(state):
    """(busy, events): busy while a run holds processing.json or is about to claim pending.json. A stale
    processing.json is dropped and its events returned, to be reported again."""
    processing = age(state.processing)
    if processing is not None:
        if processing < BUSY_PROCESSING_SECONDS:
            return True, []
        events = (harvest.read_json(state.processing) or {}).get("events", [])
        harvest.remove(state.processing)
        return False, events
    pending = age(state.pending)
    return pending is not None and pending < BUSY_PENDING_SECONDS, []


def known_keys(cfg, decisions, observed, items, tickets):
    """Item keys to read besides the search: items linked to a ticket or named in a listed ticket, and the
    issues and PRs that in-scope items name."""
    keys = {k for k, d in decisions.get("links", {}).items() if d.get("ticket")} | set(observed.get("links", {}))
    keys |= harvest.github_keys(u for t in tickets.values() for u in t.urls)
    for it in items.values():
        keys.update(it.closes + it.closers)
    have = {k.lower() for k in items}
    return {k for k in keys if k.lower() not in have and cfg.repo(k.rsplit("#", 1)[0])}


def read_universe(reader, cfg, decisions, observed, tickets, today):
    items, bodies = read_scope(reader, cfg, today)
    cached = {k.lower(): model.Item.from_dict(d) for k, d in (observed.get("items") or {}).items()}
    fetch = set()
    for key in known_keys(cfg, decisions, observed, items, tickets):
        hit = cached.get(key.lower())
        if hit and hit.terminal:
            items[hit.key] = hit
        else:
            fetch.add(key)
    if fetch:
        items.update(read_numbers(reader, cfg, fetch))
    return items, bodies


def body_fresh(cached, ticket):
    """A cached body is current while the ticket's updated_at, its last edit to the millisecond, is unchanged."""
    return bool(cached) and cached.get("updated_at") == ticket.updated_at


def list_tickets(reader, cfg, observed, reread):
    """({id: Ticket} of the tickets read from the scope view, with the GitHub URLs of their bodies when they are
    cached and current (not for the ids in `reread`, whose cached body is not trusted), whether the whole view was
    read within NOTION_LIST_SECONDS)."""
    bodies = observed.get("bodies") or {}
    tickets = {}
    listed = reader.adapter("list", {"view_url": cfg.view_url, "seconds": NOTION_LIST_SECONDS})
    complete = listed.get("complete", True)
    if not complete:
        reader.note(f"the scope view was read for {NOTION_LIST_SECONDS} s: {len(listed.get('tickets') or [])} tickets "
                    f"read, the rest were not; {' and '.join(UNREAD_SCOPE_KINDS)} are not reported this run")
    for entry in listed.get("tickets") or []:
        t = ticket_from(entry, listed=True)
        cached = bodies.get(t.id)
        if t.id not in reread and body_fresh(cached, t):
            t = dataclasses.replace(t, urls=tuple(dict.fromkeys(t.urls + tuple(cached["urls"]))))
        tickets[t.id] = t
    return tickets, complete


def get_tickets(reader, tickets, ids):
    ids = sorted({harvest.normalize_ticket_id(i) for i in ids if i} - set(tickets))
    if ids:
        for entry in reader.adapter("get", {"ids": ids}).get("tickets") or []:
            t = ticket_from(entry, listed=False)
            tickets[t.id] = t


def could_drift(cfg, item, pr_states):
    """An unlinked in-scope item that would be ticket_missing or merged_without_ticket."""
    state = pr_states.get(item.key)
    return item.in_scope and ((not item.is_pr and item.state == "OPEN") or state in (model.OPEN, model.DRAFT)
                              or (state == model.LANDED and (item.merged_at or "")[:10] >= (cfg.ask_from or "")))


def plan(reader, cfg, decisions, observed, today):
    """Reads GitHub and the tracker and returns what the run found. Only reads; writes nothing."""
    reread, reread_runs = hook_rechecks(decisions, observed)
    reread |= set(observed.get("reread_tickets") or ())
    tickets, complete = list_tickets(reader, cfg, observed, reread)
    items, bodies = read_universe(reader, cfg, decisions, observed, tickets, today)
    parents = read_parents(reader, cfg, items)
    pr_states = {k: model.pr_state(cfg, it, parents) for k, it in items.items() if it.is_pr}

    decided = decisions.get("links", {})
    found_cache = dict(observed.get("find") or {})
    found = {k: v["ids"] for k, v in found_cache.items() if v.get("ids")}
    named = {k.lower(): set(it.ticket_ids) for k, it in items.items()}  # tickets each item names now
    for key, ids in [(k, [d["ticket"]]) for k, d in decided.items() if d.get("ticket")] + list(found.items()):
        named.setdefault(key.lower(), set()).update(ids)
    wanted = set()  # tickets `list` left out that an item needs, or the item that closes it or that it closes
    for it in items.values():
        if it.in_scope or not it.terminal:
            for k in (it.key,) + it.closes + it.closers:
                wanted |= named.get(k.lower(), set())
    get_tickets(reader, tickets, wanted)

    links, conflicts = model.resolve_links(items, tickets, decided, found)
    ask = [it for k, it in sorted(items.items()) if k not in links and could_drift(cfg, it, pr_states)
           and (found_cache.get(k) or {}).get("date") != today]
    if ask:
        result = reader.adapter("find_by_url", {"urls": [it.url for it in ask]}).get("ids") or {}
        for it in ask:
            ids = [harvest.normalize_ticket_id(i) for i in result.get(it.url) or []]
            found_cache[it.key] = {"date": today, "ids": ids}
            if ids:
                found[it.key] = ids
        get_tickets(reader, tickets, {i for ids in found.values() for i in ids})
        links, conflicts = model.resolve_links(items, tickets, decided, found)

    unwritten = owner_links(cfg, decisions, observed)
    body_cache = dict(observed.get("bodies") or {})
    stale = sorted(tid for tid, t in tickets.items() if t.listed and (tid in reread or (
        (model.needs_body(cfg, items, pr_states, links, tid) or tid in unwritten.values())
        and not body_fresh(body_cache.get(tid), t))))
    if stale:
        read = reader.adapter("body", {"ids": stale}).get("bodies") or {}
        for tid in stale:
            urls = tuple((read.get(tid) or {}).get("urls") or ())
            body_cache[tid] = {"updated_at": tickets[tid].updated_at, "urls": list(urls)}
            t = tickets[tid]
            tickets[tid] = dataclasses.replace(t, urls=tuple(dict.fromkeys(t.urls + urls)))
        links, conflicts = model.resolve_links(items, tickets, decided, found)

    appends, appended = append_plan(decisions, observed, items, tickets, unwritten)
    drifts = model.detect(cfg, items, pr_states, tickets, links, conflicts)
    if not complete:  # an unread ticket may link these items
        drifts = [d for d in drifts if d.kind not in UNREAD_SCOPE_KINDS]
    kept = {k: it for k, it in items.items() if it.in_scope or (links.get(k) and links[k].ticket)}
    new_observed = {
        "links": {k: {"ticket": link.ticket, "route": link.route} for k, link in sorted(links.items())
                  if link.by == model.URL},
        "items": {k: it.to_dict() for k, it in sorted(kept.items())},
        "find": {k: v for k, v in sorted(found_cache.items()) if k in kept},
        "bodies": {tid: v for tid, v in sorted(body_cache.items()) if tid in tickets and tickets[tid].listed},
        "ai_tried": {k: v for k, v in (observed.get("ai_tried") or {}).items() if k in kept},
        "reread": sorted((set(observed.get("reread") or ()) | reread_runs) & set(decisions.get("hooks") or {})),
        "appended": appended,
    }
    return {"items": items, "bodies": bodies, "pr_states": pr_states, "tickets": tickets, "links": links,
            "drifts": drifts, "observed": new_observed, "complete": complete, "appends": appends}


def owner_links(cfg, decisions, observed):
    """{item key: ticket id} of the owner's links (ledger.py link, or a hook's result) not yet settled in that ticket's
    body, when tracker.append_links is on. An AI link is left out: the owner has not confirmed it."""
    if not cfg.append_links:
        return {}
    done = observed.get("appended") or {}
    out = {}
    for key, d in (decisions.get("links") or {}).items():
        tid = harvest.normalize_ticket_id(d.get("ticket") or "") if d.get("by") == "owner" else ""
        if tid and (done.get(key) or {}).get("ticket") != tid:
            out[key] = tid
    return out


def append_plan(decisions, observed, items, tickets, unwritten):
    """({ticket id: [(item key, URL)]} to append, observed.json's `appended`): the owner links in `unwritten` whose
    ticket is listed and lacks the item's URL, and {item key: {"ticket", "at"}} of the owner links settled: written
    into the ticket's body by a run (run adds those), or found there already. Each link is settled once per ticket, so
    a person who removes the URL later is not overruled; a link the owner moves to another ticket is written there.
    A record is kept while the owner's link to that ticket is."""
    owner = {k: harvest.normalize_ticket_id(d.get("ticket") or "") for k, d in (decisions.get("links") or {}).items()
             if d.get("by") == "owner"}
    appended = {k: v for k, v in (observed.get("appended") or {}).items() if owner.get(k) == v.get("ticket")}
    by_key = {k.lower(): it for k, it in items.items()}
    appends = {}
    for key, tid in sorted(unwritten.items()):
        t, it = tickets.get(tid), by_key.get(key.lower())
        if not (t and t.listed and it):
            continue
        if key.lower() in harvest.github_keys(t.urls):
            appended[key] = {"ticket": tid, "at": harvest.now_iso()}
        else:
            appends.setdefault(tid, []).append((key, it.url))
    return appends, dict(sorted(appended.items()))


def apply_appends(reader, appends, observed):
    """Appends each ticket's URLs to its body (the adapter's append) and records the links in observed.json's
    `appended`, and the tickets in `reread_tickets`, whose bodies the next run reads again. Returns the
    {(ticket id, lowercased item key)} written. A failed append is a note, recorded nowhere: the next run reads the body and
    appends what is still missing."""
    written = set()
    for tid, pairs in sorted(appends.items()):
        try:
            reader.adapter("append", {"id": tid, "urls": [url for _, url in pairs]})
        except Stop as e:
            reader.note(f"appending {', '.join(k for k, _ in pairs)} to ticket {tid} failed: {e.message}")
            continue
        at = harvest.now_iso()
        for key, _ in pairs:
            observed["appended"][key] = {"ticket": tid, "at": at}
            written.add((tid, key.lower()))
    observed["appended"] = dict(sorted(observed["appended"].items()))
    observed["reread_tickets"] = sorted({tid for tid, _ in written})
    return written


def drift_view(found, drift):
    """What an event says about a drift: its ticket, its items, the links that tie them, and the drift's detail."""
    items, tickets = found["items"], found["tickets"]
    view = {"key": drift.key, "kind": drift.kind, "field": drift.field}
    if drift.ticket and drift.ticket in tickets:
        view["ticket"] = tickets[drift.ticket].summary()
    elif drift.ticket:
        view["ticket"] = {"id": drift.ticket}
    view["items"] = [items[k].summary(found["pr_states"].get(k)) for k in drift.items if k in items]
    for k in drift.items:
        link = found["links"].get(k)
        if link:
            view.setdefault("links", {})[k] = {"ticket": link.ticket, "by": link.by, "route": link.route}
    view.update({name: list(v) if isinstance(v, tuple) else v for name, v in drift.detail})
    return view


# Kinds whose case is about a ticket: their Orca item links the ticket. Every other kind's links its first item.
TICKET_SUBJECT_KINDS = ("issue_missing", "ticket_gone", "status_mismatch", "all_prs_closed", "pr_link_missing")


def subject(found, drift):
    """The link of the drift's case, which its Orca item links (skills/harvest/SKILL.md), or "" when unknown."""
    if drift.kind in TICKET_SUBJECT_KINDS:
        ticket = found["tickets"].get(drift.ticket)
        return ticket.url if ticket else ""
    item = found["items"].get(drift.items[0]) if drift.items else None
    return item.url if item else ""


def event(cfg, found, drift, observed, fix=None):
    ev = drift_view(found, drift)
    ev["action"] = cfg.actions[drift.kind]
    if fix:
        ev["action"] = harvest.ASK if (fix.mode == harvest.ASK or fix.outdated) and not fix.not_fixed else harvest.NOTIFY
        ev["cause"] = fix.cause
        if fix.detail:
            ev["cause_detail"] = fix.detail
        if fix.not_fixed:
            ev["not_fixed"] = fix.not_fixed
        if fix.outdated:
            ev["answer_outdated"] = fix.outdated
    offered = [dict({"name": h.name, "option": h.option}, **({"ask_hint": h.ask_hint} if h.ask_hint else {}))
               for h in cfg.hooks.values()
               if h.when == harvest.ANSWER and drift.kind in h.kinds]
    if offered:
        ev["hooks"] = offered
    if drift.kind in AI_KINDS:
        key = drift.items[0]
        it = found["items"][key]
        if observed["ai_tried"].get(key) != it.body_hash:
            ev["ai_try"] = True
            ev["items"][0]["body"] = found["bodies"].get(key, "")[:BODY_CHARS]
            observed["ai_tried"][key] = it.body_hash
    ev["reason"] = "new"
    return ev


# ---------------------------------------------------------------- hook runs

OUTDATED_DRIFT = "the drift went away or changed before the hook ran; nothing was run"
OUTDATED_WRITE = "a status harvest wrote changed before this hook ran; nothing was run"


def hook_due(rid, subject_url, hook):
    return {"key": f"hook_due:{rid}", "kind": "hook_due", "action": "run", "run": rid, "subject": subject_url,
            "hook": {"name": hook.name, "when": hook.when, "skill": hook.skill, "args": hook.args, "then": hook.then}}


def after_write_events(cfg, found, fixes, records, read_at):
    """One hook_due for each after_write hook with the writes of this run whose kind it names: the writes whose
    set_status returned ok. Only this run tells them: a later run cannot tell harvest's write from a person's same
    edit, so a run that dies before pending.json tells nothing for its writes, and none is told twice. The run is
    not in decisions.json until the agent starts it (ledger.py hook-start)."""
    drifts = {d.key: d for d in found["drifts"]}
    written = sorted(k for k, rec in records.items() if not rec.get("not_fixed"))
    events = []
    for hook in (h for h in cfg.hooks.values() if h.when == harvest.AFTER_WRITE):
        keys = [k for k in written if drifts[k].kind in hook.kinds]
        if not keys:
            continue
        ev = hook_due(harvest.hook_run_id(hook.name, read_at), subject(found, drifts[keys[0]]), hook)
        ev["writes"] = [dict(drift_view(found, drifts[k]), **{"from": fixes[k].status, "to": fixes[k].set_to,
                                                             "cause": fixes[k].cause}) for k in keys]
        ev["written_at"] = records[keys[0]]["at"]
        events.append(ev)
    return events


def written_tickets(decisions, observed):
    """The ticket ids of the writes that answered runs not yet told carry (hook_events judges them)."""
    told = observed.get("hooks") or {}
    return {w["ticket"]["id"] for rid, run in (decisions.get("hooks") or {}).items()
            if "writes" in run and rid not in told and harvest.hook_phase(run) == harvest.ANSWERED
            for w in run["writes"]}


def writes_hold(found, writes):
    """Whether every written ticket still shows the status harvest wrote. The run reads each one the scope view left
    out (written_tickets), so a ticket that left the view is judged too; a deleted one does not hold."""
    tickets = found["tickets"]
    return all(tickets.get(w["ticket"]["id"]) and not tickets[w["ticket"]["id"]].missing
               and tickets[w["ticket"]["id"]].status == w["to"] for w in writes)


def hook_events(cfg, decisions, observed, found, occurrences):
    """(events, told): what to tell about the hook runs the owner answered (ledger.py answer), and observed.json's
    `hooks`, {run: {"told": "due" | "outdated"}}, kept while the run is in decisions.json.

    A run is judged once, while it is answered and not yet told:
    - an answer run is due while its drift is there in the occurrence it was answered on; else it is outdated.
      On a short read of the scope view, a run whose drift this run did not find waits for a run that reads it all:
      an unread ticket hides drifts of every field (model.detect skips the tickets it did not get).
    - an after_hook run is due once its parent is done with ok (ledger.py refuses it otherwise), with the drift view
      the parent's hook_due event had (the parent's `view`, which ledger.py hook-start copies from processing.json).
      One whose chain began at an after_write run carries that run's `writes` instead, and is due only while every
      written ticket shows the status harvest wrote (writes_hold).
    - a run whose hook left the config is outdated.
    Each event carries the run's `subject`, the link of the case's Orca item.
    A due run the agent started (ledger.py hook-start) is never told again: an agent that dies in the skill leaves
    processing.json, whose events a later run reports again, and hook-start then says resume."""
    runs = decisions.get("hooks") or {}
    told = {r: v for r, v in (observed.get("hooks") or {}).items() if r in runs}
    drifts = {d.key: d for d in found["drifts"]}
    events = []
    for rid, run in sorted(runs.items()):
        if rid in told or harvest.hook_phase(run) != harvest.ANSWERED:
            continue
        hook = cfg.hooks.get(run["hook"])
        parent = runs.get(run.get("parent") or "")
        if "writes" in run:
            ok = writes_hold(found, run["writes"])
        elif parent is not None:
            view = parent.get("view") or {"key": run["drift"]}
            ok = bool((parent.get("result") or {}).get("ok"))
        else:
            if not found["complete"] and run["drift"] not in drifts:
                continue
            d = drifts.get(run["drift"])
            ok = d is not None and occurrences.get(d.key) == run["occurrence"]
            view = drift_view(found, d) if ok else None
        if hook is None:
            reason = f"the hook {run['hook']} is no longer in the config; nothing was run"
        elif not ok:
            reason = OUTDATED_WRITE if "writes" in run else OUTDATED_DRIFT
        else:
            ev = hook_due(rid, run["subject"], hook)
            if "writes" in run:
                ev["writes"] = run["writes"]
            else:
                ev["drift"] = view
            ev["answer"] = {"at": run["at"], "note": run.get("note", "")}
            if parent is not None:
                ev["parent"] = {"run": run["parent"], "hook": parent["hook"], "result": parent.get("result")}
            events.append(ev)
            told[rid] = {"told": "due"}
            continue
        ev = {"key": f"hook_outdated:{rid}", "kind": "hook_outdated", "action": harvest.NOTIFY, "run": rid,
              "subject": run["subject"], "hook": {"name": run["hook"]}, "reason": reason}
        if "writes" in run:
            ev["writes"] = run["writes"]
        else:
            ev["drift_key"] = run["drift"]
        events.append(ev)
        told[rid] = {"told": "outdated"}
    return events, dict(sorted(told.items()))


DETECT_REMAINS = "the detect hook ended ok, and the drift is still there"


def detect_hooks(cfg, found, drift):
    """The detect hooks that run for this drift in place of telling the owner: those naming its kind, unless an AI
    link the owner has not confirmed ties one of its items."""
    links = found["links"]
    if any(links.get(k) and links[k].by == model.AI for k in drift.items):
        return []
    return [h for h in cfg.hooks.values() if h.when == harvest.DETECT and drift.kind in h.kinds]


def hook_rechecks(decisions, observed):
    """(ticket ids, run ids): the tickets a hook run that is done may have edited, and the runs not yet read for.
    last_edited_time is to the millisecond, but Notion can fold edits close together into one time (an edit's blocks
    were seen up to 6 s after the page's last_edited_time), so a skill's edit just after a person's may keep the time
    the cache holds. The first run after a hook is done reads the bodies again, whether the hook ended ok or not (a
    failed skill may have edited part way), and takes no cached URLs for them; observed.json's `reread` lists the runs
    read for, so later runs trust the cache again. The tickets of a run are those of its drift view (its ticket,
    its candidates, the tickets its links name) and of its writes."""
    done = set(observed.get("reread") or ())
    ids, runs = set(), set()
    for rid, run in (decisions.get("hooks") or {}).items():
        if harvest.hook_phase(run) != harvest.DONE or rid in done:
            continue
        view = run.get("view") or {}
        found = [(view.get("ticket") or {}).get("id")] + list(view.get("candidates") or ())
        found += [link.get("ticket") for link in (view.get("links") or {}).values()]
        found += [w["ticket"]["id"] for w in run.get("writes") or ()]
        ids |= {harvest.normalize_ticket_id(i) for i in found if i}
        runs.add(rid)
    return ids, runs


def detect_events(cfg, found, new_keys, occurrences, decisions, observed, new_observed, read_at):
    """(events, told): what to tell about the detect hooks, and observed.json's `detect`, {run: "due" | "remains"},
    kept while the drift occurrence it was told for is in seen.json.

    A detect run is one hook on one occurrence of a drift (its key and occurrence), so it runs at most once:
    - a new drift that detect_hooks names is told as hook_due for each of them, in place of the drift event;
    - once the run is done with ok and the drift is still there, the drift is told once with `hook_run`. A run done
      without ok is told to the owner by the agent (skills/harvest/SKILL.md), and never runs again;
    - a drift that goes away and comes back is another occurrence, with its own run."""
    before = observed.get("detect") or {}
    runs = decisions.get("hooks") or {}
    drifts = {d.key: d for d in found["drifts"]}
    events, told = [], {}
    for key, occurrence in sorted(occurrences.items()):
        kind = key.split(":", 1)[0]
        for hook in (h for h in cfg.hooks.values() if h.when == harvest.DETECT and kind in h.kinds):
            rid = harvest.hook_run_id(hook.name, key, occurrence)
            mark, run, d = before.get(rid), runs.get(rid), drifts.get(key)
            if d is not None and hook in detect_hooks(cfg, found, d):
                if mark is None and run is None and key in new_keys:
                    ev = hook_due(rid, subject(found, d), hook)
                    ev["drift"] = drift_view(found, d)
                    ev["occurrence"] = occurrence
                    ev["told_at"] = read_at
                    events.append(ev)
                    mark = "due"
                elif mark is None and run is not None:
                    mark = "due"  # told by a run that died before observed.json; judged after its recheck
                elif mark == "due" and harvest.hook_phase(run or {}) == harvest.DONE and run["result"].get("ok"):
                    ev = event(cfg, found, d, new_observed)
                    ev.update(action=harvest.NOTIFY, reason=DETECT_REMAINS,
                              hook_run={"run": rid, "hook": hook.name, "result": run["result"]})
                    events.append(ev)
                    mark = "remains"
            if mark:
                told[rid] = mark
    return events, told


def adopt_told_detects(cfg, previous, saved_at, told, decisions):
    """`previous` with the drift of each detect run a run that died after pending.json and before seen.json told:
    a detect hook_due still waiting in `told` (pending.json or a stale processing.json), or a detect run the agent
    already recorded in decisions.json. Such a drift is missing from seen.json, and the run that told it is the run
    that last wrote seen.json, whose DropGone left its new drifts out, or a later one (`told_at` >= `saved_at`, both
    its read_at). A drift told before that run is not: seen.json then held it, or that run found it gone, and it came
    back. The drift keeps the occurrence it was told with, so no run tells its hook again under another run id."""
    runs = [(ev["drift"]["key"], ev["occurrence"], ev["told_at"], ev["subject"]) for ev in told
            if ev.get("kind") == "hook_due" and (ev.get("hook") or {}).get("when") == harvest.DETECT]
    runs += [(run["drift"], run["occurrence"], run["told_at"], run["subject"])
             for run in (decisions.get("hooks") or {}).values()
             if getattr(cfg.hooks.get(run["hook"]), "when", "") == harvest.DETECT and "parent" not in run]
    out = dict(previous)
    for key, occurrence, told_at, subject_url in runs:
        kind = key.split(":", 1)[0]
        if key not in out and told_at >= saved_at and kind in cfg.actions:
            out[key] = {"occurrence": occurrence, "action": cfg.actions[kind], "subject": subject_url}
    return out


# ---------------------------------------------------------------- fixing status

@dataclasses.dataclass
class Fix:
    """One fixable drift whose ticket state has a set_to: why it is there and what this run does about it."""
    ticket: str
    status: str        # the ticket's status the cause was decided on
    set_to: str
    cause: str
    detail: str        # why the cause is unknown, or ""
    mode: str          # auto | ask, from fix_status; ignore for an ignored setter or a kind actions ignore
    write: bool        # this run writes set_to: auto on a new drift, or the owner answered fix
    not_fixed: str = ""   # why this run did not write, for the owner: a failed write
    outdated: str = ""    # why the owner's answer of fix no longer holds; the event asks again
    done: bool = False    # an earlier run wrote it: nothing to tell or write
    deferred: bool = False  # the status moved before the write; the next run decides again
    asked: bool = False     # an ask event about it went to the owner, on this run or an earlier one

    def context(self):
        """What seen.json keeps of it, so ledger.py records an answer only to a drift the owner was asked about,
        with the status and set_to that were asked about, and a later run reports the same cause."""
        return dict({"ticket": self.ticket, "cause": self.cause, "status": self.status, "set_to": self.set_to},
                    **({"cause_detail": self.detail} if self.detail else {}), **({"asked": True} if self.asked else {}))


class Owner:
    """The owner's Notion user, asked of the adapter once a run and only when a cause needs it."""

    def __init__(self, reader):
        self.reader, self.value = reader, None

    def __call__(self):
        if self.value is None:
            try:
                self.value = harvest.user_id(self.reader.adapter("self").get("user_id"))
            except Stop as e:
                self.reader.note(f"cannot tell who the owner is: {e.message}")
                self.value = ""
        return self.value


HISTORY_DAYS = 7  # notion-get-version-changes reads at most this far back in one call


class History:
    """The tracker's version history, read from a status record's time: history(since) is the adapter's `history`
    answer for that time, or {"since": "", "reason"} when it cannot be read. Notion merges each ticket's editors over
    the whole range a call reads, so a ticket's row is right only from its own record's time: one call per distinct
    time, asked only when a cause or a dead run's write needs it. A run's records share a few times (read_at, and the
    time its writes returned), so a run makes one or two calls. A time older than one call reads back is read from
    as far back as it can, which model.changes_since then refuses."""

    def __init__(self, reader, now):
        self.reader, self.answers = reader, {}
        self.floor = model.parse_time(now) - datetime.timedelta(days=HISTORY_DAYS) + datetime.timedelta(minutes=10)

    def __call__(self, since):
        start = model.parse_time(since)
        if not start:
            return {"since": "", "reason": f"no time for the status the last run saw: {since!r}"}
        since = max(start, self.floor).isoformat(timespec="milliseconds")
        if since not in self.answers:
            try:
                got = self.reader.adapter("history", {"since": since})
                answer = dict(got, tickets={harvest.normalize_ticket_id(k): v
                                            for k, v in (got.get("tickets") or {}).items()})
            except Stop as e:
                answer = {"since": "", "reason": e.message}
            if not answer.get("since"):
                self.reader.note(f"cannot read the version history from {since}: {answer.get('reason')}")
            self.answers[since] = answer
        return self.answers[since]


def plan_fixes(reader, cfg, found, new_keys, observed, decisions, seen_drifts, history):
    """{drift key: Fix} for each fixable drift with a set_to, and for each one with no set_to whose cause is an ignored
    setter. A drift seen.json does not hold has its cause decided now from the status the last run saw; one it holds
    keeps the cause seen.json recorded, also when it was there under actions ignore and is reported now, since the last
    run's status already shows it. A drift of a kind actions ignore, and an ignored setter's, has a Fix of mode ignore:
    it never writes and tells no one, on this run and later ones, and has no open ask.
    A drift written once (observed writes) is never written again. An answer whose status or set_to no longer holds
    is not acted on: the drift's event asks again, once per answer (observed outdated), with the status as it is now."""
    statuses = observed.get("statuses") or {}
    written = observed.get("writes") or {}
    told = observed.get("outdated") or {}
    answers = decisions.get("fixes") or {}
    current = {d.key for d in found["drifts"]}
    gone = {}  # ticket -> what the owner answered fix to, for a drift the last run had and this one does not
    for key, answer in answers.items():
        asked = (seen_drifts.get(key) or {}).get("fix") or {}
        if answer.get("answer") == "fix" and asked.get("ticket") and key not in current and key not in written:
            gone[asked["ticket"]] = answer
    owner = Owner(reader)
    fixes = {}
    for d in found["drifts"]:
        if d.kind not in harvest.FIXABLE:
            continue
        reported = cfg.actions[d.kind] != harvest.IGNORE
        detail = dict(d.detail)
        set_to = detail.get("set_to")
        ticket = found["tickets"][d.ticket]
        ignored = frozenset(s.user for s in cfg.ignored_setters
                            if s.matches(d.kind, detail.get("ticket_state"), ticket.status))
        if not set_to and not ignored:
            continue
        if d.key not in seen_drifts:
            cause, why = model.fix_cause(ticket, statuses.get(d.ticket), owner, history, ignored)
            status, asked = ticket.status, False
        else:
            seen = seen_drifts[d.key].get("fix") or {}
            cause, why = seen.get("cause", harvest.UNKNOWN_CAUSE), seen.get("cause_detail", "")
            status, asked = seen.get("status", ticket.status), bool(seen.get("asked")) and reported
        if not set_to and cause != harvest.IGNORED_SETTER:
            continue
        mode = model.fix_mode(cfg, cause) if reported else harvest.IGNORE
        fix = Fix(d.ticket, status, set_to, cause, why, mode, write=False, asked=asked)
        if fix.mode == harvest.IGNORE:
            fixes[d.key] = fix
            continue
        # an answer counts only for the occurrence it was given to: a drift that comes back is asked again
        answer = answers.get(d.key) or {}
        if d.key in new_keys or answer.get("occurrence") != (seen_drifts.get(d.key) or {}).get("occurrence"):
            answer = {}
        if d.key in written:
            fix.done = not written[d.key].get("not_fixed")
        elif answer.get("answer") == "fix":
            if (answer.get("status"), answer.get("set_to")) == (ticket.status, set_to):
                fix.status, fix.write = ticket.status, True
            elif told.get(d.key) != answer.get("at"):
                fix.status, fix.outdated = ticket.status, outdated(answer, ticket.status, set_to)
        elif d.key in new_keys and fix.mode == harvest.AUTO:
            fix.write = True
        if d.key in new_keys and d.ticket in gone and not fix.write:
            fix.outdated = outdated(gone[d.ticket], ticket.status, set_to)
        fixes[d.key] = fix
    return fixes


def outdated(answer, status, set_to):
    return (f"the owner answered fix for {answer.get('status')!r} -> {answer.get('set_to')!r}, but the case changed "
            f"before it was written and is now {status!r} -> {set_to!r}; nothing was written")


def told_outdated(fixes, observed, decisions):
    """observed outdated: the answer each drift's outdated event was about, so it is told once per answer."""
    answers = decisions.get("fixes") or {}
    out = {k: v for k, v in (observed.get("outdated") or {}).items() if k in answers}
    out.update({k: answers[k]["at"] for k, f in fixes.items() if f.outdated and k in answers})
    return dict(sorted(out.items()))


def apply_fixes(reader, fixes, now, journal):
    """Writes set_to for each Fix marked write, one write per ticket. The adapter reads the ticket again and writes
    only while its status is still fix.status; otherwise the Fix is deferred and nothing is recorded, so the next
    run decides again. Returns {drift key: record}: a write or a failed write, each reported once. Before each write,
    journal saves each write as pending at `now` before it is sent, and drops it once the adapter says it wrote nothing:
    deferred, or failed with a kind in harvest.NOTHING_WRITTEN. Any other failure, such as a timeout, may have landed,
    so its write stays pending and a run that dies before saving leaves it to the ticket to tell (settle).
    The records of writes that landed are at the time the last write returned, so the next run reads the version
    history from after harvest's own edits, with one call for all of them."""
    done, records = {}, {}
    for key, fix in sorted(fixes.items()):
        if fix.write:
            if fix.ticket not in done:
                sent = {k: {"ticket": f.ticket, "status": f.set_to, "from": f.status, "at": now}
                        for k, f in fixes.items() if f.write and f.ticket == fix.ticket}
                journal(sent)
                try:
                    result = reader.adapter("set_status", {"id": fix.ticket, "status": fix.set_to, "from": fix.status})
                    done[fix.ticket] = ("", None) if result.get("ok") else ("", result.get("status", ""))
                    unwritten = not result.get("ok")
                except Stop as e:
                    done[fix.ticket] = (e.message, None)
                    unwritten = e.adapter_kind in harvest.NOTHING_WRITTEN
                if unwritten:
                    journal({}, drop=sent)
            fix.not_fixed, moved = done[fix.ticket]
            if moved is not None:
                fix.deferred = True
                reader.note(f"{key}: the status is {moved!r} now, not {fix.status!r}; not written, the next run decides again")
                continue
        else:
            continue
        records[key] = dict({"ticket": fix.ticket, "status": fix.set_to, "at": now},
                            **({"not_fixed": fix.not_fixed} if fix.not_fixed else {}))
    returned = stamp()
    return {k: dict(r, at=returned) if not r.get("not_fixed") else r for k, r in records.items()}


def journal_to(path):
    """Saves observed.json's pending writes at once: adds those in `pending`, and drops those in `drop`. The writes and
    statuses records stay as the last run saved them, so a write that never lands leaves them as they were."""
    def journal(pending, drop=()):
        observed = harvest.read_json(path) or {}
        kept = {k: v for k, v in dict(observed.get("pending") or {}, **pending).items() if k not in drop}
        harvest.write_json(path, dict(observed, pending=kept))
    return journal


def settle(observed, found, history):
    """(observed, uncertain keys): each pending write a dead run left, settled by the ticket as this run reads it.
    A write the adapter said it never made is not pending, so each one may have landed or not.
    - The status it wrote: written.
    - Another status than the one before it: someone changed it, before or after the write; taken as written, so
      undone makes the drift new again and its cause is decided anew.
    - The status before it, with no edit to the ticket in the version history since the run began: never made.
      The drift's write record and the ticket's status record stay as the last run saved them, so a drift the dead
      run found new is decided anew from the status before it, not from one that already shows it.
    - The status before it, edited since or with no version history to tell: the write may never have landed, or
      someone set it back. Its drift is uncertain: new again, with a status record that makes fix_cause say so
      instead of naming an editor.
    An unread ticket's stays pending."""
    writes, statuses = dict(observed.get("writes") or {}), dict(observed.get("statuses") or {})
    pending, uncertain = {}, set()
    for key, rec in (observed.get("pending") or {}).items():
        t = found["tickets"].get(rec["ticket"])
        if not t or not t.listed:
            pending[key] = rec
            continue
        if t.status != rec["from"]:
            writes[key] = {"ticket": rec["ticket"], "status": rec["status"], "at": rec["at"]}
            statuses[rec["ticket"]] = {"status": rec["status"], "at": rec["at"]}
            continue
        row, _ = model.changes_since(history(rec["at"]), t.id, rec["at"])
        if row is None or row["editors"]:
            statuses[rec["ticket"]] = {"status": rec["from"], "at": rec["at"], "uncertain": True}
            uncertain.add(key)
    return dict(observed, writes=writes, statuses=statuses, pending=pending), uncertain


def undone(observed, found):
    """The drift keys whose write landed and whose ticket now has another status: a person changed it back.
    Each is a new drift again, with its write record dropped, so its cause is decided anew (fix_cause)."""
    keys = {d.key for d in found["drifts"]}
    out = set()
    for key, rec in (observed.get("writes") or {}).items():
        t = found["tickets"].get(rec["ticket"])
        if key in keys and not rec.get("not_fixed") and t and t.listed and t.status != rec["status"]:
            out.add(key)
    return out


def state_lock(state):
    """An exclusive lock on the state dir for one precheck run, or None when another run holds it."""
    os.makedirs(state.dir, exist_ok=True)
    f = open(os.path.join(state.dir, "precheck.lock"), "a")
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        f.close()
        return None
    return f


def next_statuses(found, previous, records, now):
    """The status of each ticket as this run leaves it, for the next run's fix_cause, with the time the next run reads
    the version history from: what it read, at `now`, the time the run began reading; or set_to where it wrote, at
    the time the write returned. An unread ticket keeps its record."""
    out = dict(previous) if not found["complete"] else {}
    for tid, t in found["tickets"].items():
        if t.listed:
            out[tid] = {"status": t.status, "at": now}
    for rec in records.values():
        if not rec.get("not_fixed"):
            out[rec["ticket"]] = {"status": rec["status"], "at": rec["at"]}
    return dict(sorted(out.items()))


def check_mode(state, seen, mode):
    """A shadow trial and a live run never share a state dir."""
    if mode == DRY_RUN or seen is None or bool(seen.get("shadow")) == (mode == SHADOW):
        return
    if mode == SHADOW:
        raise Stop("config", f"{state.dir} holds the state of live runs; give --shadow its own state_dir")
    raise Stop("config", f"{state.dir} holds the state of --shadow runs; give live runs their own state_dir")


def run(home, cfg, state, mode):
    """Returns 0 or 1, or raises Stop."""
    seen = harvest.read_json(state.seen)
    check_mode(state, seen, mode)
    is_busy, carried = busy(state) if mode == LIVE else (False, [])
    if is_busy:
        print("busy: a run is in progress or about to start")
        return 1
    started = time.time()
    reader = Reader(home, cfg)
    check_account(cfg, reader.adapter("accounts").get("accounts") or [])
    reader.id_pattern = check_schema(cfg, reader.adapter("schema"))
    decisions = harvest.read_json(state.decisions) or {}
    observed = harvest.read_json(state.observed) or {}
    today = harvest.today()
    now = harvest.now_iso()
    read_at = stamp()  # before the tracker is read: the next run reads the version history from here

    found = plan(reader, cfg, decisions, observed, today)
    drifts = found["drifts"]
    new_observed = found["observed"]
    history = History(reader, read_at)
    observed, uncertain = settle(observed, found, history)
    reverted = undone(observed, found) | uncertain
    observed = dict(observed, writes={k: v for k, v in (observed.get("writes") or {}).items() if k not in reverted})
    previous = {k: v for k, v in ((seen or {}).get("drifts") or {}).items() if k not in reverted}
    previous = adopt_told_detects(cfg, previous, (seen or {}).get("saved_at", ""),
                                  carried + (harvest.read_json(state.pending) or {}).get("events", []), decisions)
    # a drift is new when it was not there, or was there under ignore and is now reported
    new = [d for d in drifts if d.key not in previous
           or (previous[d.key].get("action") == harvest.IGNORE and cfg.actions[d.kind] != harvest.IGNORE)]
    new_keys = {d.key for d in new}
    fixes = plan_fixes(reader, cfg, found, new_keys, observed, decisions, previous, history) \
        if seen is not None and mode != SHADOW else {}
    records = apply_fixes(reader, fixes, read_at, journal_to(state.observed)) if mode == LIVE else {}
    appends = found["appends"] if seen is not None and mode != SHADOW else {}
    appended = apply_appends(reader, appends, new_observed) if mode == LIVE else set()
    if appended:
        # a drift this run's append settled tells no one and runs no detect hook, and stays out of seen.json, so a
        # later run that still finds the URL missing tells it as new
        drifts = found["drifts"] = [d for d in drifts if not (d.kind == "pr_link_missing"
                                                              and (d.ticket, d.items[0].lower()) in appended)]
        new = [d for d in new if d in drifts]
        new_keys = {d.key for d in new}
    events = []
    for d in drifts:
        fix = fixes.get(d.key)
        if fix and (fix.done or fix.deferred or fix.mode == harvest.IGNORE or (fix.write and not fix.not_fixed)):
            continue  # written, an ignored setter's, or to decide again next run: nothing for the owner now
        if detect_hooks(cfg, found, d):
            continue  # its detect hooks run in place of telling the owner (detect_events)
        if seen is not None and ((d.key in new_keys and cfg.actions[d.kind] != harvest.IGNORE)
                                 or (fix and (fix.not_fixed or fix.outdated))):
            events.append(event(cfg, found, d, new_observed, fix))
            if fix and events[-1]["action"] == harvest.ASK:
                fix.asked = True
    new_observed["statuses"] = next_statuses(found, observed.get("statuses") or {}, records, read_at)
    new_observed["outdated"] = told_outdated(fixes, observed, decisions)
    new_seen = {"baseline_at": (seen or {}).get("baseline_at") or now, "saved_at": read_at,
                "drifts": {d.key: dict({"occurrence": occurrence(previous, new_keys, d.key),
                                          "action": cfg.actions[d.kind], "subject": subject(found, d)},
                                         **({"fix": fixes[d.key].context()} if d.key in fixes else {}))
                           for d in drifts if not (d.key in fixes and fixes[d.key].deferred)}}
    if not found["complete"]:  # an unread ticket hides findings this run cannot judge; keep them so none wakes again
        new_seen["drifts"] = dict(previous, **new_seen["drifts"])
    # a write is kept while its drift is, including one an incomplete run could not read, and so is a dead run's
    # pending write that settle could not read the ticket of
    kept = set(new_seen["drifts"]) | {d.key for d in drifts}
    new_observed["writes"] = {k: v for k, v in sorted(dict(observed.get("writes") or {}, **records).items())
                              if k in kept}
    pending = {k: v for k, v in sorted(observed["pending"].items()) if k in kept}
    if pending:
        new_observed["pending"] = pending
    if seen is not None and mode != SHADOW:
        get_tickets(reader, found["tickets"], written_tickets(decisions, observed))
        occurrences = {k: v["occurrence"] for k, v in new_seen["drifts"].items()}
        hooks, new_observed["hooks"] = hook_events(cfg, decisions, observed, found, occurrences)
        detected, new_observed["detect"] = detect_events(cfg, found, new_keys, occurrences, decisions, observed,
                                                         new_observed, read_at)
        hooks += detected
    else:
        hooks, new_observed["hooks"], new_observed["detect"] = [], {}, {}
    hooks += after_write_events(cfg, found, fixes, records, read_at)
    if mode == SHADOW:
        new_seen["shadow"] = True
    stats = {"github_calls": reader.github_calls, "github_points": reader.github_points,
             "tracker_calls": reader.tracker_calls}
    last_run = dict(stats, at=now, seconds=round(time.time() - started, 1), items=len(found["items"]),
                    tickets=len(found["tickets"]), drifts=len(drifts), events=len(events) + len(hooks),
                    notes=reader.notes, writes=records)

    if mode == DRY_RUN:
        for d in drifts:
            print(f"drift {'new ' if d in new else 'seen'} {d.key}")
        for ev in events:
            print(f"event {ev['action']} {ev['key']}")
        for ev in hooks:
            print(f"hook {ev['kind'].split('_', 1)[1]} {ev['run']}")
        for key, fix in sorted(fixes.items()):
            if fix.write:
                print(f"write {key} -> {fix.set_to!r} ({fix.cause})")
        for tid, pairs in sorted(appends.items()):
            print(f"append {tid} {' '.join(url for _, url in pairs)}")
        print("stats " + json.dumps(last_run))
        return 0 if events or hooks else 1

    harvest.write_json(state.last_run, last_run)
    if seen is None and not found["complete"]:
        print("baseline not recorded: the scope view was not read in full; the next run tries again")
        return 1
    if mode == SHADOW:
        normalized.write(state.snapshot, found["links"], drifts, last_run)
        save(state, new_seen, new_observed)
        print(f"shadow: {len(found['links'])} links, {len(drifts)} drifts, {len(events)} events -> {state.snapshot}")
        return 1
    if seen is None:
        save(state, new_seen, new_observed)
        counts = {}
        for d in drifts:
            counts[d.kind] = counts.get(d.kind, 0) + 1
        detail = ", ".join(f"{k} {n}" for k, n in sorted(counts.items())) or "none"
        print(f"baseline: recorded {len(drifts)} drifts as reported ({detail}); only new ones wake the agent")
        return 1

    events += hooks
    fresh = {e["key"] for e in events}
    stale = carried + (harvest.read_json(state.pending) or {}).get("events", [])
    events = [e for e in {e["key"]: e for e in stale}.values() if e["key"] not in fresh] + events
    if not events:
        save(state, new_seen, new_observed)
        harvest.remove(state.pending)
        print("nothing to do")
        return 1
    # before pending.json, seen.json drops the drifts this run found gone and still leaves out the new ones: a run that
    # dies after pending.json then tells a drift that comes back, and one that dies before it tells the new ones again.
    # Its saved_at is this run's, since it holds this run's view of the drifts gone (adopt_told_detects)
    harvest.write_json(state.seen, dict(seen, saved_at=read_at,
                                        drifts={k: v for k, v in previous.items() if k in new_seen["drifts"]}))
    harvest.write_json(state.pending, {"generated_at": now, "events": events, "stats": stats})
    # after pending.json: a crash in between repeats events, never loses them
    save(state, new_seen, new_observed)
    print(f"pending: {len(events)} events -> {state.pending}")
    return 0


def occurrence(previous, new_keys, key):
    """The drift's occurrence in seen.json: the one it has, or a new one for a new drift. A drift reported again after
    actions ignore is a new occurrence, so an answer the owner gave before it was ignored does not answer the new ask."""
    if key in new_keys:
        return uuid.uuid4().hex
    return (previous.get(key) or {}).get("occurrence") or uuid.uuid4().hex


def save(state, seen, observed):
    """seen.json before observed.json. A run that dies in between leaves the drift it reported in seen with the
    statuses of the run before, so the next run neither reports it again nor decides its cause from a status that
    already shows the drift."""
    harvest.write_json(state.seen, seen)
    harvest.write_json(state.observed, observed)


def record_stop(state, stop):
    previous = harvest.read_json(state.stop) or {}
    same = previous.get("code") == stop.code and previous.get("message") == stop.message
    harvest.write_json(state.stop, {"code": stop.code, "kind": stop.kind, "message": stop.message,
                                    "since": previous["since"] if same else harvest.now_iso(),
                                    "reported": bool(previous.get("reported")) if same else False})


def main(argv):
    home, rest = harvest.home_arg(argv)
    config = None
    if rest[:1] == ["--dry-run"] and rest[1:2] == ["--config"] and len(rest) == 3:
        rest, config = rest[:1], os.path.abspath(rest[2])  # only a dry run: ledger.py reads config/automations/harvest.yaml
    modes = {(): LIVE, ("--dry-run",): DRY_RUN, ("--shadow",): SHADOW}
    mode = modes.get(tuple(rest))
    if mode is None:
        return harvest.usage_exit("usage: precheck.py [--home DIR] [--dry-run [--config FILE] | --shadow]")
    state = harvest.State(os.path.join(home, harvest.DEFAULT_STATE_DIR))
    try:
        try:
            cfg = harvest.load_config(home, config)
        except harvest.ConfigError as e:
            raise Stop("config", str(e)) from None
        state = harvest.State(cfg.state_dir)
        lock = state_lock(state) if mode != DRY_RUN else None
        if mode != DRY_RUN and lock is None:
            print("busy: another precheck run holds the state lock")
            return 1
        try:
            code = run(home, cfg, state, mode)
        except Stop:
            raise
        except Exception as e:  # a corrupt state file or a malformed adapter answer: tell the owner
            traceback.print_exc()
            raise Stop("internal", f"{type(e).__name__}: {e}") from None
    except Stop as e:
        line = f"stopped ({e.code} {e.kind}): {e.message}"
        print(line)
        print(line, file=sys.stderr)
        if mode == LIVE:
            record_stop(state, e)
        return e.code
    if mode == LIVE:
        harvest.remove(state.stop)
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
