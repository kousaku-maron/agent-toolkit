"""Shared parts of moody-blues: config, globs, CI checks, gh runner, state files, and immutable artifacts.

Python standard library only. Every script takes --home DIR (the bot home, default: the current
directory) and reads <home>/config/automations/moody-blues.yaml.
"""
from __future__ import annotations

import dataclasses
import datetime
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
    escape_md_cell,
    markdown_code_fence,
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
DEFAULT_MAX_PARALLEL_WORKERS = 1
DEFAULT_STATE_DIR = "state/moody-blues"
DEFAULT_ARTIFACTS_DIR = "state/verifications"
DEFAULT_PUBLISH_PR_ARTIFACT = False
PR_ARTIFACT_IDENTIFIER = "verification-report"
ARTIFACT_SCHEMA_VERSION = 1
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
SHA_RE = re.compile(r"^[0-9a-fA-F]{7,64}$")

FILES = ("seen", "pending", "processing", "stop", "missing_skills")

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
}
_ARTIFACT_KEYS = {
    "schema_version",
    "repo",
    "pr_number",
    "target_sha",
    "created_at",
    "review_mode",
    "previous_sha",
    "skills_run",
    "verdict",
    "findings",
}
_FINDING_KEYS = {
    "id",
    "skill",
    "severity",
    "file",
    "line",
    "summary",
    "failure_path",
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
    pending: str
    processing: str
    stop: str
    missing_skills: str
    lock: str

    @classmethod
    def from_dir(cls, state_dir):
        return cls(
            dir=state_dir,
            seen=os.path.join(state_dir, "seen.json"),
            pending=os.path.join(state_dir, "pending.json"),
            processing=os.path.join(state_dir, "processing.json"),
            stop=os.path.join(state_dir, "stop.json"),
            missing_skills=os.path.join(state_dir, "missing_skills.json"),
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


def fetch_pr_files(repo, number):
    """Fetches the full changed-file list for a PR via paginated REST API."""
    gh = shutil.which("gh")
    if not gh:
        raise GhError("api", "gh is not on PATH; install the GitHub CLI")
    cmd = [gh, "api", "--paginate", "--slurp", f"repos/{repo}/pulls/{number}/files"]
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise GhError("api", f"cannot run gh: {e}") from None
    if p.returncode == 4 or (p.returncode != 0 and any(mark in p.stderr for mark in AUTH_MARKS)):
        raise GhError("auth", "gh is not logged in; run `gh auth login`")
    if p.returncode != 0:
        lines = (p.stderr or p.stdout or "").strip().splitlines()
        raise GhError("api", f"gh exited {p.returncode}: {lines[-1] if lines else 'no output'}")
    try:
        pages = json.loads(p.stdout)
    except ValueError:
        raise GhError("api", f"invalid JSON from gh api for {repo}#{number} files") from None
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


def list_artifact_files(artifacts_dir):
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


def parse_iso_timestamp(value):
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.datetime.fromisoformat(text)
    except ValueError:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=datetime.timezone.utc)
    return dt.astimezone(datetime.timezone.utc)


def list_pr_artifacts(artifacts_dir, repo, pr_number):
    """Returns valid schema_version=1 artifacts for (repo, pr_number), newest UTC first."""
    entries = []
    for name in list_artifact_files(artifacts_dir):
        path = os.path.join(artifacts_dir, name)
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError, UnicodeDecodeError) as e:
            print(f"warning: ignoring artifact {name}: {e}", file=sys.stderr)
            continue
        if not isinstance(data, dict):
            print(f"warning: ignoring artifact {name}: root must be a JSON object", file=sys.stderr)
            continue
        schema_version = data.get("schema_version")
        if isinstance(schema_version, bool) or not isinstance(schema_version, int) or schema_version != ARTIFACT_SCHEMA_VERSION:
            print(f"warning: ignoring artifact {name}: unsupported schema_version {schema_version!r}", file=sys.stderr)
            continue
        art_pr = data.get("pr_number")
        if data.get("repo") != repo or isinstance(art_pr, bool) or not isinstance(art_pr, int) or art_pr != pr_number:
            continue
        raw_sha = data.get("target_sha")
        if not isinstance(raw_sha, str) or not SHA_RE.fullmatch(raw_sha):
            print(f"warning: ignoring artifact {name}: invalid target_sha {raw_sha!r}", file=sys.stderr)
            continue
        created_at = parse_iso_timestamp(data.get("created_at"))
        if created_at is None:
            print(f"warning: ignoring artifact {name}: invalid created_at {data.get('created_at')!r}", file=sys.stderr)
            continue
        entries.append(((created_at, name), data))
    entries.sort(key=lambda entry: entry[0], reverse=True)
    return [data for _, data in entries]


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


def normalize_artifact(raw, *, now=None):
    if not isinstance(raw, dict):
        raise ArtifactError("artifact must be a JSON object")
    unknown = sorted(k for k in raw if k not in _ARTIFACT_KEYS)
    if unknown:
        raise ArtifactError(f"artifact has unknown keys: {', '.join(unknown)}")

    if "schema_version" not in raw:
        schema_version = ARTIFACT_SCHEMA_VERSION
    else:
        schema_version = raw["schema_version"]
        if isinstance(schema_version, bool) or schema_version != ARTIFACT_SCHEMA_VERSION:
            raise ArtifactError(f"schema_version: must be {ARTIFACT_SCHEMA_VERSION}, got {schema_version!r}")

    repo = validate_repo(raw.get("repo"))
    pr_number = validate_pr_number(raw.get("pr_number"))
    target_sha = validate_sha(raw.get("target_sha"))

    if "created_at" not in raw:
        ts = now if now is not None else utcnow()
        created_at = ts.astimezone(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    else:
        created_at = raw["created_at"]
        if not isinstance(created_at, str) or not created_at.strip():
            raise ArtifactError("created_at: must be a non-empty string")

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

    findings_raw = raw.get("findings")
    if not isinstance(findings_raw, list):
        raise ArtifactError("findings: must be a list")

    normalized_findings = []
    for idx, finding in enumerate(findings_raw):
        where = f"findings[{idx}]"
        if not isinstance(finding, dict):
            raise ArtifactError(f"{where}: must be an object")
        f_unknown = sorted(k for k in finding if k not in _FINDING_KEYS)
        if f_unknown:
            raise ArtifactError(f"{where}: unknown keys: {', '.join(f_unknown)}")

        fid = finding.get("id")
        if not isinstance(fid, str) or not fid.strip():
            raise ArtifactError(f"{where}.id: must be a non-empty string")

        skill = finding.get("skill")
        if not isinstance(skill, str) or skill not in VALID_SKILLS:
            raise ArtifactError(f"{where}.skill: must be one of {', '.join(VALID_SKILLS)}, got {skill!r}")

        severity = finding.get("severity")
        if not isinstance(severity, str) or severity not in SEVERITIES:
            raise ArtifactError(f"{where}.severity: must be one of {', '.join(SEVERITIES)}, got {severity!r}")

        file_path = finding.get("file")
        if not isinstance(file_path, str) or not file_path.strip():
            raise ArtifactError(f"{where}.file: must be a non-empty string")

        line = finding.get("line")
        if line is not None and (isinstance(line, bool) or not isinstance(line, int) or line < 1):
            raise ArtifactError(f"{where}.line: must be a positive integer or null, got {line!r}")

        summary = finding.get("summary")
        if not isinstance(summary, str) or not summary.strip():
            raise ArtifactError(f"{where}.summary: must be a non-empty string")

        failure_path_raw = finding.get("failure_path")
        if failure_path_raw is None:
            failure_path = ""
        elif isinstance(failure_path_raw, str):
            failure_path = failure_path_raw
        else:
            raise ArtifactError(f"{where}.failure_path: must be a string or null")

        if severity == "blocking" and not failure_path.strip():
            severity = "suggestion"

        normalized_findings.append({
            "id": fid,
            "skill": skill,
            "severity": severity,
            "file": file_path,
            "line": line,
            "summary": summary,
            "failure_path": failure_path,
        })

    is_clean_merge_skip = review_meta.get("review_mode") == "incremental" and not normalized_findings
    if not normalized_skills and not is_clean_merge_skip:
        raise ArtifactError("skills_run: must be a non-empty list of valid skills")

    verdict = "fail" if any(f["severity"] == "blocking" for f in normalized_findings) else "pass"

    artifact = {
        "schema_version": schema_version,
        "repo": repo,
        "pr_number": pr_number,
        "target_sha": target_sha,
        "created_at": created_at,
        "skills_run": normalized_skills,
        "verdict": verdict,
        "findings": normalized_findings,
    }
    artifact.update(review_meta)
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


def _count_findings_by_severity(artifact):
    findings = artifact.get("findings")
    if not isinstance(findings, list):
        return 0, 0
    blocking = sum(1 for f in findings if isinstance(f, dict) and f.get("severity") == "blocking")
    suggestion = sum(1 for f in findings if isinstance(f, dict) and f.get("severity") == "suggestion")
    return blocking, suggestion


def _format_finding_location(finding):
    file_path = finding.get("file") or ""
    line = finding.get("line")
    return f"{file_path}:{line}" if line is not None else file_path


def render_verification_report_markdown(artifact, history=None):
    """Renders a normalized verification artifact dict as a GitHub Pull Request Artifact Markdown report."""
    verdict = str(artifact.get("verdict", "")).upper()
    target_sha = artifact.get("target_sha", "")
    created_at = artifact.get("created_at", "")
    review_mode = artifact.get("review_mode")
    previous_sha = artifact.get("previous_sha")
    if review_mode == "incremental" and previous_sha:
        mode_text = f"`incremental` (previous: `{previous_sha}`)"
    elif review_mode:
        mode_text = f"`{review_mode}`"
    else:
        mode_text = "not specified"

    skills = artifact.get("skills_run") or []
    skills_text = ", ".join(f"`{s}`" for s in skills) if skills else "none"

    findings = artifact.get("findings") or []
    blocking_count, suggestion_count = _count_findings_by_severity(artifact)

    lines = [
        "# Verification Report",
        "",
        "| Field | Value |",
        "| --- | --- |",
        f"| Verdict | {escape_md_cell(verdict)} |",
        f"| Target SHA | `{escape_md_cell(target_sha)}` |",
        f"| Review Mode | {escape_md_cell(mode_text)} |",
        f"| Skills Run | {escape_md_cell(skills_text)} |",
        f"| Created At | {escape_md_cell(created_at)} |",
        f"| Blocking | {blocking_count} |",
        f"| Suggestion | {suggestion_count} |",
        "",
        "## Findings",
        "",
    ]
    if not findings:
        lines.append("No findings.")
    else:
        lines.append("| ID | Severity | Skill | Location | Summary | Failure Path |")
        lines.append("| --- | --- | --- | --- | --- | --- |")
        for finding in findings:
            lines.append(
                "| "
                + " | ".join(
                    (
                        escape_md_cell(finding.get("id", "")),
                        escape_md_cell(finding.get("severity", "")),
                        escape_md_cell(finding.get("skill", "")),
                        escape_md_cell(_format_finding_location(finding)),
                        escape_md_cell(finding.get("summary", "")),
                        escape_md_cell(finding.get("failure_path", "")),
                    )
                )
                + " |"
            )

    if history:
        lines.extend(
            [
                "",
                "## Verification History",
                "",
                "| Created At | SHA | Mode | Verdict | Blocking | Suggestion | Skills |",
                "| --- | --- | --- | --- | --- | --- | --- |",
            ]
        )
        current_sha_lower = str(target_sha).lower()
        previous_rows = []
        for item in history:
            item_sha = str(item.get("target_sha", ""))
            short_sha = item_sha[:12]
            is_current = bool(item_sha and item_sha.lower() == current_sha_lower)
            if is_current:
                sha_cell = f"`{escape_md_cell(short_sha)}` (current)"
            else:
                sha_cell = f"`{escape_md_cell(short_sha)}`"
            item_mode = item.get("review_mode")
            mode_cell = f"`{escape_md_cell(item_mode)}`" if item_mode else "-"
            item_blocking, item_suggestion = _count_findings_by_severity(item)
            item_skills = item.get("skills_run") or []
            skills_val = ", ".join(f"`{s}`" for s in item_skills) if item_skills else "none"
            lines.append(
                "| "
                + " | ".join(
                    (
                        escape_md_cell(item.get("created_at", "")),
                        sha_cell,
                        mode_cell,
                        escape_md_cell(str(item.get("verdict", "")).upper()),
                        str(item_blocking),
                        str(item_suggestion),
                        escape_md_cell(skills_val),
                    )
                )
                + " |"
            )
            if not is_current:
                item_findings = item.get("findings")
                if isinstance(item_findings, list):
                    for finding in item_findings:
                        if not isinstance(finding, dict):
                            continue
                        failure_path = finding.get("failure_path")
                        failure_path_cell = (
                            escape_md_cell(failure_path)
                            if isinstance(failure_path, str) and failure_path.strip()
                            else "-"
                        )
                        previous_rows.append(
                            "| "
                            + " | ".join(
                                (
                                    f"`{escape_md_cell(short_sha)}`",
                                    escape_md_cell(finding.get("id", "")),
                                    escape_md_cell(finding.get("severity", "")),
                                    escape_md_cell(finding.get("skill", "")),
                                    escape_md_cell(_format_finding_location(finding)),
                                    escape_md_cell(finding.get("summary", "")),
                                    failure_path_cell,
                                )
                            )
                            + " |"
                        )

        if previous_rows:
            lines.extend(
                [
                    "",
                    "## Previous Findings",
                    "",
                    "| SHA | ID | Severity | Skill | File | Summary | Failure Path |",
                    "| --- | --- | --- | --- | --- | --- | --- |",
                    *previous_rows,
                ]
            )

    raw_json = json.dumps(artifact, ensure_ascii=False, indent=2)
    lines.extend(
        [
            "",
            "<details>",
            "<summary>Raw JSON</summary>",
            "",
            markdown_code_fence(raw_json, "json"),
            "",
            "</details>",
            "",
        ]
    )
    return "\n".join(lines)


# ---------------------------------------------------------------- state files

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
