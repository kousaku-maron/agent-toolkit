"""Shared parts of crazy-diamond: config, state files, the gh runner, and the PR model.

Python standard library only. Every script takes --home DIR (the bot home, default: the current
directory) and reads <home>/config/automations/crazy-diamond.yaml.
"""
from __future__ import annotations
import contextlib
import dataclasses
import datetime
import fcntl
import fnmatch
import hashlib
import json
import os
import posixpath
import re
import shutil
import subprocess
import sys

SCRIPTS_DIR = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.normpath(os.path.join(SCRIPTS_DIR, "..", "..", "..", "lib")))
from pr_artifact import (  # noqa: E402
    PrArtifactError,
    escape_md_cell,
    publish_pr_artifact,
)
from worker_model import (  # noqa: E402
    ALLOWED_ENTRY_KEYS,
    BOT_JSON_REL,
    ModelSpec,
    WorkerModelError,
    format_worker_start_args,
    parse_fallbacks,
    parse_min_remaining_percent,
    resolve_agent,
    resolve_worker_model,
    validate_fallback_fields,
)
from yaml_subset import YamlError, parse_yaml  # noqa: E402

CONFIG_REL = os.path.join("config", "automations", "crazy-diamond.yaml")
DEFAULT_STATE_DIR = os.path.join("state", "crazy-diamond")
DEFAULT_MAX_PARALLEL_WORKERS = 2
DEFAULT_QUIET_MINUTES = 15
DEFAULT_ROUND_LIMITS = {
    "conflict": 10,
    "ci_failed": 10,
    "comment_machine": 5,
    "comment_human": 10,
    "verifier": 2,
    "total": 20,
}
FIXED_BUCKETS = ("conflict", "ci_failed", "comment.machine", "comment.human", "verifier", "total")
OVERRIDE_BUCKET_PREFIX = "comment.override:"
QUEUED, RUNNING = "queued", "running"  # workers.json record["state"]

KINDS = ("conflict", "ci_failed", "comment", "verifier")
DEFAULT_ACTIONS = {
    "conflict": "merge_base",
    "ci_failed": "fix_ci",
    "comment": "triage_comments",
    "verifier": "fix_verifier",
}
NOTIFY, IGNORE = "notify", "ignore"
ACTIONS = ("merge_base", "fix_ci", "triage_comments", "fix_verifier", NOTIFY, IGNORE)  # or skill:<name>
VERIFIER_SCHEMA_VERSION = 1
SAFE_PATH_PART_RE = r"[A-Za-z0-9._-]+"
DEFAULT_PUBLISH_PR_ARTIFACT = False
PR_ARTIFACT_IDENTIFIER = "verification-triage"
FULL_SHA_RE = re.compile(r"^[0-9a-fA-F]{40}$")
TRIAGE_SCHEMA_VERSION = 1
NOT_TRIAGED = "not_triaged"  # the precheck's: a round limit was reached before a worker looked at the suggestion
TRIAGE_DISPOSITIONS = ("fixed", "needs_human", "wontfix", "false_positive", NOT_TRIAGED)
SUPPRESSING_DISPOSITIONS = frozenset(("wontfix", "false_positive"))
PRECHECK = "precheck"
TRIAGE_ACTORS = ("worker", "owner", PRECHECK)
BLOCKING, SUGGESTION = "blocking", "suggestion"
FINGERPRINT_RE = re.compile(r"^[0-9a-f]{16,64}$")
TRIAGE_REQUIRED_KEYS = (
    "schema_version",
    "recorded_at",
    "repo",
    "pr_number",
    "target_sha",
    "artifact",
    "fingerprint",
    "disposition",
    "actor",
    "reason",
    "commit_sha",
)

# How a worker answers a comment, by author class (machine: a GitHub Bot account; human: anyone else).
# Most cautious first: a reply that covers several findings follows the first kind among them.
REPLY_KINDS = ("needs_owner", "wont_fix", "fixed", "agree")
REPLY_VALUES = ("post", "draft", "react", "none")
MACHINE, HUMAN = "machine", "human"
DEFAULT_REPLIES = {
    MACHINE: dict({k: "draft" for k in REPLY_KINDS}, agree="none"),
    HUMAN: dict({k: "draft" for k in REPLY_KINDS}, agree="react"),
}
LOGIN_RE = r"[A-Za-z0-9-]+(\[bot\])?"
TEAM_RE = r"([A-Za-z0-9-]+)/([A-Za-z0-9_.-]+)"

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
    replies: "Replies"
    worker_models: "WorkerModels"
    round_limits: "RoundLimits"
    verifier_artifacts_dir: str | None = None
    verifier_artifacts_dir_rel: str | None = None
    publish_pr_artifact: bool = DEFAULT_PUBLISH_PR_ARTIFACT


@dataclasses.dataclass(frozen=True)
class RoundLimits:
    conflict: int = DEFAULT_ROUND_LIMITS["conflict"]
    ci_failed: int = DEFAULT_ROUND_LIMITS["ci_failed"]
    comment_machine: int = DEFAULT_ROUND_LIMITS["comment_machine"]
    comment_human: int = DEFAULT_ROUND_LIMITS["comment_human"]
    comment_overrides: dict = dataclasses.field(default_factory=dict)
    verifier: int = DEFAULT_ROUND_LIMITS["verifier"]
    total: int = DEFAULT_ROUND_LIMITS["total"]

    def limit_for(self, bucket):
        if bucket == "conflict":
            return self.conflict
        if bucket == "ci_failed":
            return self.ci_failed
        if bucket == "comment.machine":
            return self.comment_machine
        if bucket == "comment.human":
            return self.comment_human
        if bucket == "verifier":
            return self.verifier
        if bucket == "total":
            return self.total
        if isinstance(bucket, str) and bucket.startswith(OVERRIDE_BUCKET_PREFIX):
            return self.comment_overrides.get(bucket[len(OVERRIDE_BUCKET_PREFIX):])
        return None


@dataclasses.dataclass(frozen=True)
class WorkerModels:
    default: dict[str, ModelSpec]
    by_event: dict[str, dict[str, ModelSpec]]

    def override_for(self, agent, event_kinds):
        fallback = self.default.get(agent)
        if not event_kinds:
            return fallback
        choices = {self.by_event.get(kind, {}).get(agent, fallback) for kind in event_kinds}
        return next(iter(choices)) if len(choices) == 1 else fallback


@dataclasses.dataclass(frozen=True)
class ReplyClass:
    include: tuple  # substrings; a comment counts only when its text holds one. Empty: every comment
    exclude: tuple  # substrings; a comment whose text holds one never counts
    kinds: dict     # reply kind -> post | draft | react | none

    def wants(self, text):
        return ((not self.include or any(s in text for s in self.include))
                and not any(s in text for s in self.exclude))


@dataclasses.dataclass(frozen=True)
class Replies:
    classes: dict    # MACHINE | HUMAN -> ReplyClass
    overrides: tuple  # (who, {kind: value}) in config order; who is a normalized login or org/team

    def teams_to_check(self, login):
        """The org/team overrides that come before the first one naming this login."""
        teams = []
        for who, _ in self.overrides:
            if who == login:
                break
            if "/" in who:
                teams.append(who)
        return tuple(teams)

    def policy(self, author_class, login, teams=frozenset()):
        """{kind: value} for one comment author; teams holds the org/team entries the author belongs to."""
        kinds = dict(self.classes[author_class].kinds)
        for who, values in self.overrides:
            if who == login or who in teams:
                kinds.update(values)
                break
        return kinds


_KNOWN = {"repositories", "exclude", "comment_authors", "actions", "max_parallel_workers", "quiet_minutes",
          "state_dir", "replies", "worker_models", "round_limits", "verifier_artifacts_dir", "publish_pr_artifact"}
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

    replies = parse_replies(data.get("replies"), problems)
    worker_models = parse_worker_models(data.get("worker_models"), problems)
    round_limits = parse_round_limits(data.get("round_limits"), problems)
    verifier_dir, verifier_dir_rel = parse_verifier_artifacts_dir(data.get("verifier_artifacts_dir"), home, problems)

    if "publish_pr_artifact" not in data:
        publish_pr_artifact = DEFAULT_PUBLISH_PR_ARTIFACT
    else:
        raw_publish = data["publish_pr_artifact"]
        if isinstance(raw_publish, bool):
            publish_pr_artifact = raw_publish
        elif raw_publish in ("true", "false"):
            publish_pr_artifact = raw_publish == "true"
        else:
            problems.append(f"publish_pr_artifact: must be true or false, not {raw_publish!r}")
            publish_pr_artifact = DEFAULT_PUBLISH_PR_ARTIFACT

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
        replies=replies,
        worker_models=worker_models,
        round_limits=round_limits,
        verifier_artifacts_dir=verifier_dir,
        verifier_artifacts_dir_rel=verifier_dir_rel,
        publish_pr_artifact=publish_pr_artifact,
    )


def parse_verifier_artifacts_dir(raw, home, problems):
    """Validates optional verifier_artifacts_dir relative to bot home."""
    if raw is None:
        return None, None
    if not isinstance(raw, str) or not raw.strip():
        problems.append(f"verifier_artifacts_dir: must be a non-empty path relative to bot home, not {raw!r}")
        return None, None
    text = raw.strip()
    if "\x00" in text:
        problems.append(f"verifier_artifacts_dir: must not contain NUL bytes, not {raw!r}")
        return None, None
    if os.path.isabs(text):
        problems.append(f"verifier_artifacts_dir: must be relative to bot home, not {raw}")
        return None, None
    parts = [p for p in re.split(r"[/\\]+", text) if p]
    if ".." in parts:
        problems.append(f"verifier_artifacts_dir: must stay inside bot home, not {raw}")
        return None, None
    norm_rel = os.path.normpath(text)
    if norm_rel in (".", "..") or norm_rel.startswith(f"..{os.sep}"):
        problems.append(f"verifier_artifacts_dir: must stay inside bot home, not {raw}")
        return None, None
    joined = os.path.join(home, norm_rel)
    home_real = os.path.realpath(home)
    joined_real = os.path.realpath(joined)
    if os.path.commonpath([home_real, joined_real]) != home_real or joined_real == home_real:
        problems.append(f"verifier_artifacts_dir: must stay inside bot home, not {raw}")
        return None, None
    return joined, norm_rel


def parse_round_limits(value, problems):
    """The round_limits section; appends to problems what is wrong with it."""
    if value is None:
        return RoundLimits()
    if not isinstance(value, dict):
        problems.append("round_limits: must be a mapping")
        return RoundLimits()
    allowed = ("conflict", "ci_failed", "comment", "verifier", "total")
    problems.extend(f"round_limits.{key}: unknown key" for key in value if key not in allowed)

    def positive_int(raw, name, default):
        if isinstance(raw, bool):
            problems.append(f"{name}: must be a whole number of 1 or more, not {raw}")
            return default
        if isinstance(raw, int):
            if raw >= 1:
                return raw
            problems.append(f"{name}: must be a whole number of 1 or more, not {raw}")
            return default
        if isinstance(raw, str) and re.fullmatch(r"[0-9]+", raw) and int(raw) >= 1:
            return int(raw)
        problems.append(f"{name}: must be a whole number of 1 or more, not {raw!r}")
        return default

    conflict = (positive_int(value["conflict"], "round_limits.conflict", DEFAULT_ROUND_LIMITS["conflict"])
                if "conflict" in value else DEFAULT_ROUND_LIMITS["conflict"])
    ci_failed = (positive_int(value["ci_failed"], "round_limits.ci_failed", DEFAULT_ROUND_LIMITS["ci_failed"])
                 if "ci_failed" in value else DEFAULT_ROUND_LIMITS["ci_failed"])
    verifier = (positive_int(value["verifier"], "round_limits.verifier", DEFAULT_ROUND_LIMITS["verifier"])
                if "verifier" in value else DEFAULT_ROUND_LIMITS["verifier"])
    total = (positive_int(value["total"], "round_limits.total", DEFAULT_ROUND_LIMITS["total"])
             if "total" in value else DEFAULT_ROUND_LIMITS["total"])

    raw_comment = value.get("comment")
    comment_sec = {}
    if raw_comment is not None:
        if not isinstance(raw_comment, dict):
            problems.append("round_limits.comment: must be a mapping")
        else:
            problems.extend(
                f"round_limits.comment.{key}: unknown key"
                for key in raw_comment
                if key not in ("machine", "human", "overrides")
            )
            comment_sec = raw_comment

    comment_machine = (
        positive_int(comment_sec["machine"], "round_limits.comment.machine", DEFAULT_ROUND_LIMITS["comment_machine"])
        if "machine" in comment_sec else DEFAULT_ROUND_LIMITS["comment_machine"]
    )
    comment_human = (
        positive_int(comment_sec["human"], "round_limits.comment.human", DEFAULT_ROUND_LIMITS["comment_human"])
        if "human" in comment_sec else DEFAULT_ROUND_LIMITS["comment_human"]
    )

    comment_overrides = {}
    raw_overrides = comment_sec.get("overrides")
    if raw_overrides is not None:
        if not isinstance(raw_overrides, dict):
            problems.append("round_limits.comment.overrides: must be a mapping")
        else:
            seen_logins = {}
            for raw_login, raw_limit in raw_overrides.items():
                where = f"round_limits.comment.overrides.{raw_login}"
                if not isinstance(raw_login, str) or not re.fullmatch(LOGIN_RE, raw_login):
                    problems.append(f"{where}: not a valid GitHub login")
                    continue
                login = norm_login(raw_login)
                if login in seen_logins:
                    problems.append(f"{where}: duplicate override for {login} (conflicts with {seen_logins[login]})")
                    continue
                seen_logins[login] = raw_login
                comment_overrides[login] = positive_int(raw_limit, where, 1)

    return RoundLimits(
        conflict=conflict,
        ci_failed=ci_failed,
        comment_machine=comment_machine,
        comment_human=comment_human,
        comment_overrides=comment_overrides,
        verifier=verifier,
        total=total,
    )


def parse_worker_models(value, problems):
    if value is None:
        return WorkerModels(default={}, by_event={})
    if not isinstance(value, dict):
        problems.append("worker_models: must be a mapping")
        return WorkerModels(default={}, by_event={})
    problems.extend(
        f"worker_models.{key}: unknown key; allowed keys are default, by_event"
        for key in value
        if key not in ("default", "by_event")
    )

    def parse_agents(raw, name):
        if raw is None:
            return {}
        if not isinstance(raw, dict):
            problems.append(f"{name}: must be a mapping")
            return {}
        specs = {}
        for agent, entry in raw.items():
            where = f"{name}.{agent}"
            if not isinstance(agent, str) or not agent or any(ch.isspace() for ch in agent):
                problems.append(f"{where}: agent must be a non-empty string with no whitespace")
                continue
            if not isinstance(entry, dict):
                problems.append(f"{where}: must be a mapping")
                continue
            problems.extend(
                f"{where}.{key}: unknown key; allowed keys are {', '.join(ALLOWED_ENTRY_KEYS)}"
                for key in entry
                if key not in ALLOWED_ENTRY_KEYS
            )
            ok = True
            model = entry.get("model")
            if "model" not in entry:
                problems.append(f"{where}: missing required key 'model'")
                ok = False
            elif not isinstance(model, str) or not model.strip():
                problems.append(f"{where}.model: must be a non-empty string")
                ok = False
            effort = None
            if "effort" in entry:
                raw_effort = entry["effort"]
                if not isinstance(raw_effort, str) or not raw_effort.strip():
                    problems.append(f"{where}.effort: must be a non-empty string")
                    ok = False
                else:
                    effort = raw_effort
            fallbacks = ()
            if "fallbacks" in entry:
                try:
                    fallbacks = parse_fallbacks(entry["fallbacks"], f"{where}.fallbacks")
                except WorkerModelError as e:
                    problems.append(str(e))
                    ok = False
            min_remaining_percent = None
            if "min_remaining_percent" in entry:
                try:
                    min_remaining_percent = parse_min_remaining_percent(
                        entry["min_remaining_percent"],
                        f"{where}.min_remaining_percent",
                        allow_numeric_str=True,
                    )
                except WorkerModelError as e:
                    problems.append(str(e))
                    ok = False
            if ok:
                try:
                    validate_fallback_fields(agent, model, fallbacks, min_remaining_percent, where)
                except WorkerModelError as e:
                    problems.append(str(e))
                    continue
                specs[agent] = ModelSpec(
                    model=model,
                    effort=effort,
                    fallbacks=fallbacks,
                    min_remaining_percent=min_remaining_percent,
                )
        return specs

    default = parse_agents(value.get("default"), "worker_models.default")

    raw_by_event = value.get("by_event")
    by_event = {}
    if raw_by_event is not None:
        if not isinstance(raw_by_event, dict):
            problems.append("worker_models.by_event: must be a mapping")
        else:
            for event, raw_agents in raw_by_event.items():
                if event not in KINDS:
                    problems.append(
                        f"worker_models.by_event.{event}: unknown event; allowed events are {', '.join(KINDS)}"
                    )
                    continue
                by_event[event] = parse_agents(raw_agents, f"worker_models.by_event.{event}")

    return WorkerModels(default=default, by_event=by_event)


def resolve_worker_launch(cfg, bot_home, event_kinds=(), agent=None, check_quota=True):
    """Returns worker_model and worker_start_args for a worker launch, or {} when no agent is known."""
    if agent is None and not os.path.lexists(os.path.join(bot_home, BOT_JSON_REL)):
        return {}
    try:
        resolved_agent = resolve_agent(agent, bot_home)
        override = cfg.worker_models.override_for(resolved_agent, event_kinds)
        resolved = resolve_worker_model(
            resolved_agent,
            bot_home=bot_home,
            bots_root=os.environ.get("ORCA_BOTS_ROOT") or None,
            override=override,
            check_quota=check_quota,
        )
    except WorkerModelError as e:
        raise ConfigError(str(e)) from None
    return {
        "worker_model": resolved.to_dict(),
        "worker_start_args": format_worker_start_args(resolved),
    }


def parse_replies(value, problems):
    """The replies section; appends to problems what is wrong with it."""
    if value is None:
        value = {}
    if not isinstance(value, dict):
        problems.append("replies: must be a mapping")
        value = {}
    problems.extend(f"replies.{key}: unknown key" for key in value if key not in (MACHINE, HUMAN, "overrides"))

    def kinds(section, name, extra=()):
        out = {}
        for key, v in section.items():
            if key in extra:
                continue
            if key not in REPLY_KINDS:
                problems.append(f"{name}.{key}: unknown key; reply kinds are {', '.join(REPLY_KINDS)}")
            elif v not in REPLY_VALUES:
                problems.append(f"{name}.{key}: {v} is not one of {', '.join(REPLY_VALUES)}")
            else:
                out[key] = v
        return out

    def section(v, name):
        if v is None:
            return {}
        if not isinstance(v, dict):
            problems.append(f"{name}: must be a mapping")
            return {}
        return v

    def texts(v, name):
        if v is None:
            return ()
        if not isinstance(v, list) or not all(isinstance(t, str) and t for t in v):
            problems.append(f"{name}: must be a list of texts")
            return ()
        return tuple(v)

    classes = {}
    for cls in (MACHINE, HUMAN):
        name = f"replies.{cls}"
        sec = section(value.get(cls), name)
        classes[cls] = ReplyClass(include=texts(sec.get("include"), f"{name}.include"),
                                  exclude=texts(sec.get("exclude"), f"{name}.exclude"),
                                  kinds=dict(DEFAULT_REPLIES[cls], **kinds(sec, name, ("include", "exclude"))))

    overrides = []
    for who, values in section(value.get("overrides"), "replies.overrides").items():
        name = f"replies.overrides.{who}"
        if not (re.fullmatch(LOGIN_RE, who) or re.fullmatch(TEAM_RE, who)):
            problems.append(f"{name}: not a login or an org/team")
        values = kinds(section(values, name), name)
        if not values:
            problems.append(f"{name}: set at least one reply kind")
        overrides.append((norm_login(who) if "/" not in who else who.lower(), values))
    return Replies(classes=classes, overrides=tuple(overrides))


def reply_for(replies, kinds):
    """What to do with one reply covering findings of these kinds: the most cautious kind's value."""
    return replies[min(kinds, key=REPLY_KINDS.index)]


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


def resolve_publish_pr_artifact(home):
    """Whether PR Artifact publishing is enabled, or False when the config cannot be read."""
    try:
        return load_config(home).publish_pr_artifact
    except ConfigError as e:
        if os.path.exists(os.path.join(home, CONFIG_REL)):
            print(f"warning: disabling PR artifact publish due to config error: {e}", file=sys.stderr)
        return DEFAULT_PUBLISH_PR_ARTIFACT


# ---------------------------------------------------------------- PR model

@dataclasses.dataclass(frozen=True)
class Comment:
    id: str
    type: str  # issue_comment | review | review_comment
    author: str
    updated_at: str
    url: str
    machine: bool = False  # the author is a GitHub Bot account
    text: str = ""         # what replies include and exclude match: the body, and for a review comment its review's body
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


def nodes(value):
    return [n for n in ((value or {}).get("nodes") or []) if n]


def _failing(node):
    commits = nodes(node.get("commits"))
    rollup = (commits[-1].get("commit") or {}).get("statusCheckRollup") if commits else None
    found = {}
    for c in nodes((rollup or {}).get("contexts")):
        if c.get("__typename") == "CheckRun" and c.get("conclusion") in FAILED_CONCLUSIONS:
            found.setdefault(c.get("name", ""), Check(c.get("name", ""), c.get("detailsUrl") or ""))
        elif c.get("__typename") == "StatusContext" and c.get("state") in FAILED_STATES:
            found.setdefault(c.get("context", ""), Check(c.get("context", ""), c.get("targetUrl") or ""))
    return tuple(found[name] for name in sorted(found))


def _comments(node):
    def author(c):
        return ((c.get("author") or {}).get("login")) or "ghost"

    def machine(c):
        return (c.get("author") or {}).get("__typename") == "Bot"

    def made(c, kind, text, **extra):
        return Comment(c["id"], kind, author(c), c.get("updatedAt", ""), c.get("url", ""), machine=machine(c),
                       text=text, **extra)

    reviews = nodes(node.get("reviews"))
    review_bodies = {r["id"]: r.get("body") or "" for r in reviews}
    out = [made(c, "issue_comment", c.get("body") or "") for c in nodes(node.get("comments"))]
    out += [made(r, "review", r.get("body") or "")
            for r in reviews if (r.get("body") or "").strip() and r.get("state") != "PENDING"]
    for t in nodes(node.get("reviewThreads")):
        for c in nodes(t.get("comments")):
            review = review_bodies.get(((c.get("pullRequestReview") or {}).get("id")), "")
            out.append(made(c, "review_comment", f"{c.get('body') or ''}\n{review}", thread_id=t.get("id"),
                            path=t.get("path")))
    return tuple(out)


def parse_pr(node):
    """A PR from one search node in the GraphQL shape precheck asks for."""
    repo = node["repository"]["nameWithOwner"]
    return PR(key=f"{repo}#{node['number']}", repo=repo, number=int(node["number"]), url=node.get("url", ""),
              title=node.get("title", ""), is_draft=bool(node.get("isDraft")),
              mergeable=node.get("mergeable") or "UNKNOWN", head_ref=node.get("headRefName", ""),
              head_sha=node.get("headRefOid", ""), base_ref=node.get("baseRefName", ""),
              base_sha=((node.get("baseRef") or {}).get("target") or {}).get("oid") or "",
              labels=tuple(n.get("name", "") for n in nodes(node.get("labels"))),
              failing=_failing(node), comments=_comments(node))


def is_excluded(cfg, pr):
    return (any(lab in cfg.exclude_labels for lab in pr.labels)
            or any(fnmatch.fnmatchcase(pr.head_ref, glob) for glob in cfg.exclude_branches)
            or (cfg.exclude_drafts and pr.is_draft))


def _safe_path_part(value):
    return isinstance(value, str) and value not in ("", ".", "..") and bool(re.fullmatch(SAFE_PATH_PART_RE, value))


class TriageError(Exception):
    pass


def _first_non_empty(mapping, keys):
    for key in keys:
        value = mapping.get(key)
        if isinstance(value, str) and value.strip():
            return value
    return ""


def _normalize_triage_text(text):
    return re.sub(r"\s+", " ", text.strip().lower())


def _normalize_triage_file(text):
    if not text:
        return ""
    value = text.strip().replace("\\", "/")
    value = re.sub(r"/+", "/", value)
    while value.startswith("./"):
        value = value[2:]
    if not value:
        return ""
    norm = posixpath.normpath(value)
    return "" if norm == "." else norm


def finding_fingerprint(finding):
    """Returns a stable 24-hex SHA-256 fingerprint for a verifier finding."""
    norm_skill = _normalize_triage_text(_first_non_empty(finding, ("skill", "source", "rule")))
    norm_file = _normalize_triage_file(_first_non_empty(finding, ("file", "path")))
    norm_summary = _normalize_triage_text(_first_non_empty(finding, ("summary", "title")))
    canonical = json.dumps(
        {"file": norm_file, "skill": norm_skill, "summary": norm_summary},
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:24]


def validate_triage_entry(raw):
    """Validates and normalizes one verifier triage JSONL entry, or raises TriageError."""
    if not isinstance(raw, dict):
        raise TriageError("entry must be a JSON object")
    missing = [key for key in TRIAGE_REQUIRED_KEYS if key not in raw]
    if missing:
        raise TriageError(f"missing required key(s): {', '.join(missing)}")

    schema_version = raw["schema_version"]
    if isinstance(schema_version, bool) or not isinstance(schema_version, int) or schema_version != TRIAGE_SCHEMA_VERSION:
        raise TriageError(f"schema_version must be {TRIAGE_SCHEMA_VERSION}, got {schema_version!r}")

    recorded_at = raw["recorded_at"]
    if not isinstance(recorded_at, str) or not recorded_at.strip():
        raise TriageError(f"recorded_at must be a non-empty ISO timestamp, got {recorded_at!r}")
    try:
        parse_iso(recorded_at)
    except (ValueError, TypeError):
        raise TriageError(f"recorded_at is not a valid ISO timestamp: {recorded_at!r}") from None

    repo = raw["repo"]
    if not isinstance(repo, str) or not re.fullmatch(REPO_RE, repo):
        raise TriageError(f"repo must be OWNER/REPO, got {repo!r}")
    owner, repo_name = repo.split("/", 1)
    if owner in (".", "..") or repo_name in (".", ".."):
        raise TriageError(f"repo segments must not be '.' or '..', got {repo!r}")

    pr_number = raw["pr_number"]
    if isinstance(pr_number, bool) or not isinstance(pr_number, int) or pr_number < 1:
        raise TriageError(f"pr_number must be an integer >= 1, got {pr_number!r}")

    target_sha = raw["target_sha"]
    if not _safe_path_part(target_sha):
        raise TriageError(f"target_sha is not a safe identifier: {target_sha!r}")

    artifact = raw["artifact"]
    if not _safe_path_part(artifact):
        raise TriageError(f"artifact must be a safe basename without path separators: {artifact!r}")

    raw_fp = raw["fingerprint"]
    if not isinstance(raw_fp, str):
        raise TriageError(f"fingerprint must be a hex string, got {raw_fp!r}")
    fingerprint = raw_fp.strip().lower()
    if not FINGERPRINT_RE.fullmatch(fingerprint):
        raise TriageError(f"fingerprint must be 16-64 lowercase hex characters, got {raw_fp!r}")

    disposition = raw["disposition"]
    if not isinstance(disposition, str) or disposition not in TRIAGE_DISPOSITIONS:
        raise TriageError(
            f"disposition must be one of {', '.join(TRIAGE_DISPOSITIONS)}, got {disposition!r}"
        )

    actor = raw["actor"]
    if not isinstance(actor, str) or actor not in TRIAGE_ACTORS:
        raise TriageError(f"actor must be one of {', '.join(TRIAGE_ACTORS)}, got {actor!r}")

    if (disposition == NOT_TRIAGED) != (actor == PRECHECK):
        raise TriageError(f"disposition {NOT_TRIAGED!r} and actor {PRECHECK!r} only go together, "
                          f"got {disposition!r} and {actor!r}")

    severity = raw.get("severity")
    if severity not in (BLOCKING, SUGGESTION, None):
        raise TriageError(f"severity must be {BLOCKING}, {SUGGESTION}, or null, got {severity!r}")

    if disposition in SUPPRESSING_DISPOSITIONS and actor != "owner" and severity != SUGGESTION:
        raise TriageError(f"disposition {disposition!r} requires actor 'owner' unless the verifier artifact of "
                          f"target_sha has the finding as a suggestion, got {actor!r}")

    reason = raw["reason"]
    if not isinstance(reason, str) or not reason.strip():
        raise TriageError("reason must be a non-empty string")
    if any(ch in reason for ch in ("\n", "\r", "\x00")):
        raise TriageError("reason must be a single line without NUL bytes")

    commit_sha = raw["commit_sha"]
    if disposition == "fixed":
        if not _safe_path_part(commit_sha):
            raise TriageError(f"commit_sha is required and must be safe when disposition is 'fixed', got {commit_sha!r}")
    elif commit_sha is not None and not _safe_path_part(commit_sha):
        raise TriageError(f"commit_sha must be null or a safe identifier, got {commit_sha!r}")

    return {
        "schema_version": schema_version,
        "recorded_at": recorded_at,
        "repo": repo,
        "pr_number": pr_number,
        "target_sha": target_sha,
        "artifact": artifact,
        "fingerprint": fingerprint,
        "severity": severity,
        "disposition": disposition,
        "actor": actor,
        "reason": reason.strip(),
        "commit_sha": commit_sha,
    }


def is_suppressing_triage_entry(entry):
    """True when the owner declined the finding as a blocking one, or before its severity was known."""
    return (entry.get("actor") == "owner" and entry.get("disposition") in SUPPRESSING_DISPOSITIONS
            and entry.get("severity") != SUGGESTION)


def read_verifier_triage(path):
    """Reads valid entries from verifier-triage.jsonl, warning and skipping invalid lines."""
    entries = []
    try:
        with open(path, "rb") as f:
            for lineno, raw_line in enumerate(f, 1):
                try:
                    text = raw_line.decode("utf-8").strip()
                except UnicodeDecodeError as e:
                    print(f"warning: skipping invalid verifier triage entry at line {lineno}: {e}",
                          file=sys.stderr)
                    continue
                if not text:
                    continue
                try:
                    raw = json.loads(text)
                    entries.append(validate_triage_entry(raw))
                except (ValueError, TriageError) as e:
                    print(f"warning: skipping invalid verifier triage entry at line {lineno}: {e}",
                          file=sys.stderr)
    except FileNotFoundError:
        return []
    return entries


def append_verifier_triage(path, entry):
    """Validates and appends one triage entry as a flushed, fsynced JSONL line."""
    validated = validate_triage_entry(entry)
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    line = json.dumps(validated, sort_keys=True, separators=(",", ":"), ensure_ascii=False) + "\n"
    with open(path, "a", encoding="utf-8") as f:
        f.write(line)
        f.flush()
        os.fsync(f.fileno())
    return validated


def select_triage_commit_oid(entry):
    """Returns commit_sha if 40-char hex, else target_sha if 40-char hex, else None."""
    for key in ("commit_sha", "target_sha"):
        value = entry.get(key)
        if isinstance(value, str) and FULL_SHA_RE.fullmatch(value):
            return value.lower()
    return None


def _parse_optional_iso(value):
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    try:
        dt = parse_iso(text)
    except ValueError:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=datetime.timezone.utc)
    return dt.astimezone(datetime.timezone.utc)


def _triage_sort_key(item):
    index, entry = item
    dt = _parse_optional_iso(entry.get("recorded_at"))
    ts = dt.timestamp() if dt is not None else float("-inf")
    return (ts, index)


def _format_finding_label(fingerprint, label):
    if isinstance(label, dict):
        file_path = label.get("file").strip() if isinstance(label.get("file"), str) else ""
        raw_line = label.get("line")
        line = raw_line if isinstance(raw_line, int) and not isinstance(raw_line, bool) and raw_line >= 1 else None
        summary = label.get("summary").strip() if isinstance(label.get("summary"), str) else ""
        location = f"{file_path}:{line}" if file_path and line is not None else file_path
        if location and summary:
            return f"`{escape_md_cell(location)}` — {escape_md_cell(summary)}"
        if location:
            return f"`{escape_md_cell(location)}`"
        if summary:
            return escape_md_cell(summary)
    return f"`{escape_md_cell(fingerprint)}`"


def index_verifier_finding_labels(artifacts_dir, repo, pr_number):
    """Indexes finding file/line/summary labels from valid verifier artifacts for (repo, pr_number)."""
    if (
        not artifacts_dir
        or not isinstance(repo, str)
        or not re.fullmatch(REPO_RE, repo)
        or isinstance(pr_number, bool)
        or not isinstance(pr_number, int)
        or pr_number < 1
        or not os.path.isdir(artifacts_dir)
    ):
        return {}
    try:
        entries = sorted(os.listdir(artifacts_dir))
    except OSError:
        return {}
    base_real = os.path.realpath(artifacts_dir)
    artifacts = []
    for entry in entries:
        if not entry.endswith(".json") or entry.startswith(".tmp-"):
            continue
        full = os.path.join(artifacts_dir, entry)
        if os.path.islink(full) or not os.path.isfile(full):
            continue
        target_real = os.path.realpath(full)
        if os.path.commonpath([base_real, target_real]) != base_real or os.path.dirname(target_real) != base_real:
            continue
        try:
            with open(target_real, encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, UnicodeDecodeError, ValueError) as e:
            print(f"warning: ignoring verifier artifact {entry}: {e}", file=sys.stderr)
            continue
        if not isinstance(data, dict):
            continue
        schema_version = data.get("schema_version")
        if isinstance(schema_version, bool) or not isinstance(schema_version, int) or schema_version != VERIFIER_SCHEMA_VERSION:
            continue
        art_pr = data.get("pr_number")
        if data.get("repo") != repo or isinstance(art_pr, bool) or not isinstance(art_pr, int) or art_pr != pr_number:
            continue
        target_sha = data.get("target_sha")
        if not isinstance(target_sha, str) or not _safe_path_part(target_sha):
            continue
        findings = data.get("findings")
        if not isinstance(findings, list):
            continue
        dt = _parse_optional_iso(data.get("created_at"))
        sort_ts = dt.timestamp() if dt is not None else float("-inf")
        artifacts.append(((sort_ts, entry), target_sha, findings))

    # Oldest first so newer artifacts overwrite the fallback fingerprint key.
    artifacts.sort(key=lambda item: item[0])
    labels = {}
    for _, target_sha, findings in artifacts:
        sha_lower = target_sha.lower()
        for finding in findings:
            if not isinstance(finding, dict):
                continue
            fp = finding_fingerprint(finding)
            file_path = _first_non_empty(finding, ("file", "path")).strip()
            raw_line = finding.get("line")
            line = raw_line if isinstance(raw_line, int) and not isinstance(raw_line, bool) and raw_line >= 1 else None
            summary = _first_non_empty(finding, ("summary", "title")).strip()
            if not file_path and not summary:
                continue
            label = {"file": file_path, "line": line, "summary": summary}
            labels[(target_sha, fp)] = label
            labels[(sha_lower, fp)] = label
            labels[fp] = label
    return labels


def render_verification_triage_markdown(repo, pr_number, entries, finding_labels=None):
    """Renders valid triage entries for one PR as a GitHub Pull Request Artifact Markdown report."""
    matching = [
        (idx, entry)
        for idx, entry in enumerate(entries)
        if entry.get("repo") == repo and entry.get("pr_number") == pr_number
    ]
    matching.sort(key=_triage_sort_key, reverse=True)

    lines = [
        "# Verification Triage",
        "",
        f"PR: `{repo}#{pr_number}` ({len(matching)} {'entry' if len(matching) == 1 else 'entries'})",
        "",
    ]
    if not matching:
        lines.append("No triage entries recorded.")
        lines.append("")
        return "\n".join(lines)

    lines.extend([
        "| Recorded At | Finding | Severity | Disposition | Actor | Commit | Reason | Target SHA |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ])
    for _, entry in matching:
        fingerprint = entry.get("fingerprint", "")
        target_sha = entry.get("target_sha", "")
        label = None
        if isinstance(finding_labels, dict):
            label = (
                finding_labels.get((target_sha, fingerprint))
                or finding_labels.get((str(target_sha).lower(), fingerprint))
                or finding_labels.get(fingerprint)
            )
        commit_sha = entry.get("commit_sha")
        lines.append(
            "| "
            + " | ".join((
                escape_md_cell(entry.get("recorded_at", "")),
                _format_finding_label(fingerprint, label),
                escape_md_cell(entry.get("severity") or "-"),
                escape_md_cell(entry.get("disposition", "")),
                escape_md_cell(entry.get("actor", "")),
                escape_md_cell(commit_sha if commit_sha is not None else "-"),
                escape_md_cell(entry.get("reason", "")),
                escape_md_cell(target_sha),
            ))
            + " |"
        )
    lines.append("")
    return "\n".join(lines)


def publish_verification_triage(entries, entry, artifacts_dir, timeout=30):
    """Publishes the report of entry's PR out of entries. Returns None, or the error it warned about."""
    markdown = render_verification_triage_markdown(
        entry["repo"],
        entry["pr_number"],
        entries,
        finding_labels=index_verifier_finding_labels(artifacts_dir, entry["repo"], entry["pr_number"]),
    )
    try:
        publish_pr_artifact(
            entry["repo"],
            entry["pr_number"],
            PR_ARTIFACT_IDENTIFIER,
            markdown,
            commit_oid=select_triage_commit_oid(entry),
            timeout=timeout,
        )
    except PrArtifactError as e:
        print(f"warning: failed to publish PR artifact: {e}", file=sys.stderr)
        return str(e)
    return None


def suppressed_verifier_fingerprints(entries):
    """Returns {(repo, pr_number, fingerprint)} for owner-approved suppressing triage entries."""
    return {
        (e["repo"], e["pr_number"], e["fingerprint"])
        for e in entries
        if is_suppressing_triage_entry(e)
    }


def triaged_verifier_fingerprints(entries):
    """Returns {(repo, pr_number, fingerprint)} for findings a worker or the owner has decided on or taken up."""
    return {(e["repo"], e["pr_number"], e["fingerprint"]) for e in entries if e["disposition"] != NOT_TRIAGED}


def finding_detail(item):
    """One finding of a verifier artifact as a verifier event carries it."""
    line, failure_path = item.get("line"), item.get("failure_path")
    return {
        "fingerprint": finding_fingerprint(item),
        "file": item.get("file") if isinstance(item.get("file"), str) else "",
        "line": line if isinstance(line, int) and not isinstance(line, bool) else None,
        "summary": item.get("summary") if isinstance(item.get("summary"), str) else "",
        "failure_path": failure_path.strip() if isinstance(failure_path, str) else "",
    }


def read_verifier_artifact(artifacts_dir, repo, number, sha):
    """Reads the verifier artifact of that commit. Returns its (file name, verdict, blocking findings,
    suggestions), or None. A finding in it as both is only in blocking."""
    if "/" not in repo:
        return None
    owner, repo_name = repo.split("/", 1)
    if (not _safe_path_part(owner) or not _safe_path_part(repo_name)
            or not _safe_path_part(sha)
            or isinstance(number, bool) or not isinstance(number, int) or number < 1):
        print(f"warning: skipping verifier artifact lookup with unsafe PR identifier: {repo}#{number}@{sha}",
              file=sys.stderr)
        return None
    filename = f"{owner}__{repo_name}__{number}__{sha}.json"
    candidate = os.path.join(artifacts_dir, filename)
    if not os.path.lexists(candidate):
        return None
    base_real = os.path.realpath(artifacts_dir)
    cand_real = os.path.realpath(candidate)
    if os.path.commonpath([base_real, cand_real]) != base_real or os.path.dirname(cand_real) != base_real:
        print(f"warning: ignoring verifier artifact outside artifacts dir: {filename}", file=sys.stderr)
        return None
    if not os.path.isfile(cand_real):
        print(f"warning: ignoring non-file verifier artifact: {filename}", file=sys.stderr)
        return None
    try:
        with open(cand_real, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, UnicodeDecodeError, ValueError) as e:
        print(f"warning: ignoring invalid verifier artifact {filename}: {e}", file=sys.stderr)
        return None
    if not isinstance(data, dict):
        print(f"warning: ignoring verifier artifact {filename}: root must be an object", file=sys.stderr)
        return None
    schema_version = data.get("schema_version")
    if isinstance(schema_version, bool) or not isinstance(schema_version, int) or schema_version != VERIFIER_SCHEMA_VERSION:
        print(f"warning: ignoring verifier artifact {filename}: unsupported schema_version {schema_version!r}",
              file=sys.stderr)
        return None
    pr_number = data.get("pr_number")
    if (data.get("repo") != repo
            or isinstance(pr_number, bool) or not isinstance(pr_number, int) or pr_number != number
            or data.get("target_sha") != sha):
        print(f"warning: ignoring verifier artifact {filename}: repo/pr_number/target_sha mismatch",
              file=sys.stderr)
        return None
    verdict = data.get("verdict")
    if verdict not in ("pass", "fail"):
        print(f"warning: ignoring verifier artifact {filename}: unknown verdict {verdict!r}", file=sys.stderr)
        return None
    findings = data.get("findings")
    if not isinstance(findings, list):
        print(f"warning: ignoring verifier artifact {filename}: findings must be a list", file=sys.stderr)
        return None
    details = [(item.get("severity"), finding_detail(item)) for item in findings if isinstance(item, dict)]
    blocking = [d for severity, d in details if verdict == "fail" and severity == BLOCKING and d["failure_path"]]
    proven = {d["fingerprint"] for d in blocking}
    suggestions = [d for severity, d in details if severity == SUGGESTION and d["fingerprint"] not in proven]
    return filename, verdict, blocking, suggestions


def finding_severity(artifacts_dir, repo, number, sha, fingerprint):
    """The severity the verifier artifact of that commit gives the finding, or None when it cannot tell."""
    found = read_verifier_artifact(artifacts_dir, repo, number, sha) if artifacts_dir else None
    if found is None:
        return None
    _, _, blocking, suggestions = found
    wanted = fingerprint.strip().lower()
    for severity, findings in ((BLOCKING, blocking), (SUGGESTION, suggestions)):
        if any(f["fingerprint"] == wanted for f in findings):
            return severity
    return None


def load_verifier_artifacts(cfg, prs, triage_entries=()):
    """Returns {pr.key: verifier event detail} for PRs whose head has findings left after triage: blocking ones
    the owner did not decline, and suggestions with no decision yet."""
    if not cfg.verifier_artifacts_dir:
        return {}
    if not os.path.lexists(cfg.verifier_artifacts_dir):
        return {}
    if not os.path.isdir(cfg.verifier_artifacts_dir):
        print(f"warning: verifier_artifacts_dir is not a directory: {cfg.verifier_artifacts_dir_rel}",
              file=sys.stderr)
        return {}
    suppressed = suppressed_verifier_fingerprints(triage_entries)
    triaged = triaged_verifier_fingerprints(triage_entries)
    details = {}
    for pr in prs:
        found = read_verifier_artifact(cfg.verifier_artifacts_dir, pr.repo, pr.number, pr.head_sha)
        if found is None:
            continue
        filename, verdict, blocking, suggestions = found
        blocking = [f for f in blocking if (pr.repo, pr.number, f["fingerprint"]) not in suppressed]
        suggestions = [f for f in suggestions if (pr.repo, pr.number, f["fingerprint"]) not in triaged]
        if blocking or suggestions:
            details[pr.key] = {
                "sha": pr.head_sha,
                "artifact": os.path.join(cfg.verifier_artifacts_dir_rel, filename),
                "verdict": verdict,
                "blocking": blocking,
                "suggestions": suggestions,
            }
    return details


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

FILE_NAMES = {
    "seen": "seen.json",
    "heads": "heads.json",
    "holds": "holds.json",
    "workers": "workers.json",
    "rounds": "rounds.json",
    "pending": "pending.json",
    "processing": "processing.json",
    "stop": "stop.json",
    "verifier_triage": "verifier-triage.jsonl",
}
FILES = tuple(FILE_NAMES)


class State:
    def __init__(self, state_dir):
        self.dir = state_dir
        for name, filename in FILE_NAMES.items():
            setattr(self, name, os.path.join(state_dir, filename))
        self.lock = os.path.join(state_dir, "state.lock")


def empty_round_counts():
    return {
        "conflict": 0,
        "ci_failed": 0,
        "comment_machine": 0,
        "comment_human": 0,
        "comment_authors": {},
        "verifier": 0,
        "total": 0,
    }


def empty_round_entry():
    return {
        "rounds": empty_round_counts(),
        "last_worker_head_sha": None,
        "limit_notified": {},
    }


def _copy_round_entry(entry):
    if not isinstance(entry, dict):
        return empty_round_entry()
    raw_rounds = entry.get("rounds") or {}
    rounds = empty_round_counts()
    for key in ("conflict", "ci_failed", "comment_machine", "comment_human", "verifier", "total"):
        rounds[key] = int(raw_rounds.get(key, 0))
    rounds["comment_authors"] = {
        str(k): int(v) for k, v in (raw_rounds.get("comment_authors") or {}).items()
    }
    out = {
        "rounds": rounds,
        "last_worker_head_sha": entry.get("last_worker_head_sha"),
        "limit_notified": dict(entry.get("limit_notified") or {}),
    }
    pending = entry.get("pending_round")
    if isinstance(pending, dict):
        out["pending_round"] = {
            "start_head_sha": pending.get("start_head_sha"),
            "buckets": list(pending.get("buckets") or []),
            "finished_at": pending.get("finished_at"),
        }
    return out


def comment_bucket(round_limits, author, author_class):
    login = norm_login(author)
    if login in round_limits.comment_overrides:
        return f"{OVERRIDE_BUCKET_PREFIX}{login}"
    return "comment.machine" if author_class == MACHINE else "comment.human"


def event_buckets(round_limits, event):
    kind = event.get("kind")
    if kind == "conflict":
        return {"conflict"}
    if kind == "ci_failed":
        return {"ci_failed"}
    if kind == "verifier":
        return {"verifier"}
    if kind == "comment":
        detail = event.get("detail") or {}
        return {
            comment_bucket(round_limits, c.get("author"), c.get("class"))
            for c in detail.get("comments") or []
        }
    return set()


def bucket_count(rounds, bucket):
    if bucket == "conflict":
        return int(rounds.get("conflict", 0))
    if bucket == "ci_failed":
        return int(rounds.get("ci_failed", 0))
    if bucket == "comment.machine":
        return int(rounds.get("comment_machine", 0))
    if bucket == "comment.human":
        return int(rounds.get("comment_human", 0))
    if bucket == "verifier":
        return int(rounds.get("verifier", 0))
    if bucket == "total":
        return int(rounds.get("total", 0))
    if isinstance(bucket, str) and bucket.startswith(OVERRIDE_BUCKET_PREFIX):
        return int((rounds.get("comment_authors") or {}).get(bucket[len(OVERRIDE_BUCKET_PREFIX):], 0))
    return 0


def increment_rounds(entry, buckets):
    unique = set(buckets)
    if not unique:
        return entry
    rounds = entry.setdefault("rounds", empty_round_counts())
    authors = rounds.setdefault("comment_authors", {})
    for bucket in unique:
        if bucket == "conflict":
            rounds["conflict"] = int(rounds.get("conflict", 0)) + 1
        elif bucket == "ci_failed":
            rounds["ci_failed"] = int(rounds.get("ci_failed", 0)) + 1
        elif bucket == "comment.machine":
            rounds["comment_machine"] = int(rounds.get("comment_machine", 0)) + 1
        elif bucket == "comment.human":
            rounds["comment_human"] = int(rounds.get("comment_human", 0)) + 1
        elif bucket == "verifier":
            rounds["verifier"] = int(rounds.get("verifier", 0)) + 1
        elif bucket.startswith(OVERRIDE_BUCKET_PREFIX):
            login = bucket[len(OVERRIDE_BUCKET_PREFIX):]
            authors[login] = int(authors.get(login, 0)) + 1
    rounds["total"] = int(rounds.get("total", 0)) + 1
    return entry


def parse_bucket(text):
    if not isinstance(text, str) or not text:
        return None
    if text in FIXED_BUCKETS:
        return text
    if text.startswith(OVERRIDE_BUCKET_PREFIX):
        raw_login = text[len(OVERRIDE_BUCKET_PREFIX):]
        if not re.fullmatch(LOGIN_RE, raw_login):
            return None
        return f"{OVERRIDE_BUCKET_PREFIX}{norm_login(raw_login)}"
    return None


def reset_round_entry(entry, bucket=None):
    if bucket is None:
        return empty_round_entry()
    updated = _copy_round_entry(entry)
    rounds = updated["rounds"]
    if bucket == "conflict":
        rounds["conflict"] = 0
    elif bucket == "ci_failed":
        rounds["ci_failed"] = 0
    elif bucket == "comment.machine":
        rounds["comment_machine"] = 0
    elif bucket == "comment.human":
        rounds["comment_human"] = 0
    elif bucket == "verifier":
        rounds["verifier"] = 0
    elif bucket == "total":
        rounds["total"] = 0
    elif bucket.startswith(OVERRIDE_BUCKET_PREFIX):
        rounds["comment_authors"].pop(bucket[len(OVERRIDE_BUCKET_PREFIX):], None)
    updated["limit_notified"].pop(bucket, None)
    return updated


def record_worker_completion(entry, start_head_sha, end_head_sha, buckets):
    updated = _copy_round_entry(entry)
    if end_head_sha:
        updated.pop("pending_round", None)
        if start_head_sha and end_head_sha != start_head_sha:
            increment_rounds(updated, buckets)
        updated["last_worker_head_sha"] = end_head_sha
    elif start_head_sha:
        updated["pending_round"] = {
            "start_head_sha": start_head_sha,
            "buckets": sorted(set(buckets)),
            "finished_at": now_iso(),
        }
    return updated


def reconcile_rounds_for_pr(entry, head_sha, is_running):
    current = _copy_round_entry(entry)
    if is_running:
        return current, "running"
    pending = current.get("pending_round")
    if pending:
        start_sha = pending.get("start_head_sha")
        buckets = pending.get("buckets") or []
        current.pop("pending_round", None)
        if start_sha and head_sha != start_sha:
            increment_rounds(current, buckets)
            action = "resolved_pending_push"
        else:
            action = "resolved_pending_no_push"
        current["last_worker_head_sha"] = head_sha
        return current, action
    last_sha = current.get("last_worker_head_sha")
    if last_sha and head_sha != last_sha:
        return empty_round_entry(), "auto_reset"
    return current, "none"


@contextlib.contextmanager
def locked(state):
    """Holds <state>/state.lock exclusively: read-modify-write of workers.json, holds.json, and rounds.json."""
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


def agent_arg(argv):
    """Splits --agent ID out of argv; returns (agent, rest)."""
    agent, rest, it = None, [], iter(argv)
    for a in it:
        if a == "--agent":
            val = next(it, None)
            if val is None:
                raise SystemExit(usage_exit("--agent needs an ID"))
            agent = val
        else:
            rest.append(a)
    return agent, rest


def usage_exit(message):
    print(message, file=sys.stderr)
    return 2
