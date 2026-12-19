#!/usr/bin/env python3
"""A fake `gh` for the tests, answering from a JSON fixture.

    FAKE_GH_FIXTURE=gh.json fake_gh.py issue view <url> --json state

The fixture holds:
- "issues" {url: "OPEN" | "CLOSED" | {"state", "body", "comments": [text], "closing": [N]}} (an unlisted
  issue is open, with no body); `issue view` answers state, body, comments, and closedByPullRequestsReferences.
- "timeline" {N: ["OWNER/REPO#M", ...]}: the PRs whose cross-references `api .../issues/N/timeline` prints, one per
  line, as its --jq filter would.
- "prs" {url: {"state", "isDraft", "reviewDecision", "author", "baseRefName", "headRefName"}}; `pr view` prints it
  with author as {"login"} (default "owner"). `api repos/R/issues/N` is a PR when a PR url ends in /pull/N.
- "me": the gh user's login (default "owner").
- "branches": the branches that exist (default: every branch); "merged_heads" {branch: base}: the base of the
  merged PR whose head was that branch; "default_branch" (default "main"); "missing" [N]: numbers that are neither
  an issue nor a PR, for which `api repos/R/issues/N` fails with HTTP 404.
Each call is appended to FAKE_GH_LOG as one JSON line.
"""
import json
import os
import re
import sys


NOT_FOUND = object()


def pr_numbers(fx):
    return {int(m.group(1)) for url in fx.get("prs", {}) for m in [re.search(r"/pull/(\d+)$", url)] if m}


def answer(fx, argv):
    """The fake's stdout for argv, or None when it has no answer."""
    if argv[:2] == ["issue", "view"]:
        raw = fx.get("issues", {}).get(argv[2], "OPEN")
        issue = raw if isinstance(raw, dict) else {"state": raw}
        return {"state": issue.get("state", "OPEN"), "body": issue.get("body", ""),
                "comments": [{"body": c} for c in issue.get("comments", [])],
                "closedByPullRequestsReferences": [{"number": n} for n in issue.get("closing", [])]}
    if argv[:2] == ["pr", "view"] and argv[2] in fx.get("prs", {}):
        pr = dict(fx["prs"][argv[2]])
        pr["author"] = {"login": pr.get("author", "owner")}
        return pr
    if argv[:2] == ["pr", "list"] and "--head" in argv:
        base = fx.get("merged_heads", {}).get(argv[argv.index("--head") + 1])
        return [{"baseRefName": base}] if base else []
    if argv[:2] == ["repo", "view"]:
        return {"defaultBranchRef": {"name": fx.get("default_branch", "main")}}
    if argv[:2] == ["api", "user"]:
        return {"login": fx.get("me", "owner")}
    if argv[0] == "api" and len(argv) > 1:
        path = argv[1]
        m = re.fullmatch(r"repos/[^/]+/[^/]+/git/matching-refs/heads/(.+)", path)
        if m:
            branch = m.group(1)
            exists = "branches" not in fx or branch in fx["branches"]
            return [{"ref": f"refs/heads/{branch}"}] if exists else []
        m = re.fullmatch(r"repos/[^/]+/[^/]+/issues/(\d+)/timeline", path)
        if m:
            return "\n".join(fx.get("timeline", {}).get(m.group(1), []))
        m = re.fullmatch(r"repos/[^/]+/[^/]+/issues/(\d+)", path)
        if m:
            n = int(m.group(1))
            if n in fx.get("missing", []):
                return NOT_FOUND
            return dict({"number": n}, **({"pull_request": {}} if n in pr_numbers(fx) else {}))
    return None


def main(argv):
    path = os.environ["FAKE_GH_FIXTURE"]
    fx = {}
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            fx = json.load(f)
    log = os.environ.get("FAKE_GH_LOG")
    if log:
        with open(log, "a", encoding="utf-8") as f:
            f.write(json.dumps(argv) + "\n")
    out = answer(fx, argv)
    if out is NOT_FOUND:
        print("gh: Not Found (HTTP 404)", file=sys.stderr)
        return 1
    if out is None:
        print(f"fake gh: no answer for {' '.join(argv)}", file=sys.stderr)
        return 1
    print(out if isinstance(out, str) else json.dumps(out))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
