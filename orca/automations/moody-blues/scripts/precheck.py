#!/usr/bin/env python3
"""Finds your open PRs that need read-only verification and writes <state>/pending.json.

    precheck.py [--home DIR] [--agent ID] [--skills-home DIR] [--dry-run]

One `gh api graphql` call reads the newest open PRs you authored in the configured repositories.
PRs are filtered by baseline recorded head_sha (<state>/seen.json), exclude rules, require_ci_green,
path_globs (fetching paginated PR files only when a PR has more than 100 changed files), and whether
an immutable artifact already exists for the PR's current head_sha. turns.py then decides which of them may be
verified now: a stack goes from the bottom up. A PR whose own diff is the verified one gets its artifact here,
without a worker (carry_over.py). The others go to pending.json when a worker slot is free.

What crazy-diamond will still do on the PRs is in the file `crazy_diamond_outlook` names. While that cannot be read, the
PRs it matters for wait. <state>/outlook_unreadable.json says since when, and after 30 minutes pending.json has
`outlook_unreadable`, next to the PRs that may start (maybe none), until `state.py ack-outlook-unreadable`.

It asks Orca about the workers that workers.json says run (worker_runs.py), so that a worker that died holds neither a
slot nor its PR.

Before querying PRs, when the Coding Agent is known (claude, antigravity, or codex), precheck
verifies that each enabled pstack skill exists under the agent's skill/plugin directories
(--skills-home, MOODY_BLUES_SKILLS_HOME, or HOME). When any skill is missing, it records
<state>/missing_skills.json and writes pending.json with `prs: []` and `missing_skills` once
until `state.py ack-missing-skills` marks it reported or the missing set changes. This runs before
baseline recording so a missing skill never writes <state>/seen.json.

When <state>/seen.json does not exist, the first run records every open PR's current head_sha
(including excluded, non-green, and path_globs-unmatched PRs) into <state>/seen.json and wakes
nobody (exit 1). On subsequent runs, PRs whose head_sha matches <state>/seen.json are skipped,
while new PRs and PRs whose head_sha moved are evaluated normally. --dry-run skips writing or
removing state files.

Exit codes: 0 wrote pending.json (with --dry-run: it would be written); 1 nothing to do, busy, or
baseline recorded; 2 usage; 10 config; 11 gh auth; 12 GitHub API or gh failure. A stop (10 and up) is
printed as `stopped (<code> <kind>): <message>` and written to <state>/stop.json.
"""
import dataclasses
import datetime
import json
import os
import sys
import time

import carry_over
import moody_blues
import turns
import worker_runs

BUSY_PENDING_SECONDS = 15 * 60
# For all comparisons of one run together. The Automation kills the precheck after 60 seconds, and a killed one starts
# nothing at all.
CARRY_OVER_SECONDS = 15
STOP_CODES = {"config": 10, "auth": 11, "api": 12}
_MISSING = object()

PR_FIELDS = f"""
      number url title isDraft isCrossRepository headRefName headRefOid baseRefName baseRef {{ target {{ oid }} }}
      repository {{ nameWithOwner }}
      labels(first: 20) {{ nodes {{ name }} }}
      commits(last: 1) {{ nodes {{ commit {{ oid statusCheckRollup {{ state
        contexts(first: {moody_blues.MAX_CONTEXTS}) {{ totalCount nodes {{ __typename
          ... on CheckRun {{ name conclusion status detailsUrl }}
          ... on StatusContext {{ context state targetUrl }} }} }} }} }} }} }}
      files(first: {moody_blues.MAX_FILES}) {{ totalCount nodes {{ path }} }}"""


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
    """(query, search string, {alias: repo}) for the one GraphQL call."""
    aliases = {f"r{i}": repo for i, repo in enumerate(cfg.repositories)}
    checks = "".join(
        f'\n  {a}: repository(owner: "{split_repo(r)[0]}", name: "{split_repo(r)[1]}") {{ nameWithOwner }}'
        for a, r in aliases.items()
    )
    query = (
        f"query($q: String!) {{\n  viewer {{ login }}{checks}\n"
        f"  search(query: $q, type: ISSUE, first: {moody_blues.MAX_PRS}) {{\n    issueCount\n"
        f"    nodes {{ ... on PullRequest {{{PR_FIELDS}\n    }} }}\n  }}\n}}"
    )
    q = "is:pr is:open author:@me archived:false sort:updated-desc " + " ".join(
        f"repo:{r}" for r in cfg.repositories
    )
    return query, q, aliases


def age(path):
    try:
        return time.time() - os.path.getmtime(path)
    except FileNotFoundError:
        return None


def busy(state):
    """True while an agent starts the workers of pending.json, or is about to."""
    pending = age(state.pending)
    return pending is not None and pending < BUSY_PENDING_SECONDS


def parse_seen(data, path):
    """Validates seen.json shape and returns (baseline_at, {pr_key: head_sha})."""
    if not isinstance(data, dict):
        raise Stop("config", f"{path}: seen.json must be an object")
    baseline_at = data.get("baseline_at")
    prs = data.get("prs")
    if not isinstance(baseline_at, str) or not baseline_at.strip():
        raise Stop("config", f"{path}: seen.json missing valid baseline_at")
    if not isinstance(prs, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in prs.items()):
        raise Stop("config", f"{path}: seen.json prs must be a mapping of PR key to head_sha")
    return baseline_at, dict(prs)


def prune_seen(seen_prs, prs, *, complete):
    """Drops PRs whose head_sha moved, and (when all open PRs were returned) closed PRs."""
    by_key = {pr.key: pr.head_sha for pr in prs}
    return {
        key: sha
        for key, sha in seen_prs.items()
        if (key in by_key and by_key[key] == sha) or (not complete and key not in by_key)
    }


def check_workers(cfg, workers, answers, now):
    """workers.json without the records that are settled. A worker that ended without an artifact for its head leaves a
    failed record, so that its slot is free and the PR gets another worker."""
    kept = {}
    for key, record in workers.items():
        repo, number = key.rsplit("#", 1)
        if os.path.lexists(moody_blues.artifact_path(cfg.artifacts_dir, repo, int(number), record["head_sha"])):
            continue
        if record["state"] == moody_blues.RUNNING:
            record, why = worker_runs.check(record, answers, now)
            if why:
                record = moody_blues.failed_record(record, now)
                print(f"verified again: {key}: {why}", file=sys.stderr)
        kept[key] = record
    return kept


def track_heads(prev_heads, prs, now):
    heads = {}
    for pr in prs:
        prev = prev_heads.get(pr.key) or {}
        heads[pr.key] = prev if prev.get("head_sha") == pr.head_sha else {
            "head_sha": pr.head_sha, "seen_at": now.isoformat(), "moves": None, "needs_worker": None}
    return heads


def track_unreadable(state, crazy, path, now, *, dry_run):
    """(crazy, what the owner has to hear or None). An Unreadable gets the time since which it has been so without a
    break, from outlook_unreadable.json."""
    with moody_blues.locked(state):
        if not isinstance(crazy, turns.Unreadable):
            if not dry_run:
                moody_blues.remove(state.outlook_unreadable)
            return crazy, None
        print(f"warning: crazy-diamond's {path} cannot be read: {crazy.why}", file=sys.stderr)
        known = moody_blues.read_json(state.outlook_unreadable) or {"since": now.isoformat(), "reported": False}
        crazy = dataclasses.replace(crazy, since=datetime.datetime.fromisoformat(known["since"]))
        told = {"since": known["since"], "why": crazy.why, "path": path}
        if not dry_run:
            moody_blues.write_json(state.outlook_unreadable, {**told, "reported": known["reported"]})
    return crazy, told if crazy.is_long(now) and not known["reported"] else None


def take_turns(cfg, prs, seen_prs, workers, heads, crazy, now, *, carry):
    """The Turns of this run, after every PR that may be verified now and can do without a worker got its artifact. With
    carry False nothing is compared or saved. heads gets why each PR that was compared needs a worker."""
    by_key = {pr.key: pr for pr in prs}
    standings = {
        key: turns.standing(cfg, pr, seen_sha=seen_prs.get(key), record=workers.get(key),
                            seen_at=datetime.datetime.fromisoformat(heads[key]["seen_at"]), now=now)
        for key, pr in by_key.items()}
    decided, findings_saved, undecided = {}, {}, {}
    if isinstance(crazy, turns.CrazyDiamond):
        decided = crazy.decided
        findings_saved = {key: turns.findings_saved_at(cfg.artifacts_dir, pr) for key, pr in by_key.items()}
    elif isinstance(crazy, turns.Unreadable):
        undecided = {key: ids for key, pr in by_key.items() if standings[key] == turns.READY
                     and heads[key]["needs_worker"] is None and (ids := carry_over.maybe_decided(cfg, pr))}
    board = turns.Turns(prs=by_key, standings=standings, records=workers, heads=heads, crazy=crazy,
                        findings_saved=findings_saved, undecided=undecided, now=now)
    board.note_moves()
    compared, stop_at = 0, time.monotonic() + CARRY_OVER_SECONDS
    while carry:
        key = next((k for k in board.ready() if heads[k]["needs_worker"] is None), None)
        if key is None or (compared and time.monotonic() > stop_at):
            break
        compared += 1
        why = carry_over.carry_over(cfg, by_key[key], decided.get(key) or {}, stop_at)
        if why and compared > 1 and time.monotonic() > stop_at:
            break  # it got no fair share of the time, and is the first in the next run
        heads[key]["needs_worker"] = why
        print(f"{key}: {'carried over to the new head' if why is None else f'needs a worker: {why}'}", file=sys.stderr)
        if why is None:
            board.standings[key] = turns.VERIFIED
            board.note_moves()
    return board


def check_missing_skills(cfg, state, worker_launch, skills_home, dry_run=False):
    """Returns None to proceed, 0 if pending.json was written with missing_skills, or 1 if already reported."""
    agent = (worker_launch.get("worker_model") or {}).get("agent")
    if not agent:
        return None
    effective_home = moody_blues.resolve_skills_home(skills_home)
    missing, searched = moody_blues.find_missing_skills(agent, cfg.enabled_skills(), effective_home)
    if not missing:
        if not dry_run:
            moody_blues.remove(state.missing_skills)
        return None
    sorted_missing = sorted(missing)
    prev = moody_blues.read_json(state.missing_skills) or {}
    same = prev.get("agent") == agent and sorted(prev.get("skills") or []) == sorted_missing
    if same and prev.get("reported"):
        if not dry_run:
            moody_blues.remove(state.pending)
        print(f"missing skills already reported for {agent}: {', '.join(missing)}")
        return 1
    if not dry_run:
        moody_blues.write_json(
            state.missing_skills,
            {
                "agent": agent,
                "skills": sorted_missing,
                "searched": searched,
                "since": prev["since"] if same and prev.get("since") else moody_blues.now_iso(),
                "reported": False,
            },
        )
    payload = {
        "generated_at": moody_blues.now_iso(),
        "prs": [],
        "checks": dict(cfg.checks),
        "skills": list(cfg.enabled_skills()),
        "artifacts_dir": cfg.artifacts_dir,
        "max_parallel_workers": cfg.max_parallel_workers,
        "missing_skills": {
            "agent": agent,
            "skills": missing,
            "searched": searched,
        },
        **worker_launch,
    }
    if not dry_run:
        moody_blues.write_json(state.pending, payload)
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


def run(cfg, state, home, agent=None, skills_home=None, dry_run=False):
    """Returns 0 or 1, or raises Stop."""
    if busy(state):
        print("busy: a run is about to start workers")
        return 1
    try:
        worker_launch = moody_blues.resolve_worker_launch(cfg, home, agent=agent, check_quota=False)
    except moody_blues.ConfigError as e:
        raise Stop("config", str(e)) from None

    skill_rc = check_missing_skills(cfg, state, worker_launch, skills_home, dry_run=dry_run)
    if skill_rc is not None:
        return skill_rc

    try:
        seen_raw = moody_blues.read_json(state.seen, default=_MISSING)
    except ValueError as e:
        raise Stop("config", f"{state.seen}: invalid JSON: {e}") from None
    except OSError as e:
        raise Stop("config", f"{state.seen}: cannot read: {e}") from None
    if seen_raw is not _MISSING:
        baseline_at, seen_prs = parse_seen(seen_raw, state.seen)
    else:
        baseline_at, seen_prs = None, None

    now = moody_blues.utcnow()
    running = [r for r in (moody_blues.read_json(state.workers) or {}).values() if r["state"] == moody_blues.RUNNING]
    answers = worker_runs.ask_orca(running, now)
    query, q, aliases = search_query(cfg)
    try:
        data = moody_blues.graphql(query, {"q": q}, repo_aliases=aliases)
        search = data.get("search")
        if not isinstance(search, dict):
            raise Stop("api", "GitHub GraphQL response missing search object")
        prs = [moody_blues.parse_pr(n) for n in search.get("nodes") or [] if n and "number" in n]
        raw_count = search.get("issueCount")
        has_count = isinstance(raw_count, int) and not isinstance(raw_count, bool)
        if has_count and raw_count > moody_blues.MAX_PRS:
            print(
                f"warning: {raw_count} open PRs; checking the {moody_blues.MAX_PRS} most recently updated",
                file=sys.stderr,
            )
        if seen_raw is _MISSING:
            baseline_prs = {pr.key: pr.head_sha for pr in prs}
            if not dry_run:
                moody_blues.write_json(state.seen, {"baseline_at": moody_blues.now_iso(), "prs": baseline_prs})
                moody_blues.remove(state.pending)
                print(
                    f"baseline: recorded {len(baseline_prs)} PRs; "
                    "only new PRs or new commits from now on wake the agent"
                )
            else:
                print(
                    f"baseline (dry-run): would record {len(baseline_prs)} PRs; "
                    "only new PRs or new commits from now on wake the agent"
                )
            return 1

        complete = has_count and raw_count <= moody_blues.MAX_PRS
        with moody_blues.locked(state):
            workers = check_workers(cfg, moody_blues.read_json(state.workers) or {}, answers, now)
            by_key = {pr.key: pr for pr in prs}
            workers = {key: r for key, r in workers.items() if r["state"] == moody_blues.RUNNING or (
                by_key[key].head_sha == r["head_sha"] if key in by_key else not complete)}
            if not dry_run:
                moody_blues.write_json(state.workers, workers)
        heads = track_heads((moody_blues.read_json(state.heads) or {}).get("prs") or {}, prs, now)
        path = cfg.crazy_diamond_outlook
        crazy, unreadable = track_unreadable(state, turns.read_crazy_diamond(path, now), path, now, dry_run=dry_run)
        board = take_turns(cfg, prs, seen_prs, workers, heads, crazy, now, carry=not dry_run)
        ready = [by_key[key] for key in board.ready() if dry_run or heads[key]["needs_worker"]]
    except moody_blues.GhError as e:
        raise Stop(e.kind, e.message) from None
    except moody_blues.ArtifactError as e:
        raise Stop("api", str(e)) from None

    pruned_seen = prune_seen(seen_prs, prs, complete=complete)
    free_slots = cfg.max_parallel_workers - sum(r["state"] == moody_blues.RUNNING for r in workers.values())
    if not dry_run:
        said = board.waiting(free_slots)
        moody_blues.write_json(state.heads, {"checked_at": now.isoformat(), "prs": {
            key: dict(head, waiting=said[key]) for key, head in heads.items()}})
        if pruned_seen != seen_prs:
            moody_blues.write_json(state.seen, {"baseline_at": baseline_at, "prs": pruned_seen})

    starting = ready if free_slots > 0 else []
    if not starting and not unreadable:
        if not dry_run:
            moody_blues.remove(state.pending)
        print(f"nothing to do: {len(ready)} PRs may be verified, {max(0, free_slots)} worker slots are free")
        return 1

    prs_payload = []
    for pr in starting:
        review_mode, previous_sha = moody_blues.resolve_review_mode(
            cfg.artifacts_dir, pr.repo, pr.number, pr.head_sha
        )
        prs_payload.append(dict(pr.to_dict(review_mode=review_mode, previous_sha=previous_sha),
                                needs_worker=heads[pr.key]["needs_worker"]))

    try:
        worker_launch = moody_blues.resolve_worker_launch(cfg, home, agent=agent)
    except moody_blues.ConfigError as e:
        raise Stop("config", str(e)) from None

    payload = {
        "generated_at": moody_blues.now_iso(),
        "prs": prs_payload,
        "checks": dict(cfg.checks),
        "skills": list(cfg.enabled_skills()),
        "artifacts_dir": cfg.artifacts_dir,
        "max_parallel_workers": cfg.max_parallel_workers,
        **({"outlook_unreadable": unreadable} if unreadable else {}),
        **worker_launch,
    }
    if not dry_run:
        moody_blues.write_json(state.pending, payload)
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


def record_stop(state, stop):
    previous = moody_blues.read_json(state.stop) or {}
    same = previous.get("code") == stop.code and previous.get("message") == stop.message
    moody_blues.write_json(
        state.stop,
        {
            "code": stop.code,
            "kind": stop.kind,
            "message": stop.message,
            "since": previous["since"] if same else moody_blues.now_iso(),
            "reported": bool(previous.get("reported")) if same else False,
        },
    )


def main(argv):
    home, rest = moody_blues.home_arg(argv)
    agent, rest = moody_blues.agent_arg(rest)
    skills_home, rest = moody_blues.skills_home_arg(rest)
    dry_run, rest = moody_blues.dry_run_arg(rest)
    if rest:
        return moody_blues.usage_exit(
            "usage: precheck.py [--home DIR] [--agent ID] [--skills-home DIR] [--dry-run]"
        )
    state = moody_blues.State.from_dir(os.path.join(home, moody_blues.DEFAULT_STATE_DIR))
    try:
        try:
            cfg = moody_blues.load_config(home)
        except moody_blues.ConfigError as e:
            raise Stop("config", str(e)) from None
        state = moody_blues.State.from_dir(cfg.state_dir)
        code = run(cfg, state, home, agent=agent, skills_home=skills_home, dry_run=dry_run)
    except Stop as e:
        if not dry_run:
            record_stop(state, e)
        line = f"stopped ({e.code} {e.kind}): {e.message}"
        print(line)
        print(line, file=sys.stderr)
        return e.code
    if not dry_run:
        moody_blues.remove(state.stop)
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
