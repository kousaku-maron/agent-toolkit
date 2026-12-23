#!/usr/bin/env python3
"""The state and immutable verification artifacts of moody-blues.

    state.py [--home DIR] claim
    state.py [--home DIR] finish
    state.py [--home DIR] ack-stop
    state.py [--home DIR] unreported-stop
    state.py [--home DIR] ack-missing-skills
    state.py [--home DIR] show
    state.py [--home DIR] write-artifact [--input-file PATH] [--review-mode MODE] [--previous-sha SHA]
    state.py [--home DIR] list-artifacts [--repo OWNER/REPO] [--pr NUMBER]
    state.py [--home DIR] earlier-findings <OWNER/REPO> <PR_NUMBER>
    state.py [--home DIR] show-artifact <OWNER/REPO> <PR_NUMBER> <SHA>
"""
import json
import os
import sys

import moody_blues
import verification_artifacts

USAGE = __doc__.split("\n\n", 1)[1]


def emit(data):
    print(json.dumps(data, ensure_ascii=False, indent=2))
    return 0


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
    print(f"acknowledged missing skills for {missing.get('agent')}: {', '.join(missing.get('skills') or [])}")
    return 0


def write_artifact(artifacts_dir, args, publish_enabled=False):
    usage = "usage: state.py write-artifact [--input-file PATH] [--review-mode MODE] [--previous-sha SHA]"
    input_file = None
    review_mode = None
    previous_sha = None
    i = 0
    while i < len(args):
        flag = args[i]
        if flag == "--input-file":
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

    try:
        artifact = moody_blues.normalize_artifact(raw, artifacts_dir)
        moody_blues.write_artifact_atomic(artifacts_dir, artifact)
    except moody_blues.ArtifactExistsError as e:
        print(str(e), file=sys.stderr)
        return 3
    except (moody_blues.ArtifactError, OSError) as e:
        print(str(e), file=sys.stderr)
        return 1

    output = dict(artifact)
    if publish_enabled:
        history = verification_artifacts.list_pr_artifacts(
            artifacts_dir,
            artifact["repo"],
            artifact["pr_number"],
        )
        markdown = moody_blues.render_verification_report(artifact, history=history)
        try:
            moody_blues.publish_pr_artifact(
                artifact["repo"],
                artifact["pr_number"],
                moody_blues.PR_ARTIFACT_IDENTIFIER,
                markdown,
                commit_oid=artifact["target_sha"],
            )
        except moody_blues.PrArtifactError as e:
            print(f"warning: failed to publish PR artifact: {e}", file=sys.stderr)
            output["pr_artifact_published"] = False
            output["pr_artifact_error"] = str(e)
        else:
            output["pr_artifact_published"] = True

    return emit(output)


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

    if cmd == "claim" and not args:
        return claim(state)
    if cmd == "finish" and not args:
        moody_blues.remove(state.processing)
        return 0
    if cmd == "ack-stop" and not args:
        return ack_stop(state)
    if cmd == "unreported-stop" and not args:
        stop = moody_blues.read_json(state.stop)
        return 0 if stop and not stop.get("reported") else 1
    if cmd == "ack-missing-skills" and not args:
        return ack_missing_skills(state)
    if cmd == "show" and not args:
        return emit(
            {
                **{name: moody_blues.read_json(getattr(state, name)) for name in moody_blues.FILES},
                "artifacts": verification_artifacts.list_artifact_files(artifacts_dir),
            }
        )
    if cmd == "write-artifact":
        return write_artifact(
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
