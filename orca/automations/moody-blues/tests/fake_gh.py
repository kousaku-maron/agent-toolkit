#!/usr/bin/env python3
"""A fake `gh` for moody-blues tests.

Supports:
  - `gh api graphql -f query=... [-f q=...]`
  - `gh api --paginate --slurp repos/<owner>/<repo>/pulls/<number>/files`
  - `gh api repos/<owner>/<repo>/compare/<a>...<b>?per_page=1`, and the same with the diff media type
  - `gh api --method PUT /repos/<owner>/<repo>/pulls/<number>/artifacts/<identifier> --input -`

The JSON fixture (FAKE_GH_FIXTURE) holds:
  - "viewer": login string
  - "repos": list of existing OWNER/REPO strings
  - "prs": list of GraphQL PullRequest nodes
  - "pr_files": {"OWNER/REPO#N": ["path1", ...]} for paginated REST file calls
  - "ancestors": {"<commit>": ["<commits it contains>", ...]}
  - "diffs": {"<base>...<head>": "<diff>"}; a pair it lacks is a 404
  - "compare_seconds": how long each compare call takes
  - "issue_count": optional override for search.issueCount
  - "fail": optional {"exit", "stdout"?, "stderr"?} returned for every call
"""
import json
import os
import re
import sys
import time


def main(argv):
    with open(os.environ["FAKE_GH_FIXTURE"], encoding="utf-8") as f:
        fx = json.load(f)
    raw_stdin = None
    if "--input" in argv:
        idx = argv.index("--input")
        if idx + 1 < len(argv) and argv[idx + 1] == "-":
            raw_stdin = sys.stdin.read()

    log_path = os.environ.get("FAKE_GH_LOG")
    if log_path:
        entry = {"argv": argv}
        if raw_stdin is not None:
            entry["stdin"] = raw_stdin
        with open(log_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry) + "\n")

    fail = fx.get("fail")
    if fail:
        sys.stdout.write(fail.get("stdout", ""))
        sys.stderr.write(fail.get("stderr", ""))
        return fail["exit"]

    if argv[:2] == ["api", "graphql"]:
        fields = dict(argv[i + 1].split("=", 1) for i in range(len(argv) - 1) if argv[i] == "-f")
        query = fields.get("query", "")
        data, errors = {}, []
        for alias, owner, name, rest in re.findall(
            r'(\w+): repository\(owner: "([^"]+)", name: "([^"]+)"\) \{ (\w+)', query
        ):
            repo = f"{owner}/{name}"
            if repo not in fx.get("repos", []):
                data[alias] = None
                errors.append(
                    {"type": "NOT_FOUND", "path": [alias], "message": f"Could not resolve to a Repository {repo}"}
                )
            elif rest == "nameWithOwner":
                data[alias] = {"nameWithOwner": repo}
        if "viewer" in query:
            data["viewer"] = {"login": fx.get("viewer", "alice")}
        if "search(" in query:
            repos = re.findall(r"repo:(\S+)", fields.get("q", ""))
            nodes = [n for n in fx.get("prs", []) if n["repository"]["nameWithOwner"] in repos]
            data["search"] = {"issueCount": fx.get("issue_count", len(nodes)), "nodes": nodes}
        print(json.dumps({"data": data, **({"errors": errors} if errors else {})}))
        if errors:
            print("gh: GraphQL error", file=sys.stderr)
            return 1
        return 0

    if argv[:1] == ["api"] and len(argv) >= 2:
        method = None
        if "--method" in argv:
            m_idx = argv.index("--method")
            if m_idx + 1 < len(argv):
                method = argv[m_idx + 1]
        if method == "PUT" and raw_stdin is not None:
            endpoint_arg = next((a for a in argv[1:] if a.startswith("/repos/")), "")
            m_art = re.fullmatch(r"/repos/([^/]+/[^/]+)/pulls/(\d+)/artifacts/([^/]+)", endpoint_arg)
            if m_art:
                payload = json.loads(raw_stdin)
                print(json.dumps({
                    "repo": m_art.group(1),
                    "pr_number": int(m_art.group(2)),
                    "identifier": m_art.group(3),
                    "type": payload.get("type"),
                }))
                return 0
        endpoint = argv[-1]
        m = re.fullmatch(r"repos/[^/]+/[^/]+/compare/(\w+)\.\.\.(\w+)(\?per_page=1)?", endpoint)
        if m:
            time.sleep(fx.get("compare_seconds", 0))
        if m and m.group(3):
            print(json.dumps({"status": "ahead" if m.group(1) in fx.get("ancestors", {}).get(m.group(2), []) else "diverged"}))
            return 0
        if m:
            diff = fx.get("diffs", {}).get(f"{m.group(1)}...{m.group(2)}")
            if diff is None or "Accept: application/vnd.github.diff" not in argv:
                print("gh: Not Found (HTTP 404)", file=sys.stderr)
                return 1
            sys.stdout.write(diff)
            return 0
        m = re.fullmatch(r"repos/([^/]+/[^/]+)/pulls/(\d+)/files", endpoint)
        if m:
            key = f"{m.group(1)}#{m.group(2)}"
            paths = fx.get("pr_files", {}).get(key, [])
            page_size = 100
            items = [{"filename": p} for p in paths]
            pages = [items[i:i + page_size] for i in range(0, len(items), page_size)] or [[]]
            if "--slurp" in argv:
                print(json.dumps(pages))
            else:
                print(json.dumps(items))
            return 0

    print(f"fake gh: unsupported {argv}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
