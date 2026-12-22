#!/usr/bin/env python3
"""Finds your open PRs that need read-only verification and writes <state>/pending.json.

    precheck.py [--home DIR] [--agent ID] [--skills-home DIR] [--dry-run]

One `gh api graphql` call reads the newest open PRs you authored in the configured repositories.
PRs are filtered by baseline recorded head_sha (<state>/seen.json), exclude rules, require_ci_green,
path_globs (fetching paginated PR files only when a PR has more than 100 changed files), and whether
an immutable artifact already exists for the PR's current head_sha.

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

Exit codes: 0 wrote pending.json (with --dry-run: PRs would be selected); 1 nothing to do, busy, or
baseline recorded; 2 usage; 10 config; 11 gh auth; 12 GitHub API or gh failure. A stop (10 and up) is
printed as `stopped (<code> <kind>): <message>` and written to <state>/stop.json.
"""
import json
import os
import sys
import time

import moody_blues

BUSY_PROCESSING_SECONDS = 60 * 60
BUSY_PENDING_SECONDS = 15 * 60
STOP_CODES = {"config": 10, "auth": 11, "api": 12}
_MISSING = object()

PR_FIELDS = f"""
      number url title isDraft headRefName headRefOid baseRefName baseRef {{ target {{ oid }} }}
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


def busy(state, clear_stale=True):
    """True while a run holds processing.json or is about to claim pending.json."""
    processing = age(state.processing)
    if processing is not None:
        if processing < BUSY_PROCESSING_SECONDS:
            return True
        if clear_stale:
            moody_blues.remove(state.processing)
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


def select_prs(cfg, prs, seen_prs=None, fetch_files_fn=moody_blues.fetch_pr_files):
    """Filters PRs by baseline seen SHAs, exclude, require_ci_green, path_globs, and existing artifacts."""
    selected = []
    for pr in prs:
        if seen_prs is not None and seen_prs.get(pr.key) == pr.head_sha:
            continue
        if moody_blues.is_excluded(cfg, pr):
            continue
        if cfg.require_ci_green and pr.ci != "green":
            continue
        if cfg.path_globs:
            files = pr.files
            if pr.files_total > len(pr.files):
                files = fetch_files_fn(pr.repo, pr.number)
            if not moody_blues.matches_path_globs(cfg, files):
                continue
        dest = moody_blues.artifact_path(cfg.artifacts_dir, pr.repo, pr.number, pr.head_sha)
        if os.path.lexists(dest):
            continue
        selected.append(pr)
    return selected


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
    if busy(state, clear_stale=not dry_run):
        print("busy: a run is in progress or about to start")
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
        selected = select_prs(cfg, prs, seen_prs=seen_prs)
    except moody_blues.GhError as e:
        raise Stop(e.kind, e.message) from None
    except moody_blues.ArtifactError as e:
        raise Stop("api", str(e)) from None

    complete = has_count and raw_count <= moody_blues.MAX_PRS
    pruned_seen = prune_seen(seen_prs, prs, complete=complete)
    seen_changed = pruned_seen != seen_prs

    if not selected:
        if not dry_run:
            if seen_changed:
                moody_blues.write_json(state.seen, {"baseline_at": baseline_at, "prs": pruned_seen})
            moody_blues.remove(state.pending)
        print("nothing to do")
        return 1

    prs_payload = []
    for pr in selected:
        review_mode, previous_sha = moody_blues.resolve_review_mode(
            cfg.artifacts_dir, pr.repo, pr.number, pr.head_sha
        )
        prs_payload.append(pr.to_dict(review_mode=review_mode, previous_sha=previous_sha))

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
        **worker_launch,
    }
    if not dry_run:
        moody_blues.write_json(state.pending, payload)
        if seen_changed:
            moody_blues.write_json(state.seen, {"baseline_at": baseline_at, "prs": pruned_seen})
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
