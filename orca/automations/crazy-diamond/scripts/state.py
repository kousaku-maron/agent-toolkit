#!/usr/bin/env python3
"""The state of crazy-diamond, for the Automation agent. One worker per PR.

    state.py [--home DIR] claim                                   pending.json -> processing.json, printed
    state.py [--home DIR] route <event key>                       sends a claimed event to the owner, the PR's
                                                                  running worker, or the PR's queued record
    state.py [--home DIR] next [--agent ID]                        starts the oldest queued PR that may start, if a
                                                                  slot is free; outlook.py says which may
    state.py [--home DIR] started <pr key> --run R --dispatch D [--item N]
                                                                  records a running worker's dispatch and item;
                                                                  exit 1 when run R is no longer the PR's worker,
                                                                  which must then change nothing
    state.py [--home DIR] done <pr key> [--run R] [--head-sha <sha>]
                                                                  records worker outcome, deletes record, frees slot;
                                                                  with --run, only when R is still the PR's worker,
                                                                  and without --head-sha the worker ended without
                                                                  a report, so the next precheck queues its PR again
    state.py [--home DIR] done <pr key> --run R --head-sha <sha> --moved
                                                                  the worker stopped because someone else pushed to
                                                                  the PR's head branch: the next precheck queues the
                                                                  PR again with the changes still there ("retry":
                                                                  true); the third in a row deletes the record, for
                                                                  the owner to hear of ("retry": false)
    state.py [--home DIR] outlook                                 what crazy-diamond will still do on each PR by
                                                                  itself, for moody-blues; read-only
    state.py [--home DIR] reset-rounds <pr key> [--bucket <bucket>]
                                                                  resets all round counts or one bucket for the PR
    state.py [--home DIR] record-triage --repo <OWNER/REPO> --pr <N> --target-sha <sha>
                                        --artifact <filename> --disposition <d> --actor <a>
                                        --reason <text> [--detail <text>] [--commit-sha <sha>]
                                        [--grounds-file <json>] [--item <N>]
                                        (--fingerprint <hex> | --file <path> --summary <text> [--skill <name>])
                                                                  appends one verifier triage entry, with the
                                                                  severity the artifact gives the finding;
                                                                  a worker's wontfix needs --grounds-file, the
                                                                  "grounds" of a record of record-round, and
                                                                  follow_up needs --item, the open Orca item that
                                                                  names the finding and holds its work
    state.py [--home DIR] list-triage [--repo <OWNER/REPO>] [--pr <N>]
                                                                  lists valid verifier triage entries
    state.py [--home DIR] record-round --repo <OWNER/REPO> --pr <N> --target-sha <sha> --input-file <json>
                                       [--dry-run]                records all a worker decided about one
                                                                  verifier artifact: {"questions": [...],
                                                                  "records": [...], "not_landed": [...]}; --dry-run
                                                                  only checks it and prints the questions
    state.py [--home DIR] needs-you --repo <OWNER/REPO> --pr <N> --comment-file <path>
                                                                  writes the open questions of the PR to the path and
                                                                  prints the arguments of their orca bot item set;
                                                                  exit 1 when none is open
    state.py [--home DIR] answer-question --repo <OWNER/REPO> --pr <N> --question <id> [--option <letter>]
                                          [--answer <text>]
                                          [--disposition <wontfix|false_positive|follow_up>] [--item <N>]
                                          [--actor <worker|owner>]
                                                                  records the owner's answer, and with --disposition
                                                                  that decision for every finding of the question;
                                                                  follow_up sends them to another PR and needs
                                                                  --item, as in record-triage;
                                                                  --actor worker --answer <text> closes a question
                                                                  whose subject is gone
    state.py [--home DIR] list-questions [--repo <OWNER/REPO>] [--pr <N>]
                                                                  lists the questions with their answer and state
    state.py [--home DIR] publish-triage --repo <OWNER/REPO> --pr <N>
                                                                  publishes the report on the PR's newest verified
                                                                  commit when it has past findings, or findings
                                                                  that wait for no worker; safe to run again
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
import decline_grounds
import follow_up_item
import outlook
import record_fields
import standing_triage
import verification_text
import verifier_questions
import verifier_triage
import worker_runs
from verification_artifacts import list_pr_artifacts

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
    processing = crazy_diamond.read_json(state.processing) or {}
    ev = next((e for e in processing.get("events", []) if e["key"] == key), None)
    if ev is None:
        print(f"{key} is not an event in processing.json", file=sys.stderr)
        return 1
    code = send(state, {k: v for k, v in ev.items() if k != "routed"})
    # Last, so that the precheck gives an event of a run that died before this to the next run.
    ev["routed"] = True
    crazy_diamond.write_json(state.processing, processing)
    return code


def send(state, ev):
    """Puts one event where it goes, and prints where that is."""
    key = ev["key"]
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
        if "lost" in record:
            record["lost"] = record["lost"][-1:]  # new tries, and the next worker still knows that one was lost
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
    """Marks the oldest queued PR that may start running and prints its record, with the head and base the precheck
    last read; exit 1 when none is queued, no slot is free, or no queued PR may start."""
    now = crazy_diamond.utcnow()
    board = outlook.load(cfg, state, now)
    workers, heads, queue = board.workers, board.heads, board.queue()
    crazy_diamond.write_json(state.workers, workers)
    if not queue:
        print("no PR is queued", file=sys.stderr)
        return 1
    ready = [k for k, blocker in queue if blocker is None]
    if not ready or board.running() >= cfg.max_parallel_workers:
        print("\n".join([f"{len(queue)} queued, none can start:"]
                        + [f"  {k}: {why}" for k, why in board.waiting().items()]), file=sys.stderr)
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
    workers[key].update(state=crazy_diamond.RUNNING, run=worker_runs.new_run(), started_at=now.isoformat(),
                        start_head_sha=start_head_sha)
    crazy_diamond.write_json(state.workers, workers)
    return emit(dict(workers[key], key=key,
                     **{k: head[k] for k in ("head_sha", "base_ref", "base_sha") if k in head},
                     **worker_launch))


def started(state, key, run, dispatch, item):
    workers = crazy_diamond.read_json(state.workers, {}) or {}
    record = workers.get(key) or {}
    if record.get("run") != run:
        print(f"run {run} is not the worker of {key} (state.py next starts one); change nothing", file=sys.stderr)
        return 1
    if record["dispatch"] not in (None, dispatch):
        print(f"run {run} of {key} is dispatch {record['dispatch']}; change nothing", file=sys.stderr)
        return 1
    record.update(dispatch=dispatch, item=item or record["item"])
    crazy_diamond.write_json(state.workers, workers)
    return emit({"key": key, "item": record["item"], "dispatch": dispatch})


def done(cfg, state, key, run=None, end_head_sha=None, moved=False):
    workers = crazy_diamond.read_json(state.workers, {}) or {}
    record = workers.get(key)
    if record is None:
        print(f"{key} has no worker record", file=sys.stderr)
        return 1
    if run is not None and record.get("run") != run:
        print(f"run {run} is no longer the worker of {key}; its record stays as it is", file=sys.stderr)
        return 1
    if run is not None and end_head_sha is None:
        workers[key] = worker_runs.without_report(record, crazy_diamond.utcnow())
        crazy_diamond.write_json(state.workers, workers)
        return emit({"key": key, "item": record.get("item"), "lost": True})
    result = {"key": key, "item": record.get("item")}
    if moved:
        now = crazy_diamond.utcnow()
        stops = [*record.get("moved", []),
                 {"dispatch": record["dispatch"], "at": now.isoformat(), "head_sha": end_head_sha}]
        result["retry"] = len(stops) < outlook.MAX_MOVED_STOPS
        if result["retry"]:
            workers[key] = dict(crazy_diamond.without_run(record, crazy_diamond.MOVED, now), moved=stops)
        else:
            result.update(moved=stops, kinds=sorted({e["kind"] for e in record["events"]}))
    if not result.get("retry"):
        del workers[key]
    buckets = crazy_diamond.record_buckets(cfg.round_limits, record)
    start_head_sha = record.get("start_head_sha") or (
        ((record.get("events") or [{}])[0].get("pr") or {}).get("head_sha")
    )
    rounds_prs = read_rounds(state)
    rounds_prs[key] = crazy_diamond.record_worker_completion(
        rounds_prs.get(key), start_head_sha, end_head_sha, buckets
    )
    crazy_diamond.write_json(state.rounds, {"prs": rounds_prs})
    crazy_diamond.write_json(state.workers, workers)
    return emit(result)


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
    "--artifact <filename> --disposition <fixed|wontfix|false_positive|follow_up> "
    "--actor <worker|owner> --reason <text> [--detail <text>] [--commit-sha <sha>] [--grounds-file <json>] [--item <N>] "
    "(--fingerprint <hex> | --file <path> --summary <text> [--skill <name>])"
)
RECORD_ROUND_USAGE = ("usage: state.py record-round --repo <OWNER/REPO> --pr <N> --target-sha <sha> "
                      "--input-file <json> [--dry-run]")
NEEDS_YOU_USAGE = "usage: state.py needs-you --repo <OWNER/REPO> --pr <N> --comment-file <path>"
PUBLISH_TRIAGE_USAGE = "usage: state.py publish-triage --repo <OWNER/REPO> --pr <N>"
ANSWER_QUESTION_USAGE = ("usage: state.py answer-question --repo <OWNER/REPO> --pr <N> --question <id> "
                         "[--option <letter>] [--answer <text>] [--disposition <wontfix|false_positive|follow_up>] "
                         "[--item <N>] [--actor <worker|owner>]; at least one of --option and --answer, and only --answer "
                         "with --actor worker")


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


def parse_required_flags(args, required, optional, usage):
    opts = parse_flag_values(args, (*required, *optional), usage)
    missing = [flag for flag in required if flag not in opts]
    if missing:
        raise ValueError(f"missing required flag(s): {', '.join(missing)}\n{usage}")
    return opts


def parse_repo_flag(raw):
    if not re.fullmatch(crazy_diamond.REPO_RE, raw):
        raise ValueError(f"--repo must be OWNER/REPO, got {raw!r}")
    return raw


def parse_number_flag(opts, flag):
    if not re.fullmatch(r"[0-9]+", opts[flag]) or int(opts[flag]) < 1:
        raise ValueError(f"{flag} must be a positive integer, got {opts[flag]!r}")
    return int(opts[flag])


def parse_item_flag(opts):
    if ("--item" in opts) != (opts.get("--disposition") == crazy_diamond.FOLLOW_UP):
        raise ValueError(f"--disposition {crazy_diamond.FOLLOW_UP} and --item <N> only go together: the item is the open "
                         "Orca item that holds the work")
    if "--item" not in opts:
        return None
    if opts.get("--actor", verifier_questions.OWNER) != verifier_questions.OWNER:
        raise ValueError(f"--disposition {crazy_diamond.FOLLOW_UP} needs --actor owner: only the owner can send a finding "
                         "to another PR, so ask with a question that has it as an option")
    return parse_number_flag(opts, "--item")


def verifier_config(home):
    """(publish_pr_artifact, verifier_artifacts_dir), or the defaults with a warning when the config is broken."""
    try:
        cfg = crazy_diamond.load_config(home)
        return cfg.publish_pr_artifact, cfg.verifier_artifacts_dir
    except crazy_diamond.ConfigError as e:
        if os.path.exists(os.path.join(home, crazy_diamond.CONFIG_REL)):
            print(f"warning: disabling PR artifact publish due to config error: {e}", file=sys.stderr)
        return crazy_diamond.DEFAULT_PUBLISH_PR_ARTIFACT, None


def read_logs(state):
    """(the lines of verifier-questions.jsonl, the triage entries)."""
    return (verifier_questions.read_log(state.verifier_questions),
            verifier_triage.read_log(state.verifier_triage))


def emit_published(state, output, publish_enabled, logs, written, verifier_artifacts_dir):
    """Publishes the report of the PR of written and prints output with the result. Call it outside state.lock."""
    if publish_enabled:
        lines, entries = logs
        error = crazy_diamond.publish_verification_triage(
            entries, verifier_questions.fold(lines, entries), written, verifier_artifacts_dir)
        standing_triage.record_command_published(state, written["repo"], written["pr_number"])
        output["pr_artifact_published"] = error is None
        if error is not None:
            output["pr_artifact_error"] = error
    return emit(output)


def record_triage(home, state, args, publish_enabled=False, verifier_artifacts_dir=None):
    required = ("--repo", "--pr", "--target-sha", "--artifact", "--disposition", "--actor", "--reason")
    optional = ("--detail", "--commit-sha", "--grounds-file", "--item", "--fingerprint", "--skill", "--file", "--summary")
    try:
        opts = parse_required_flags(args, required, optional, RECORD_TRIAGE_USAGE)
        if opts["--disposition"] == crazy_diamond.NEEDS_HUMAN:
            raise ValueError(f"--disposition {crazy_diamond.NEEDS_HUMAN} needs a question the owner can answer: "
                             f"use record-round with the finding in a question\n{RECORD_ROUND_USAGE}")
        too_long = record_fields.too_long(opts["--reason"], "--reason", "--detail")
        if too_long:
            raise ValueError(too_long)
        pr_number = parse_number_flag(opts, "--pr")
        has_fp = "--fingerprint" in opts
        has_parts = any(flag in opts for flag in ("--skill", "--file", "--summary"))
        if has_fp and has_parts:
            raise ValueError(f"cannot mix --fingerprint with --skill/--file/--summary\n{RECORD_TRIAGE_USAGE}")
        if not has_fp and not has_parts:
            raise ValueError(f"specify --fingerprint or --file and --summary\n{RECORD_TRIAGE_USAGE}")
        if has_parts and ("--file" not in opts or "--summary" not in opts):
            raise ValueError(f"--file and --summary are required when --fingerprint is omitted\n{RECORD_TRIAGE_USAGE}")
        item_number = parse_item_flag(opts)
        grounds = None
        if "--grounds-file" in opts:
            with open(opts["--grounds-file"], encoding="utf-8") as f:
                grounds = json.load(f)
    except (OSError, ValueError) as e:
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
        "severity": crazy_diamond.finding_severity(
            verifier_artifacts_dir, opts["--repo"], pr_number, opts["--target-sha"], fingerprint),
        "disposition": opts["--disposition"],
        "actor": opts["--actor"],
        "reason": opts["--reason"],
        "commit_sha": opts.get("--commit-sha"),
        "detail": opts.get("--detail"),
    }
    try:
        entry["grounds"] = decline_grounds.parse_given(grounds, "--grounds-file", entry["disposition"], entry["actor"],
                                                       entry["reason"])
        if item_number:
            entry["item"] = follow_up_item.read_open_item(item_number, entry["repo"], pr_number, [fingerprint])
        with outlook.recording(home, state):
            recorded = verifier_triage.append_entry(state.verifier_triage, entry)
            logs = read_logs(state) if publish_enabled else None
    except crazy_diamond.TriageError as e:
        return crazy_diamond.usage_exit(f"invalid triage entry: {e}")

    return emit_published(state, recorded, publish_enabled, logs, recorded, verifier_artifacts_dir)


def record_round(home, state, args, publish_enabled, verifier_artifacts_dir):
    dry_run = "--dry-run" in args
    try:
        opts = parse_required_flags([a for a in args if a != "--dry-run"],
                                    ("--repo", "--pr", "--target-sha", "--input-file"), (), RECORD_ROUND_USAGE)
        repo, pr_number = parse_repo_flag(opts["--repo"]), parse_number_flag(opts, "--pr")
        with open(opts["--input-file"], encoding="utf-8") as f:
            raw = json.load(f)
    except (OSError, ValueError) as e:
        return crazy_diamond.usage_exit(str(e))
    try:
        with crazy_diamond.locked(state) if dry_run else outlook.recording(home, state):
            lines, entries = read_logs(state)
            asked, recorded = verifier_questions.plan_round(
                raw, verifier_artifacts_dir, repo, pr_number, opts["--target-sha"], lines, entries)
            if not dry_run:
                # A run that dies in between leaves questions without records, which the next round asks again.
                if asked:
                    crazy_diamond.append_jsonl(state.verifier_questions, asked)
                if recorded:
                    crazy_diamond.append_jsonl(state.verifier_triage, recorded)
    except crazy_diamond.TriageError as e:
        return crazy_diamond.usage_exit(f"invalid round, nothing was recorded: {e}")

    if dry_run:
        if asked:
            sys.stdout.write(verifier_questions.render_needs_you(verifier_artifacts_dir, repo, pr_number, asked))
        else:
            print("the round is valid and asks nothing", file=sys.stderr)
        return 0
    output = {"questions": [q["id"] for q in asked], "records": recorded,
              "numbers": crazy_diamond.read_verified_pr(verifier_artifacts_dir, repo, pr_number).numbers}
    if not recorded:
        return emit(output)
    written = next((e for e in reversed(recorded) if e["disposition"] == "fixed"), recorded[-1])
    return emit_published(state, output, publish_enabled, (lines + asked, entries + recorded), written,
                          verifier_artifacts_dir)


def needs_you(state, args, verifier_artifacts_dir):
    try:
        opts = parse_required_flags(args, ("--repo", "--pr", "--comment-file"), (), NEEDS_YOU_USAGE)
        repo, pr_number = parse_repo_flag(opts["--repo"]), parse_number_flag(opts, "--pr")
    except ValueError as e:
        return crazy_diamond.usage_exit(str(e))
    questions = verifier_questions.open_questions(verifier_questions.fold(*read_logs(state)), repo, pr_number)
    if not questions:
        print(f"no question is open on {repo}#{pr_number}", file=sys.stderr)
        return 1
    comment = verifier_questions.render_needs_you(verifier_artifacts_dir, repo, pr_number, questions)
    path = opts["--comment-file"]
    try:
        with open(path, "w", encoding="utf-8") as f:
            f.write(comment)
    except OSError as e:
        return crazy_diamond.usage_exit(f"cannot write --comment-file: {e}")
    orca_args = ["--comment-file", path]
    for question in questions:
        orca_args += ["--ask", verification_text.ask_line(question)]
        for index in range(len(question["options"])):
            orca_args += ["--option", verification_text.option_label(question, index)]
        orca_args += ["--recommended", str(verification_text.recommended_index(question) + 1)]
    return emit({"questions": [q["id"] for q in questions], "orca_args": orca_args})


def find_question(logs, repo, pr_number, qid):
    question = next((q for q in verifier_questions.fold(*logs)
                     if (q["repo"], q["pr_number"], q["id"]) == (repo, pr_number, qid)), None)
    if question is None:
        raise crazy_diamond.TriageError(f"{repo}#{pr_number} has no question {qid}")
    return question


def answer_question(home, state, args, publish_enabled, verifier_artifacts_dir):
    try:
        opts = parse_required_flags(args, ("--repo", "--pr", "--question"),
                                    ("--option", "--answer", "--disposition", "--item", "--actor"), ANSWER_QUESTION_USAGE)
        repo, pr_number = parse_repo_flag(opts["--repo"]), parse_number_flag(opts, "--pr")
        letter, text = opts.get("--option"), opts.get("--answer")
        if letter is None and text is None:
            raise ValueError(ANSWER_QUESTION_USAGE)
        if text is not None and not text.strip():
            raise ValueError("--answer must not be empty")
        disposition = opts.get("--disposition")
        if disposition is not None and disposition not in crazy_diamond.SUPPRESSING_DISPOSITIONS:
            raise ValueError(f"--disposition must be one of {', '.join(crazy_diamond.SUPPRESSING_DISPOSITIONS)}, "
                             f"got {disposition!r}")
        item_number = parse_item_flag(opts)
        actor = opts.get("--actor", verifier_questions.OWNER)
        if actor not in (verifier_questions.OWNER, verifier_questions.WORKER):
            raise ValueError(f"--actor must be worker or owner, got {actor!r}")
        if actor == verifier_questions.WORKER and (text is None or letter is not None or disposition is not None):
            raise ValueError("--actor worker only closes a question whose subject is gone: it needs --answer, and "
                             "--option and --disposition are the owner's")
    except ValueError as e:
        return crazy_diamond.usage_exit(str(e))
    try:
        item = None
        if item_number:
            with crazy_diamond.locked(state):
                asked = find_question(read_logs(state), repo, pr_number, opts["--question"])
            item = follow_up_item.read_open_item(item_number, repo, pr_number, verifier_questions.question_findings(asked))
        with outlook.recording(home, state):
            lines, entries = read_logs(state)
            question = find_question((lines, entries), repo, pr_number, opts["--question"])
            if actor == verifier_questions.WORKER and question["owner_answered_at"]:
                raise crazy_diamond.TriageError(f"the owner already answered {question['id']}")
            labels = [verification_text.option_label(question, i) for i in range(len(question["options"]))]
            letters = [label[0] for label in labels]
            option = letters.index(letter) if letter in letters else None
            if letter is not None and option is None:
                raise crazy_diamond.TriageError(f"{question['id']} has no option {letter!r}: {'; '.join(labels)}")
            head = {"schema_version": crazy_diamond.TRIAGE_SCHEMA_VERSION, "recorded_at": crazy_diamond.now_iso(),
                    "repo": repo, "pr_number": pr_number}
            answered = {**head, "type": verifier_questions.ANSWERED_LINE, "id": question["id"], "option": option,
                        "text": text.strip() if text else None, "actor": actor}
            answer = "; ".join(([labels[option]] if option is not None else []) + ([text] if text else []))
            recorded = [verifier_triage.validate_entry({
                **head,
                "target_sha": question["target_sha"],
                "artifact": question["artifact"],
                "fingerprint": fingerprint,
                "severity": crazy_diamond.finding_severity(verifier_artifacts_dir, repo, pr_number,
                                                           question["target_sha"], fingerprint),
                "disposition": disposition,
                "actor": "owner",
                "reason": " ".join(f"{question['id']}: {answer}".split()),
                "commit_sha": None,
                "item": item,
            }) for fingerprint in (verifier_questions.question_findings(question) if disposition else [])]
            crazy_diamond.append_jsonl(state.verifier_questions, [answered])
            if recorded:
                crazy_diamond.append_jsonl(state.verifier_triage, recorded)
    except crazy_diamond.TriageError as e:
        return crazy_diamond.usage_exit(f"invalid answer, nothing was recorded: {e}")
    return emit_published(
        state,
        {"question": question["id"], "option": option, "text": answered["text"], "actor": actor, "records": recorded},
        publish_enabled, (lines + [answered], entries + recorded), question, verifier_artifacts_dir)


def publish_triage(state, args, publish_enabled, verifier_artifacts_dir):
    try:
        opts = parse_required_flags(args, ("--repo", "--pr"), (), PUBLISH_TRIAGE_USAGE)
        repo, pr_number = parse_repo_flag(opts["--repo"]), parse_number_flag(opts, "--pr")
    except ValueError as e:
        return crazy_diamond.usage_exit(str(e))
    if not publish_enabled or not verifier_artifacts_dir:
        return emit({"result": standing_triage.NOTHING,
                     "why": "the config lacks publish_pr_artifact: true or verifier_artifacts_dir"})
    artifacts = list_pr_artifacts(verifier_artifacts_dir, repo, pr_number)
    if not artifacts:
        return emit({"result": standing_triage.NOTHING, "why": f"no verifier artifact of {repo}#{pr_number} is saved"})
    sha = artifacts[0]["target_sha"]
    result, why = standing_triage.publish(state, verifier_artifacts_dir, repo, pr_number, sha, seconds=60,
                                          ask_github=True)
    emit({"result": result, "target_sha": sha, "why": why})
    return 1 if result == standing_triage.FAILED else 0


def list_log(cmd, args, read):
    """Prints what read() returns as JSON, only for --repo and --pr when given."""
    try:
        opts = parse_flag_values(args, ("--repo", "--pr"), f"usage: state.py {cmd} [--repo <OWNER/REPO>] [--pr <N>]")
        repo = parse_repo_flag(opts["--repo"]) if "--repo" in opts else None
        pr_number = parse_number_flag(opts, "--pr") if "--pr" in opts else None
    except ValueError as e:
        return crazy_diamond.usage_exit(str(e))
    items = [item for item in read() if repo in (None, item["repo"]) and pr_number in (None, item["pr_number"])]
    print(json.dumps(items, ensure_ascii=False, indent=2))
    return 0


def show(home, state):
    readers = {
        "verifier_triage": verifier_triage.read_log,
        "verifier_questions": lambda _: verifier_questions.fold(*read_logs(state)),
    }
    data = {}
    for name in crazy_diamond.FILES:
        path = getattr(state, name)
        data[name] = readers.get(name, crazy_diamond.read_json)(path) if os.path.exists(path) else None
    try:
        data["waiting"] = outlook.load(crazy_diamond.load_config(home), state, crazy_diamond.utcnow()).waiting()
    except crazy_diamond.ConfigError as e:
        data["waiting"] = f"unknown: {e}"
    print(json.dumps(data, ensure_ascii=False, indent=2))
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
            with outlook.recording(home, state):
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
        with outlook.recording(home, state):
            return hold(state, target[0], target[1], delta)
    state = crazy_diamond.State(crazy_diamond.resolve_state_dir(home))
    if cmd == "claim" and not args:
        return claim(state)
    if cmd == "route" and len(args) == 1:
        with outlook.recording(home, state):
            return route(state, args[0])
    if cmd == "started" and args:
        usage = "usage: state.py started <pr key> --run <run> --dispatch <id> [--item <N>]"
        try:
            opts = parse_required_flags(args[1:], ("--run", "--dispatch"), ("--item",), usage)
            item = parse_number_flag(opts, "--item") if "--item" in opts else None
        except ValueError as e:
            return crazy_diamond.usage_exit(str(e))
        with crazy_diamond.locked(state):
            return started(state, args[0], opts["--run"], opts["--dispatch"], item)
    if cmd == "done":
        usage = "usage: state.py done <pr key> [--run <run>] [--head-sha <sha>] [--moved, with both of them]"
        try:
            if not args:
                raise ValueError(usage)
            moved = "--moved" in args[1:]
            opts = parse_flag_values([a for a in args[1:] if a != "--moved"], ("--run", "--head-sha"), usage)
            if not all(value.strip() for value in opts.values()) or (moved and len(opts) < 2):
                raise ValueError(usage)
        except ValueError as e:
            return crazy_diamond.usage_exit(str(e))
        cfg = load_config(home)
        state = crazy_diamond.State(cfg.state_dir)
        with outlook.recording(home, state):
            return done(cfg, state, args[0], opts.get("--run"), opts.get("--head-sha", "").strip() or None, moved)
    if cmd == "outlook" and not args:
        cfg = load_config(home)
        return emit(outlook.report(cfg, crazy_diamond.State(cfg.state_dir), crazy_diamond.utcnow()))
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
        with outlook.recording(home, state):
            return reset_rounds(state, pr_key, bucket=bucket)
    if cmd == "release" and len(args) == 2:
        target = hold_args(args)
        if not target:
            return crazy_diamond.usage_exit("usage: state.py release <OWNER/REPO> <PR number or branch glob>")
        with outlook.recording(home, state):
            return release(state, *target)
    if cmd == "finish" and not args:
        crazy_diamond.remove(state.processing)
        return 0
    if cmd == "ack-stop" and not args:
        return ack_stop(state)
    if cmd == "record-triage":
        return record_triage(home, state, args, *verifier_config(home))
    if cmd == "record-round":
        return record_round(home, state, args, *verifier_config(home))
    if cmd == "needs-you":
        return needs_you(state, args, verifier_config(home)[1])
    if cmd == "answer-question":
        return answer_question(home, state, args, *verifier_config(home))
    if cmd == "publish-triage":
        return publish_triage(state, args, *verifier_config(home))
    if cmd == "list-triage":
        return list_log(cmd, args, lambda: verifier_triage.read_log(state.verifier_triage))
    if cmd == "list-questions":
        return list_log(cmd, args, lambda: verifier_questions.fold(*read_logs(state)))
    if cmd == "unreported-stop" and not args:
        stop = crazy_diamond.read_json(state.stop)
        return 0 if stop and not stop.get("reported") else 1
    if cmd == "show" and not args:
        return show(home, state)
    return crazy_diamond.usage_exit(USAGE)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
