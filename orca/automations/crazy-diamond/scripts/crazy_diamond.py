"""Shared parts of crazy-diamond: config, state files, the gh runner, and the PR model.

Python standard library only. Every script takes --home DIR (the bot home, default: the current
directory) and reads <home>/config/crazy-diamond.yaml.
"""
import contextlib
import dataclasses
import datetime
import fcntl
import fnmatch
import json
import os
import re
import shutil
import subprocess
import sys

SCRIPTS_DIR = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.normpath(os.path.join(SCRIPTS_DIR, "..", "..", "..", "lib")))
from yaml_subset import YamlError, parse_yaml  # noqa: E402

CONFIG_REL = os.path.join("config", "crazy-diamond.yaml")
DEFAULT_STATE_DIR = os.path.join("state", "crazy-diamond")
DEFAULT_MAX_PARALLEL_WORKERS = 2
DEFAULT_QUIET_MINUTES = 15
QUEUED, RUNNING = "queued", "running"  # workers.json record["state"]

KINDS = ("conflict", "ci_failed", "comment")
DEFAULT_ACTIONS = {"conflict": "merge_base", "ci_failed": "fix_ci", "comment": "triage_comments"}
NOTIFY, IGNORE = "notify", "ignore"
ACTIONS = ("merge_base", "fix_ci", "triage_comments", NOTIFY, IGNORE)  # or skill:<name>

# What one GraphQL call reads. A new comment is always among the newest, so `last:` catches it
# unless more than the cap arrive within one run.
MAX_PRS = 20
MAX_CONTEXTS = 100
MAX_COMMENTS = 30
MAX_REVIEWS = 30
MAX_THREADS = 30
MAX_THREAD_COMMENTS = 10

FAILED_CONCLUSIONS = {"FAILURE", "TIMED_OUT", "STARTUP_FAILURE", "ACTION_REQUIRED"}
FAILED_STATES = {"FAILURE", "ERROR"}
AUTH_MARKS = ("gh auth login", "HTTP 401", "Bad credentials")  # read on stderr only: stdout carries review bodies


# ---------------------------------------------------------------- config

class ConfigError(Exception):
    pass


@dataclasses.dataclass(frozen=True)
class Config:
    repositories: tuple
    exclude_labels: tuple
    exclude_branches: tuple  # fnmatch globs on the head branch
    exclude_drafts: bool
    comment_authors: tuple   # normalized logins; empty = everyone but the viewer
    actions: dict            # kind -> action
    max_parallel_workers: int
    quiet_minutes: int       # a PR whose head or base moved this recently wakes nobody; 0 = off
    state_dir: str


_KNOWN = {"repositories", "exclude", "comment_authors", "actions", "max_parallel_workers", "quiet_minutes",
          "state_dir"}
REPO_RE = r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+"


def norm_login(login):
    """Lowercased, with a trailing [bot] dropped."""
    login = (login or "ghost").lower()
    return login[:-5] if login.endswith("[bot]") else login


def parse_config(data, home):
    """Builds a Config from parsed YAML, or raises ConfigError naming every problem."""
    problems = [f"{key}: unknown key" for key in data if key not in _KNOWN]

    def strings(value, name):
        if value is None:
            return ()
        if not isinstance(value, list) or not all(isinstance(v, str) and v for v in value):
            problems.append(f"{name}: must be a list of names")
            return ()
        return tuple(value)

    def mapping(name, keys):
        value = data.get(name)
        if value is None:
            return {}
        if not isinstance(value, dict):
            problems.append(f"{name}: must be a mapping")
            return {}
        problems.extend(f"{name}.{key}: unknown key" for key in value if key not in keys)
        return value

    repos = strings(data.get("repositories"), "repositories")
    if not repos:
        problems.append("repositories: list at least one OWNER/REPO")
    problems.extend(f"repositories: not OWNER/REPO: {r}" for r in repos
                    if not re.fullmatch(REPO_RE, r))

    exclude = mapping("exclude", ("labels", "branches", "drafts"))
    drafts = exclude.get("drafts") or "false"
    if drafts not in ("true", "false"):
        problems.append(f"exclude.drafts: must be true or false, not {drafts}")

    actions = dict(DEFAULT_ACTIONS)
    for kind, action in mapping("actions", KINDS).items():
        if action in ACTIONS or (isinstance(action, str) and re.fullmatch(r"skill:[A-Za-z0-9_.:-]+", action)):
            actions[kind] = action
        else:
            problems.append(f"actions.{kind}: {action} is not one of {', '.join(ACTIONS)}, or skill:<name>")

    max_workers = data.get("max_parallel_workers") or str(DEFAULT_MAX_PARALLEL_WORKERS)
    if not isinstance(max_workers, str) or not max_workers.isdigit() or int(max_workers) < 1:
        problems.append(f"max_parallel_workers: must be a whole number of 1 or more, not {max_workers}")
        max_workers = str(DEFAULT_MAX_PARALLEL_WORKERS)

    quiet = data.get("quiet_minutes") or str(DEFAULT_QUIET_MINUTES)
    if not isinstance(quiet, str) or not quiet.isdigit():
        problems.append(f"quiet_minutes: must be a whole number of 0 or more, not {quiet}")
        quiet = str(DEFAULT_QUIET_MINUTES)

    state_dir = data.get("state_dir") or DEFAULT_STATE_DIR
    if not isinstance(state_dir, str):
        problems.append("state_dir: must be a path")
        state_dir = DEFAULT_STATE_DIR

    if problems:
        raise ConfigError("; ".join(problems))
    return Config(
        repositories=repos,
        exclude_labels=strings(exclude.get("labels"), "exclude.labels"),
        exclude_branches=strings(exclude.get("branches"), "exclude.branches"),
        exclude_drafts=drafts == "true",
        comment_authors=tuple(norm_login(a) for a in strings(data.get("comment_authors"), "comment_authors")),
        actions=actions,
        max_parallel_workers=int(max_workers),
        quiet_minutes=int(quiet),
        state_dir=os.path.join(home, state_dir),
    )


def load_config(home):
    path = os.path.join(home, CONFIG_REL)
    try:
        with open(path, encoding="utf-8") as f:
            data = parse_yaml(f.read())
    except FileNotFoundError:
        raise ConfigError(f"{path} is missing; copy config.example.yaml there") from None
    except YamlError as e:
        raise ConfigError(f"{path}: {e}") from None
    try:
        return parse_config(data, home)
    except ConfigError as e:
        raise ConfigError(f"{path}: {e}") from None


def resolve_state_dir(home):
    """The configured state dir, or the default one when the config cannot be read."""
    try:
        return load_config(home).state_dir
    except ConfigError:
        return os.path.join(home, DEFAULT_STATE_DIR)


# ---------------------------------------------------------------- PR model

@dataclasses.dataclass(frozen=True)
class Comment:
    id: str
    type: str  # issue_comment | review | review_comment
    author: str
    updated_at: str
    url: str
    thread_id: str = None
    path: str = None


@dataclasses.dataclass(frozen=True)
class Check:
    name: str
    url: str


@dataclasses.dataclass(frozen=True)
class PR:
    key: str  # owner/repo#12
    repo: str
    number: int
    url: str
    title: str
    is_draft: bool
    mergeable: str  # MERGEABLE | CONFLICTING | UNKNOWN
    head_ref: str
    head_sha: str
    base_ref: str
    base_sha: str    # the base branch's tip; empty when GitHub returns no baseRef
    labels: tuple
    failing: tuple   # Check, sorted by name, failing on head_sha
    comments: tuple  # Comment

    def to_dict(self):
        return {"key": self.key, "repo": self.repo, "number": self.number, "url": self.url, "title": self.title,
                "head_ref": self.head_ref, "base_ref": self.base_ref, "head_sha": self.head_sha,
                "base_sha": self.base_sha, "is_draft": self.is_draft}


def _nodes(value):
    return [n for n in ((value or {}).get("nodes") or []) if n]


def _failing(node):
    commits = _nodes(node.get("commits"))
    rollup = (commits[-1].get("commit") or {}).get("statusCheckRollup") if commits else None
    found = {}
    for c in _nodes((rollup or {}).get("contexts")):
        if c.get("__typename") == "CheckRun" and c.get("conclusion") in FAILED_CONCLUSIONS:
            found.setdefault(c.get("name", ""), Check(c.get("name", ""), c.get("detailsUrl") or ""))
        elif c.get("__typename") == "StatusContext" and c.get("state") in FAILED_STATES:
            found.setdefault(c.get("context", ""), Check(c.get("context", ""), c.get("targetUrl") or ""))
    return tuple(found[name] for name in sorted(found))


def _comments(node):
    def author(c):
        return ((c.get("author") or {}).get("login")) or "ghost"

    out = [Comment(c["id"], "issue_comment", author(c), c.get("updatedAt", ""), c.get("url", ""))
           for c in _nodes(node.get("comments"))]
    out += [Comment(r["id"], "review", author(r), r.get("updatedAt", ""), r.get("url", ""))
            for r in _nodes(node.get("reviews")) if (r.get("body") or "").strip() and r.get("state") != "PENDING"]
    for t in _nodes(node.get("reviewThreads")):
        out += [Comment(c["id"], "review_comment", author(c), c.get("updatedAt", ""), c.get("url", ""),
                        thread_id=t.get("id"), path=t.get("path"))
                for c in _nodes(t.get("comments"))]
    return tuple(out)


def parse_pr(node):
    """A PR from one search node in the GraphQL shape precheck asks for."""
    repo = node["repository"]["nameWithOwner"]
    return PR(key=f"{repo}#{node['number']}", repo=repo, number=int(node["number"]), url=node.get("url", ""),
              title=node.get("title", ""), is_draft=bool(node.get("isDraft")),
              mergeable=node.get("mergeable") or "UNKNOWN", head_ref=node.get("headRefName", ""),
              head_sha=node.get("headRefOid", ""), base_ref=node.get("baseRefName", ""),
              base_sha=((node.get("baseRef") or {}).get("target") or {}).get("oid") or "",
              labels=tuple(n.get("name", "") for n in _nodes(node.get("labels"))),
              failing=_failing(node), comments=_comments(node))


def is_excluded(cfg, pr):
    return (any(lab in cfg.exclude_labels for lab in pr.labels)
            or any(fnmatch.fnmatchcase(pr.head_ref, glob) for glob in cfg.exclude_branches)
            or (cfg.exclude_drafts and pr.is_draft))


# ---------------------------------------------------------------- holds and the quiet window

def hold_id(repo, target):
    return f"{repo} {target}"


def parse_target(text):
    """A hold target: a PR number (a leading # dropped) or a glob on the head branch; None when empty."""
    if text.startswith("#"):
        return text[1:] if text[1:].isdigit() else None
    return text or None


def hold_matches(hold, repo, number, head_ref):
    target = hold["target"]
    return hold["repo"] == repo and (str(number) == target if target.isdigit()
                                     else fnmatch.fnmatchcase(head_ref, target))


def blocked(cfg, pr_key, head_ref, heads_entry, holds, now):
    """Why no worker may start on this PR now, or None. holds is holds.json's {id: hold}; heads_entry is
    the PR's heads.json entry (None when there is none)."""
    repo, number = pr_key.rsplit("#", 1)
    for _, hold in sorted(holds.items()):
        if now < parse_iso(hold["until"]) and hold_matches(hold, repo, number, head_ref):
            return f"held: {hold['repo']} {hold['target']} until {hold['until']}"
    if heads_entry and now < parse_iso(heads_entry["moved_at"]) + datetime.timedelta(minutes=cfg.quiet_minutes):
        return f"moving: head or base moved at {heads_entry['moved_at']}"
    return None


# ---------------------------------------------------------------- gh

class GhError(Exception):
    def __init__(self, kind, message):
        super().__init__(message)
        self.kind = kind  # auth | api | config
        self.message = message


def classify(code, out, err, repo_aliases=None, missing_ok=False):
    """The `data` of a `gh api graphql` run, or raises GhError. repo_aliases maps an alias to the
    OWNER/REPO it checks; missing_ok returns data whose only errors are NOT_FOUND."""
    if code == 4 or (code != 0 and any(mark in err for mark in AUTH_MARKS)):
        raise GhError("auth", "gh is not logged in; run `gh auth login`")
    try:
        body = json.loads(out)
    except ValueError:
        body = None
    if isinstance(body, dict):
        errors, data = body.get("errors") or [], body.get("data") or {}
        not_found = [e for e in errors if e.get("type") == "NOT_FOUND"]
        missing = [repo_aliases[e["path"][0]] for e in not_found
                   if repo_aliases and (e.get("path") or [None])[0] in repo_aliases and data.get(e["path"][0]) is None]
        if missing:
            raise GhError("config", f"repository not found or no access: {', '.join(missing)}")
        if (not errors and code == 0) or (missing_ok and data and len(not_found) == len(errors)):
            return data
        if errors:
            raise GhError("api", f"GitHub GraphQL error: {errors[0].get('message', errors[0])}")
    lines = (err or out or "").strip().splitlines()
    raise GhError("api", f"gh exited {code}: {lines[-1] if lines else 'no JSON output'}")


def graphql(query, variables=None, repo_aliases=None, missing_ok=False):
    gh = shutil.which("gh")
    if not gh:
        raise GhError("api", "gh is not on PATH; install the GitHub CLI")
    cmd = [gh, "api", "graphql", "-f", f"query={query}"]
    for key, value in (variables or {}).items():
        cmd += ["-f", f"{key}={value}"]
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise GhError("api", f"cannot run gh: {e}") from None
    return classify(p.returncode, p.stdout, p.stderr, repo_aliases, missing_ok)


# ---------------------------------------------------------------- state files

class State:
    def __init__(self, state_dir):
        self.dir = state_dir
        for name in FILES:
            setattr(self, name, os.path.join(state_dir, f"{name}.json"))
        self.lock = os.path.join(state_dir, "state.lock")


FILES = ("seen", "heads", "holds", "workers", "pending", "processing", "stop")


@contextlib.contextmanager
def locked(state):
    """Holds <state>/state.lock exclusively: state.py's read-modify-write of workers.json and holds.json."""
    os.makedirs(state.dir, exist_ok=True)
    with open(state.lock, "a", encoding="utf-8") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield


def read_json(path, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return default


def write_json(path, data):
    """Writes atomically: a temp file in the same folder, then os.replace."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = f"{path}.{os.getpid()}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\n")
    os.replace(tmp, path)


def remove(path):
    try:
        os.remove(path)
    except FileNotFoundError:
        pass


def utcnow():
    return datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0)


def now_iso():
    return utcnow().isoformat()


def parse_iso(text):
    return datetime.datetime.fromisoformat(text)


def live_workers(workers, seen_prs):
    """{key: record} of workers whose PR is still open (in seen.json)."""
    return {k: r for k, r in workers.items() if k in seen_prs}


def home_arg(argv):
    """Splits --home DIR out of argv; returns (home, rest)."""
    home, rest, it = os.getcwd(), [], iter(argv)
    for a in it:
        if a == "--home":
            home = next(it, None)
            if not home:
                raise SystemExit(usage_exit("--home needs a directory"))
        else:
            rest.append(a)
    return os.path.abspath(home), rest


def usage_exit(message):
    print(message, file=sys.stderr)
    return 2
