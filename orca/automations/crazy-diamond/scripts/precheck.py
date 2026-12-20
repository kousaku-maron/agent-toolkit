#!/usr/bin/env python3
"""Finds changes on your open PRs without running a model, and writes <state>/pending.json.

    precheck.py [--home DIR] [--agent ID]

One `gh api graphql` call reads the newest open PRs you authored in the configured repositories. A conflict,
a CI failure not reported yet for the head commit, and a new or edited comment each become an event with the
action the config names. Only comments that replies' include and exclude let through count, and each carries the
replies its worker may make; a second call checks team membership only when an org/team override needs it. The
first run records what is there now and wakes nobody.

A PR that is held (state.py hold) or whose head or base moved within quiet_minutes wakes nobody: its changes
stay unrecorded and fire on the first run after it settles. A hold that has run out becomes a hold_expired event.

Exit codes: 0 wrote pending.json; 1 nothing to do, busy, or baseline recorded; 2 usage; 10 config;
11 gh auth; 12 GitHub API or gh failure. A stop (10 and up) is printed as `stopped (<code> <kind>): <message>`
and written to <state>/stop.json.
"""
import hashlib
import json
import os
import sys
import time

import crazy_diamond

BUSY_PROCESSING_SECONDS = 60 * 60
BUSY_PENDING_SECONDS = 15 * 60
STOP_CODES = {"config": 10, "auth": 11, "api": 12}

AUTHOR = "author { __typename login }"
PR_FIELDS = f"""
      number url title isDraft mergeable headRefName headRefOid baseRefName baseRef {{ target {{ oid }} }}
      repository {{ nameWithOwner }}
      labels(first: 20) {{ nodes {{ name }} }}
      commits(last: 1) {{ nodes {{ commit {{ oid statusCheckRollup {{ state
        contexts(first: {crazy_diamond.MAX_CONTEXTS}) {{ nodes {{ __typename
          ... on CheckRun {{ name conclusion status detailsUrl }}
          ... on StatusContext {{ context state targetUrl }} }} }} }} }} }} }}
      comments(last: {crazy_diamond.MAX_COMMENTS}) {{ nodes {{ id {AUTHOR} body updatedAt url }} }}
      reviews(last: {crazy_diamond.MAX_REVIEWS}) {{ nodes {{ id {AUTHOR} state body updatedAt url }} }}
      reviewThreads(last: {crazy_diamond.MAX_THREADS}) {{ nodes {{ id isResolved path
        comments(last: {crazy_diamond.MAX_THREAD_COMMENTS}) {{ nodes {{ id {AUTHOR} body updatedAt url
          pullRequestReview {{ id }} }} }} }} }}"""


class Stop(Exception):
    def __init__(self, kind, message):
        super().__init__(message)
        self.kind = kind
        self.code = STOP_CODES[kind]
        self.message = message


def split_repo(repo):
    owner, name = repo.split("/", 1)
    return owner, name


def search_query(cfg):
    """(query, search string, {alias: repo}) for the one call."""
    aliases = {f"r{i}": repo for i, repo in enumerate(cfg.repositories)}
    checks = "".join(f'\n  {a}: repository(owner: "{split_repo(r)[0]}", name: "{split_repo(r)[1]}") {{ nameWithOwner }}'
                     for a, r in aliases.items())
    query = (f"query($q: String!) {{\n  viewer {{ login }}{checks}\n"
             f"  search(query: $q, type: ISSUE, first: {crazy_diamond.MAX_PRS}) {{\n    issueCount\n"
             f"    nodes {{ ... on PullRequest {{{PR_FIELDS}\n    }} }}\n  }}\n}}")
    q = "is:pr is:open author:@me archived:false sort:updated-desc " + " ".join(f"repo:{r}" for r in cfg.repositories)
    return query, q, aliases


def event(pr, kind, action, discriminator, detail):
    return {"key": f"{pr.key}:{kind}:{discriminator}", "kind": kind, "action": action, "pr": pr.to_dict(),
            "detail": detail}


def track_heads(prev_heads, prs, now):
    """heads.json's prs for the PRs the search returned: moved_at is when this triple was first seen."""
    heads = {}
    for pr in prs:
        entry = {"head_sha": pr.head_sha, "base_ref": pr.base_ref, "base_sha": pr.base_sha}
        prev = prev_heads.get(pr.key) or {}
        same = all(prev.get(k) == v for k, v in entry.items())
        heads[pr.key] = dict(entry, moved_at=prev["moved_at"] if same else now.isoformat())
    return heads


def expired_holds(holds, now):
    return [{"key": f"hold_expired:{hid}@{hold['until']}", "kind": "hold_expired", "action": crazy_diamond.NOTIFY,
             "hold": {k: hold[k] for k in ("repo", "target", "until", "held_at")}}
            for hid, hold in sorted(holds.items()) if crazy_diamond.parse_iso(hold["until"]) <= now]


def plan(cfg, viewer, seen_prs, prs, blocked=frozenset()):
    """(events, new seen prs) from the last seen state and the PRs the search returned. A PR key in blocked
    fires nothing and leaves what would have fired unrecorded. Pure: no I/O."""
    me = crazy_diamond.norm_login(viewer)
    events, new_seen = [], {}
    for pr in prs:
        prev = seen_prs.get(pr.key) or {}
        found = []

        mergeable = pr.mergeable if pr.mergeable != "UNKNOWN" else prev.get("mergeable", "UNKNOWN")
        if mergeable == "CONFLICTING" and prev.get("mergeable") != "CONFLICTING":
            found.append(("conflict", pr.head_sha, {}))

        ci = prev.get("ci") or {}
        reported = set(ci.get("reported", [])) if ci.get("sha") == pr.head_sha else set()
        failing = [c.name for c in pr.failing]
        new = [name for name in failing if name not in reported]
        if new:
            found.append(("ci_failed", f"{pr.head_sha}:{','.join(failing)}",
                          {"sha": pr.head_sha, "failed": [{"name": c.name, "url": c.url} for c in pr.failing],
                           "new": new}))

        prev_comments = prev.get("comments") or {}
        comments, targets = dict(prev_comments), []
        for c in pr.comments:
            known = prev_comments.get(c.id)
            author = crazy_diamond.norm_login(c.author)
            author_class = crazy_diamond.MACHINE if c.machine else crazy_diamond.HUMAN
            wanted = (author != me and (not cfg.comment_authors or author in cfg.comment_authors)
                      and cfg.replies.classes[author_class].wants(c.text))
            if wanted and (known is None or c.updated_at > known):
                entry = {"id": c.id, "type": c.type, "author": c.author, "class": author_class, "url": c.url,
                         "updated_at": c.updated_at, "edited": known is not None}
                entry.update({k: v for k, v in (("thread_id", c.thread_id), ("path", c.path)) if v})
                targets.append(entry)
            comments[c.id] = max(c.updated_at, known or "")
        if targets:
            digest = hashlib.sha1(",".join(f"{t['id']}@{t['updated_at']}" for t in targets).encode()).hexdigest()
            found.append(("comment", digest[:12], {"comments": targets}))

        excluded = crazy_diamond.is_excluded(cfg, pr)
        if not excluded and pr.key in blocked:
            if mergeable == "CONFLICTING":
                mergeable = prev.get("mergeable", "UNKNOWN")
            failing, comments = [], prev_comments
        elif not excluded:
            events += [event(pr, kind, cfg.actions[kind], disc, detail) for kind, disc, detail in found
                       if cfg.actions[kind] != crazy_diamond.IGNORE]
        new_seen[pr.key] = {"url": pr.url, "title": pr.title, "head_sha": pr.head_sha, "mergeable": mergeable,
                            "ci": {"sha": pr.head_sha, "reported": sorted(reported | set(failing))},
                            "comments": comments}
    return events, new_seen


def add_replies(replies, events):
    """Puts on each comment of each comment event the replies its worker may make, {kind: value}. Checks the
    org/team overrides a human author may belong to in one GraphQL call; a GitHub Bot is in no team."""
    comments = [c for e in events if e["kind"] == "comment" for c in e["detail"]["comments"]]
    logins = {c["id"]: crazy_diamond.norm_login(c["author"]) for c in comments}
    asks = sorted({(logins[c["id"]], team) for c in comments if c["class"] == crazy_diamond.HUMAN
                   for team in replies.teams_to_check(logins[c["id"]])})
    member = set()
    if asks:
        fields = "".join(f"\n  t{i}: organization(login: {json.dumps(team.split('/')[0])}) "
                         f"{{ team(slug: {json.dumps(team.split('/')[1])}) {{ members(query: {json.dumps(login)}, "
                         f"first: 100, membership: ALL) {{ nodes {{ login }} }} }} }}"
                         for i, (login, team) in enumerate(asks))
        try:
            data = crazy_diamond.graphql(f"query {{{fields}\n}}", missing_ok=True)
        except crazy_diamond.GhError as e:
            if e.kind != "api":
                raise
            raise crazy_diamond.GhError("config", f"replies.overrides: cannot read team members "
                                                  f"(gh needs the read:org scope): {e.message}") from None
        for i, (login, team) in enumerate(asks):
            found = (data.get(f"t{i}") or {}).get("team")
            if found is None:
                raise crazy_diamond.GhError("config", f"replies.overrides.{team}: team not found or no access "
                                                      "(gh needs the read:org scope)")
            if any(crazy_diamond.norm_login(m.get("login")) == login for m in crazy_diamond.nodes(found["members"])):
                member.add((login, team))
    for c in comments:
        login = logins[c["id"]]
        c["replies"] = replies.policy(c["class"], login, {team for who, team in member if who == login})


def confirm_missing(cfg, seen_prs, new_seen):
    """Adds to new_seen the PRs the search missed that are still open; prints the ones that closed."""
    missing = [k for k in seen_prs if k not in new_seen]
    asked = []
    for key in missing:
        repo, number = key.rsplit("#", 1)
        if repo in cfg.repositories:
            asked.append((key, repo, int(number)))
        else:
            print(f"dropped: {key} (its repository is no longer configured)")
    if not asked:
        return
    fields = "".join(f'\n  p{i}: repository(owner: "{split_repo(repo)[0]}", name: "{split_repo(repo)[1]}") '
                     f"{{ pullRequest(number: {n}) {{ state }} }}" for i, (_, repo, n) in enumerate(asked))
    data = crazy_diamond.graphql(f"query {{{fields}\n}}", missing_ok=True)
    for i, (key, _, _) in enumerate(asked):
        pull = (data.get(f"p{i}") or {}).get("pullRequest")
        if pull and pull.get("state") == "OPEN":
            new_seen[key] = seen_prs[key]
        else:
            print(f"closed: {key}")


def age(path):
    try:
        return time.time() - os.path.getmtime(path)
    except FileNotFoundError:
        return None


def busy(state):
    """True while a run holds processing.json or is about to claim pending.json; drops a stale processing.json."""
    processing = age(state.processing)
    if processing is not None:
        if processing < BUSY_PROCESSING_SECONDS:
            return True
        crazy_diamond.remove(state.processing)
    pending = age(state.pending)
    return pending is not None and pending < BUSY_PENDING_SECONDS


def run(cfg, state, home, agent=None):
    """Returns 0 or 1, or raises Stop."""
    if busy(state):
        print("busy: a run is in progress or about to start")
        return 1
    try:
        crazy_diamond.resolve_worker_launch(cfg, home, (), agent=agent)
    except crazy_diamond.ConfigError as e:
        raise Stop("config", str(e)) from None
    now = crazy_diamond.utcnow()
    query, q, aliases = search_query(cfg)
    try:
        data = crazy_diamond.graphql(query, {"q": q}, repo_aliases=aliases)
        search = data.get("search") or {}
        prs = [crazy_diamond.parse_pr(n) for n in search.get("nodes") or [] if n and "number" in n]
        if (search.get("issueCount") or 0) > crazy_diamond.MAX_PRS:
            print(f"warning: {search['issueCount']} open PRs; watching the {crazy_diamond.MAX_PRS} most recently updated")
        seen = crazy_diamond.read_json(state.seen)
        prev_heads = (crazy_diamond.read_json(state.heads) or {}).get("prs") or {}
        heads = track_heads(prev_heads, prs, now)
        holds = (crazy_diamond.read_json(state.holds) or {}).get("holds") or {}
        if seen is None:
            _, new_seen = plan(cfg, data["viewer"]["login"], {}, prs)
            write_heads(state, heads, new_seen)
            crazy_diamond.write_json(state.seen, {"baseline_at": now.isoformat(), "prs": new_seen})
            print(f"baseline: recorded {len(new_seen)} PRs; only changes from now on wake the agent")
            return 1
        blocked = {pr.key for pr in prs if crazy_diamond.blocked(cfg, pr.key, pr.head_ref, heads[pr.key], holds, now)}
        events, new_seen = plan(cfg, data["viewer"]["login"], seen.get("prs") or {}, prs, blocked)
        add_replies(cfg.replies, events)
        confirm_missing(cfg, seen.get("prs") or {}, new_seen)
    except crazy_diamond.GhError as e:
        raise Stop(e.kind, e.message) from None
    heads = {**prev_heads, **heads}  # a PR the search missed that is still open keeps its entry
    events += expired_holds(holds, now)

    stale = (crazy_diamond.read_json(state.pending) or {}).get("events", [])
    keys = {e["key"] for e in events}
    events = [e for e in stale if e["key"] not in keys] + events

    workers = crazy_diamond.live_workers(crazy_diamond.read_json(state.workers, {}) or {}, new_seen)
    running = sum(1 for r in workers.values() if r.get("state") == crazy_diamond.RUNNING)
    queued = {k: r for k, r in workers.items() if r.get("state") == crazy_diamond.QUEUED}
    ready = [k for k, r in queued.items()
             if not crazy_diamond.blocked(cfg, k, r["head_ref"], heads.get(k), holds, now)]
    startable = min(len(ready), max(0, cfg.max_parallel_workers - running))
    seen = dict(seen, prs=new_seen)
    # heads.json first: a crash before seen.json must not leave state.py next gating on an older moved_at
    write_heads(state, heads, new_seen)
    if not events and not startable:
        crazy_diamond.write_json(state.seen, seen)
        crazy_diamond.remove(state.pending)
        print("nothing to do")
        return 1
    queued_kinds = {k: [e["kind"] for e in r.get("events", [])] for k, r in queued.items()}
    pending_kinds = {}
    for ev in events:
        if "pr" in ev and ev.get("action") != crazy_diamond.NOTIFY:
            pending_kinds.setdefault(ev["pr"]["key"], []).append(ev["kind"])
    try:
        launches = {
            pr_key: crazy_diamond.resolve_worker_launch(cfg, home, queued_kinds.get(pr_key, []) + kinds, agent=agent)
            for pr_key, kinds in pending_kinds.items()
        }
    except crazy_diamond.ConfigError as e:
        raise Stop("config", str(e)) from None
    events = [
        {
            **{k: v for k, v in ev.items() if k not in ("worker_model", "worker_start_args")},
            **(launches[ev["pr"]["key"]] if "pr" in ev and ev.get("action") != crazy_diamond.NOTIFY else {}),
        }
        for ev in events
    ]
    crazy_diamond.write_json(state.pending, {"generated_at": crazy_diamond.now_iso(), "events": events,
                                   "workers": {"running": running, "queued": len(queued),
                                               "max": cfg.max_parallel_workers, "startable": startable}})
    crazy_diamond.write_json(state.seen, seen)  # after pending.json: a crash in between repeats events, never loses them
    print(f"pending: {len(events)} events, {startable} queued to start -> {state.pending}")
    return 0


def write_heads(state, heads, new_seen):
    crazy_diamond.write_json(state.heads, {"prs": {k: heads[k] for k in new_seen if k in heads}})


def record_stop(state, stop):
    previous = crazy_diamond.read_json(state.stop) or {}
    same = previous.get("code") == stop.code and previous.get("message") == stop.message
    crazy_diamond.write_json(state.stop, {"code": stop.code, "kind": stop.kind, "message": stop.message,
                                "since": previous["since"] if same else crazy_diamond.now_iso(),
                                "reported": bool(previous.get("reported")) if same else False})


def main(argv):
    home, rest = crazy_diamond.home_arg(argv)
    agent, rest = crazy_diamond.agent_arg(rest)
    if rest:
        return crazy_diamond.usage_exit("usage: precheck.py [--home DIR] [--agent ID]")
    state = crazy_diamond.State(os.path.join(home, crazy_diamond.DEFAULT_STATE_DIR))
    try:
        try:
            cfg = crazy_diamond.load_config(home)
        except crazy_diamond.ConfigError as e:
            raise Stop("config", str(e)) from None
        state = crazy_diamond.State(cfg.state_dir)
        code = run(cfg, state, home, agent=agent)
    except Stop as e:
        record_stop(state, e)
        line = f"stopped ({e.code} {e.kind}): {e.message}"
        print(line)
        print(line, file=sys.stderr)
        return e.code
    crazy_diamond.remove(state.stop)
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
