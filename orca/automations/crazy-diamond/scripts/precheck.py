#!/usr/bin/env python3
"""Finds changes on your open PRs without running a model, and writes <state>/pending.json.

    precheck.py [--home DIR] [--agent ID]

One `gh api graphql` call reads the newest open PRs you authored in the configured repositories. A conflict,
a CI failure not reported yet for the head commit, a new or edited comment, and (when `verifier_artifacts_dir`
is configured) a verifier artifact for the head commit with blocking findings or suggestions left to triage each
become an event with the action the config names. Only comments that replies' include and exclude let through
count, and each carries the replies its worker may make; a second call checks team membership only when an
org/team override needs it. The first run records what is there now and wakes nobody.

At a round limit the owner is told once, except when only suggestions are waiting: those go to
verifier-triage.jsonl as not_triaged. When a verified head has past findings, or has findings but nothing for a
worker, it publishes the verification-triage on that commit (standing_triage.py).

A PR that is held (state.py hold) wakes nobody: its changes stay unrecorded and fire on the first run after the hold.
A hold that has run out becomes a hold_expired event. While checks run on a head, its CI failures wait in the same way,
for 6 hours at most, so that one event has them all. Those of a head that a running worker made wait for its end.

It asks Orca about the workers that workers.json says run (worker_runs.py). The PR of a worker that ended without its
report handled is queued again, and after too many of them it goes to the owner as a worker_lost event. The PR of a
worker that stopped because someone else pushed is queued again too, with the changes that are still there.

It writes outlook.json for moody-blues once all its other files are written (outlook.py).

Exit codes: 0 wrote pending.json; 1 nothing to do, busy, or baseline recorded; 2 usage; 10 config;
11 gh auth; 12 GitHub API or gh failure. A stop (10 and up) is printed as `stopped (<code> <kind>): <message>`
and written to <state>/stop.json.
"""
import hashlib
import json
import os
import random
import sys
import time

import crazy_diamond
import outlook
import pr_stack
import standing_triage
import verifier_triage
import worker_runs

BUSY_PROCESSING_SECONDS = 60 * 60
BUSY_PENDING_SECONDS = 15 * 60
PUBLISH_TIMEOUT_SECONDS = 10
STOP_CODES = {"config": 10, "auth": 11, "api": 12}

AUTHOR = "author { __typename login }"
PR_FIELDS = f"""
      number url title isDraft isCrossRepository mergeable headRefName headRefOid baseRefName baseRef {{ target {{ oid }} }}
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
    """heads.json's prs for the PRs the search returned: checks_since is when checks were first seen running on this
    head, and unknown_since when GitHub first did not know whether it has a conflict, both without a break until now."""
    heads = {}
    for pr in prs:
        prev = prev_heads.get(pr.key) or {}

        def since(field, on):
            return ((prev.get("head_sha") == pr.head_sha and prev.get(field)) or now.isoformat()) if on else None

        heads[pr.key] = {"head_sha": pr.head_sha, "base_ref": pr.base_ref, "base_sha": pr.base_sha,
                         "head_ref": None if pr.is_fork else pr.head_ref,
                         "checks_since": since("checks_since", pr.ci_running),
                         "unknown_since": since("unknown_since", pr.mergeable == "UNKNOWN")}
    return heads


def ci_failures_wait(cfg, prs, heads, workers, answers, now):
    """The keys of the PRs whose CI failures wait: for the checks that still run, or for the end of a worker that is on
    another head. That worker fixes only the head it started from, so a failure handed to it would be lost."""
    action = cfg.actions["ci_failed"]

    def worker_on_another_head(pr):
        record = workers.get(pr.key)
        return (action != crazy_diamond.NOTIFY and record is not None and record["state"] == crazy_diamond.RUNNING
                and record.get("start_head_sha") != pr.head_sha and worker_runs.check(record, answers, now)[1] is None)

    def others_run(pr):
        return pr.ci_running and now < crazy_diamond.parse_iso(heads[pr.key]["checks_since"]) + pr_stack.WAIT_LIMIT

    return {pr.key for pr in prs if action != crazy_diamond.IGNORE and not crazy_diamond.is_excluded(cfg, pr)
            and (others_run(pr) or worker_on_another_head(pr))}


def add_due(cfg, prs, heads, new_seen, ci_waits, held_changes, rounds_prs, now):
    """Puts on each heads.json entry what outlook.py cannot see in the other files: whether the PR is excluded, whether
    a failed check starts a worker later, whether a conflict that GitHub still works out would, and whether a change that
    a hold keeps unrecorded would."""
    for pr in prs:
        excluded = crazy_diamond.is_excluded(cfg, pr)
        rounds = (rounds_prs.get(pr.key) or {}).get("rounds") or {}

        def starts_worker(kind):
            return (not excluded and cfg.actions[kind] not in (crazy_diamond.IGNORE, crazy_diamond.NOTIFY)
                    and crazy_diamond.bucket_count(rounds, kind) < cfg.round_limits.limit_for(kind))

        head, now_seen = heads[pr.key], new_seen[pr.key]
        due = None
        if starts_worker("ci_failed"):
            if pr.key in ci_waits and any(c.name not in now_seen["ci"]["reported"] for c in pr.failing):
                due = outlook.CI_FAILED
            elif pr.ci_running:
                due = outlook.CI
        may_conflict = (pr.mergeable == "UNKNOWN" and now_seen["mergeable"] != "CONFLICTING" and starts_worker("conflict")
                        and now < crazy_diamond.parse_iso(head["unknown_since"]) + pr_stack.WAIT_LIMIT)
        head.update(excluded=excluded, due=due, may_conflict=may_conflict, held_change=pr.key in held_changes)


def queue_again(record, why, now):
    """The record of a lost worker, back in its place in the queue."""
    return dict(crazy_diamond.without_run(record, crazy_diamond.QUEUED, now),
                lost=[*record.get("lost", []), {"dispatch": record["dispatch"], "at": now.isoformat(), "why": why}])


def still_stands(ev, pr):
    """True when an event of a worker that stopped is still there on the head this precheck read."""
    if ev["kind"] == "conflict":
        return pr.mergeable != "MERGEABLE"  # UNKNOWN: GitHub works it out again after a push
    return ev["kind"] == "comment" or ev["detail"]["sha"] == pr.head_sha


def queue_moved(cfg, workers, prs, read_at):
    """Queues the PR of each worker that stopped because someone else pushed, in workers, with the changes that still
    stand. read_at is from before prs were read: a worker that stopped later may have seen a newer head than prs has."""
    for pr in prs:
        record = workers.get(pr.key)
        if (not record or record["state"] != crazy_diamond.MOVED
                or read_at < crazy_diamond.parse_iso(record["moved"][-1]["at"])):
            continue
        events = [ev for ev in record["events"] if still_stands(ev, pr)]
        if not events and record.get("lost"):
            events = record["events"]  # the next worker still has to carry up what the lost one may have pushed
        excluded = crazy_diamond.is_excluded(cfg, pr)
        if excluded or not events:
            del workers[pr.key]
            print(f"nothing left to do: {pr.key}: {'excluded' if excluded else 'someone else pushed'}")
            continue
        workers[pr.key] = dict(record, state=crazy_diamond.QUEUED, events=[dict(ev, pr=pr.to_dict()) for ev in events])
        print(f"queued again: {pr.key}: someone else pushed while its worker ran")


def check_workers(cfg, workers, rounds_prs, answers, now):
    """Puts the PR of each lost worker back in the queue, in workers and rounds_prs."""
    for key, record in workers.items():
        if record["state"] != crazy_diamond.RUNNING:
            continue
        workers[key], why = worker_runs.check(record, answers, now)
        if why is None:
            continue
        workers[key] = queue_again(record, why, now)
        # As after `state.py done` without a head: reconcile_rounds_for_pr counts the round if the worker pushed.
        rounds_prs[key] = crazy_diamond.record_worker_completion(
            rounds_prs.get(key), record.get("start_head_sha"), None,
            crazy_diamond.record_buckets(cfg.round_limits, record))
        print(f"queued again: {key}: {why}")


def limited_in_queue(cfg, workers, prs, rounds_prs):
    """The limit_reached events of queued PRs that reached the total limit after their changes were routed, which plan
    never sees again. The record keeps its place until the limit is reset. Notes each in rounds_prs as told. As in plan,
    suggestions alone tell nobody."""
    events = []
    for pr in prs:
        record, entry = workers.get(pr.key), rounds_prs[pr.key]
        if (not record or record["state"] != crazy_diamond.QUEUED or record.get("lost")
                or "total" in entry["limit_notified"] or not outlook.round_limit(cfg, entry)):
            continue
        if all(e["kind"] == "verifier" and not e["detail"]["blocking"] for e in record["events"]):
            continue
        entry["limit_notified"]["total"] = pr.head_sha
        events.append(event(pr, "limit_reached", crazy_diamond.NOTIFY, f"total:{pr.head_sha}", {
            "bucket": "total", "count": crazy_diamond.bucket_count(entry["rounds"], "total"),
            "limit": cfg.round_limits.total, "head_sha": pr.head_sha,
            "blocked_kinds": sorted({e["kind"] for e in record["events"]})}))
    return events


def worker_lost_event(key, record):
    return {"key": f"{key}:worker_lost:{record['lost'][-1]['at']}", "kind": "worker_lost",
            "action": crazy_diamond.NOTIFY, "pr": record["events"][0]["pr"],
            "detail": {"lost": record["lost"], "kinds": sorted({e["kind"] for e in record["events"]})}}


def expired_holds(holds, now):
    return [{"key": f"hold_expired:{hid}@{hold['until']}", "kind": "hold_expired", "action": crazy_diamond.NOTIFY,
             "hold": {k: hold[k] for k in ("repo", "target", "until", "held_at")}}
            for hid, hold in sorted(holds.items()) if crazy_diamond.parse_iso(hold["until"]) <= now]


def plan(cfg, viewer, seen_prs, prs, blocked=frozenset(), ci_waits=frozenset(), round_limits=None, rounds_prs=None,
         verifier_artifacts=None):
    """(events, new seen prs, new limit notifications, leftovers) from the last seen state and the PRs the search
    returned. leftovers is {pr key: bucket} of the PRs whose suggestions a round limit kept from a worker, which
    is not a limit notification. A PR key in blocked fires nothing and leaves what would have fired unrecorded, and one
    in ci_waits does so with its CI failures. Pure: no I/O."""
    round_limits = round_limits if round_limits is not None else cfg.round_limits
    rounds_prs = rounds_prs or {}
    verifier_artifacts = verifier_artifacts or {}
    me = crazy_diamond.norm_login(viewer)
    events, new_seen, new_notified, leftovers = [], {}, {}, {}
    for pr in prs:
        prev = seen_prs.get(pr.key) or {}
        found = []

        mergeable = pr.mergeable if pr.mergeable != "UNKNOWN" else prev.get("mergeable", "UNKNOWN")
        if mergeable == "CONFLICTING" and prev.get("mergeable") != "CONFLICTING":
            found.append(("conflict", pr.head_sha, {}))

        ci = prev.get("ci") or {}
        reported = set(ci.get("reported", [])) if ci.get("sha") == pr.head_sha else set()
        failing = [c.name for c in pr.failing] if pr.key not in ci_waits else []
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

        prev_verifier_sha = (prev.get("verifier") or {}).get("sha")
        verifier_sha = prev_verifier_sha
        artifact = verifier_artifacts.get(pr.key)
        only_suggestions = bool(artifact) and not artifact["blocking"]
        if only_suggestions and cfg.actions["verifier"] == crazy_diamond.NOTIFY:
            artifact = None
        if artifact and prev_verifier_sha != pr.head_sha:
            found.append(("verifier", pr.head_sha, artifact))
            verifier_sha = pr.head_sha

        excluded = crazy_diamond.is_excluded(cfg, pr)
        if not excluded and pr.key in blocked:
            if mergeable == "CONFLICTING":
                mergeable = prev.get("mergeable", "UNKNOWN")
            failing, comments, verifier_sha = [], prev_comments, prev_verifier_sha
        elif not excluded:
            round_entry = rounds_prs.get(pr.key) or {}
            rounds = round_entry.get("rounds") or crazy_diamond.empty_round_counts()
            notified = round_entry.get("limit_notified") or {}
            pr_new_notified = {}
            worker_found = [item for item in found
                            if cfg.actions[item[0]] not in (crazy_diamond.IGNORE, crazy_diamond.NOTIFY)]
            total_count = crazy_diamond.bucket_count(rounds, "total")
            if worker_found and total_count >= round_limits.total:
                blocked_kinds = []
                for kind, disc, detail in found:
                    action = cfg.actions[kind]
                    if action == crazy_diamond.IGNORE:
                        continue
                    if action == crazy_diamond.NOTIFY:
                        events.append(event(pr, kind, action, disc, detail))
                        continue
                    blocked_kinds.append(kind)
                    if kind == "conflict":
                        mergeable = prev.get("mergeable", "UNKNOWN")
                    elif kind == "ci_failed":
                        failing = []
                    elif kind == "verifier":
                        verifier_sha = prev_verifier_sha
                        if only_suggestions:
                            leftovers[pr.key] = "total"
                    elif kind == "comment":
                        for t in detail["comments"]:
                            if t["id"] in prev_comments:
                                comments[t["id"]] = prev_comments[t["id"]]
                            else:
                                comments.pop(t["id"], None)
                if "total" not in notified and not (only_suggestions and blocked_kinds == ["verifier"]):
                    events.append(event(
                        pr,
                        "limit_reached",
                        crazy_diamond.NOTIFY,
                        f"total:{pr.head_sha}",
                        {
                            "bucket": "total",
                            "count": total_count,
                            "limit": round_limits.total,
                            "head_sha": pr.head_sha,
                            "blocked_kinds": sorted(blocked_kinds),
                        },
                    ))
                    pr_new_notified["total"] = pr.head_sha
            else:
                for kind, disc, detail in found:
                    action = cfg.actions[kind]
                    if action == crazy_diamond.IGNORE:
                        continue
                    if action == crazy_diamond.NOTIFY:
                        events.append(event(pr, kind, action, disc, detail))
                        continue
                    if kind == "conflict":
                        count = crazy_diamond.bucket_count(rounds, "conflict")
                        limit = round_limits.limit_for("conflict")
                        if limit is not None and count >= limit:
                            mergeable = prev.get("mergeable", "UNKNOWN")
                            if "conflict" not in notified and "conflict" not in pr_new_notified:
                                events.append(event(
                                    pr,
                                    "limit_reached",
                                    crazy_diamond.NOTIFY,
                                    f"conflict:{pr.head_sha}",
                                    {
                                        "bucket": "conflict",
                                        "count": count,
                                        "limit": limit,
                                        "head_sha": pr.head_sha,
                                        "blocked_kinds": ["conflict"],
                                    },
                                ))
                                pr_new_notified["conflict"] = pr.head_sha
                        else:
                            events.append(event(pr, kind, action, disc, detail))
                    elif kind == "ci_failed":
                        count = crazy_diamond.bucket_count(rounds, "ci_failed")
                        limit = round_limits.limit_for("ci_failed")
                        if limit is not None and count >= limit:
                            failing = []
                            if "ci_failed" not in notified and "ci_failed" not in pr_new_notified:
                                events.append(event(
                                    pr,
                                    "limit_reached",
                                    crazy_diamond.NOTIFY,
                                    f"ci_failed:{pr.head_sha}",
                                    {
                                        "bucket": "ci_failed",
                                        "count": count,
                                        "limit": limit,
                                        "head_sha": pr.head_sha,
                                        "blocked_kinds": ["ci_failed"],
                                    },
                                ))
                                pr_new_notified["ci_failed"] = pr.head_sha
                        else:
                            events.append(event(pr, kind, action, disc, detail))
                    elif kind == "verifier":
                        count = crazy_diamond.bucket_count(rounds, "verifier")
                        limit = round_limits.limit_for("verifier")
                        if limit is not None and count >= limit:
                            verifier_sha = prev_verifier_sha
                            if only_suggestions:
                                leftovers[pr.key] = "verifier"
                            elif "verifier" not in notified and "verifier" not in pr_new_notified:
                                events.append(event(
                                    pr,
                                    "limit_reached",
                                    crazy_diamond.NOTIFY,
                                    f"verifier:{pr.head_sha}",
                                    {
                                        "bucket": "verifier",
                                        "count": count,
                                        "limit": limit,
                                        "head_sha": pr.head_sha,
                                        "blocked_kinds": ["verifier"],
                                    },
                                ))
                                pr_new_notified["verifier"] = pr.head_sha
                        else:
                            events.append(event(pr, kind, action, disc, detail))
                    elif kind == "comment":
                        allowed_targets, blocked_by_bucket = [], {}
                        for t in detail["comments"]:
                            bucket = crazy_diamond.comment_bucket(round_limits, t["author"], t["class"])
                            count = crazy_diamond.bucket_count(rounds, bucket)
                            limit = round_limits.limit_for(bucket)
                            if limit is not None and count >= limit:
                                blocked_by_bucket.setdefault(bucket, []).append(t)
                                if t["id"] in prev_comments:
                                    comments[t["id"]] = prev_comments[t["id"]]
                                else:
                                    comments.pop(t["id"], None)
                            else:
                                allowed_targets.append(t)
                        if allowed_targets:
                            digest = hashlib.sha1(
                                ",".join(f"{t['id']}@{t['updated_at']}" for t in allowed_targets).encode()
                            ).hexdigest()
                            events.append(event(pr, "comment", action, digest[:12], {"comments": allowed_targets}))
                        for bucket, b_targets in sorted(blocked_by_bucket.items()):
                            if bucket not in notified and bucket not in pr_new_notified:
                                count = crazy_diamond.bucket_count(rounds, bucket)
                                limit = round_limits.limit_for(bucket)
                                events.append(event(
                                    pr,
                                    "limit_reached",
                                    crazy_diamond.NOTIFY,
                                    f"{bucket}:{pr.head_sha}",
                                    {
                                        "bucket": bucket,
                                        "count": count,
                                        "limit": limit,
                                        "head_sha": pr.head_sha,
                                        "blocked_kinds": ["comment"],
                                        "blocked_comments": [
                                            {"id": t["id"], "author": t["author"], "class": t["class"], "url": t["url"]}
                                            for t in b_targets
                                        ],
                                    },
                                ))
                                pr_new_notified[bucket] = pr.head_sha
            if pr_new_notified:
                new_notified[pr.key] = pr_new_notified
        seen_entry = {"url": pr.url, "title": pr.title, "head_sha": pr.head_sha, "mergeable": mergeable,
                      "ci": {"sha": pr.head_sha, "reported": sorted(reported | set(failing))},
                      "comments": comments}
        if verifier_sha is not None:
            seen_entry["verifier"] = {"sha": verifier_sha}
        new_seen[pr.key] = seen_entry
    return events, new_seen, new_notified, leftovers


def record_leftovers(cfg, state, artifacts, prs, leftovers, rounds_prs):
    """Appends a not_triaged entry for each suggestion in leftovers that has no entry yet, so a run every minute
    writes it once. Call it under state.lock."""
    entries = verifier_triage.read_log(state.verifier_triage) if leftovers else []
    known = {(e["repo"], e["pr_number"], e["fingerprint"]) for e in entries}
    for pr in prs:
        bucket = leftovers.get(pr.key)
        if bucket is None:
            continue
        count = crazy_diamond.bucket_count(rounds_prs[pr.key]["rounds"], bucket)
        limit = cfg.round_limits.limit_for(bucket)
        if count < limit:
            continue  # reset since plan read the counts: the suggestions fire on the next run
        artifact = artifacts[pr.key]
        for finding in artifact["suggestions"]:
            key = (pr.repo, pr.number, finding["fingerprint"])
            if key in known:
                continue
            known.add(key)
            verifier_triage.append_entry(state.verifier_triage, {
                "schema_version": crazy_diamond.TRIAGE_SCHEMA_VERSION,
                "recorded_at": crazy_diamond.now_iso(),
                "repo": pr.repo,
                "pr_number": pr.number,
                "target_sha": artifact["sha"],
                "artifact": os.path.basename(artifact["artifact"]),
                "fingerprint": finding["fingerprint"],
                "severity": crazy_diamond.SUGGESTION,
                "disposition": crazy_diamond.NOT_TRIAGED,
                "actor": crazy_diamond.PRECHECK,
                "reason": f"round limit reached before a worker looked at it: {bucket} {count}/{limit}",
                "commit_sha": None,
            })


def publish_standing(cfg, state, prs, new_seen):
    """Publishes the report of each PR whose head has past findings, or findings but none for a worker. Call it once the
    state files are written: the Automation kills a precheck that runs too long, and a kill must not lose an event."""
    if not cfg.publish_pr_artifact or not cfg.verifier_artifacts_dir or cfg.actions["verifier"] == crazy_diamond.IGNORE:
        return
    standing_triage.forget(state, new_seen)
    stop_at = time.monotonic() + PUBLISH_TIMEOUT_SECONDS
    for pr in random.sample(prs, len(prs)):  # so that one PR GitHub is slow on does not keep the others out
        left = stop_at - time.monotonic()
        if left <= 0:
            return  # a later run goes on
        if not crazy_diamond.is_excluded(cfg, pr):
            standing_triage.publish(state, cfg.verifier_artifacts_dir, pr.repo, pr.number, pr.head_sha, left)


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
    """True while a run holds processing.json or is about to claim pending.json."""
    processing = age(state.processing)
    if processing is not None and processing < BUSY_PROCESSING_SECONDS:
        return True
    pending = age(state.pending)
    return pending is not None and pending < BUSY_PENDING_SECONDS


def run(cfg, state, home, agent=None):
    """Returns 0 or 1, or raises Stop."""
    if busy(state):
        print("busy: a run is in progress or about to start")
        return 1
    try:
        crazy_diamond.resolve_worker_launch(cfg, home, (), agent=agent, check_quota=False)
    except crazy_diamond.ConfigError as e:
        raise Stop("config", str(e)) from None
    now = crazy_diamond.utcnow()
    running_records = [r for r in (crazy_diamond.read_json(state.workers, {}) or {}).values()
                       if r["state"] == crazy_diamond.RUNNING]
    answers = worker_runs.ask_orca(running_records, now)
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
        triage_entries = verifier_triage.read_log(state.verifier_triage)
        verifier_artifacts = crazy_diamond.load_verifier_artifacts(cfg, prs, triage_entries)
        if seen is None:
            _, new_seen, _, _ = plan(cfg, data["viewer"]["login"], {}, prs, verifier_artifacts=verifier_artifacts)
            outlook.withdraw(state)
            write_heads(state, heads, new_seen)
            crazy_diamond.write_json(state.seen, {"baseline_at": now.isoformat(), "prs": new_seen})
            outlook.create(cfg, state, now)
            print(f"baseline: recorded {len(new_seen)} PRs; only changes from now on wake the agent")
            return 1
        with crazy_diamond.locked(state):
            workers_now = crazy_diamond.read_json(state.workers, {}) or {}
            rounds_now = (crazy_diamond.read_json(state.rounds) or {}).get("prs") or {}
            reconciled_snapshot = {
                pr.key: crazy_diamond.reconcile_rounds_for_pr(
                    rounds_now.get(pr.key),
                    pr.head_sha,
                    (workers_now.get(pr.key) or {}).get("state") == crazy_diamond.RUNNING,
                )[0]
                for pr in prs
            }
        blocked = {pr.key for pr in prs if crazy_diamond.blocked(pr.key, pr.head_ref, holds, now)}
        ci_waits = ci_failures_wait(cfg, prs, heads, workers_now, answers, now)

        def planned(blocked):
            return plan(cfg, data["viewer"]["login"], seen.get("prs") or {}, prs, blocked, ci_waits,
                        round_limits=cfg.round_limits, rounds_prs=reconciled_snapshot,
                        verifier_artifacts=verifier_artifacts)

        events, new_seen, new_notified, leftovers = planned(blocked)
        held_changes = blocked & {e["pr"]["key"] for e in planned(frozenset())[0] if outlook.starts_worker(e)}
        add_due(cfg, prs, heads, new_seen, ci_waits, held_changes, reconciled_snapshot, now)
        add_replies(cfg.replies, events)
        confirm_missing(cfg, seen.get("prs") or {}, new_seen)
    except crazy_diamond.GhError as e:
        raise Stop(e.kind, e.message) from None
    # A PR the search missed that is still open keeps its entry, but no precheck turns a change on it into an event.
    heads = {**{key: dict(head, excluded=True, due=None, may_conflict=False, held_change=False)
                for key, head in prev_heads.items()}, **heads}
    events += expired_holds(holds, now)

    outlook.withdraw(state)
    # Before the PRs of lost and moved workers are queued again: state.py next must not start one on its old head.
    write_heads(state, heads, new_seen)
    with crazy_diamond.locked(state):
        raw_workers = crazy_diamond.read_json(state.workers, {}) or {}
        rounds_prs = (crazy_diamond.read_json(state.rounds) or {}).get("prs") or {}
        check_workers(cfg, raw_workers, rounds_prs, answers, now)
        queue_moved(cfg, raw_workers, prs, now)
        reconciled_prs = dict(rounds_prs)
        reconcile_actions = {}
        for pr in prs:
            is_running = (raw_workers.get(pr.key) or {}).get("state") == crazy_diamond.RUNNING
            updated, reason = crazy_diamond.reconcile_rounds_for_pr(rounds_prs.get(pr.key), pr.head_sha, is_running)
            reconciled_prs[pr.key] = updated
            reconcile_actions[pr.key] = reason
        dropped_limit_events = set()
        for pr_key, bucket_map in new_notified.items():
            entry = reconciled_prs.get(pr_key)
            if not entry or reconcile_actions.get(pr_key) == "auto_reset":
                dropped_limit_events.update((pr_key, bucket) for bucket in bucket_map)
                continue
            rounds = entry.get("rounds") or {}
            notified = entry.setdefault("limit_notified", {})
            for bucket, head_sha in bucket_map.items():
                limit = cfg.round_limits.limit_for(bucket)
                count = crazy_diamond.bucket_count(rounds, bucket)
                if limit is not None and count >= limit:
                    notified[bucket] = head_sha
                else:
                    dropped_limit_events.add((pr_key, bucket))
        may_tell = [pr for pr in prs if pr.key not in blocked and not heads[pr.key]["excluded"]]
        events += limited_in_queue(cfg, raw_workers, may_tell, reconciled_prs)
        reconciled_prs = {k: v for k, v in reconciled_prs.items() if k in new_seen}
        crazy_diamond.write_json(state.rounds, {"prs": reconciled_prs})
        workers = crazy_diamond.live_workers(raw_workers, new_seen)
        crazy_diamond.write_json(state.workers, workers)
        record_leftovers(cfg, state, verifier_artifacts, prs, leftovers, reconciled_prs)

    if dropped_limit_events:
        events = [
            ev for ev in events
            if not (
                ev.get("kind") == "limit_reached"
                and ((ev.get("pr") or {}).get("key"), (ev.get("detail") or {}).get("bucket")) in dropped_limit_events
            )
        ]

    # Also those of a run that died between its claim and its last route
    stale = outlook.unrouted_events(state)
    # A new change gives the PR new tries, with the events of the lost workers.
    with_new = {e["pr"]["key"] for e in [*events, *stale] if outlook.starts_worker(e)}
    given_up = {key: worker_lost_event(key, r) for key, r in workers.items()
                if key not in with_new and outlook.given_up(cfg, r, reconciled_prs.get(key))}
    events += given_up.values()
    keys = {e["key"] for e in events}

    def keep_stale(ev):
        if ev["key"] in keys:
            return False
        if ev.get("kind") == "limit_reached":
            pr_key = (ev.get("pr") or {}).get("key")
            bucket = (ev.get("detail") or {}).get("bucket")
            notified = (reconciled_prs.get(pr_key) or {}).get("limit_notified") or {}
            return bool(pr_key and bucket and bucket in notified)
        return True

    events = [e for e in stale if keep_stale(e)] + events

    queued = {k: r for k, r in workers.items() if r["state"] == crazy_diamond.QUEUED}
    board = outlook.Outlook(
        cfg=cfg, workers=workers, heads=heads, seen=new_seen, holds=holds, rounds=reconciled_prs, events=events,
        triage=triage_entries, now=now)
    running, ready = board.running(), [key for key, blocker in board.queue() if blocker is None]
    startable = min(len(ready), max(0, cfg.max_parallel_workers - running))
    seen = dict(seen, prs=new_seen)
    if not events and not startable:
        crazy_diamond.write_json(state.seen, seen)
        crazy_diamond.remove(state.pending)
        crazy_diamond.remove(state.processing)
        outlook.create(cfg, state, now)
        publish_standing(cfg, state, prs, new_seen)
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
    crazy_diamond.remove(state.processing)
    if given_up:
        with crazy_diamond.locked(state):
            kept = crazy_diamond.read_json(state.workers, {})
            crazy_diamond.write_json(state.workers, {k: r for k, r in kept.items()
                                                     if not (k in given_up and r == workers[k])})
    outlook.create(cfg, state, now)
    publish_standing(cfg, state, prs, new_seen)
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
