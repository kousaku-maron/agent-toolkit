#!/usr/bin/env python3
"""The state of crazy-diamond, for the Automation agent. One worker per PR.

    state.py [--home DIR] claim                                   pending.json -> processing.json, printed
    state.py [--home DIR] route <event key>                       sends a claimed event to the owner, the PR's
                                                                  running worker, or the PR's queued record
    state.py [--home DIR] next [--agent ID]                        starts the oldest queued PR that is not held
                                                                  or moving, if a slot is free
    state.py [--home DIR] started <pr key> --item N --dispatch D  records a running worker's item and dispatch
    state.py [--home DIR] done <pr key> [--head-sha <sha>]      records worker outcome, deletes record, frees slot
    state.py [--home DIR] reset-rounds <pr key> [--bucket <bucket>]
                                                                  resets all round counts or one bucket for the PR
    state.py [--home DIR] record-triage --repo <OWNER/REPO> --pr <N> --target-sha <sha>
                                        --artifact <filename> --disposition <d> --actor <a>
                                        --reason <text> [--commit-sha <sha>]
                                        (--fingerprint <hex> | --file <path> --summary <text> [--skill <name>])
                                                                  appends one verifier triage entry
    state.py [--home DIR] list-triage [--repo <OWNER/REPO>] [--pr <N>]
                                                                  lists valid verifier triage entries
    state.py [--home DIR] hold <OWNER/REPO> <target> --for <n>m|h|d
                                                                  no worker starts on matching PRs until then;
                                                                  target is a PR number or a head branch glob;
                                                                  exit 3 when a worker already runs on one
    state.py [--home DIR] release <OWNER/REPO> <target>           deletes that hold
    state.py [--home DIR] finish                                  deletes processing.json
    state.py [--home DIR] ack-stop                                the owner has been told about stop.json
    state.py [--home DIR] unreported-stop                         exit 0 when stop.json is not reported yet
    state.py [--home DIR] show
    state.py reply '<comment replies JSON>' <kind>...             prints what to do with one reply covering
                                                                  findings of these kinds
"""
import datetime
import json
import os
import re
import sys

import crazy_diamond

USAGE = __doc__.split("\n\n", 1)[1]
DURATION_UNITS = {"m": "minutes", "h": "hours", "d": "days"}


def claim(state):
    try:
        os.replace(state.pending, state.processing)
    except FileNotFoundError:
        print("nothing pending", file=sys.stderr)
        return 1
    os.utime(state.processing)
    with open(state.processing, encoding="utf-8") as f:
        sys.stdout.write(f.read())
    return 0


def emit(data):
    print(json.dumps(data, ensure_ascii=False))
    return 0


def read_holds(state):
    return (crazy_diamond.read_json(state.holds) or {}).get("holds") or {}


def read_rounds(state):
    return (crazy_diamond.read_json(state.rounds) or {}).get("prs") or {}


def route(state, key):
    events = (crazy_diamond.read_json(state.processing) or {}).get("events", [])
    ev = next((e for e in events if e["key"] == key), None)
    if ev is None:
        print(f"{key} is not an event in processing.json", file=sys.stderr)
        return 1
    if ev["kind"] == "hold_expired":
        holds = read_holds(state)
        hid = crazy_diamond.hold_id(ev["hold"]["repo"], ev["hold"]["target"])
        if (holds.get(hid) or {}).get("until") != ev["hold"]["until"]:
            return emit({"to": "none", "event": ev})  # released, renewed, or already told
        del holds[hid]
        crazy_diamond.write_json(state.holds, {"holds": holds})
        return emit({"to": "owner", "event": ev})
    if ev["action"] == crazy_diamond.NOTIFY:
        return emit({"to": "owner", "event": ev})
    workers = crazy_diamond.read_json(state.workers, {}) or {}
    pr = ev["pr"]
    record = workers.get(pr["key"])
    if record is None:
        seq = 1 + max((r.get("seq", 0) for r in workers.values()), default=0)
        record = workers[pr["key"]] = {"state": crazy_diamond.QUEUED, "seq": seq, "url": pr["url"], "title": pr["title"],
                                       "head_ref": pr["head_ref"], "base_ref": pr["base_ref"], "events": [],
                                       "item": None, "dispatch": None, "queued_at": crazy_diamond.now_iso()}
    if all(e["key"] != key for e in record["events"]):
        record["events"].append(ev)
    crazy_diamond.write_json(state.workers, workers)
    if record["state"] == crazy_diamond.RUNNING:
        return emit({"to": "worker", "dispatch": record["dispatch"], "item": record["item"], "event": ev})
    return emit({"to": "queue", "key": pr["key"]})


def read_quota_before_lock(cfg, home, agent):
    """Resolves the launch of every event kind, so that next_worker's own resolve finds the quota already read:
    agy takes seconds, and a precheck with a time limit waits for the same lock."""
    try:
        for kinds in ((), *((kind,) for kind in crazy_diamond.KINDS)):
            crazy_diamond.resolve_worker_launch(cfg, home, kinds, agent=agent)
    except crazy_diamond.ConfigError as e:
        print(e, file=sys.stderr)
        raise SystemExit(10) from None


def next_worker(cfg, state, home, agent=None):
    """Marks the oldest queued PR that is not blocked running and prints its record, with the head and base
    the quiet window saw; exit 1 when none is queued, no slot is free, or every queued PR is blocked."""
    seen = (crazy_diamond.read_json(state.seen) or {}).get("prs") or {}
    workers = crazy_diamond.live_workers(crazy_diamond.read_json(state.workers, {}) or {}, seen)
    running = [k for k, r in workers.items() if r["state"] == crazy_diamond.RUNNING]
    queued = sorted((k for k, r in workers.items() if r["state"] == crazy_diamond.QUEUED), key=lambda k: workers[k]["seq"])
    crazy_diamond.write_json(state.workers, workers)
    if not queued:
        print("no PR is queued", file=sys.stderr)
        return 1
    if len(running) >= cfg.max_parallel_workers:
        print(f"all {cfg.max_parallel_workers} worker slots are busy; {len(queued)} queued", file=sys.stderr)
        return 1
    heads = (crazy_diamond.read_json(state.heads) or {}).get("prs") or {}
    holds, rounds_prs, now = read_holds(state), read_rounds(state), crazy_diamond.utcnow()
    reasons = {}
    for k in queued:
        reason = crazy_diamond.blocked(cfg, k, workers[k]["head_ref"], heads.get(k), holds, now)
        if reason is None:
            total = crazy_diamond.bucket_count((rounds_prs.get(k) or {}).get("rounds") or {}, "total")
            if total >= cfg.round_limits.total:
                reason = f"limited: total {total}/{cfg.round_limits.total}"
        reasons[k] = reason
    ready = [k for k in queued if reasons[k] is None]
    if not ready:
        held = sum(1 for r in reasons.values() if r.startswith("held:"))
        limited = sum(1 for r in reasons.values() if r.startswith("limited:"))
        moving = len(queued) - held - limited
        msg = f"{len(queued)} queued, none can start: {held} held, {moving} moving"
        if limited:
            msg += f", {limited} limited"
        print(msg, file=sys.stderr)
        return 1
    key = ready[0]
    event_kinds = tuple(e["kind"] for e in workers[key]["events"])
    try:
        worker_launch = crazy_diamond.resolve_worker_launch(cfg, home, event_kinds, agent=agent)
    except crazy_diamond.ConfigError as e:
        print(e, file=sys.stderr)
        raise SystemExit(10) from None
    head = heads.get(key) or {}
    first_ev_sha = ((workers[key].get("events") or [{}])[0].get("pr") or {}).get("head_sha")
    start_head_sha = head.get("head_sha") or first_ev_sha
    workers[key].update(state=crazy_diamond.RUNNING, started_at=now.isoformat(), start_head_sha=start_head_sha)
    crazy_diamond.write_json(state.workers, workers)
    return emit(dict(workers[key], key=key,
                     **{k: head[k] for k in ("head_sha", "base_ref", "base_sha") if k in head},
                     **worker_launch))


def started(state, args):
    workers = crazy_diamond.read_json(state.workers, {}) or {}
    record = workers.get(args[0])
    if not record or record["state"] != crazy_diamond.RUNNING:
        print(f"{args[0]} has no running worker (state.py next starts one)", file=sys.stderr)
        return 1
    record.update(item=int(args[2]), dispatch=args[4])
    crazy_diamond.write_json(state.workers, workers)
    return emit({"key": args[0], "item": record["item"], "dispatch": record["dispatch"]})


def done(cfg, state, key, end_head_sha=None):
    workers = crazy_diamond.read_json(state.workers, {}) or {}
    record = workers.pop(key, None)
    if record is None:
        print(f"{key} has no worker record", file=sys.stderr)
        return 1
    buckets = set()
    for ev in record.get("events") or []:
        buckets |= crazy_diamond.event_buckets(cfg.round_limits, ev)
    start_head_sha = record.get("start_head_sha") or (
        ((record.get("events") or [{}])[0].get("pr") or {}).get("head_sha")
    )
    rounds_prs = read_rounds(state)
    rounds_prs[key] = crazy_diamond.record_worker_completion(
        rounds_prs.get(key), start_head_sha, end_head_sha, buckets
    )
    crazy_diamond.write_json(state.rounds, {"prs": rounds_prs})
    crazy_diamond.write_json(state.workers, workers)
    return emit({"key": key, "item": record.get("item")})


def reset_rounds(state, pr_key, bucket=None):
    rounds_prs = read_rounds(state)
    updated = crazy_diamond.reset_round_entry(rounds_prs.get(pr_key), bucket)
    rounds_prs[pr_key] = updated
    crazy_diamond.write_json(state.rounds, {"prs": rounds_prs})
    return emit({"key": pr_key, "bucket": bucket or "all", "rounds": updated["rounds"]})


def hold_args(args):
    """(repo, target) from <OWNER/REPO> <target>, or None."""
    if not re.fullmatch(crazy_diamond.REPO_RE, args[0]):
        return None
    target = crazy_diamond.parse_target(args[1])
    return (args[0], target) if target else None


def hold(state, repo, target, duration):
    now = crazy_diamond.utcnow()
    until = (now + duration).isoformat()
    hid = crazy_diamond.hold_id(repo, target)
    holds = read_holds(state)
    holds[hid] = {"repo": repo, "target": target, "until": until, "held_at": now.isoformat()}
    crazy_diamond.write_json(state.holds, {"holds": holds})
    workers = crazy_diamond.read_json(state.workers, {}) or {}
    running = [{"key": k, "item": r.get("item")} for k, r in sorted(workers.items())
               if r["state"] == crazy_diamond.RUNNING and crazy_diamond.hold_matches(holds[hid], *k.rsplit("#", 1),
                                                                                       r["head_ref"])]
    if running:
        print(f"held, but a worker already runs on {', '.join(r['key'] for r in running)}; "
              "wait for it to finish, then run hold again", file=sys.stderr)
        print(json.dumps({"held": hid, "until": until, "running": running}, ensure_ascii=False))
        return 3
    return emit({"held": hid, "until": until})


def release(state, repo, target):
    hid = crazy_diamond.hold_id(repo, target)
    holds = read_holds(state)
    existed = holds.pop(hid, None) is not None
    if existed:
        crazy_diamond.write_json(state.holds, {"holds": holds})
    return emit({"released": hid, "existed": existed})


def ack_stop(state):
    stop = crazy_diamond.read_json(state.stop)
    if not stop:
        print("no stop to acknowledge")
        return 0
    crazy_diamond.write_json(state.stop, dict(stop, reported=True))
    print(f"acknowledged: {stop.get('message')}")
    return 0


RECORD_TRIAGE_USAGE = (
    "usage: state.py record-triage --repo <OWNER/REPO> --pr <N> --target-sha <sha> "
    "--artifact <filename> --disposition <fixed|needs_human|wontfix|false_positive> "
    "--actor <worker|owner> --reason <text> [--commit-sha <sha>] "
    "(--fingerprint <hex> | --file <path> --summary <text> [--skill <name>])"
)
LIST_TRIAGE_USAGE = "usage: state.py list-triage [--repo <OWNER/REPO>] [--pr <N>]"


def parse_flag_values(args, allowed_flags, usage):
    """Parses --flag value pairs strictly without unknown or duplicate flags."""
    values = {}
    i = 0
    while i < len(args):
        flag = args[i]
        if flag not in allowed_flags:
            raise ValueError(f"unknown or unexpected argument: {flag}\n{usage}")
        if flag in values:
            raise ValueError(f"duplicate flag: {flag}\n{usage}")
        if i + 1 >= len(args):
            raise ValueError(f"{flag} needs a value\n{usage}")
        values[flag] = args[i + 1]
        i += 2
    return values


def parse_pr_flag(raw):
    if not isinstance(raw, str) or not re.fullmatch(r"[0-9]+", raw) or int(raw) < 1:
        raise ValueError(f"--pr must be a positive integer, got {raw!r}")
    return int(raw)


def record_triage(state, args, publish_enabled=False, verifier_artifacts_dir=None):
    allowed = (
        "--repo",
        "--pr",
        "--target-sha",
        "--artifact",
        "--disposition",
        "--actor",
        "--reason",
        "--commit-sha",
        "--fingerprint",
        "--skill",
        "--file",
        "--summary",
    )
    required = ("--repo", "--pr", "--target-sha", "--artifact", "--disposition", "--actor", "--reason")
    try:
        opts = parse_flag_values(args, allowed, RECORD_TRIAGE_USAGE)
        missing = [flag for flag in required if flag not in opts]
        if missing:
            raise ValueError(f"missing required flag(s): {', '.join(missing)}\n{RECORD_TRIAGE_USAGE}")
        pr_number = parse_pr_flag(opts["--pr"])
        has_fp = "--fingerprint" in opts
        has_parts = any(flag in opts for flag in ("--skill", "--file", "--summary"))
        if has_fp and has_parts:
            raise ValueError(f"cannot mix --fingerprint with --skill/--file/--summary\n{RECORD_TRIAGE_USAGE}")
        if not has_fp and not has_parts:
            raise ValueError(f"specify --fingerprint or --file and --summary\n{RECORD_TRIAGE_USAGE}")
        if has_parts and ("--file" not in opts or "--summary" not in opts):
            raise ValueError(f"--file and --summary are required when --fingerprint is omitted\n{RECORD_TRIAGE_USAGE}")
    except ValueError as e:
        return crazy_diamond.usage_exit(str(e))

    if has_fp:
        fingerprint = opts["--fingerprint"]
    else:
        fingerprint = crazy_diamond.finding_fingerprint({
            "skill": opts.get("--skill") or "",
            "file": opts["--file"],
            "summary": opts["--summary"],
        })

    entry = {
        "schema_version": crazy_diamond.TRIAGE_SCHEMA_VERSION,
        "recorded_at": crazy_diamond.now_iso(),
        "repo": opts["--repo"],
        "pr_number": pr_number,
        "target_sha": opts["--target-sha"],
        "artifact": opts["--artifact"],
        "fingerprint": fingerprint,
        "disposition": opts["--disposition"],
        "actor": opts["--actor"],
        "reason": opts["--reason"],
        "commit_sha": opts.get("--commit-sha"),
    }
    try:
        with crazy_diamond.locked(state):
            recorded = crazy_diamond.append_verifier_triage(state.verifier_triage, entry)
            pr_entries = (
                [
                    e for e in crazy_diamond.read_verifier_triage(state.verifier_triage)
                    if e["repo"] == recorded["repo"] and e["pr_number"] == recorded["pr_number"]
                ]
                if publish_enabled else None
            )
    except crazy_diamond.TriageError as e:
        return crazy_diamond.usage_exit(f"invalid triage entry: {e}")

    output = dict(recorded)
    if publish_enabled:
        finding_labels = (
            crazy_diamond.index_verifier_finding_labels(
                verifier_artifacts_dir,
                recorded["repo"],
                recorded["pr_number"],
            )
            if verifier_artifacts_dir
            else None
        )
        markdown = crazy_diamond.render_verification_triage_markdown(
            recorded["repo"],
            recorded["pr_number"],
            pr_entries,
            finding_labels=finding_labels,
        )
        commit_oid = crazy_diamond.select_triage_commit_oid(recorded)
        try:
            crazy_diamond.publish_pr_artifact(
                recorded["repo"],
                recorded["pr_number"],
                crazy_diamond.PR_ARTIFACT_IDENTIFIER,
                markdown,
                commit_oid=commit_oid,
            )
        except crazy_diamond.PrArtifactError as e:
            print(f"warning: failed to publish PR artifact: {e}", file=sys.stderr)
            output["pr_artifact_published"] = False
            output["pr_artifact_error"] = str(e)
        else:
            output["pr_artifact_published"] = True
    return emit(output)


def list_triage(state, args):
    try:
        opts = parse_flag_values(args, ("--repo", "--pr"), LIST_TRIAGE_USAGE)
        repo = opts.get("--repo")
        if repo is not None and not re.fullmatch(crazy_diamond.REPO_RE, repo):
            raise ValueError(f"--repo must be OWNER/REPO, got {repo!r}\n{LIST_TRIAGE_USAGE}")
        pr_number = parse_pr_flag(opts["--pr"]) if "--pr" in opts else None
    except ValueError as e:
        return crazy_diamond.usage_exit(str(e))
    entries = crazy_diamond.read_verifier_triage(state.verifier_triage)
    if repo is not None:
        entries = [e for e in entries if e["repo"] == repo]
    if pr_number is not None:
        entries = [e for e in entries if e["pr_number"] == pr_number]
    print(json.dumps(entries, ensure_ascii=False, indent=2))
    return 0


def reply(replies_json, kinds):
    try:
        replies = json.loads(replies_json)
    except ValueError:
        replies = None
    unknown = [k for k in kinds if k not in crazy_diamond.REPLY_KINDS]
    if not isinstance(replies, dict) or unknown or any(k not in replies for k in kinds):
        return crazy_diamond.usage_exit(f"usage: state.py reply '<comment replies JSON>' <kind>...; "
                                        f"kinds are {', '.join(crazy_diamond.REPLY_KINDS)}")
    print(crazy_diamond.reply_for(replies, kinds))
    return 0


def load_config(home):
    try:
        return crazy_diamond.load_config(home)
    except crazy_diamond.ConfigError as e:
        print(e, file=sys.stderr)
        raise SystemExit(10) from None


def main(argv):
    home, rest = crazy_diamond.home_arg(argv)
    if not rest:
        return crazy_diamond.usage_exit(USAGE)
    cmd, args = rest[0], rest[1:]
    if cmd == "reply" and len(args) >= 2:
        return reply(args[0], args[1:])
    if cmd == "next":
        agent, args = crazy_diamond.agent_arg(args)
        if not args:
            cfg = load_config(home)
            state = crazy_diamond.State(cfg.state_dir)
            read_quota_before_lock(cfg, home, agent)
            with crazy_diamond.locked(state):
                return next_worker(cfg, state, home, agent=agent)
    if cmd == "hold":
        target = hold_args(args) if len(args) == 4 and args[2] == "--for" else None
        duration = re.fullmatch(r"([0-9]+)([mhd])", args[3]) if target else None
        if not duration or int(duration.group(1)) < 1:
            return crazy_diamond.usage_exit("usage: state.py hold <OWNER/REPO> <PR number or branch glob> "
                                            "--for <n>m|<n>h|<n>d (n >= 1)")
        cfg = load_config(home)
        if target[0] not in cfg.repositories:
            return crazy_diamond.usage_exit(f"{target[0]} is not in repositories: {', '.join(cfg.repositories)}")
        state = crazy_diamond.State(cfg.state_dir)
        delta = datetime.timedelta(**{DURATION_UNITS[duration.group(2)]: int(duration.group(1))})
        with crazy_diamond.locked(state):
            return hold(state, target[0], target[1], delta)
    state = crazy_diamond.State(crazy_diamond.resolve_state_dir(home))
    if cmd == "claim" and not args:
        return claim(state)
    if cmd == "route" and len(args) == 1:
        with crazy_diamond.locked(state):
            return route(state, args[0])
    if cmd == "started":
        if len(args) != 5 or args[1] != "--item" or not args[2].isdigit() or args[3] != "--dispatch" or not args[4]:
            return crazy_diamond.usage_exit(USAGE)
        with crazy_diamond.locked(state):
            return started(state, args)
    if cmd == "done":
        if len(args) == 1:
            pr_key, head_sha = args[0], None
        elif len(args) == 3 and args[1] == "--head-sha" and args[2].strip():
            pr_key, head_sha = args[0], args[2].strip()
        else:
            return crazy_diamond.usage_exit("usage: state.py done <pr key> [--head-sha <sha>]")
        cfg = load_config(home)
        state = crazy_diamond.State(cfg.state_dir)
        with crazy_diamond.locked(state):
            return done(cfg, state, pr_key, end_head_sha=head_sha)
    if cmd == "reset-rounds":
        if len(args) == 1:
            pr_key, bucket = args[0], None
        elif len(args) == 3 and args[1] == "--bucket":
            pr_key = args[0]
            bucket = crazy_diamond.parse_bucket(args[2])
            if bucket is None:
                return crazy_diamond.usage_exit(
                    "usage: state.py reset-rounds <OWNER/REPO#N> [--bucket <bucket>]; invalid bucket"
                )
        else:
            return crazy_diamond.usage_exit("usage: state.py reset-rounds <OWNER/REPO#N> [--bucket <bucket>]")
        if not re.fullmatch(rf"{crazy_diamond.REPO_RE}#[0-9]+", pr_key):
            return crazy_diamond.usage_exit("usage: state.py reset-rounds <OWNER/REPO#N> [--bucket <bucket>]")
        with crazy_diamond.locked(state):
            return reset_rounds(state, pr_key, bucket=bucket)
    if cmd == "release" and len(args) == 2:
        target = hold_args(args)
        if not target:
            return crazy_diamond.usage_exit("usage: state.py release <OWNER/REPO> <PR number or branch glob>")
        with crazy_diamond.locked(state):
            return release(state, *target)
    if cmd == "finish" and not args:
        crazy_diamond.remove(state.processing)
        return 0
    if cmd == "ack-stop" and not args:
        return ack_stop(state)
    if cmd == "record-triage":
        try:
            cfg = crazy_diamond.load_config(home)
            publish_enabled = cfg.publish_pr_artifact
            verifier_artifacts_dir = cfg.verifier_artifacts_dir
        except crazy_diamond.ConfigError as e:
            if os.path.exists(os.path.join(home, crazy_diamond.CONFIG_REL)):
                print(f"warning: disabling PR artifact publish due to config error: {e}", file=sys.stderr)
            publish_enabled = crazy_diamond.DEFAULT_PUBLISH_PR_ARTIFACT
            verifier_artifacts_dir = None
        return record_triage(
            state,
            args,
            publish_enabled=publish_enabled,
            verifier_artifacts_dir=verifier_artifacts_dir,
        )
    if cmd == "list-triage":
        return list_triage(state, args)
    if cmd == "unreported-stop" and not args:
        stop = crazy_diamond.read_json(state.stop)
        return 0 if stop and not stop.get("reported") else 1
    if cmd == "show" and not args:
        data = {
            name: (
                (crazy_diamond.read_verifier_triage(state.verifier_triage)
                 if os.path.exists(state.verifier_triage) else None)
                if name == "verifier_triage"
                else crazy_diamond.read_json(getattr(state, name))
            )
            for name in crazy_diamond.FILES
        }
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return 0
    return crazy_diamond.usage_exit(USAGE)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
