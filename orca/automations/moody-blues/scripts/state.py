#!/usr/bin/env python3
"""The state and immutable verification artifacts of moody-blues.

    state.py [--home DIR] claim
    state.py [--home DIR] finish
    state.py [--home DIR] ack-stop
    state.py [--home DIR] unreported-stop
    state.py [--home DIR] ack-missing-skills
    state.py [--home DIR] show
    state.py [--home DIR] write-artifact [--input-file PATH]
    state.py [--home DIR] list-artifacts [--repo OWNER/REPO] [--pr NUMBER]
    state.py [--home DIR] show-artifact <OWNER/REPO> <PR_NUMBER> <SHA>
"""
import json
import os
import sys

import moody_blues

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


def _list_artifact_files(artifacts_dir):
    if not os.path.isdir(artifacts_dir):
        return []
    base_real = os.path.realpath(artifacts_dir)
    names = []
    for entry in sorted(os.listdir(artifacts_dir)):
        if not entry.endswith(".json") or entry.startswith(".tmp-"):
            continue
        full = os.path.join(artifacts_dir, entry)
        if os.path.islink(full) or not os.path.isfile(full):
            continue
        target_real = os.path.realpath(full)
        if os.path.commonpath([base_real, target_real]) != base_real or os.path.dirname(target_real) != base_real:
            continue
        names.append(entry)
    return names


def write_artifact(artifacts_dir, args):
    input_file = None
    i = 0
    while i < len(args):
        if args[i] == "--input-file":
            if i + 1 >= len(args) or not args[i + 1]:
                return moody_blues.usage_exit("usage: state.py write-artifact [--input-file PATH]")
            if input_file is not None:
                return moody_blues.usage_exit("usage: state.py write-artifact [--input-file PATH]")
            input_file = args[i + 1]
            i += 2
        else:
            return moody_blues.usage_exit("usage: state.py write-artifact [--input-file PATH]")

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

    try:
        artifact = moody_blues.normalize_artifact(raw)
        moody_blues.write_artifact_atomic(artifacts_dir, artifact)
    except moody_blues.ArtifactExistsError as e:
        print(str(e), file=sys.stderr)
        return 3
    except (moody_blues.ArtifactError, OSError) as e:
        print(str(e), file=sys.stderr)
        return 1

    return emit(artifact)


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
    for name in _list_artifact_files(artifacts_dir):
        path = os.path.join(artifacts_dir, name)
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError) as e:
            print(f"cannot read {name}: {e}", file=sys.stderr)
            return 1
        if not isinstance(data, dict):
            continue
        if repo_filter is not None and data.get("repo") != repo_filter:
            continue
        if pr_filter is not None and data.get("pr_number") != pr_filter:
            continue
        items.append(data)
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
                "artifacts": _list_artifact_files(artifacts_dir),
            }
        )
    if cmd == "write-artifact":
        return write_artifact(artifacts_dir, args)
    if cmd == "list-artifacts":
        return list_artifacts(artifacts_dir, args)
    if cmd == "show-artifact":
        return show_artifact(artifacts_dir, args)
    return moody_blues.usage_exit(USAGE)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
