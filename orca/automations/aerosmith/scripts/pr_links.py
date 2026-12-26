"""What `state.py done` does on GitHub with a bundle's PR: whether it closes the issues it fixes, and one comment
per issue on the line that fixes it."""
from __future__ import annotations
import dataclasses
import re
import urllib.parse

import aerosmith
from closing_refs import closing_refs  # aerosmith puts orca/lib on sys.path

PR_URL = re.compile(r"https?://github\.com/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)/pull/(\d+)")
# What the check of a PR's links found: every link as it should be, some to add or remove, GitHub not read, or
# nothing to check.
OK, MISMATCH, UNREAD, NONE = "ok", "mismatch", "unread", "none"
# What became of an issue's comment.
POSTED, EXISTS, INVALID, FAILED = "posted", "exists", "invalid", "failed"


# ---------------------------------------------------------------- links

@dataclasses.dataclass(frozen=True)
class PullRequest:
    url: str
    repository: str
    number: int
    merged: bool
    named: frozenset       # the issue tasks (OWNER/REPO#N, lowercase) its description names with a closing keyword
    closes: frozenset      # the issue tasks it is linked to, so that landing on the default branch closes them
    closes_on_merge: bool  # merging it into its present base closes them


def read_pr(url):
    """The PR as gh reads it now, or raises GhError.

    On the default branch GitHub's own links are the truth. On any other base GitHub makes no link from a keyword
    until the PR's base becomes the default branch, and a link it still shows there closes nothing, so the
    description is. GitHub's stacked PRs (`stack`) close their issues when the stack's base is the default branch."""
    m = PR_URL.match(url)
    if not m:
        raise aerosmith.GhError(f"{url} is not a PR's URL")
    repository, number = m.group(1), int(m.group(2))
    url = aerosmith.pr_url(repository, number)
    view = aerosmith.gh_json(["api", f"repos/{repository}/pulls/{number}"])
    base, default = view["base"]["ref"], view["base"]["repo"]["default_branch"]
    named = frozenset(ref.lower() for ref in closing_refs(repository, view["body"]))
    closes = named
    if base == default:
        linked = aerosmith.gh_json(["pr", "view", url, "--json", "closingIssuesReferences"])
        closes = frozenset(_issue_ref(i["url"]).lower() for i in linked["closingIssuesReferences"])
    stack = view.get("stack")
    return PullRequest(url=url, repository=repository, number=number, merged=view["merged"], named=named,
                       closes=closes, closes_on_merge=(stack["base"]["ref"] if stack else base) == default)


def _issue_ref(url):
    owner, repo, number = aerosmith.ISSUE_URL.match(url).groups()
    return f"{owner}/{repo}#{number}"


def _ref_in(pr, issue_url):
    """The issue as the PR's own text names it: #N, or OWNER/REPO#N for another repository's."""
    ref = _issue_ref(issue_url)
    repository, number = ref.split("#")
    return f"#{number}" if repository.lower() == pr.repository.lower() else ref


def links(status, missing=None, extra=(), closes_on_merge=None, **error):
    return dict({"status": status, "missing": missing or {}, "extra": list(extra),
                 "closes_on_merge": closes_on_merge}, **error)


def check(pr, inside, outside):
    """The links to add and remove: `inside` are the issue tasks the PR fixes, `outside` those of the run it does not
    ({task id: issue URL})."""
    missing = {tid: f"Closes {_ref_in(pr, url)}" for tid, url in inside.items() if tid not in pr.closes}
    extra = [tid for tid in outside if tid in pr.closes]
    return links(MISMATCH if missing or extra else OK, missing, extra, pr.closes_on_merge)


def advice(pr, found):
    """The lines that say how to mend what `check` found."""
    missing, extra = found["missing"], found["extra"]
    if pr.merged:
        return ([f"{pr.url} has merged without closing {', '.join(missing)}, and a line added now closes nothing. "
                 "Tell the owner to close them by hand."] if missing else []) + \
               ([f"{pr.url} has merged and says it closes {', '.join(extra)}, which it does not fix. Tell the owner "
                 "to check that they are open."] if extra else [])
    out = []
    to_write = [line for tid, line in missing.items() if tid not in pr.named]
    if to_write:
        lines = " ".join(f"'{line}'" for line in to_write)
        out += [f"{pr.url} does not close {', '.join(t for t in missing if t not in pr.named)}. Put the lines at the "
                "top of its description, where no open code block hides them, and keep the rest:",
                f"  f=$(mktemp) && {{ printf '%s\\n' {lines} ''; gh pr view {pr.url} --json body --jq .body; }} > "
                f"\"$f\" && gh pr edit {pr.url} --body-file \"$f\"",
                "When the PR fixes only a part of one, take it out of handled in the report instead."]
    waiting = [tid for tid in missing if tid in pr.named]
    if waiting:
        out.append(f"The description of {pr.url} has the line for {', '.join(waiting)}, but GitHub has not linked it "
                   "yet. Leave the line as it is.")
    if extra:
        out.append(f"{pr.url} closes {', '.join(extra)}, which the report does not list as handled. Remove the "
                   "closing line or the link on the PR, or, when the PR fixes all of it, move it to handled.")
    return out


# ---------------------------------------------------------------- comments on fixes

class InvalidFix(Exception):
    pass


@dataclasses.dataclass(frozen=True)
class Fix:
    commit: str
    path: str
    anchor: str  # L12 or L12-L20
    reason: str


def parse_fix(raw):
    """A Fix from an entry of the report's fixes, or raises InvalidFix."""
    if not isinstance(raw, dict):
        raise InvalidFix("the report's fixes has no entry for it with commit, path, lines, and reason")
    commit, path, lines, reason = (str(raw.get(k) or "").strip() for k in ("commit", "path", "lines", "reason"))
    if not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise InvalidFix(f"commit must be a full 40-digit commit id, not {commit!r}")
    if not path or path.startswith("/") or ".." in path.split("/"):
        raise InvalidFix(f"path must be a file's path from the repository's root, not {path!r}")
    m = re.fullmatch(r"([1-9]\d*)(?:-([1-9]\d*))?", lines)
    if not m or int(m.group(2) or m.group(1)) < int(m.group(1)):
        raise InvalidFix(f"lines must be a line or a range such as 12 or 12-20, not {lines!r}")
    if not reason:
        raise InvalidFix("reason is missing")
    return Fix(commit, path, f"L{m.group(1)}" + (f"-L{m.group(2)}" if m.group(2) else ""), " ".join(reason.split()))


def permalink(pr, fix):
    return f"https://github.com/{pr.repository}/blob/{fix.commit}/{urllib.parse.quote(fix.path)}#{fix.anchor}"


def mark(tid):
    """The line that tells a later `done` that the task has its comment."""
    return f"<!-- aerosmith fix:{tid} -->"


def post_fixes(pr, fixes):
    """Comments on the PR once per task of `fixes` ({task id: (issue URL, entry of the report's fixes)}); returns
    {task id: {"status", "url"?, "error"?}}."""
    try:
        written = set(aerosmith.gh_lines(["api", f"repos/{pr.repository}/issues/{pr.number}/comments?per_page=100",
                                          "--paginate", "--jq", ".[].body"]))
    except aerosmith.GhError as e:
        return {tid: {"status": FAILED, "error": str(e)} for tid in fixes}
    return {tid: {"status": EXISTS} if mark(tid) in written else _post_fix(pr, tid, issue_url, raw)
            for tid, (issue_url, raw) in fixes.items()}


def _post_fix(pr, tid, issue_url, raw):
    try:
        fix = parse_fix(raw)
        _check_file(pr, fix)
        body = f"{permalink(pr, fix)}\n\nissue {_ref_in(pr, issue_url)}: {fix.reason}\n\n{mark(tid)}"
        posted = aerosmith.gh_json(["api", "--method", "POST", f"repos/{pr.repository}/issues/{pr.number}/comments",
                                    "-f", f"body={body}"])
    except InvalidFix as e:
        return {"status": INVALID, "error": str(e)}
    except aerosmith.GhError as e:
        return {"status": FAILED, "error": str(e)}
    return {"status": POSTED, "url": posted["html_url"]}


def _check_file(pr, fix):
    try:
        aerosmith.gh_json(["api", f"repos/{pr.repository}/contents/{urllib.parse.quote(fix.path)}?ref={fix.commit}"])
    except aerosmith.GhError as e:
        if "HTTP 404" not in str(e):
            raise
        raise InvalidFix(f"GitHub has no {fix.path} at commit {fix.commit}") from None
