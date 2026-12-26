#!/usr/bin/env python3
"""The state and immutable verification artifacts of moody-blues.

    state.py [--home DIR] next                                     starts the next PR of pending.json if a slot is free
    state.py [--home DIR] started <pr key> --run R --dispatch D [--item N]
                                                                   records a running worker's dispatch and item; exit 1
                                                                   when run R is no longer the PR's worker, which must
                                                                   then change nothing
    state.py [--home DIR] done <pr key> --run R                    deletes the record of a worker that ended
    state.py [--home DIR] ack-stop
    state.py [--home DIR] unreported-stop
    state.py [--home DIR] ack-missing-skills
    state.py [--home DIR] ack-outlook-unreadable                   the owner has been told about outlook_unreadable.json;
                                                                   the PRs of pending.json are next
    state.py [--home DIR] show
    state.py [--home DIR] write-artifact [--run R] [--input-file PATH] [--review-mode MODE] [--previous-sha SHA]
                                                                   with a run that is no longer the PR's worker, exit 1
    state.py [--home DIR] list-artifacts [--repo OWNER/REPO] [--pr NUMBER]
    state.py [--home DIR] earlier-findings <OWNER/REPO> <PR_NUMBER>
    state.py [--home DIR] show-artifact <OWNER/REPO> <PR_NUMBER> <SHA>
"""
import json
import os
import sys

import moody_blues
import verification_artifacts
import worker_runs

USAGE = __doc__.split("\n\n", 1)[1]


def emit(data):
    print(json.dumps(data, ensure_ascii=False, indent=2))
    return 0


def next_worker(state, artifacts_dir):
    """Marks the first PR of pending.json that still needs one running, and prints what its worker needs; exit 1 when
    there is none or no slot is free."""
    pending = moody_blues.read_json(state.pending)
    if pending is None:
        print("nothing pending", file=sys.stderr)
        return 1
    if pending.get("missing_skills"):
        return emit(pending)
    if pending.get("outlook_unreadable"):
        return emit({"outlook_unreadable": pending["outlook_unreadable"]})
    workers = moody_blues.read_json(state.workers) or {}
    running = sum(r["state"] == moody_blues.RUNNING for r in workers.values())
    prs, why = pending["prs"], "every pending PR has a worker or an artifact"
    while prs:
        pr, record = prs[0], workers.get(prs[0]["key"]) or {}
        artifact = moody_blues.artifact_path(artifacts_dir, pr["repo"], pr["number"], pr["head_sha"])
        if record.get("state") == moody_blues.RUNNING or os.path.lexists(artifact):
            prs.pop(0)
            continue
        if running >= pending["max_parallel_workers"]:
            why = f"all {running} worker slots are busy; {len(prs)} PRs wait for the next precheck"
            break
        prs.pop(0)
        failures = record.get("failures", 0) if record.get("head_sha") == pr["head_sha"] else 0
        run = worker_runs.new_run()
        workers[pr["key"]] = {
            "state": moody_blues.RUNNING, "run": run, "head_sha": pr["head_sha"], "base_sha": pr["base_sha"],
            "url": pr["url"], "item": None, "dispatch": None, "failures": failures, "started_at": moody_blues.now_iso()}
        moody_blues.write_json(state.workers, workers)
        moody_blues.write_json(state.pending, pending)
        return emit({**pr, "run": run, **{k: pending[k] for k in ("skills", "worker_model", "worker_start_args")
                                          if k in pending}})
    moody_blues.remove(state.pending)
    print(why, file=sys.stderr)
    return 1


def started(state, key, run, dispatch, item):
    workers = moody_blues.read_json(state.workers) or {}
    record = workers.get(key) or {}
    if record.get("run") != run:
        print(f"run {run} is not the worker of {key} (state.py next starts one); change nothing", file=sys.stderr)
        return 1
    if record["dispatch"] not in (None, dispatch):
        print(f"run {run} of {key} is dispatch {record['dispatch']}; change nothing", file=sys.stderr)
        return 1
    record.update(dispatch=dispatch, item=item or record["item"])
    moody_blues.write_json(state.workers, workers)
    return emit({"key": key, "item": record["item"], "dispatch": dispatch})


def done(state, artifacts_dir, key, run):
    workers = moody_blues.read_json(state.workers) or {}
    record = workers.get(key) or {}
    if record.get("run") != run:
        print(f"run {run} is no longer the worker of {key}; nothing to delete", file=sys.stderr)
        return 1
    repo, number = key.rsplit("#", 1)
    verified = os.path.lexists(moody_blues.artifact_path(artifacts_dir, repo, int(number), record["head_sha"]))
    if verified:
        del workers[key]
    else:
        workers[key] = moody_blues.failed_record(record, moody_blues.utcnow())
    moody_blues.write_json(state.workers, workers)
    return emit({"key": key, "item": record["item"], "head_sha": record["head_sha"], "verified": verified})


def parse_flags(args, required, optional, usage):
    """{flag: value} of args, or SystemExit(2)."""
    pairs = dict(zip(args[::2], args[1::2]))
    if (len(args) % 2 or len(pairs) != len(args) // 2 or not all(pairs.values())
            or not set(required) <= set(pairs) <= {*required, *optional}
            or not pairs.get("--item", "1").isdigit()):
        raise SystemExit(moody_blues.usage_exit(usage))
    return pairs


def ack_stop(state):
    stop = moody_blues.read_json(state.stop)
    if not stop:
        print("no stop to acknowledge")
        return 0
    moody_blues.write_json(state.stop, dict(stop, reported=True))
    print(f"acknowledged: {stop.get('message')}")
    return 0


def ack_missing_skills(state):
    missing = moody_blues.read_json(state.missing_skills)
    if not missing:
        print("no missing skills to acknowledge")
        return 0
    moody_blues.write_json(state.missing_skills, dict(missing, reported=True))
    moody_blues.remove(state.pending)
    print(f"acknowledged missing skills for {missing.get('agent')}: {', '.join(missing.get('skills') or [])}")
    return 0


def ack_outlook_unreadable(state):
    record, pending = moody_blues.read_json(state.outlook_unreadable), moody_blues.read_json(state.pending) or {}
    if record:
        moody_blues.write_json(state.outlook_unreadable, dict(record, reported=True))
    if pending.pop("outlook_unreadable", None):
        moody_blues.write_json(state.pending, pending)
    print("acknowledged: outlook_unreadable.json" if record else "crazy-diamond's outlook.json can be read again")
    return 0


def record_of_run(state, raw, run):
    """The workers.json record of the worker that writes this artifact, or None when run is not the worker of its head."""
    record = (moody_blues.read_json(state.workers) or {}).get(f"{raw.get('repo')}#{raw.get('pr_number')}") or {}
    return record if record.get("run") == run and record["head_sha"] == raw.get("target_sha") else None


def write_artifact(state, artifacts_dir, args, publish_enabled=False):
    usage = "usage: state.py write-artifact [--run R] [--input-file PATH] [--review-mode MODE] [--previous-sha SHA]"
    run = None
    input_file = None
    review_mode = None
    previous_sha = None
    i = 0
    while i < len(args):
        flag = args[i]
        if flag == "--run":
            if i + 1 >= len(args) or not args[i + 1] or run is not None:
                return moody_blues.usage_exit(usage)
            run = args[i + 1]
            i += 2
        elif flag == "--input-file":
            if i + 1 >= len(args) or not args[i + 1] or input_file is not None:
                return moody_blues.usage_exit(usage)
            input_file = args[i + 1]
            i += 2
        elif flag == "--review-mode":
            if i + 1 >= len(args) or review_mode is not None:
                return moody_blues.usage_exit(usage)
            review_mode = args[i + 1]
            i += 2
        elif flag == "--previous-sha":
            if i + 1 >= len(args) or previous_sha is not None:
                return moody_blues.usage_exit(usage)
            previous_sha = args[i + 1]
            i += 2
        else:
            return moody_blues.usage_exit(usage)

    try:
        if input_file is not None:
            with open(input_file, encoding="utf-8") as f:
                text = f.read()
        else:
            text = sys.stdin.read()
    except OSError as e:
        print(f"cannot read artifact input: {e}", file=sys.stderr)
        return 1

    try:
        raw = json.loads(text)
    except ValueError as e:
        print(f"invalid artifact JSON: {e}", file=sys.stderr)
        return 1

    if isinstance(raw, dict):
        if review_mode is not None:
            raw["review_mode"] = review_mode
        if previous_sha is not None:
            raw["previous_sha"] = previous_sha

    base_sha = None
    if run is not None and isinstance(raw, dict):
        record = record_of_run(state, raw, run)
        if record is None:
            print(f"run {run} is not the worker of this head; nothing was saved", file=sys.stderr)
            return 1
        base_sha = record["base_sha"]
    try:
        return emit(moody_blues.save_artifact(artifacts_dir, raw, base_sha=base_sha,
                                              publish=publish_enabled))
    except moody_blues.ArtifactExistsError as e:
        print(str(e), file=sys.stderr)
        return 3
    except (moody_blues.ArtifactError, OSError) as e:
        print(str(e), file=sys.stderr)
        return 1


def list_artifacts(artifacts_dir, args):
    repo_filter = None
    pr_filter = None
    i = 0
    while i < len(args):
        if args[i] == "--repo":
            if i + 1 >= len(args) or not args[i + 1]:
                return moody_blues.usage_exit("usage: state.py list-artifacts [--repo OWNER/REPO] [--pr NUMBER]")
            repo_filter = args[i + 1]
            if not moody_blues.is_valid_repo(repo_filter):
                return moody_blues.usage_exit(f"invalid --repo: {repo_filter!r}")
            i += 2
        elif args[i] == "--pr":
            if i + 1 >= len(args) or not args[i + 1].isdigit() or int(args[i + 1]) < 1:
                return moody_blues.usage_exit("usage: state.py list-artifacts [--repo OWNER/REPO] [--pr NUMBER]")
            pr_filter = int(args[i + 1])
            i += 2
        else:
            return moody_blues.usage_exit("usage: state.py list-artifacts [--repo OWNER/REPO] [--pr NUMBER]")

    items = []
    for name in verification_artifacts.list_artifact_files(artifacts_dir):
        path = os.path.join(artifacts_dir, name)
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError) as e:
            print(f"warning: ignoring artifact {name}: {e}", file=sys.stderr)
            continue
        if not isinstance(data, dict):
            continue
        if repo_filter is not None and data.get("repo") != repo_filter:
            continue
        if pr_filter is not None and data.get("pr_number") != pr_filter:
            continue
        items.append(data)
    return emit(items)


def earlier_findings(artifacts_dir, args):
    """What the next artifact of the PR has to account for: every finding so far, with the texts and decisions it keeps.
    A null text is one the next artifact must write, and null decisions are ones it may write."""
    if len(args) != 2 or not args[1].isdigit() or int(args[1]) < 1:
        return moody_blues.usage_exit("usage: state.py earlier-findings <OWNER/REPO> <PR_NUMBER>")
    if not moody_blues.is_valid_repo(args[0]):
        return moody_blues.usage_exit(f"invalid repo: {args[0]!r}")
    artifacts = verification_artifacts.list_pr_artifacts(artifacts_dir, args[0], int(args[1]))
    said = verification_artifacts.said_about(artifacts)
    items = []
    for found in verification_artifacts.earlier_findings(artifacts):
        status = verification_artifacts.last_status(said[found.fingerprint])
        items.append({
            "id": f"F{found.number}",
            "found_in": {key: found.found_in[key] for key in ("target_sha", "created_at")},
            **{key: found.finding.get(key) for key in ("skill", "severity", "file", "line", "summary", "failure_path")},
            **moody_blues.known_texts(said[found.fingerprint]),
            "decisions": moody_blues.known_decisions_of(said[found.fingerprint]),
            "last_status": status and {"target_sha": status[0]["target_sha"],
                                       **{key: status[1].get(key) for key in ("status", "checked_by", "status_note")}},
        })
    return emit(items)


def show_artifact(artifacts_dir, args):
    if len(args) != 3:
        return moody_blues.usage_exit("usage: state.py show-artifact <OWNER/REPO> <PR_NUMBER> <SHA>")
    repo, pr_raw, sha = args
    if not pr_raw.isdigit() or int(pr_raw) < 1:
        print(f"invalid pr_number: {pr_raw!r}", file=sys.stderr)
        return 1
    pr_number = int(pr_raw)
    try:
        dest = moody_blues.artifact_path(artifacts_dir, repo, pr_number, sha)
    except moody_blues.ArtifactError as e:
        print(str(e), file=sys.stderr)
        return 1
    try:
        with open(dest, encoding="utf-8") as f:
            sys.stdout.write(f.read())
    except FileNotFoundError:
        print(f"artifact not found: {os.path.basename(dest)}", file=sys.stderr)
        return 1
    except OSError as e:
        print(f"cannot read artifact: {e}", file=sys.stderr)
        return 1
    return 0


def main(argv):
    home, rest = moody_blues.home_arg(argv)
    if not rest:
        return moody_blues.usage_exit(USAGE)
    cmd, args = rest[0], rest[1:]
    state = moody_blues.State.from_dir(moody_blues.resolve_state_dir(home))
    artifacts_dir = moody_blues.resolve_artifacts_dir(home)

    if cmd == "next" and not args:
        with moody_blues.locked(state):
            return next_worker(state, artifacts_dir)
    if cmd == "started" and args:
        opts = parse_flags(args[1:], ("--run", "--dispatch"), ("--item",),
                           "usage: state.py started <pr key> --run <run> --dispatch <id> [--item <N>]")
        with moody_blues.locked(state):
            return started(state, args[0], opts["--run"], opts["--dispatch"], int(opts.get("--item", 0)))
    if cmd == "done" and args:
        opts = parse_flags(args[1:], ("--run",), (), "usage: state.py done <pr key> --run <run>")
        with moody_blues.locked(state):
            return done(state, artifacts_dir, args[0], opts["--run"])
    if cmd == "ack-stop" and not args:
        return ack_stop(state)
    if cmd == "unreported-stop" and not args:
        stop = moody_blues.read_json(state.stop)
        return 0 if stop and not stop.get("reported") else 1
    if cmd == "ack-missing-skills" and not args:
        return ack_missing_skills(state)
    if cmd == "ack-outlook-unreadable" and not args:
        with moody_blues.locked(state):
            return ack_outlook_unreadable(state)
    if cmd == "show" and not args:
        return emit(
            {
                **{name: moody_blues.read_json(getattr(state, name)) for name in moody_blues.FILES},
                "artifacts": verification_artifacts.list_artifact_files(artifacts_dir),
            }
        )
    if cmd == "write-artifact":
        return write_artifact(
            state,
            artifacts_dir,
            args,
            publish_enabled=moody_blues.resolve_publish_pr_artifact(home),
        )
    if cmd == "list-artifacts":
        return list_artifacts(artifacts_dir, args)
    if cmd == "earlier-findings":
        return earlier_findings(artifacts_dir, args)
    if cmd == "show-artifact":
        return show_artifact(artifacts_dir, args)
    return moody_blues.usage_exit(USAGE)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
