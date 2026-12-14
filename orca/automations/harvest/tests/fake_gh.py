#!/usr/bin/env python3
"""A fake `gh` for the tests: answers `gh api graphql -f query=... [-f alias=search]` from a JSON fixture.

    FAKE_GH_FIXTURE=fixture.json FAKE_GH_LOG=calls.jsonl gh api graphql -f query=...

The fixture holds "repos" (repositories that exist), "items" (Issue and PullRequest nodes in GraphQL shape),
"hidden" (item keys no search returns), "cost" (rateLimit cost per call), "issue_count" (the issueCount every
search reports, instead of its real count), "no_end_cursor" (true: pages give no endCursor), and "fail" ({"exit", "stdout"?, "stderr"?}, returned for every call).
A search honors repo:, is:issue/is:pr, and is:open/is:closed only, and pages by `first` and `after`.
Each call is appended to the log as {"searches", "afters", "numbers", "parents"}.
"""
import json
import os
import re
import sys

REPO_FIELD = re.compile(r'(\w+): repository\(owner: ("[^"]*"), name: ("[^"]*")\) \{ (\w+)(?:\(([^)]*)\))?')


def key(node):
    return f"{node['repository']['nameWithOwner']}#{node['number']}"


def matches(node, q):
    repo = re.search(r"repo:(\S+)", q).group(1)
    kind = "PullRequest" if "is:pr" in q else "Issue"
    want_open = "is:open" in q
    return (node["repository"]["nameWithOwner"] == repo and node["__typename"] == kind
            and (node["state"] == "OPEN") == want_open)


def main(argv):
    with open(os.environ["FAKE_GH_FIXTURE"], encoding="utf-8") as f:
        fx = json.load(f)
    fields = dict(argv[i + 1].split("=", 1) for i in range(len(argv) - 1) if argv[i] == "-f")
    query = fields.pop("query", "")
    numbers, parents = [], []
    data, errors = {}, []
    for alias, owner, name, what, args in REPO_FIELD.findall(query):
        repo = f"{json.loads(owner)}/{json.loads(name)}"
        if repo not in fx.get("repos", []):
            data[alias] = None
            errors.append({"type": "NOT_FOUND", "path": [alias], "message": f"Could not resolve to a Repository {repo}"})
        elif what == "nameWithOwner":
            data[alias] = {"nameWithOwner": repo}
        elif what == "issueOrPullRequest":
            n = int(re.search(r"number: (\d+)", args).group(1))
            numbers.append(f"{repo}#{n}")
            node = next((i for i in fx.get("items", []) if key(i) == f"{repo}#{n}"), None)
            data[alias] = {"issueOrPullRequest": node}
            if node is None:
                errors.append({"type": "NOT_FOUND", "path": [alias, "issueOrPullRequest"], "message": "not found"})
        elif what == "pullRequests":
            head = json.loads(re.search(r'headRefName: ("[^"]*")', args).group(1))
            parents.append(f"{repo}:{head}")
            data[alias] = {"pullRequests": {"nodes": [
                i for i in fx.get("items", []) if i["__typename"] == "PullRequest"
                and i["repository"]["nameWithOwner"] == repo and i.get("headRefName") == head]}}
    searches, afters = [], []
    for alias, var, first, after in re.findall(r"(\w+): search\(query: \$(\w+), type: ISSUE, first: (\d+)"
                                               r"(?:, after: \$(\w+))?\)", query):
        q = fields[var]
        searches.append(q)
        start = int(fields[after]) if after else 0
        afters.append(start)
        nodes = [n for n in fx.get("items", []) if matches(n, q) and key(n) not in fx.get("hidden", [])]
        end = start + int(first)
        data[alias] = {"issueCount": fx.get("issue_count", len(nodes)), "nodes": nodes[start:end],
                       "pageInfo": {"hasNextPage": end < len(nodes),
                                    "endCursor": None if fx.get("no_end_cursor") else str(end)}}
    if "rateLimit" in query:
        data["rateLimit"] = {"cost": fx.get("cost", 1)}
    with open(os.environ["FAKE_GH_LOG"], "a", encoding="utf-8") as f:
        f.write(json.dumps({"searches": searches, "afters": afters, "numbers": numbers, "parents": parents}) + "\n")
    if argv[:2] != ["api", "graphql"]:
        print(f"fake gh: unsupported {argv}", file=sys.stderr)
        return 1
    fail = fx.get("fail")
    if fail:
        sys.stdout.write(fail.get("stdout", ""))
        sys.stderr.write(fail.get("stderr", ""))
        return fail["exit"]
    print(json.dumps({"data": data, **({"errors": errors} if errors else {})}))
    if errors:
        print("gh: GraphQL error", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
