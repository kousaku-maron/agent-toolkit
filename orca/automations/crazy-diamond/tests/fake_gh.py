#!/usr/bin/env python3
"""A fake `gh` for the tests.

Supports:
  - `gh api graphql -f query=... [-f q=...]`
  - `gh api --method PUT /repos/<owner>/<repo>/pulls/<number>/artifacts/<identifier> --input -`
  - `gh api "/repos/<owner>/<repo>/pulls/<number>/artifacts?commit_oid=<sha>&per_page=100"`, which lists the artifacts
    the PUT calls in the log published and did not fail

    FAKE_GH_FIXTURE=fixture.json FAKE_GH_LOG=calls.jsonl gh api graphql -f query=... -f q=...

The fixture holds "viewer" (login), "repos" (the repositories that exist), "prs" (search nodes in GraphQL
shape), "omit" (PR keys the search leaves out), "issue_count", "states" ({"o/r#N": "OPEN"|"MERGED"|"CLOSED"}),
"teams" ({"org/team": [member logins]}; a team not listed does not exist), and "fail" ({"exit", "stdout"?, "stderr"?}, returned for every call) or "fail_put" (the same, for PUT calls only). Each call is
appended to the log. What replies.py reads and writes is in fake_reviews.py.
"""
import json
import os
import re
import sys

import fake_reviews


def main(argv):
    with open(os.environ["FAKE_GH_FIXTURE"], encoding="utf-8") as f:
        fx = json.load(f)
    raw_stdin = None
    if "--input" in argv:
        idx = argv.index("--input")
        if idx + 1 < len(argv) and argv[idx + 1] == "-":
            raw_stdin = sys.stdin.read()

    fields = dict(argv[i + 1].split("=", 1) for i in range(len(argv) - 1) if argv[i] == "-f")
    query = fields.get("query", "")
    log_entry = {"argv": argv[:2], "search": "search(" in query, "q": fields.get("q"),
                 "teams": "team(slug" in query}
    fail = fx.get("fail") or (fx.get("fail_put") if "PUT" in argv else None)
    if raw_stdin is not None:
        log_entry["full_argv"] = argv
        log_entry["failed"] = bool(fail)
        log_entry["stdin"] = raw_stdin
    with open(os.environ["FAKE_GH_LOG"], "a", encoding="utf-8") as f:
        f.write(json.dumps(log_entry) + "\n")

    if fail:
        sys.stdout.write(fail.get("stdout", ""))
        sys.stderr.write(fail.get("stderr", ""))
        return fail["exit"]

    if fake_reviews.handles(argv, query):
        return fake_reviews.main(argv, fields)

    if argv[:1] == ["api"] and "--method" in argv:
        m_idx = argv.index("--method")
        if m_idx + 1 < len(argv) and argv[m_idx + 1] == "PUT" and raw_stdin is not None:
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

    listed = re.fullmatch(r"(/repos/[^/]+/[^/]+/pulls/\d+/artifacts)\?commit_oid=([0-9a-f]+)&per_page=100", argv[-1])
    if argv[:1] == ["api"] and listed:
        there = {}
        with open(os.environ["FAKE_GH_LOG"], encoding="utf-8") as f:
            for call in map(json.loads, f):
                endpoint, _, name = next((a for a in call.get("full_argv", []) if a.startswith("/repos/")), "").rpartition("/")
                if endpoint == listed[1] and not call["failed"]:
                    there[name, json.loads(call["stdin"]).get("commit_oid")] = json.loads(call["stdin"])["body"]
        print(json.dumps([{"name": name, "commit_oid": oid, "body": body} for (name, oid), body in there.items()
                          if oid == listed[2]]))
        return 0

    if argv[:2] != ["api", "graphql"]:
        print(f"fake gh: unsupported {argv}", file=sys.stderr)
        return 1

    data, errors = {}, []
    for alias, owner, name, rest in re.findall(r'(\w+): repository\(owner: "([^"]+)", name: "([^"]+)"\) \{ (\w+)', query):
        repo = f"{owner}/{name}"
        if repo not in fx.get("repos", []):
            data[alias] = None
            errors.append({"type": "NOT_FOUND", "path": [alias], "message": f"Could not resolve to a Repository {repo}"})
        elif rest == "nameWithOwner":
            data[alias] = {"nameWithOwner": repo}
        else:
            number = re.search(rf"{alias}: repository\([^)]*\) {{ pullRequest\(number: (\d+)\)", query).group(1)
            state = fx.get("states", {}).get(f"{repo}#{number}")
            data[alias] = {"pullRequest": {"state": state} if state else None}
            if state and re.search(rf"{alias}: [^\n]* reviews\(states: PENDING", query):
                data[alias]["pullRequest"]["reviews"] = fake_reviews.pending_reviews()
            if not state:
                errors.append({"type": "NOT_FOUND", "path": [alias, "pullRequest"], "message": "no such PR"})
    team_re = r'(\w+): organization\(login: "([^"]+)"\) \{ team\(slug: "([^"]+)"\) \{ members\(query: "([^"]+)"'
    for alias, org, slug, login in re.findall(team_re, query):
        members = fx.get("teams", {}).get(f"{org}/{slug}")
        if members is None:
            data[alias] = {"team": None}
            errors.append({"type": "NOT_FOUND", "path": [alias, "team"], "message": "no such team"})
        else:
            data[alias] = {"team": {"members": {"nodes": [{"login": m} for m in members if login.lower() in m.lower()]}}}
    if "viewer" in query:
        data["viewer"] = {"login": fx.get("viewer", "alice")}
    if "search(" in query:
        repos = re.findall(r"repo:(\S+)", fields.get("q", ""))
        nodes = [n for n in fx.get("prs", []) if n["repository"]["nameWithOwner"] in repos
                 and f"{n['repository']['nameWithOwner']}#{n['number']}" not in fx.get("omit", [])]
        data["search"] = {"issueCount": fx.get("issue_count", len(nodes)), "nodes": nodes}
    print(json.dumps({"data": data, **({"errors": errors} if errors else {})}))
    if errors:
        print("gh: GraphQL error", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
