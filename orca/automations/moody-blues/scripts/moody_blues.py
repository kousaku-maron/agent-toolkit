"""Shared parts of moody-blues: config, globs, CI checks, gh runner, state files, and immutable artifacts.

Python standard library only. Every script takes --home DIR (the bot home, default: the current
directory) and reads <home>/config/automations/moody-blues.yaml.
"""
from __future__ import annotations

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
import tempfile

SCRIPTS_DIR = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.normpath(os.path.join(SCRIPTS_DIR, "..", "..", "..", "lib")))
from pr_artifact import (  # noqa: E402
    PrArtifactError,
    publish_pr_artifact,
)
from verification_artifacts import (  # noqa: E402
    CHECKED_BY,
    FINDING_TEXTS,
    PAST_STATUSES,
    SCHEMA_VERSION,
    SHA_RE,
    earlier_findings,
    finding_decisions,
    finding_fingerprint,
    finding_label,
    finding_numbers,
    finding_texts,
    list_pr_artifacts,
    parse_iso_timestamp,
    said_about,
)
from verification_text import SOURCE_KINDS, render_verification_report  # noqa: E402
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

CONFIG_REL = os.path.join("config", "automations", "moody-blues.yaml")

CHECKS = ("interrogate", "blast_radius", "thermos")
CHECK_TO_SKILL = {
    "interrogate": "interrogate",
    "blast_radius": "blast-radius",
    "thermos": "thermos",
}
VALID_SKILLS = ("interrogate", "blast-radius", "thermos")
DEFAULT_CHECKS = {"interrogate": True, "blast_radius": False, "thermos": False}
DEFAULT_REQUIRE_CI_GREEN = True
DEFAULT_MAX_PARALLEL_WORKERS = 4
DEFAULT_STATE_DIR = "state/moody-blues"
DEFAULT_ARTIFACTS_DIR = "state/verifications"
DEFAULT_PUBLISH_PR_ARTIFACT = False
PR_ARTIFACT_IDENTIFIER = "verification-report"
REVIEW_MODES = ("full", "incremental")
SEVERITIES = ("blocking", "suggestion")
VERDICTS = ("pass", "fail")
_MISSING = object()

MAX_PRS = 20
MAX_CONTEXTS = 100
MAX_FILES = 100

GREEN_CONCLUSIONS = {"SUCCESS", "NEUTRAL", "SKIPPED"}
PENDING_STATES = {"PENDING", "EXPECTED"}
FAILED_STATES = {"FAILURE", "ERROR"}
AUTH_MARKS = ("gh auth login", "HTTP 401", "Bad credentials")

REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
DATE_RE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
HTTP_URL_RE = re.compile(r"https?://\S+")

FILES = ("seen", "heads", "workers", "pending", "stop", "missing_skills", "outlook_unreadable")
RUNNING, FAILED = "running", "failed"  # the state of a workers.json record

SKILL_AGENTS = ("claude", "antigravity", "codex")

_KNOWN = {
    "repositories",
    "path_globs",
    "exclude",
    "checks",
    "require_ci_green",
    "max_parallel_workers",
    "state_dir",
    "artifacts_dir",
    "publish_pr_artifact",
    "worker_models",
    "crazy_diamond_outlook",
}
_ARTIFACT_KEYS = {
    "schema_version",
    "repo",
    "pr_number",
    "pr_title",
    "target_sha",
    "created_at",
    "review_mode",
    "previous_sha",
    "skills_run",
    "verdict",
    "spec",
    "production_impact",
    "before_release",
    "checked",
    "unchecked",
    "findings",
    "past_findings",
}
_SPEC_KEYS = {"purpose", "example", "note", "exceptions", "decisions"}
_EXAMPLE_KEYS = {"situation", "steps"}
_EXCEPTION_KEYS = {"when", "what", "money_loss"}
_DECISION_KEYS = {"id", "topic", "summary", "value", "reason", "source"}
_SOURCE_KEYS = {"kind", "ref", "url", "date"}
_CHECKED_KEYS = {"by", "text"}
_FINDING_KEYS = {
    "skill",
    "severity",
    "file",
    "line",
    "summary",
    "title",
    "situation",
    "impact",
    "cause",
    "proposed_fix",
    "failure_path",
    "decision_ids",
}
_PAST_FINDING_KEYS = {"id", "status", "checked_by", "status_note", *FINDING_TEXTS, "decision_ids"}

MAX_EXAMPLE_STEPS = 5
# What the owner reads in the reports: field -> (most characters, where longer text goes).
TEXT_LIMITS = {
    "production_impact": (80, "checked"),
    "before_release": (80, "unchecked"),
    "spec.purpose": (60, "spec.exceptions or spec.decisions"),
    "spec.example.situation": (60, "spec.exceptions"),
    "spec.example.steps[]": (60, "spec.exceptions"),
    "spec.note": (80, "spec.exceptions"),
    "spec.exceptions[].when": (60, "what"),  # of a row with a money_loss, which the report shows with it
    "spec.exceptions[].money_loss": (70, "what"),
    "spec.decisions[].summary": (60, "value and reason"),
    "findings[].summary": (50, "failure_path"),
    "findings[].title": (50, "failure_path"),
    "findings[].situation": (90, "failure_path"),
    "findings[].impact": (70, "failure_path"),
    "findings[].cause": (70, "failure_path"),
    "findings[].proposed_fix": (70, "failure_path"),
    # The report still folds the failure_path of the artifact that raised it.
    "past_findings[].title": (50, None),
    "past_findings[].situation": (90, None),
    "past_findings[].impact": (70, None),
    "past_findings[].cause": (70, None),
    "past_findings[].proposed_fix": (70, None),
    "past_findings[].status_note": (70, "checked"),
}


# ---------------------------------------------------------------- errors

class ConfigError(Exception):
    pass


class ArtifactError(Exception):
    pass


class ArtifactExistsError(ArtifactError):
    pass


class GhError(Exception):
    def __init__(self, kind, message):
        super().__init__(message)
        self.kind = kind  # auth | api | config
        self.message = message


# ---------------------------------------------------------------- data shapes

@dataclasses.dataclass(frozen=True)
class Config:
    repositories: tuple
    path_globs: tuple
    exclude_labels: tuple
    exclude_branches: tuple
    exclude_drafts: bool
    checks: dict
    require_ci_green: bool
    max_parallel_workers: int
    state_dir: str
    artifacts_dir: str
    worker_models: dict[str, ModelSpec]
    publish_pr_artifact: bool = DEFAULT_PUBLISH_PR_ARTIFACT
    crazy_diamond_outlook: str | None = None  # None: no crazy-diamond works on these PRs

    def enabled_skills(self):
        return tuple(CHECK_TO_SKILL[k] for k in CHECKS if self.checks.get(k))


@dataclasses.dataclass(frozen=True)
class PR:
    key: str  # owner/repo#12
    repo: str
    number: int
    url: str
    title: str
    is_draft: bool
    head_ref: str
    head_sha: str
    base_ref: str
    base_sha: str
    labels: tuple
    ci: str  # green | pending | failed | none
    files: tuple
    files_total: int
    is_fork: bool  # the head branch is in another repository

    def to_dict(self, review_mode="full", previous_sha=None):
        return {
            "key": self.key,
            "repo": self.repo,
            "number": self.number,
            "url": self.url,
            "title": self.title,
            "head_ref": self.head_ref,
            "base_ref": self.base_ref,
            "head_sha": self.head_sha,
            "base_sha": self.base_sha,
            "is_draft": self.is_draft,
            "ci": self.ci,
            "review_mode": review_mode,
            "previous_sha": previous_sha,
        }


@dataclasses.dataclass(frozen=True)
class State:
    dir: str
    seen: str
    heads: str
    workers: str
    pending: str
    stop: str
    missing_skills: str
    outlook_unreadable: str
    lock: str

    @classmethod
    def from_dir(cls, state_dir):
        return cls(
            dir=state_dir,
            seen=os.path.join(state_dir, "seen.json"),
            heads=os.path.join(state_dir, "heads.json"),
            workers=os.path.join(state_dir, "workers.json"),
            pending=os.path.join(state_dir, "pending.json"),
            stop=os.path.join(state_dir, "stop.json"),
            missing_skills=os.path.join(state_dir, "missing_skills.json"),
            outlook_unreadable=os.path.join(state_dir, "outlook_unreadable.json"),
            lock=os.path.join(state_dir, "state.lock"),
        )


# ---------------------------------------------------------------- validation helpers

def is_valid_repo(repo):
    if not isinstance(repo, str) or not REPO_RE.fullmatch(repo):
        return False
    owner, name = repo.split("/", 1)
    return owner not in (".", "..") and name not in (".", "..")


def validate_repo(repo):
    if not is_valid_repo(repo):
        raise ArtifactError(f"repo: must be OWNER/REPO without '.' or '..' segments, got {repo!r}")
    return repo


def validate_pr_number(pr_number):
    if isinstance(pr_number, bool) or not isinstance(pr_number, int) or pr_number < 1:
        raise ArtifactError(f"pr_number: must be a positive integer, got {pr_number!r}")
    return pr_number


def validate_sha(target_sha):
    if not isinstance(target_sha, str) or not SHA_RE.fullmatch(target_sha):
        raise ArtifactError(f"target_sha: must be 7-64 hex characters, got {target_sha!r}")
    return target_sha.lower()


def _parse_bool(value, name, problems):
    if isinstance(value, bool):
        return value
    if value in ("true", "false"):
        return value == "true"
    problems.append(f"{name}: must be true or false, not {value!r}")
    return False


# ---------------------------------------------------------------- config

def parse_worker_models(value, problems):
    if value is None:
        return {}
    if not isinstance(value, dict):
        problems.append("worker_models: must be a mapping")
        return {}
    for key in value:
        if key != "default":
            problems.append(f"worker_models.{key}: unknown key; allowed keys are default")
    default = value.get("default")
    if default is None:
        return {}
    if not isinstance(default, dict):
        problems.append("worker_models.default: must be a mapping")
        return {}
    specs = {}
    for agent, entry in default.items():
        if not isinstance(agent, str) or not agent or any(ch.isspace() for ch in agent):
            problems.append(f"worker_models.default.{agent!r}: agent must be a non-empty string with no whitespace")
            continue
        where = f"worker_models.default.{agent}"
        if not isinstance(entry, dict):
            problems.append(f"{where}: must be a mapping with model and optional effort")
            continue
        for key in entry:
            if key not in ALLOWED_ENTRY_KEYS:
                problems.append(f"{where}.{key}: unknown key")
        model = entry.get("model")
        if "model" not in entry:
            problems.append(f"{where}.model: missing")
            model_ok = False
        else:
            model_ok = isinstance(model, str) and bool(model.strip())
            if not model_ok:
                problems.append(f"{where}.model: must be a non-empty string")
        effort = None
        effort_ok = True
        if "effort" in entry:
            raw_effort = entry["effort"]
            effort_ok = isinstance(raw_effort, str) and bool(raw_effort.strip())
            if not effort_ok:
                problems.append(f"{where}.effort: must be a non-empty string")
            else:
                effort = raw_effort
        fallbacks = ()
        fallbacks_ok = True
        if "fallbacks" in entry:
            try:
                fallbacks = parse_fallbacks(entry["fallbacks"], f"{where}.fallbacks")
            except WorkerModelError as e:
                problems.append(str(e))
                fallbacks_ok = False
        min_remaining_percent = None
        min_ok = True
        if "min_remaining_percent" in entry:
            try:
                min_remaining_percent = parse_min_remaining_percent(
                    entry["min_remaining_percent"],
                    f"{where}.min_remaining_percent",
                    allow_numeric_str=True,
                )
            except WorkerModelError as e:
                problems.append(str(e))
                min_ok = False
        if model_ok and effort_ok and fallbacks_ok and min_ok:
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


def parse_crazy_diamond_outlook(raw, home, problems):
    """The path of crazy-diamond's outlook.json, or None when it is not set."""
    if raw is None:
        return None
    path = raw.strip() if isinstance(raw, str) else ""
    if not path or "\x00" in path or os.path.isabs(path) or ".." in re.split(r"[/\\]", path):
        problems.append(f"crazy_diamond_outlook: must be a path relative to the bot home without '..', not {raw!r}")
        return None
    return os.path.join(home, path)


def parse_config(data, home):
    """Builds a Config from parsed YAML, or raises ConfigError naming every problem."""
    if not isinstance(data, dict):
        raise ConfigError("config must be a mapping")
    problems = [f"{key}: unknown key" for key in data if key not in _KNOWN]

    def strings(value, name, *, allow_empty=True):
        if value is None:
            return ()
        if not isinstance(value, list) or not all(isinstance(v, str) and v.strip() for v in value):
            problems.append(f"{name}: must be a list of non-empty strings")
            return ()
        if not allow_empty and not value:
            problems.append(f"{name}: must be a non-empty list")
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
    problems.extend(f"repositories: not OWNER/REPO: {r}" for r in repos if not is_valid_repo(r))

    if "path_globs" not in data or data.get("path_globs") is None:
        path_globs = ()
    else:
        path_globs = strings(data.get("path_globs"), "path_globs", allow_empty=False)
        if not path_globs and isinstance(data.get("path_globs"), list) and len(data.get("path_globs")) == 0:
            pass  # error already added by allow_empty=False

    exclude = mapping("exclude", ("labels", "branches", "drafts"))
    exclude_labels = strings(exclude.get("labels"), "exclude.labels")
    exclude_branches = strings(exclude.get("branches"), "exclude.branches")
    if "drafts" in exclude and exclude["drafts"] is not None:
        exclude_drafts = _parse_bool(exclude["drafts"], "exclude.drafts", problems)
    else:
        exclude_drafts = False

    if "checks" not in data:
        checks = dict(DEFAULT_CHECKS)
    else:
        raw_checks = data.get("checks")
        if not isinstance(raw_checks, dict) or not raw_checks:
            problems.append("checks: must be a non-empty mapping")
            checks = dict(DEFAULT_CHECKS)
        else:
            problems.extend(f"checks.{key}: unknown key" for key in raw_checks if key not in CHECKS)
            checks = {k: False for k in CHECKS}
            for key, value in raw_checks.items():
                if key in CHECKS:
                    checks[key] = _parse_bool(value, f"checks.{key}", problems)
            if not any(checks.values()):
                problems.append("checks: enable at least one check")

    if "require_ci_green" not in data:
        require_ci_green = DEFAULT_REQUIRE_CI_GREEN
    else:
        require_ci_green = _parse_bool(data["require_ci_green"], "require_ci_green", problems)

    if "max_parallel_workers" not in data or data.get("max_parallel_workers") is None:
        max_workers = DEFAULT_MAX_PARALLEL_WORKERS
    else:
        raw_workers = data["max_parallel_workers"]
        if isinstance(raw_workers, bool):
            problems.append(f"max_parallel_workers: must be an integer of 1 or more, not {raw_workers!r}")
            max_workers = DEFAULT_MAX_PARALLEL_WORKERS
        elif isinstance(raw_workers, int) and raw_workers >= 1:
            max_workers = raw_workers
        elif isinstance(raw_workers, str) and raw_workers.isdigit() and int(raw_workers) >= 1:
            max_workers = int(raw_workers)
        else:
            problems.append(f"max_parallel_workers: must be an integer of 1 or more, not {raw_workers!r}")
            max_workers = DEFAULT_MAX_PARALLEL_WORKERS

    if "state_dir" not in data or data.get("state_dir") is None:
        state_dir = DEFAULT_STATE_DIR
    else:
        raw_state = data["state_dir"]
        if not isinstance(raw_state, str) or not raw_state.strip():
            problems.append("state_dir: must be a non-empty path")
            state_dir = DEFAULT_STATE_DIR
        else:
            state_dir = raw_state

    if "artifacts_dir" not in data or data.get("artifacts_dir") is None:
        artifacts_dir = DEFAULT_ARTIFACTS_DIR
    else:
        raw_artifacts = data["artifacts_dir"]
        if not isinstance(raw_artifacts, str) or not raw_artifacts.strip():
            problems.append("artifacts_dir: must be a non-empty path")
            artifacts_dir = DEFAULT_ARTIFACTS_DIR
        else:
            artifacts_dir = raw_artifacts

    if "publish_pr_artifact" not in data:
        publish_pr_artifact = DEFAULT_PUBLISH_PR_ARTIFACT
    else:
        publish_pr_artifact = _parse_bool(data["publish_pr_artifact"], "publish_pr_artifact", problems)

    worker_models = parse_worker_models(data.get("worker_models"), problems)
    crazy_diamond_outlook = parse_crazy_diamond_outlook(data.get("crazy_diamond_outlook"), home, problems)

    if problems:
        raise ConfigError("; ".join(problems))
    return Config(
        repositories=repos,
        path_globs=path_globs,
        exclude_labels=exclude_labels,
        exclude_branches=exclude_branches,
        exclude_drafts=exclude_drafts,
        checks=checks,
        require_ci_green=require_ci_green,
        max_parallel_workers=max_workers,
        state_dir=os.path.join(home, state_dir),
        artifacts_dir=os.path.join(home, artifacts_dir),
        worker_models=worker_models,
        publish_pr_artifact=publish_pr_artifact,
        crazy_diamond_outlook=crazy_diamond_outlook,
    )


def resolve_worker_launch(cfg, bot_home, agent=None, check_quota=True):
    """Returns worker_model and worker_start_args for a worker launch, or {} when no agent is known."""
    if agent is None and not os.path.lexists(os.path.join(bot_home, BOT_JSON_REL)):
        return {}
    try:
        resolved_agent = resolve_agent(agent, bot_home)
        override = cfg.worker_models.get(resolved_agent)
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


def resolve_artifacts_dir(home):
    """The configured artifacts dir, or the default one when the config cannot be read."""
    try:
        return load_config(home).artifacts_dir
    except ConfigError:
        return os.path.join(home, DEFAULT_ARTIFACTS_DIR)


def resolve_publish_pr_artifact(home):
    """Whether PR Artifact publishing is enabled, or False when the config cannot be read."""
    try:
        return load_config(home).publish_pr_artifact
    except ConfigError as e:
        if os.path.exists(os.path.join(home, CONFIG_REL)):
            print(f"warning: disabling PR artifact publish due to config error: {e}", file=sys.stderr)
        return DEFAULT_PUBLISH_PR_ARTIFACT


# ---------------------------------------------------------------- skill availability

def resolve_skills_home(skills_home=None):
    """Returns the root directory used to search for installed Coding Agent skills."""
    if skills_home:
        return os.path.abspath(skills_home)
    env_root = os.environ.get("MOODY_BLUES_SKILLS_HOME")
    if env_root:
        return os.path.abspath(env_root)
    return os.path.abspath(os.environ.get("HOME") or os.path.expanduser("~"))


def _claude_plugin_skill_found(plugins_root, skill):
    """True when a pstack plugin directory under ~/.claude/plugins contains skills/<skill>/SKILL.md."""
    if not os.path.isdir(plugins_root):
        return False
    for dirpath, dirnames, _filenames in os.walk(plugins_root):
        dirnames.sort()
        rel = os.path.relpath(dirpath, plugins_root)
        parts = [] if rel == "." else rel.split(os.sep)
        if any("pstack" in part.lower() for part in parts):
            candidate = os.path.join(dirpath, "skills", skill, "SKILL.md")
            if os.path.isfile(candidate):
                return True
    return False


def skill_search_patterns(agent, skills_home):
    """Display patterns searched for one Coding Agent's pstack skills."""
    if agent == "claude":
        return [
            os.path.join(skills_home, ".claude", "plugins", "**", "*pstack*", "skills", "<skill>", "SKILL.md"),
            os.path.join(skills_home, ".claude", "skills", "<skill>", "SKILL.md"),
        ]
    if agent == "antigravity":
        return [
            os.path.join(skills_home, ".gemini", "config", "plugins", "pstack", "skills", "<skill>", "SKILL.md"),
            os.path.join(skills_home, ".gemini", "skills", "<skill>", "SKILL.md"),
        ]
    if agent == "codex":
        return [
            os.path.join(skills_home, ".codex", "skills", "<skill>", "SKILL.md"),
            os.path.join(skills_home, ".agents", "skills", "<skill>", "SKILL.md"),
        ]
    return []


def is_skill_installed(agent, skill, skills_home):
    """True when <skill>/SKILL.md exists in the target Coding Agent's environment."""
    if agent == "claude":
        plugins_root = os.path.join(skills_home, ".claude", "plugins")
        direct = os.path.join(skills_home, ".claude", "skills", skill, "SKILL.md")
        return _claude_plugin_skill_found(plugins_root, skill) or os.path.isfile(direct)
    if agent == "antigravity":
        plugin_path = os.path.join(skills_home, ".gemini", "config", "plugins", "pstack", "skills", skill, "SKILL.md")
        direct = os.path.join(skills_home, ".gemini", "skills", skill, "SKILL.md")
        return os.path.isfile(plugin_path) or os.path.isfile(direct)
    if agent == "codex":
        codex_path = os.path.join(skills_home, ".codex", "skills", skill, "SKILL.md")
        agents_path = os.path.join(skills_home, ".agents", "skills", skill, "SKILL.md")
        return os.path.isfile(codex_path) or os.path.isfile(agents_path)
    return True


def find_missing_skills(agent, skills, skills_home):
    """Returns (missing_skills, searched_patterns) for a supported agent, or ([], []) otherwise."""
    if agent not in SKILL_AGENTS:
        return [], []
    searched = skill_search_patterns(agent, skills_home)
    missing = [skill for skill in skills if not is_skill_installed(agent, skill, skills_home)]
    return missing, searched


# ---------------------------------------------------------------- glob matching

def _glob_to_regex(pattern):
    parts = ["^"]
    i, n = 0, len(pattern)
    while i < n:
        if pattern.startswith("**/", i):
            parts.append("(?:.*/)?")
            i += 3
        elif pattern.startswith("/**", i) and i + 3 == n:
            parts.append("/.*")
            i += 3
        elif pattern.startswith("**", i):
            parts.append(".*")
            i += 2
        elif pattern[i] == "*":
            parts.append("[^/]*")
            i += 1
        elif pattern[i] == "?":
            parts.append("[^/]")
            i += 1
        elif pattern[i] == "[":
            j = i + 1
            if j < n and pattern[j] == "!":
                j += 1
            if j < n and pattern[j] == "]":
                j += 1
            while j < n and pattern[j] != "]":
                j += 1
            if j >= n:
                parts.append(re.escape("["))
                i += 1
            else:
                stuff = pattern[i + 1:j]
                if stuff.startswith("!"):
                    stuff = "^" + stuff[1:]
                elif stuff.startswith("^"):
                    stuff = "\\" + stuff
                stuff = stuff.replace("\\", "\\\\")
                parts.append(f"[{stuff}]")
                i = j + 1
        else:
            parts.append(re.escape(pattern[i]))
            i += 1
    parts.append("$")
    return "".join(parts)


def path_matches_glob(path, pattern):
    """Matches a POSIX file path against a glob supporting **/, /**, **, *, ?, and [...]."""
    return re.match(_glob_to_regex(pattern), path) is not None


def matches_path_globs(cfg, files):
    """Returns True when no path_globs are configured, or any file matches a configured glob."""
    if not cfg.path_globs:
        return True
    return any(path_matches_glob(path, glob) for path in files for glob in cfg.path_globs)


# ---------------------------------------------------------------- PR model & CI status

def nodes(value):
    return [n for n in ((value or {}).get("nodes") or []) if n]


def ci_status(node):
    """Returns 'green', 'pending', 'failed', or 'none' for a PR node's latest commit checks."""
    commits = nodes(node.get("commits"))
    if not commits:
        return "none"
    rollup = (commits[-1].get("commit") or {}).get("statusCheckRollup")
    if not rollup:
        return "none"
    contexts = nodes(rollup.get("contexts"))
    if not contexts:
        return "none"
    has_pending = False
    has_failed = False
    for ctx in contexts:
        typename = ctx.get("__typename")
        if typename == "CheckRun":
            if ctx.get("status") != "COMPLETED":
                has_pending = True
            elif ctx.get("conclusion") not in GREEN_CONCLUSIONS:
                has_failed = True
        elif typename == "StatusContext":
            state = ctx.get("state")
            if state in PENDING_STATES:
                has_pending = True
            elif state != "SUCCESS":
                has_failed = True
    rollup_state = rollup.get("state")
    if has_pending or rollup_state in PENDING_STATES:
        return "pending"
    if has_failed or rollup_state in FAILED_STATES:
        return "failed"
    if rollup_state is not None and rollup_state != "SUCCESS":
        return "failed"
    return "green"


def parse_pr(node):
    repo = node["repository"]["nameWithOwner"]
    files_obj = node.get("files") or {}
    file_paths = tuple(n.get("path", "") for n in nodes(files_obj) if n.get("path"))
    total_raw = files_obj.get("totalCount")
    files_total = int(total_raw) if isinstance(total_raw, int) and not isinstance(total_raw, bool) else len(file_paths)
    return PR(
        key=f"{repo}#{node['number']}",
        repo=repo,
        number=int(node["number"]),
        url=node.get("url", ""),
        title=node.get("title", ""),
        is_draft=bool(node.get("isDraft")),
        head_ref=node.get("headRefName", ""),
        head_sha=node.get("headRefOid", ""),
        base_ref=node.get("baseRefName", ""),
        base_sha=((node.get("baseRef") or {}).get("target") or {}).get("oid") or "",
        labels=tuple(n.get("name", "") for n in nodes(node.get("labels"))),
        ci=ci_status(node),
        files=file_paths,
        files_total=files_total,
        is_fork=bool(node.get("isCrossRepository")),
    )


def is_excluded(cfg, pr):
    return (
        any(lab in cfg.exclude_labels for lab in pr.labels)
        or any(fnmatch.fnmatchcase(pr.head_ref, glob) for glob in cfg.exclude_branches)
        or (cfg.exclude_drafts and pr.is_draft)
    )


# ---------------------------------------------------------------- gh

def classify(code, out, err, repo_aliases=None, missing_ok=False):
    if code == 4 or (code != 0 and any(mark in err for mark in AUTH_MARKS)):
        raise GhError("auth", "gh is not logged in; run `gh auth login`")
    try:
        body = json.loads(out)
    except ValueError:
        body = None
    if isinstance(body, dict):
        errors, data = body.get("errors") or [], body.get("data") or {}
        not_found = [e for e in errors if e.get("type") == "NOT_FOUND"]
        missing = [
            repo_aliases[e["path"][0]]
            for e in not_found
            if repo_aliases and (e.get("path") or [None])[0] in repo_aliases and data.get(e["path"][0]) is None
        ]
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


def gh_api(endpoint, *flags, accept=None, timeout=120):
    """The body of a GET on the REST API, as bytes."""
    gh = shutil.which("gh")
    if not gh:
        raise GhError("api", "gh is not on PATH; install the GitHub CLI")
    cmd = [gh, "api", *flags, *(["-H", f"Accept: {accept}"] if accept else []), endpoint]
    try:
        p = subprocess.run(cmd, capture_output=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise GhError("api", f"cannot run gh: {e}") from None
    if p.returncode == 0:
        return p.stdout
    err = p.stderr.decode("utf-8", "replace")
    if p.returncode == 4 or any(mark in err for mark in AUTH_MARKS):
        raise GhError("auth", "gh is not logged in; run `gh auth login`")
    lines = (err or p.stdout.decode("utf-8", "replace")).strip().splitlines()
    raise GhError("api", f"gh exited {p.returncode}: {lines[-1] if lines else 'no output'}")


def gh_api_json(endpoint, *flags, timeout=120):
    try:
        return json.loads(gh_api(endpoint, *flags, timeout=timeout))
    except ValueError:
        raise GhError("api", f"invalid JSON from gh api for {endpoint}") from None


def fetch_pr_files(repo, number):
    """Fetches the full changed-file list for a PR via paginated REST API."""
    pages = gh_api_json(f"repos/{repo}/pulls/{number}/files", "--paginate", "--slurp")
    if not isinstance(pages, list):
        raise GhError("api", f"unexpected JSON shape from gh api for {repo}#{number} files")
    items = []
    for entry in pages:
        if isinstance(entry, list):
            items.extend(entry)
        elif isinstance(entry, dict):
            items.append(entry)
    return tuple(item["filename"] for item in items if isinstance(item, dict) and isinstance(item.get("filename"), str))


# ---------------------------------------------------------------- artifacts

def artifact_filename(repo, pr_number, target_sha):
    validate_repo(repo)
    validate_pr_number(pr_number)
    sha = validate_sha(target_sha)
    owner, name = repo.split("/", 1)
    return f"{owner}__{name}__{pr_number}__{sha}.json"


def artifact_path(artifacts_dir, repo, pr_number, target_sha):
    filename = artifact_filename(repo, pr_number, target_sha)
    base_real = os.path.realpath(artifacts_dir)
    dest = os.path.join(artifacts_dir, filename)
    target_real = os.path.realpath(os.path.join(base_real, filename))
    if os.path.commonpath([base_real, target_real]) != base_real or os.path.dirname(target_real) != base_real:
        raise ArtifactError(f"artifact path escapes artifacts_dir: {filename!r}")
    if os.path.islink(dest):
        raise ArtifactError(f"artifact path must not be a symlink: {filename!r}")
    return dest


def resolve_previous_artifact(artifacts_dir, repo, pr_number, current_head_sha):
    current_lower = current_head_sha.lower()
    for data in list_pr_artifacts(artifacts_dir, repo, pr_number):
        if data["target_sha"].lower() != current_lower:
            return data
    return None


def resolve_review_mode(artifacts_dir, repo, pr_number, current_head_sha):
    prev = resolve_previous_artifact(artifacts_dir, repo, pr_number, current_head_sha)
    if prev is None:
        return ("full", None)
    return ("incremental", prev["target_sha"].lower())


def validate_review_metadata(review_mode, previous_sha, target_sha=None):
    if review_mode is _MISSING and previous_sha is _MISSING:
        return {}
    if review_mode is _MISSING:
        if previous_sha is None:
            return {"previous_sha": None}
        raise ArtifactError("previous_sha: cannot be set without review_mode")
    if review_mode == "full":
        if previous_sha is not _MISSING and previous_sha is not None:
            raise ArtifactError(f"previous_sha: must be null for review_mode 'full', got {previous_sha!r}")
        return {"review_mode": "full", "previous_sha": None}
    if review_mode == "incremental":
        if not isinstance(previous_sha, str) or not SHA_RE.fullmatch(previous_sha):
            raise ArtifactError(
                f"previous_sha: must be 7-64 hex characters for review_mode 'incremental', got {previous_sha!r}"
            )
        prev_lower = previous_sha.lower()
        if target_sha is not None and prev_lower == target_sha.lower():
            raise ArtifactError("previous_sha: must differ from target_sha for review_mode 'incremental'")
        return {"review_mode": "incremental", "previous_sha": prev_lower}
    raise ArtifactError(f"review_mode: must be one of {', '.join(REVIEW_MODES)}, got {review_mode!r}")


def _require_text(value, where):
    if not isinstance(value, str) or not value.strip():
        raise ArtifactError(f"{where}: must be a non-empty string")
    return value


def _is_one_line(text):
    return len(text.splitlines()) == 1


def _short_line(value, where, problems):
    """The text of a TEXT_LIMITS field. What makes it too long goes to problems, so that one error names every field."""
    text = _require_text(value, where).strip()
    limit, rest = TEXT_LIMITS[re.sub(r"\[[0-9]+\]", "[]", where)]
    put = f"; put the rest in {rest}" if rest else ""
    if not _is_one_line(text):
        problems.append(f"{where}: must be one line{put}")
    elif len(text) > limit:
        problems.append(f"{where}: at most {limit} characters, got {len(text)}{put}")
    return text


def _short_line_or_null(value, where, problems):
    return None if value is None else _short_line(value, where, problems)


def _require_key(value, key, where):
    if key not in value:
        raise ArtifactError(f"{where}: required; null when there is none")
    return value[key]


def _require_list(value, where):
    if not isinstance(value, list):
        raise ArtifactError(f"{where}: must be a list")
    return value


def _require_object(value, where, known_keys):
    if not isinstance(value, dict):
        raise ArtifactError(f"{where}: must be an object")
    unknown = sorted(k for k in value if k not in known_keys)
    if unknown:
        raise ArtifactError(f"{where}: unknown keys: {', '.join(unknown)}")
    return value


def _is_iso_date(value):
    if not isinstance(value, str) or not DATE_RE.fullmatch(value):
        return False
    try:
        datetime.date.fromisoformat(value)
    except ValueError:
        return False
    return True


def _normalize_source(raw, where):
    _require_object(raw, where, _SOURCE_KEYS)
    kind = raw.get("kind")
    if kind not in SOURCE_KINDS:
        raise ArtifactError(f"{where}.kind: must be one of {', '.join(SOURCE_KINDS)}, got {kind!r}")
    source = {"kind": kind, "ref": _require_text(raw.get("ref"), f"{where}.ref")}
    if "url" in raw:
        if not isinstance(raw["url"], str) or not HTTP_URL_RE.fullmatch(raw["url"]):
            raise ArtifactError(f"{where}.url: must be an http or https URL, got {raw['url']!r}")
        source["url"] = raw["url"]
    if "date" in raw:
        if not _is_iso_date(raw["date"]):
            raise ArtifactError(f"{where}.date: must be a real date as YYYY-MM-DD, got {raw['date']!r}")
        source["date"] = raw["date"]
    return source


def _normalize_example(raw, where, problems):
    if raw is None:
        return None
    _require_object(raw, where, _EXAMPLE_KEYS)
    steps = _require_list(raw.get("steps"), f"{where}.steps")
    if not 1 <= len(steps) <= MAX_EXAMPLE_STEPS:
        raise ArtifactError(f"{where}.steps: must have 1 to {MAX_EXAMPLE_STEPS} items, got {len(steps)}")
    return {
        "situation": _short_line(raw.get("situation"), f"{where}.situation", problems),
        "steps": [_short_line(step, f"{where}.steps[{idx}]", problems) for idx, step in enumerate(steps)],
    }


def _normalize_spec(raw, where, problems):
    _require_object(raw, where, _SPEC_KEYS)
    purpose = _short_line(raw.get("purpose"), f"{where}.purpose", problems)
    example = _normalize_example(_require_key(raw, "example", f"{where}.example"), f"{where}.example", problems)
    note = _short_line_or_null(_require_key(raw, "note", f"{where}.note"), f"{where}.note", problems)

    exceptions = []
    for idx, item in enumerate(_require_list(raw.get("exceptions"), f"{where}.exceptions")):
        at = f"{where}.exceptions[{idx}]"
        _require_object(item, at, _EXCEPTION_KEYS)
        money_loss = _short_line_or_null(
            _require_key(item, "money_loss", f"{at}.money_loss"), f"{at}.money_loss", problems)
        exceptions.append({
            "when": (_require_text(item.get("when"), f"{at}.when") if money_loss is None
                     else _short_line(item.get("when"), f"{at}.when", problems)),
            "what": _require_text(item.get("what"), f"{at}.what"),
            "money_loss": money_loss,
        })

    decisions, seen_ids = [], set()
    for idx, decision in enumerate(_require_list(raw.get("decisions"), f"{where}.decisions")):
        at = f"{where}.decisions[{idx}]"
        _require_object(decision, at, _DECISION_KEYS)
        decision_id = _require_text(decision.get("id"), f"{at}.id")
        if decision_id in seen_ids:
            raise ArtifactError(f"{at}.id: duplicate id {decision_id!r}")
        seen_ids.add(decision_id)
        decisions.append({
            "id": decision_id,
            "topic": _require_text(decision.get("topic"), f"{at}.topic"),
            "summary": _short_line(decision.get("summary"), f"{at}.summary", problems),
            "value": _require_text(decision.get("value"), f"{at}.value"),
            "reason": _require_text(decision.get("reason"), f"{at}.reason"),
            "source": _normalize_source(decision.get("source"), f"{at}.source"),
        })
    return {"purpose": purpose, "example": example, "note": note, "exceptions": exceptions, "decisions": decisions}


def _normalize_checked(raw, where, _problems):
    checked = []
    for idx, item in enumerate(_require_list(raw, where)):
        at = f"{where}[{idx}]"
        _require_object(item, at, _CHECKED_KEYS)
        by = item.get("by")
        if by not in CHECKED_BY:
            raise ArtifactError(f"{at}.by: must be one of {', '.join(CHECKED_BY)}, got {by!r}")
        checked.append({"by": by, "text": _require_text(item.get("text"), f"{at}.text")})
    return checked


def _normalize_unchecked(raw, where, _problems):
    return [_require_text(item, f"{where}[{idx}]") for idx, item in enumerate(_require_list(raw, where))]


# The fields an incremental artifact may leave out, for what its previous artifact says, with their normalizers.
_INHERITED_BY_EVERY_RUN = {"spec": _normalize_spec, "production_impact": _short_line}
# What a run did itself, so only a run without skills (a clean base merge) takes these over.
_INHERITED_WITHOUT_SKILLS = {
    "before_release": _short_line_or_null,
    "checked": _normalize_checked,
    "unchecked": _normalize_unchecked,
}
_REPORT_FIELDS = {**_INHERITED_BY_EVERY_RUN, **_INHERITED_WITHOUT_SKILLS}


def _inherited_fields(keys, previous_sha, saved):
    """The normalized fields of the previous artifact, or an error naming each one this artifact has to write."""
    previous = next((a for a in saved if a["target_sha"].lower() == previous_sha), None)
    absent = [key for key in keys if previous is None or key not in previous]
    values, refused = {}, {}
    for key in keys:
        if key in absent:
            continue
        problems = []
        try:
            values[key] = _REPORT_FIELDS[key](previous[key], key, problems)
        except ArtifactError as e:
            problems.append(str(e))
        if problems:
            refused[key] = "; ".join(problems)
    if not absent and not refused:
        return values
    why = []
    if previous is None:
        why.append("is not saved")
    elif absent:
        why.append(f"has no {', '.join(absent)}")
    if refused:
        why.append(f"was saved in an older shape ({'; '.join(refused.values())})")
    names = ", ".join(key for key in keys if key in absent or key in refused)
    raise ArtifactError(
        f"{names}: required; the previous artifact {previous_sha} {' and '.join(why)}, so write {names} in this artifact"
    )


def _report_fields(raw, review_meta, skills_run, saved, problems):
    inheritable = ()
    if review_meta.get("review_mode") == "incremental":
        inheritable = _INHERITED_BY_EVERY_RUN if skills_run else _REPORT_FIELDS
    missing = [key for key in inheritable if key not in raw]
    values = _inherited_fields(missing, review_meta["previous_sha"], saved) if missing else {}
    for key, normalize in _REPORT_FIELDS.items():
        if key in values:
            continue
        if key not in raw:
            raise ArtifactError(f"{key}: required")
        values[key] = normalize(raw[key], key, problems)
    return values


def _refuse_repeated_findings(findings):
    first = {}
    for idx, finding in enumerate(findings):
        earlier = first.setdefault(finding_fingerprint(finding), idx)
        if earlier != idx:
            raise ArtifactError(f"findings[{earlier}] and findings[{idx}]: the same skill, file, and summary, so they "
                                "are one finding; merge them, or say in each summary what differs")


def known_texts(said):
    """The texts the reports show for an earlier finding. None is one no artifact has, which the next one writes once.
    said is what said_about has for the finding."""
    texts = finding_texts(said)
    if texts["title"] is None:
        summary = finding_label(said[-1][1])["summary"]
        if summary and _is_one_line(summary) and len(summary) <= TEXT_LIMITS["findings[].title"][0]:
            texts["title"] = summary
    return texts


def known_decisions_of(said):
    """{id: topic} of the decisions the finding comes from, or None when no artifact says."""
    decisions = finding_decisions(said)
    return None if decisions is None else {d["id"]: d["topic"] for d in decisions}


def _refuse_other_words(item, key, saved, where, problems):
    """A finding stays as it was raised. What became of it goes in status_note, and a new problem is a new finding."""
    if key in item and item[key] != saved:
        problems.append(f"{where}.{key}: leave it out; the finding keeps what was saved when it was raised")


def _normalize_decision_ids(raw, where, known_decisions):
    for n, decision_id in enumerate(_require_list(raw, where)):
        if not isinstance(decision_id, str) or decision_id not in known_decisions:
            raise ArtifactError(f"{where}[{n}]: must be the id of a spec decision, got {decision_id!r}")
    return raw


def _normalize_status(item, where, skills_run, problems):
    status, checked_by = item.get("status"), item.get("checked_by")
    if not skills_run:
        if status not in (None, "not_checked") or checked_by is not None or item.get("status_note") is not None:
            raise ArtifactError(f"{where}: this run checked nothing (skills_run is empty), so leave out status, "
                                "checked_by, and status_note")
        return {"status": "not_checked", "checked_by": None, "status_note": None}
    if status not in PAST_STATUSES:
        raise ArtifactError(f"{where}.status: must be one of {', '.join(PAST_STATUSES)}, got {status!r}")
    if status == "not_checked" and checked_by is not None:
        raise ArtifactError(f"{where}.checked_by: must be null when status is not_checked, got {checked_by!r}")
    if status != "not_checked" and checked_by not in CHECKED_BY:
        raise ArtifactError(f"{where}.checked_by: must be one of {', '.join(CHECKED_BY)}, got {checked_by!r}")
    return {"status": status, "checked_by": checked_by,
            "status_note": _short_line(item.get("status_note"), f"{where}.status_note", problems)}


def _normalize_past_findings(raw, saved, said, findings, known_decisions, skills_run, problems):
    """An entry for every finding of saved that findings does not raise again, by number."""
    raised = {finding_fingerprint(f) for f in findings}
    earlier = {f"F{e.number}": e for e in earlier_findings(saved)}
    given = {}
    for idx, item in enumerate(_require_list(raw, "past_findings")):
        where = f"past_findings[{idx}]"
        _require_object(item, where, _PAST_FINDING_KEYS)
        finding_id = item.get("id")
        if not isinstance(finding_id, str) or finding_id not in earlier:
            raise ArtifactError(f"{where}.id: must be the number of an earlier finding ({', '.join(earlier) or 'none'}), "
                                f"got {finding_id!r}")
        if earlier[finding_id].fingerprint in raised:
            raise ArtifactError(f"{where}: {finding_id} is in findings, so leave it out here")
        if finding_id in given:
            raise ArtifactError(f"{where}.id: duplicate id {finding_id!r}")
        given[finding_id] = (where, item)
    past = {i: e for i, e in earlier.items() if e.fingerprint not in raised}
    missing = [i for i in past if i not in given]
    if missing and skills_run:
        names = "".join(f"\n  {i} {' '.join(finding_label(past[i].finding)['summary'].split())}" for i in missing)
        problems.append("past_findings: say what became of every earlier finding that is not in findings; "
                        f"missing:{names}")
        past = {i: e for i, e in past.items() if i in given}

    entries = []
    for finding_id, found in past.items():
        where, item = given.get(finding_id, (f"past_findings ({finding_id})", {}))
        written = {}
        for key, saved_text in known_texts(said[found.fingerprint]).items():
            if saved_text is not None:
                _refuse_other_words(item, key, saved_text, where, problems)
            elif key in item:
                written[key] = _short_line(item[key], f"{where}.{key}", problems)
            else:
                problems.append(f"{where}.{key}: required, because no earlier artifact has one")
        named = known_decisions_of(said[found.fingerprint])
        if named is not None:
            _refuse_other_words(item, "decision_ids", list(named), where, problems)
        elif "decision_ids" in item:
            written["decision_ids"] = _normalize_decision_ids(
                item["decision_ids"], f"{where}.decision_ids", known_decisions)
        entries.append({"id": finding_id, "fingerprint": found.fingerprint,
                        **_normalize_status(item, where, skills_run, problems), **written})
    return entries


def _created_at(raw, saved):
    """The time of the new artifact. It is after every saved one, because findings are numbered in that order."""
    newest = parse_iso_timestamp(saved[0]["created_at"]) if saved else None
    if "created_at" not in raw:
        at = utcnow()
        if newest:
            at = max(at, newest + datetime.timedelta(seconds=1))  # a saved time can be ahead of this clock
        return at.strftime("%Y-%m-%dT%H:%M:%SZ")
    created_at = raw["created_at"]
    at = parse_iso_timestamp(created_at)
    if at is None:
        raise ArtifactError(f"created_at: must be an ISO 8601 time such as 2026-12-21T10:00:00Z, got {created_at!r}")
    if newest and at <= newest:
        raise ArtifactError(f"created_at: must be after the PR's newest artifact ({saved[0]['created_at']}), "
                            f"got {created_at!r}; leave it out")
    return created_at


def normalize_artifact(raw, artifacts_dir, base_sha=None):
    """Checks the input of write-artifact and returns the artifact to save, or raises ArtifactError.

    The artifacts of the PR in artifacts_dir give what the input inherits, and the numbers of its findings.
    base_sha is the head of the PR's base branch that the verification compared with, or None when nobody recorded it.
    """
    if not isinstance(raw, dict):
        raise ArtifactError("artifact must be a JSON object")
    unknown = sorted(k for k in raw if k not in _ARTIFACT_KEYS)
    if unknown:
        raise ArtifactError(f"artifact has unknown keys: {', '.join(unknown)}")

    if "schema_version" not in raw:
        schema_version = SCHEMA_VERSION
    else:
        schema_version = raw["schema_version"]
        if isinstance(schema_version, bool) or schema_version != SCHEMA_VERSION:
            raise ArtifactError(f"schema_version: must be {SCHEMA_VERSION}, got {schema_version!r}")

    repo = validate_repo(raw.get("repo"))
    pr_number = validate_pr_number(raw.get("pr_number"))
    target_sha = validate_sha(raw.get("target_sha"))
    pr_title = _require_text(raw.get("pr_title"), "pr_title").strip()
    if not _is_one_line(pr_title):
        raise ArtifactError("pr_title: must be one line")

    saved = list_pr_artifacts(artifacts_dir, repo, pr_number)
    created_at = _created_at(raw, saved)

    review_meta = validate_review_metadata(
        raw.get("review_mode", _MISSING),
        raw.get("previous_sha", _MISSING),
        target_sha=target_sha,
    )

    skills_run = raw.get("skills_run")
    if not isinstance(skills_run, list):
        raise ArtifactError("skills_run: must be a non-empty list of valid skills")
    seen_skills = set()
    normalized_skills = []
    for skill in skills_run:
        if not isinstance(skill, str) or skill not in VALID_SKILLS:
            raise ArtifactError(f"skills_run: invalid skill {skill!r}; allowed: {', '.join(VALID_SKILLS)}")
        if skill in seen_skills:
            raise ArtifactError(f"skills_run: duplicate skill {skill!r}")
        seen_skills.add(skill)
        normalized_skills.append(skill)

    if "verdict" in raw and raw["verdict"] not in VERDICTS:
        raise ArtifactError(f"verdict: must be one of {', '.join(VERDICTS)}, got {raw['verdict']!r}")

    problems = []
    report = _report_fields(raw, review_meta, normalized_skills, saved, problems)
    if normalized_skills and not report["checked"]:
        raise ArtifactError("checked: must be a non-empty list when skills_run is not empty")
    known_decisions = {decision["id"]: decision["topic"] for decision in report["spec"]["decisions"]}
    said = said_about(saved)

    normalized_findings = []
    for idx, finding in enumerate(_require_list(raw.get("findings"), "findings")):
        where = f"findings[{idx}]"
        _require_object(finding, where, _FINDING_KEYS)

        skill = finding.get("skill")
        if not isinstance(skill, str) or skill not in VALID_SKILLS:
            raise ArtifactError(f"{where}.skill: must be one of {', '.join(VALID_SKILLS)}, got {skill!r}")

        severity = finding.get("severity")
        if not isinstance(severity, str) or severity not in SEVERITIES:
            raise ArtifactError(f"{where}.severity: must be one of {', '.join(SEVERITIES)}, got {severity!r}")

        file_path = _require_text(finding.get("file"), f"{where}.file")
        if not _is_one_line(file_path):
            raise ArtifactError(f"{where}.file: must be one line")

        line = finding.get("line")
        if line is not None and (isinstance(line, bool) or not isinstance(line, int) or line < 1):
            raise ArtifactError(f"{where}.line: must be a positive integer or null, got {line!r}")

        # A finding an older artifact already has keeps its summary at any length: new words would make it a new finding.
        # The title is what the reports show instead.
        summary, earlier = finding.get("summary"), said.get(finding_fingerprint(finding))
        if earlier:
            summary = " ".join(_require_text(summary, f"{where}.summary").split())
            title = known_texts(earlier)["title"]
        else:
            summary = title = _short_line(summary, f"{where}.summary", problems)
        if earlier and title is not None:
            _refuse_other_words(finding, "title", title, where, problems)
        elif "title" in finding:
            title = _short_line(finding["title"], f"{where}.title", problems)
        elif title is None:
            problems.append(f"{where}.title: required, because the summary of the earlier finding is over its limit or not "
                            "one line")
        situation = _short_line(finding.get("situation"), f"{where}.situation", problems)
        impact = _short_line(finding.get("impact"), f"{where}.impact", problems)
        cause = _short_line(finding.get("cause"), f"{where}.cause", problems)
        proposed_fix = _short_line(finding.get("proposed_fix"), f"{where}.proposed_fix", problems)

        failure_path_raw = finding.get("failure_path")
        if failure_path_raw is None:
            failure_path = ""
        elif isinstance(failure_path_raw, str):
            failure_path = failure_path_raw
        else:
            raise ArtifactError(f"{where}.failure_path: must be a string or null")

        decision_ids = _normalize_decision_ids(finding.get("decision_ids"), f"{where}.decision_ids", known_decisions)

        if severity == "blocking" and not failure_path.strip():
            severity = "suggestion"

        normalized_findings.append({
            "skill": skill,
            "severity": severity,
            "file": file_path,
            "line": line,
            "summary": summary,
            "title": title,
            "situation": situation,
            "impact": impact,
            "cause": cause,
            "proposed_fix": proposed_fix,
            "failure_path": failure_path,
            "decision_ids": decision_ids,
        })

    past = _normalize_past_findings(raw.get("past_findings", []), saved, said, normalized_findings, known_decisions,
                                    normalized_skills, problems)
    if problems:
        raise ArtifactError("\n".join(problems))
    _refuse_repeated_findings(normalized_findings)

    is_clean_merge_skip = review_meta.get("review_mode") == "incremental" and not normalized_findings
    if not normalized_skills and not is_clean_merge_skip:
        raise ArtifactError("skills_run: must be a non-empty list of valid skills")

    verdict = "fail" if any(f["severity"] == "blocking" for f in normalized_findings) else "pass"

    artifact = {
        "schema_version": schema_version,
        "repo": repo,
        "pr_number": pr_number,
        "pr_title": pr_title,
        "target_sha": target_sha,
        "base_sha": base_sha,
        "created_at": created_at,
        "skills_run": normalized_skills,
        "verdict": verdict,
        **report,
        "findings": normalized_findings,
        "past_findings": past,
    }
    artifact.update(review_meta)
    numbers = finding_numbers([*saved, artifact])
    artifact["findings"] = [{"id": f"F{numbers[finding_fingerprint(f)]}", **f} for f in normalized_findings]
    return artifact


def _fsync_dir(path):
    dir_fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(dir_fd)
    finally:
        os.close(dir_fd)


def write_artifact_atomic(artifacts_dir, artifact):
    """Writes an immutable artifact JSON atomically; raises ArtifactExistsError if already present."""
    os.makedirs(artifacts_dir, exist_ok=True)
    dest = artifact_path(artifacts_dir, artifact["repo"], artifact["pr_number"], artifact["target_sha"])
    if os.path.lexists(dest):
        raise ArtifactExistsError(f"artifact already exists: {os.path.basename(dest)}")
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=artifacts_dir,
            prefix=".tmp-",
            delete=False,
        ) as f:
            tmp = f.name
            json.dump(artifact, f, ensure_ascii=False, indent=2)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, dest)
        tmp = None
        _fsync_dir(artifacts_dir)
    finally:
        if tmp is not None:
            remove(tmp)
    return dest


def save_artifact(artifacts_dir, raw, *, base_sha, publish, publish_seconds=30):
    """Normalizes, saves, and, with publish, publishes an artifact. Returns it with whether it was published."""
    artifact = normalize_artifact(raw, artifacts_dir, base_sha)
    write_artifact_atomic(artifacts_dir, artifact)
    if not publish:
        return artifact
    markdown = render_verification_report(
        artifact, history=list_pr_artifacts(artifacts_dir, artifact["repo"], artifact["pr_number"]))
    try:
        publish_pr_artifact(artifact["repo"], artifact["pr_number"], PR_ARTIFACT_IDENTIFIER, markdown,
                            commit_oid=artifact["target_sha"], timeout=publish_seconds)
    except PrArtifactError as e:
        print(f"warning: failed to publish PR artifact: {e}", file=sys.stderr)
        return dict(artifact, pr_artifact_published=False, pr_artifact_error=str(e))
    return dict(artifact, pr_artifact_published=True)


# ---------------------------------------------------------------- state files

@contextlib.contextmanager
def locked(state):
    """Holds <state>/state.lock exclusively: read-modify-write of workers.json and pending.json."""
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
    """Writes atomically: temp file in the same folder with fsync, os.replace, and directory fsync."""
    parent = os.path.dirname(os.path.abspath(path))
    os.makedirs(parent, exist_ok=True)
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=parent,
            prefix=".tmp-",
            delete=False,
        ) as f:
            tmp = f.name
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
        tmp = None
        _fsync_dir(parent)
    finally:
        if tmp is not None:
            remove(tmp)


def remove(path):
    try:
        os.remove(path)
    except FileNotFoundError:
        pass


def failed_record(record, now):
    """The workers.json record after a worker on record ended without an artifact for its head."""
    return {"state": FAILED, "head_sha": record["head_sha"], "failures": record.get("failures", 0) + 1,
            "failed_at": now.isoformat()}


def utcnow():
    return datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0)


def now_iso():
    return utcnow().isoformat()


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


def skills_home_arg(argv):
    """Splits --skills-home DIR out of argv; returns (skills_home, rest)."""
    skills_home, rest, it = None, [], iter(argv)
    for a in it:
        if a == "--skills-home":
            val = next(it, None)
            if not val:
                raise SystemExit(usage_exit("--skills-home needs a directory"))
            skills_home = val
        else:
            rest.append(a)
    return skills_home, rest


def dry_run_arg(argv):
    """Splits --dry-run out of argv; returns (dry_run, rest)."""
    dry_run, rest = False, []
    for a in argv:
        if a == "--dry-run":
            dry_run = True
        else:
            rest.append(a)
    return dry_run, rest


def usage_exit(message):
    print(message, file=sys.stderr)
    return 2
