#!/usr/bin/env python3
"""Finds your open PRs that need read-only verification and writes <state>/pending.json.

    precheck.py [--home DIR] [--agent ID] [--skills-home DIR]

One `gh api graphql` call reads the newest open PRs you authored in the configured repositories.
PRs are filtered by exclude rules, require_ci_green, path_globs (fetching paginated PR files only
when a PR has more than 100 changed files), and whether an immutable artifact already exists for
the PR's current head_sha.

Before querying PRs, when the Coding Agent is known (claude, antigravity, or codex), precheck
verifies that each enabled pstack skill exists under the agent's skill/plugin directories
(--skills-home, MOODY_BLUES_SKILLS_HOME, or HOME). When any skill is missing, it records
<state>/missing_skills.json and writes pending.json with `prs: []` and `missing_skills` once
until `state.py ack-missing-skills` marks it reported or the missing set changes.

Exit codes: 0 wrote pending.json; 1 nothing to do or busy; 2 usage; 10 config;
11 gh auth; 12 GitHub API or gh failure. A stop (10 and up) is printed as
`stopped (<code> <kind>): <message>` and written to <state>/stop.json.
"""
import json
import os
import sys
import time

import moody_blues

BUSY_PROCESSING_SECONDS = 60 * 60
BUSY_PENDING_SECONDS = 15 * 60
STOP_CODES = {"config": 10, "auth": 11, "api": 12}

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


def busy(state):
    """True while a run holds processing.json or is about to claim pending.json."""
    processing = age(state.processing)
    if processing is not None:
        if processing < BUSY_PROCESSING_SECONDS:
            return True
        moody_blues.remove(state.processing)
    pending = age(state.pending)
    return pending is not None and pending < BUSY_PENDING_SECONDS


def select_prs(cfg, prs, fetch_files_fn=moody_blues.fetch_pr_files):
    """Filters PRs by exclude, require_ci_green, path_globs, and existing immutable artifacts."""
    selected = []
    for pr in prs:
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


def check_missing_skills(cfg, state, worker_launch, skills_home):
    """Returns None to proceed, 0 if pending.json was written with missing_skills, or 1 if already reported."""
    agent = (worker_launch.get("worker_model") or {}).get("agent")
    if not agent:
        return None
    effective_home = moody_blues.resolve_skills_home(skills_home)
    missing, searched = moody_blues.find_missing_skills(agent, cfg.enabled_skills(), effective_home)
    if not missing:
        moody_blues.remove(state.missing_skills)
        return None
    sorted_missing = sorted(missing)
    prev = moody_blues.read_json(state.missing_skills) or {}
    same = prev.get("agent") == agent and sorted(prev.get("skills") or []) == sorted_missing
    if same and prev.get("reported"):
        moody_blues.remove(state.pending)
        print(f"missing skills already reported for {agent}: {', '.join(missing)}")
        return 1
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
    moody_blues.write_json(state.pending, payload)
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


def run(cfg, state, home, agent=None, skills_home=None):
    """Returns 0 or 1, or raises Stop."""
    if busy(state):
        print("busy: a run is in progress or about to start")
        return 1
    try:
        worker_launch = moody_blues.resolve_worker_launch(cfg, home, agent=agent)
    except moody_blues.ConfigError as e:
        raise Stop("config", str(e)) from None

    skill_rc = check_missing_skills(cfg, state, worker_launch, skills_home)
    if skill_rc is not None:
        return skill_rc

    query, q, aliases = search_query(cfg)
    try:
        data = moody_blues.graphql(query, {"q": q}, repo_aliases=aliases)
        search = data.get("search") or {}
        prs = [moody_blues.parse_pr(n) for n in search.get("nodes") or [] if n and "number" in n]
        if (search.get("issueCount") or 0) > moody_blues.MAX_PRS:
            print(
                f"warning: {search['issueCount']} open PRs; checking the {moody_blues.MAX_PRS} most recently updated",
                file=sys.stderr,
            )
        selected = select_prs(cfg, prs)
    except moody_blues.GhError as e:
        raise Stop(e.kind, e.message) from None
    except moody_blues.ArtifactError as e:
        raise Stop("api", str(e)) from None

    if not selected:
        moody_blues.remove(state.pending)
        print("nothing to do")
        return 1

    payload = {
        "generated_at": moody_blues.now_iso(),
        "prs": [pr.to_dict() for pr in selected],
        "checks": dict(cfg.checks),
        "skills": list(cfg.enabled_skills()),
        "artifacts_dir": cfg.artifacts_dir,
        "max_parallel_workers": cfg.max_parallel_workers,
        **worker_launch,
    }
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
    if rest:
        return moody_blues.usage_exit("usage: precheck.py [--home DIR] [--agent ID] [--skills-home DIR]")
    state = moody_blues.State.from_dir(os.path.join(home, moody_blues.DEFAULT_STATE_DIR))
    try:
        try:
            cfg = moody_blues.load_config(home)
        except moody_blues.ConfigError as e:
            raise Stop("config", str(e)) from None
        state = moody_blues.State.from_dir(cfg.state_dir)
        code = run(cfg, state, home, agent=agent, skills_home=skills_home)
    except Stop as e:
        record_stop(state, e)
        line = f"stopped ({e.code} {e.kind}): {e.message}"
        print(line)
        print(line, file=sys.stderr)
        return e.code
    moody_blues.remove(state.stop)
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
