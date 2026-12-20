"""Shared parts of aerosmith: config, tickets, tasks and bundles, state files, GitHub, and the adapter runner.

Python standard library only. Every script takes --home DIR (the bot home, default: the current
directory) and reads <home>/config/automations/aerosmith.yaml.
"""
from __future__ import annotations
import dataclasses
import datetime
import hashlib
import json
import os
import re
import subprocess
import sys
import urllib.parse

SCRIPTS_DIR = os.path.dirname(os.path.realpath(__file__))
LIB_DIR = os.path.normpath(os.path.join(SCRIPTS_DIR, "..", "..", "..", "lib"))
sys.path.insert(0, LIB_DIR)
from notion_codex import normalize_id, normalize_user, property_values  # noqa: E402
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

CONFIG_REL = os.path.join("config", "automations", "aerosmith.yaml")
DEFAULT_STATE_DIR = os.path.join("state", "aerosmith")
BUNDLED_ADAPTER = os.path.join(SCRIPTS_DIR, "notion_codex_adapter.py")

# A ticket holds tasks; a bundle is the tasks of one goal that one worker settles in one PR.
# Task kinds: an issue of the configured repository (id OWNER/REPO#N), or the ticket's body (id <ticket>#body).
ISSUE, BODY = "issue", "body"
# A task's goal is the PR that caused it (key pr#N), or, with no such PR, its ticket (key: the ticket id). A body
# task's goal is its ticket; an issue task's goal stays None until the agent or the owner names one.
# Where a goal came from: the ticket (a body task), the precheck's candidates, the agent's inference, the owner.
GOAL_SOURCES = (TICKET_SOURCE, CANDIDATES, INFERRED, OWNER_SOURCE) = ("ticket", "candidates", "inferred", "owner")
# How a bundle's worker settles it: add to the open goal PR itself, or open a new PR on `base`.
JOIN_TARGET, NEW_PR = "join_target", "new_pr"
# Task states. BASELINE, MERGED, SKIPPED, CLOSED, and STOPPED are final; reopen-task takes STOPPED back to OPEN.
BASELINE, UNLABELED, OPEN, BUNDLED, IN_PR, MERGED, SKIPPED, CLOSED, STOPPED = (
    "baseline", "unlabeled", "open", "bundled", "in_pr", "merged", "skipped", "closed", "stopped")
LIVE_TASK_STATES = (UNLABELED, OPEN, BUNDLED, IN_PR)
# Bundle states. QUEUED, RUNNING, and PR_OPEN are open; the others are final.
QUEUED, RUNNING, PR_OPEN, PR_MERGED, PR_CLOSED, BUNDLE_STOPPED = (
    "queued", "running", "pr_open", "merged", "closed", "stopped")
OPEN_BUNDLE_STATES = (QUEUED, RUNNING, PR_OPEN)

DEFAULT_MAX_PARALLEL_WORKERS = 2
# How a task added to a ticket joins the ticket's bundle whose PR is open or whose worker runs, by the PR's state
# (a running bundle with no PR yet counts as draft): auto joins it, ask asks the owner on the ticket's item.
AUTO, ASK = "auto", "ask"
MERGE_STATES = ("draft", "review", "approved")
DEFAULT_MERGE = {"draft": AUTO, "review": ASK, "approved": ASK}
# A task a worker leaves out of its report this many times stops instead of opening again.
MAX_ATTEMPTS = 2

# What a label makes the bot do: fix reproduces twice and fixes, improve records before and after and
# changes, skip only records the ticket (no item, nothing written to Notion).
FIX, IMPROVE, SKIP = "fix", "improve", "skip"
ACTIONS = (FIX, IMPROVE, SKIP)
DEFAULT_LABELS = (
    ("bug", "意図どおりに動かない: エラー、誤った表示や結果、クラッシュ、フリーズ、以前は動いていたのに壊れた（デグレ）、"
            "性能が壊れている", FIX),
    ("improvement", "コードを変更して既存の動作をよくする。速く・軽くすることも含む", IMPROVE),
    ("feature", "まだない機能を新しく追加する", SKIP),
    ("verification", "コードを変えることが目的でないもの: 検証、計測、調査、手作業や運用の作業、設定や構成の変更、"
                     "データの修正、調整・連絡", SKIP),
)
JEV_URL = "https://api.typesafe.ai/v1/systemone"
JEV_MODEL = "jev-1.14.0"
JEV_KEY_FILE = "~/.config/typesafe/api-key"
JEV_TIMEOUT_SECONDS = 15


# ---------------------------------------------------------------- config

class ConfigError(Exception):
    pass


@dataclasses.dataclass(frozen=True)
class Label:
    name: str
    description: str  # what Jev and the agent read to pick this label
    action: str       # one of ACTIONS


@dataclasses.dataclass(frozen=True)
class Jev:
    enabled: bool
    api_key_file: str  # expanded path; the key itself is read only when a request is sent
    url: str
    model: str
    timeout: float


@dataclasses.dataclass(frozen=True)
class Config:
    codex_home: str
    link_name: str
    workspace_name: str
    data_source_id: str
    title_property: str
    status_property: str
    assignee_property: str
    assignee_user_id: str
    exclude_statuses: tuple
    include: dict  # property name -> tuple of values; a ticket must have one of them ("" = empty)
    exclude: dict  # property name -> tuple of values; a ticket with one of them is skipped
    url_properties: tuple  # properties whose values are read for GitHub issue URLs, besides the body
    repository: str
    state_dir: str
    max_parallel_workers: int
    labels: tuple  # Label, in the configured order
    jev: Jev
    adapter: str
    merge: dict  # PR state (MERGE_STATES) -> AUTO or ASK
    worker_models: dict[str, ModelSpec]

    def label(self, name):
        return next((lab for lab in self.labels if lab.name == name), None)


_KNOWN = {
    "": {"codex", "notion", "repository", "state_dir", "max_parallel_workers", "labels", "jev", "adapter", "merge",
         "worker_models"},
    "codex": {"home", "link_name", "workspace_name"},
    "notion": {"data_source_id", "title_property", "status_property", "assignee_property",
               "assignee_user_id", "exclude_statuses", "include", "exclude", "url_properties"},
    "jev": {"enabled", "api_key_file", "url", "model", "timeout_seconds"},
    "merge": set(MERGE_STATES),
}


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


def config_path(home):
    return os.path.join(home, CONFIG_REL)


def parse_config(data, home):
    """Builds a Config from parsed YAML, or raises ConfigError naming every problem."""
    problems = []

    def section(name):
        value = data.get(name)
        if value is None:
            return {}
        if not isinstance(value, dict):
            problems.append(f"{name}: must be a mapping")
            return {}
        return value

    sections = {"": data, "codex": section("codex"), "notion": section("notion"), "jev": section("jev"),
                "merge": section("merge")}
    for name, keys in _KNOWN.items():
        for key in sections[name]:
            if key not in keys:
                problems.append(f"{name + '.' if name else ''}{key}: unknown key")

    def text(name, key, required=True, default=""):
        value = sections[name].get(key)
        dotted = f"{name + '.' if name else ''}{key}"
        if value is None or value == "":
            if required:
                problems.append(f"{dotted}: missing")
            return default
        if not isinstance(value, str):
            problems.append(f"{dotted}: must be a string")
            return default
        return value

    def uuid(name, key):
        value = text(name, key)
        if value and not re.fullmatch(r"[0-9a-f]{32}", value.replace("-", "").lower()):
            problems.append(f"{name}.{key}: not a UUID: {value}")
        return value.lower()

    excluded = sections["notion"].get("exclude_statuses") or []
    if not isinstance(excluded, list):
        problems.append("notion.exclude_statuses: must be a list")
        excluded = []
    url_props = sections["notion"].get("url_properties") or []
    if not isinstance(url_props, list):
        problems.append("notion.url_properties: must be a list of property names")
        url_props = []

    def property_values(key):
        raw = sections["notion"].get(key) or {}
        if not isinstance(raw, dict):
            problems.append(f"notion.{key}: must be a mapping of property name to a list of values")
            return {}
        out = {}
        for name, values in raw.items():
            if not isinstance(values, list) or not values:
                problems.append(f"notion.{key}.{name}: must be a non-empty list of values")
                continue
            out[name] = tuple("" if v is None else str(v) for v in values)
        return out

    max_workers = text("", "max_parallel_workers", required=False, default=str(DEFAULT_MAX_PARALLEL_WORKERS))
    if not max_workers.isdigit() or int(max_workers) < 1:
        problems.append(f"max_parallel_workers: must be a whole number of 1 or more, not {max_workers}")
        max_workers = str(DEFAULT_MAX_PARALLEL_WORKERS)

    labels = []
    raw_labels = data.get("labels")
    if raw_labels is None:
        labels = [Label(*entry) for entry in DEFAULT_LABELS]
    elif not isinstance(raw_labels, dict) or not raw_labels:
        problems.append("labels: must be a mapping of label name to its description and action")
    else:
        for name, entry in raw_labels.items():
            if not isinstance(entry, dict):
                problems.append(f"labels.{name}: must be a mapping with description and action")
                continue
            for key in entry:
                if key not in ("description", "action"):
                    problems.append(f"labels.{name}.{key}: unknown key")
            description, action = entry.get("description"), entry.get("action")
            if not isinstance(description, str) or not description.strip():
                problems.append(f"labels.{name}.description: missing")
            if action not in ACTIONS:
                problems.append(f"labels.{name}.action: {action} is not one of {', '.join(ACTIONS)}")
            labels.append(Label(name, description or "", action))

    enabled = text("jev", "enabled", required=False, default="false").lower()
    if enabled not in ("true", "false"):
        problems.append(f"jev.enabled: must be true or false, not {enabled}")
    timeout = text("jev", "timeout_seconds", required=False, default=str(JEV_TIMEOUT_SECONDS))
    if not timeout.isdigit() or int(timeout) < 1:
        problems.append(f"jev.timeout_seconds: must be a whole number of 1 or more, not {timeout}")
        timeout = str(JEV_TIMEOUT_SECONDS)
    jev_url = text("jev", "url", required=False, default=JEV_URL)
    u = urllib.parse.urlparse(jev_url)
    if not (u.scheme == "https" or (u.scheme == "http" and u.hostname in ("127.0.0.1", "localhost"))):
        problems.append(f"jev.url: must be https (the API key goes with it), not {jev_url}")
    jev = Jev(enabled=enabled == "true",
              api_key_file=os.path.expanduser(text("jev", "api_key_file", required=False, default=JEV_KEY_FILE)),
              url=jev_url,
              model=text("jev", "model", required=False, default=JEV_MODEL),
              timeout=float(timeout))

    merge = {}
    for state in MERGE_STATES:
        value = text("merge", state, required=False, default=DEFAULT_MERGE[state])
        if value not in (AUTO, ASK):
            problems.append(f"merge.{state}: must be {AUTO} or {ASK}, not {value}")
        merge[state] = value

    cfg = Config(
        codex_home=text("codex", "home", required=False),
        link_name=text("codex", "link_name"),
        workspace_name=text("codex", "workspace_name", required=False),
        data_source_id=uuid("notion", "data_source_id"),
        title_property=text("notion", "title_property"),
        status_property=text("notion", "status_property"),
        assignee_property=text("notion", "assignee_property"),
        assignee_user_id=uuid("notion", "assignee_user_id"),
        exclude_statuses=tuple(str(s) for s in excluded),
        include=property_values("include"),
        exclude=property_values("exclude"),
        url_properties=tuple(str(p) for p in url_props),
        repository=text("", "repository"),
        state_dir=os.path.join(home, text("", "state_dir", required=False, default=DEFAULT_STATE_DIR)),
        max_parallel_workers=int(max_workers),
        labels=tuple(labels),
        jev=jev,
        adapter=text("", "adapter", required=False),
        merge=merge,
        worker_models=parse_worker_models(data.get("worker_models"), problems),
    )
    if problems:
        raise ConfigError("; ".join(problems))
    return cfg


def load_config(home):
    path = config_path(home)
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


def resolve_worker_launch(cfg, bot_home, agent=None):
    """Returns worker_model and worker_start_args for the bot, or {} when no agent is set and bot.json is absent."""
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
        )
    except WorkerModelError as e:
        raise ConfigError(str(e)) from None
    return {
        "worker_model": resolved.to_dict(),
        "worker_start_args": format_worker_start_args(resolved),
    }


def resolve_state_dir(home):
    """The configured state dir, or the default one when the config cannot be read."""
    try:
        return load_config(home).state_dir
    except ConfigError:
        return os.path.join(home, DEFAULT_STATE_DIR)


# ---------------------------------------------------------------- tickets

@dataclasses.dataclass(frozen=True)
class Ticket:
    id: str
    url: str
    title: str
    status: str
    assignees: tuple
    properties: dict = dataclasses.field(default_factory=dict)  # the include/exclude properties only
    edited_at: str = ""  # the last_edited_time column, normalized by edit_time; "" when unread
    urls: tuple = ()     # the values of the url_properties

    def to_dict(self):
        return {"id": self.id, "url": self.url, "title": self.title, "status": self.status,
                "assignees": list(self.assignees), "properties": self.properties,
                "edited_at": self.edited_at, "urls": list(self.urls)}

    @classmethod
    def from_dict(cls, d):
        return cls(id=normalize_id(d["id"]), url=d.get("url", ""), title=d.get("title", ""),
                   status=d.get("status", ""),
                   assignees=tuple(sorted(normalize_user(a) for a in d.get("assignees", []))),
                   properties={k: property_values(v) for k, v in (d.get("properties") or {}).items()},
                   edited_at=edit_time(d.get("edited_at")),
                   urls=tuple(u for v in (d.get("urls") or []) for u in property_values(v)))


def edit_time(value):
    """A Notion edit time as UTC ISO 8601 with milliseconds, so that two readings of one edit compare equal
    whichever tool gave them; "" when empty or unreadable."""
    text = str(value or "").strip()
    if not text:
        return ""
    try:
        t = datetime.datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return ""
    if t.tzinfo is None:
        t = t.replace(tzinfo=datetime.timezone.utc)
    t = t.astimezone(datetime.timezone.utc)
    return t.strftime("%Y-%m-%dT%H:%M:%S.") + f"{t.microsecond // 1000:03d}Z"


ISSUE_URL = re.compile(r"https?://github\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)/issues/(\d+)")


def issue_keys(texts, repository):
    """{OWNER/REPO#N: URL} of the issues of `repository` named in the texts; keys are lowercased."""
    want = repository.lower()
    out = {}
    for text in texts:
        for m in ISSUE_URL.finditer(text or ""):
            repo = f"{m.group(1)}/{m.group(2)}".lower()
            if repo == want:
                out.setdefault(f"{repo}#{m.group(3)}", f"https://github.com/{m.group(1)}/{m.group(2)}/issues/{m.group(3)}")
    return out


def own_sections_removed(body, headings):
    """The body without the sections aerosmith appended: each `## <heading>` line it wrote and what follows,
    up to the next heading of level 1 or 2."""
    own = {" ".join(h.split()) for h in headings}
    out, skipping = [], False
    for line in (body or "").splitlines():
        m = re.match(r"^(#{1,2})\s+(.*)$", line.strip())
        if m:
            skipping = len(m.group(1)) == 2 and " ".join(m.group(2).split()) in own
        if not skipping:
            out.append(line)
    return "\n".join(out)


def fingerprint(body, headings, urls):
    """What a change to a ticket is judged by: its body without aerosmith's own sections, and its URL properties.
    A status or assignee edit leaves it as it was."""
    text = "\n".join(line.rstrip() for line in own_sections_removed(body, headings).strip().splitlines())
    return hashlib.sha256((text + "\n--\n" + "\n".join(sorted(urls))).encode("utf-8")).hexdigest()


def filter_properties(cfg):
    """The property names the include/exclude filters read."""
    return sorted(set(cfg.include) | set(cfg.exclude))


def is_wanted(cfg, ticket):
    """Assigned to the owner, not in an excluded status, and passing include/exclude."""
    if cfg.assignee_user_id.replace("-", "") not in {a.replace("-", "") for a in ticket.assignees}:
        return False
    if ticket.status in cfg.exclude_statuses:
        return False

    def hit(name, listed):
        values = ticket.properties.get(name, [])
        return any(v in listed for v in values) or (not values and "" in listed)

    return (all(hit(name, listed) for name, listed in cfg.include.items())
            and not any(hit(name, listed) for name, listed in cfg.exclude.items()))


# ---------------------------------------------------------------- state files

class State:
    def __init__(self, state_dir):
        self.dir = state_dir
        self.ledger = os.path.join(state_dir, "state.json")  # tickets, tasks, and bundles; the baseline makes it
        self.pending = os.path.join(state_dir, "pending.json")
        self.processing = os.path.join(state_dir, "processing.json")
        self.stop = os.path.join(state_dir, "stop.json")


def empty_ledger():
    """tickets, tasks, and bundles; targets: the goal PRs as gh last read them, by number; questions: the owner's
    merge question per goal; refs: whether a number of the repository is a PR, as gh answered."""
    return {"tickets": {}, "tasks": {}, "bundles": {}, "targets": {}, "questions": {}, "refs": {}}


def read_ledger(state):
    """state.json, or None before the baseline."""
    data = read_json(state.ledger)
    return None if data is None else dict(empty_ledger(), **data)


def bundles(ledger, states, ticket=None, goal=None):
    """[(id, bundle)] in one of `states` (holding a task of `ticket`, of `goal`, when given), oldest queued first."""
    found = [(bid, b) for bid, b in ledger["bundles"].items()
             if b["state"] in states and (ticket is None or ticket in b["tickets"])
             and (goal is None or b["goal"] == goal)]
    return sorted(found, key=lambda kv: kv[1]["seq"])


def pr_goal(number):
    return f"pr#{int(number)}"


def goal_pr(goal):
    """The PR number of a pr#N goal, or None for a ticket goal."""
    m = re.fullmatch(r"pr#(\d+)", goal or "")
    return int(m.group(1)) if m else None


def pr_number(url):
    m = re.search(r"/pull/(\d+)", url or "")
    return int(m.group(1)) if m else None


def lead_ticket(bundle):
    """The ticket whose item a bundle's worker reports to: the first ticket a task of the bundle came from."""
    return bundle["tickets"][0]


def body_task_id(ticket_id):
    return f"{ticket_id}#body"


def add_task(ledger, task_id, ticket_id, kind, ref, title, state, now):
    goal = ({"key": ticket_id, "source": TICKET_SOURCE, "evidence": "the ticket's body", "at": now}
            if kind == BODY else None)
    ledger["tasks"][task_id] = {"ticket": ticket_id, "kind": kind, "ref": ref, "title": title, "label": None,
                                "action": None, "state": state, "bundle": None, "added_at": now, "reason": None,
                                "goal": goal, "before": [], "candidates": [], "goal_question": None,
                                "retarget": None}


def new_bundle(ledger, goal, task_ids, now, mode=NEW_PR, base=None, pr=None):
    """Puts the tasks in a new queued bundle <goal>-b<n>; returns its id. A join_target bundle starts with the
    goal PR as its PR; a new_pr bundle's worker opens one on `base` (None: the repository's default branch)."""
    n = 1 + sum(1 for b in ledger["bundles"].values() if b["goal"] == goal)
    seq = 1 + max((b["seq"] for b in ledger["bundles"].values()), default=0)
    bid = f"{goal}-b{n}"
    ledger["bundles"][bid] = {"goal": goal, "tickets": [], "tasks": [], "mode": mode, "base": base, "before": [],
                              "state": QUEUED, "seq": seq, "run": 1, "dispatch": None, "pr": pr,
                              "appended_runs": [], "queued_at": now}
    join_bundle(ledger, bid, task_ids)
    return bid


def join_bundle(ledger, bid, task_ids):
    b = ledger["bundles"][bid]
    for tid in task_ids:
        task = ledger["tasks"][tid]
        task.update(state=BUNDLED, bundle=bid, attempts=task.get("attempts", 0) + 1)
        if tid not in b["tasks"]:
            b["tasks"].append(tid)
        if task["ticket"] not in b["tickets"]:
            b["tickets"].append(task["ticket"])
        b["before"] = sorted(set(b["before"]) | set(task.get("before") or []))


# Where `state.py route` sends a goal's open tasks. AWAITING_TARGET holds a ticket's open tasks with no goal yet;
# TARGET_CLOSED holds a goal's tasks whose goal PR closed without merging, until the owner names another goal.
NEW, QUEUE, WORKER, REOPEN, ASK_OWNER, ASKED, WAIT, AWAITING_TARGET, TARGET_CLOSED = (
    "new", "queue", "worker", "reopen", "ask", "asked", "wait", "awaiting_target", "target_closed")
QUIET_ROUTES = (WAIT, ASKED, AWAITING_TARGET, TARGET_CLOSED)  # routes that need nothing done this run
MERGE, SEPARATE = "merge", "new"  # the owner's answers to an ask
OPEN_PR_STATES = MERGE_STATES


def merge_question(ledger, goal):
    """The goal's question to the owner while the PR it is about can still take tasks; else None. A question
    about a bundle's PR holds while that bundle runs or its PR is open; one about the goal PR before any bundle
    holds while the goal PR is open."""
    q = ledger["questions"].get(goal)
    if not q:
        return None
    if q.get("bundle"):
        return q if ledger["bundles"].get(q["bundle"], {}).get("state") in (RUNNING, PR_OPEN) else None
    target = ledger["targets"].get(str(goal_pr(goal)), {})
    return q if target.get("state") in OPEN_PR_STATES else None


def goal_base(ledger, goal):
    """The base of a new PR for the goal: the branch a merged goal PR landed on, the head of an open one, or None
    (the repository's default branch) for a ticket goal."""
    target = ledger["targets"].get(str(goal_pr(goal)))
    if target is None:
        return None
    return target.get("landing") if target["state"] == "merged" else target.get("head")


def open_tasks(ledger, goal):
    """The goal's open tasks whose ticket is still one to work on."""
    return sorted(t for t, task in ledger["tasks"].items()
                  if task["state"] == OPEN and (task.get("goal") or {}).get("key") == goal
                  and ledger["tickets"].get(task["ticket"], {}).get("active"))


def route_plan(cfg, ledger, goal):
    """{"to", "goal", "tasks", "bundle"?, "pr"?, "pr_state"?, "own"?, "mode"?, "base"?} for the goal's open tasks.

    - A queued bundle of the goal: join it.
    - No open bundle: a new one. For a pr#N goal, a merged goal PR gives a new PR on the branch it landed on; an
      open one is joined like an open PR (below), as a join_target bundle; a closed one holds the tasks.
    - A bundle whose worker runs or whose PR is open: join it (worker: hand the tasks to the running worker;
      reopen: queue the bundle again on the same PR) when cfg.merge says auto for its PR's state and the PR is
      the owner's, or when the owner answered merge; ask the owner once otherwise. The answer new makes a new
      bundle beside it."""
    tasks = open_tasks(ledger, goal)
    plan = {"goal": goal, "tasks": tasks}
    if not tasks:
        return dict(plan, to=WAIT)
    open_bundles = bundles(ledger, OPEN_BUNDLE_STATES, goal=goal)
    queued = [bid for bid, b in open_bundles if b["state"] == QUEUED]
    if queued:
        return dict(plan, to=QUEUE, bundle=queued[0])
    number = goal_pr(goal)
    target = ledger["targets"].get(str(number)) if number else None
    q = merge_question(ledger, goal)
    if open_bundles:
        bid, b = open_bundles[-1]
        pr_state = (b.get("pr") or {}).get("state") or "draft"
        own = b["mode"] == NEW_PR or bool((target or {}).get("own"))
        plan.update(bundle=bid, pr=(b.get("pr") or {}).get("url"), pr_state=pr_state, own=own)
        join = WORKER if b["state"] == RUNNING else REOPEN
        answer = q.get("answer") if q and q.get("bundle") == bid else None
        asked = bool(q and q.get("bundle") == bid)
    elif number is None:
        return dict(plan, to=NEW, mode=NEW_PR, base=None)
    elif target is None:
        return dict(plan, to=WAIT)
    elif target["state"] == "closed":
        return dict(plan, to=TARGET_CLOSED, pr=target["url"])
    elif target["state"] == "merged":
        return dict(plan, to=NEW, mode=NEW_PR, base=target.get("landing"))
    else:
        plan.update(pr=target["url"], pr_state=target["state"], own=bool(target.get("own")))
        join = NEW
        answer = q.get("answer") if q and not q.get("bundle") else None
        asked = bool(q and not q.get("bundle"))
    if answer == SEPARATE:
        return dict(plan, to=NEW, mode=NEW_PR, base=goal_base(ledger, goal), bundle=None)
    if answer == MERGE or (plan["own"] and cfg.merge.get(plan["pr_state"], ASK) == AUTO):
        if join == NEW:
            return dict(plan, to=NEW, mode=JOIN_TARGET, base=target.get("base"))
        return dict(plan, to=join)
    return dict(plan, to=ASKED if asked else ASK_OWNER)


def awaiting_target(ledger):
    """[{"to": awaiting_target, "ticket", "tasks"}] of the active tickets' open tasks with no goal yet."""
    out = {}
    for tid, task in sorted(ledger["tasks"].items()):
        if (task["state"] == OPEN and not task.get("goal")
                and ledger["tickets"].get(task["ticket"], {}).get("active")):
            out.setdefault(task["ticket"], []).append(tid)
    return [{"to": AWAITING_TARGET, "ticket": t, "tasks": tasks} for t, tasks in sorted(out.items())]


def route_plans(cfg, ledger):
    """The plan of every goal with open tasks, then the tickets whose open tasks wait for a goal."""
    goals = sorted({task["goal"]["key"] for task in ledger["tasks"].values()
                    if task["state"] == OPEN and task.get("goal")})
    plans = [route_plan(cfg, ledger, g) for g in goals]
    return [p for p in plans if p["tasks"]] + awaiting_target(ledger)


def pr_state(view):
    """merged, closed, draft, approved, or review, from `gh pr view --json state,isDraft,reviewDecision`."""
    if view.get("state") == "MERGED":
        return "merged"
    if view.get("state") == "CLOSED":
        return "closed"
    if view.get("isDraft"):
        return "draft"
    return "approved" if view.get("reviewDecision") == "APPROVED" else "review"


class GhError(Exception):
    pass


def gh_json(args):
    """Runs `gh <args>` (which must ask for --json) and returns its JSON, or raises GhError."""
    try:
        p = subprocess.run(["gh"] + list(args), capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise GhError(f"cannot run gh: {e}") from None
    if p.returncode != 0:
        detail = (p.stderr or p.stdout or "").strip().splitlines()
        raise GhError(f"gh {' '.join(args[:2])} exited {p.returncode}: {detail[-1] if detail else 'no output'}")
    try:
        return json.loads(p.stdout)
    except ValueError:
        raise GhError(f"gh {' '.join(args[:2])} printed no JSON") from None


def gh_lines(args):
    """Runs `gh <args>` (which prints one value per line, as with --jq) and returns the lines, or raises GhError."""
    try:
        p = subprocess.run(["gh"] + list(args), capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise GhError(f"cannot run gh: {e}") from None
    if p.returncode != 0:
        detail = (p.stderr or p.stdout or "").strip().splitlines()
        raise GhError(f"gh {' '.join(args[:2])} exited {p.returncode}: {detail[-1] if detail else 'no output'}")
    return [line.strip() for line in p.stdout.splitlines() if line.strip()]


def pr_url(repository, number):
    return f"https://github.com/{repository}/pull/{int(number)}"


def landing_branch(repository, base):
    """The branch a PR merged into `base` lives on now: `base` while it exists; once it is gone, the base of the
    merged PR whose head it was, followed down the stack; the repository's default branch when that ends."""
    branch = base
    for _ in range(20):
        refs = gh_json(["api", f"repos/{repository}/git/matching-refs/heads/{branch}"])
        if any(r.get("ref") == f"refs/heads/{branch}" for r in refs or []):
            return branch
        merged = gh_json(["pr", "list", "--repo", repository, "--state", "merged", "--head", branch,
                          "--json", "baseRefName", "--limit", "1"])
        if not merged:
            break
        branch = merged[0]["baseRefName"]
    return gh_json(["repo", "view", repository, "--json", "defaultBranchRef"])["defaultBranchRef"]["name"]


def read_target(repository, number, me):
    """The goal PR as gh reads it now: {url, state, author, own, base, head, landing}. `own` is whether `me` (the
    gh user, the owner) wrote it; `landing` is set once it merged."""
    url = pr_url(repository, number)
    view = gh_json(["pr", "view", url, "--json",
                    "state,isDraft,reviewDecision,author,baseRefName,headRefName"])
    author = (view.get("author") or {}).get("login", "")
    state = pr_state(view)
    return {"url": url, "state": state, "author": author, "own": author.lower() == (me or "").lower(),
            "base": view.get("baseRefName"), "head": view.get("headRefName"),
            "landing": landing_branch(repository, view.get("baseRefName")) if state == "merged" else None,
            "checked_at": now_iso()}


def gh_user():
    return gh_json(["api", "user"]).get("login", "")


def text_refs(texts, repository):
    """The numbers of the repository's issues and PRs the texts name: #N, OWNER/REPO#N, and their URLs."""
    owner_repo = re.escape(repository)
    patterns = (rf"https?://github\.com/{owner_repo}/(?:pull|issues)/(\d+)",
                rf"(?<![\w/]){owner_repo}#(\d+)", r"(?<![\w/#&])#(\d+)\b")
    out = set()
    for text in texts:
        for pat in patterns:
            out.update(int(n) for n in re.findall(pat, text or "", flags=re.IGNORECASE))
    return out


def is_pr(ledger, repository, number):
    """Whether the repository's number N is a PR (else an issue, or nothing: a deleted issue, or `#333333` that
    was a color); gh's answer is kept in the ledger's refs."""
    key = str(number)
    if key not in ledger["refs"]:
        try:
            ledger["refs"][key] = "pull_request" in gh_json(["api", f"repos/{repository}/issues/{number}"])
        except GhError as e:
            if "HTTP 404" not in str(e) and "HTTP 410" not in str(e):
                raise
            ledger["refs"][key] = False
    return ledger["refs"][key]


def issue_candidates(ledger, repository, number, view):
    """The PRs that may have caused issue N: those its body and comments name, and those that mention it (the
    timeline's cross-references); not those that close it (closing references and the Development links) and
    not aerosmith's own bundles' PRs. `view` is `gh issue view --json body,comments,closedByPullRequestsReferences`."""
    texts = [view.get("body") or ""] + [c.get("body") or "" for c in view.get("comments") or []]
    named = text_refs(texts, repository)
    mentioned = set()
    for line in gh_lines(["api", f"repos/{repository}/issues/{number}/timeline", "--paginate", "--jq",
                          '.[] | select(.event == "cross-referenced") | .source.issue '
                          '| select(.pull_request != null) | "\\(.repository.full_name)#\\(.number)"']):
        repo, _, n = line.rpartition("#")
        if repo.lower() == repository.lower() and n.isdigit():
            mentioned.add(int(n))
            ledger["refs"][n] = True
    closing = {int(r["number"]) for r in view.get("closedByPullRequestsReferences") or [] if r.get("number")}
    own = {pr_number((b.get("pr") or {}).get("url")) for b in ledger["bundles"].values() if b["mode"] == NEW_PR}
    found = (named | mentioned) - closing - own - {number}
    return sorted(n for n in found if is_pr(ledger, repository, n))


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


def now_iso():
    return datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0).isoformat()


# ---------------------------------------------------------------- adapter

class AdapterError(Exception):
    def __init__(self, kind, message):
        super().__init__(message)
        self.kind = kind
        self.message = message


def adapter_command(home, cfg):
    if not cfg.adapter:
        return [sys.executable, BUNDLED_ADAPTER]
    return [os.path.join(home, os.path.expanduser(cfg.adapter))]


def run_adapter(home, cfg, op, payload=None):
    """Runs `<adapter> --home DIR <op>` with JSON on stdin; returns its JSON or raises AdapterError."""
    cmd = adapter_command(home, cfg) + ["--home", home, op]
    try:
        p = subprocess.run(cmd, input=json.dumps(payload or {}), capture_output=True, text=True, timeout=600)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise AdapterError("adapter", f"cannot run {cmd[0]}: {e}") from None
    try:
        out = json.loads(p.stdout or "null")
    except ValueError:
        out = None
    if p.returncode == 0 and isinstance(out, dict) and "error" not in out:
        return out
    err = out.get("error") if isinstance(out, dict) else None
    if isinstance(err, dict):
        raise AdapterError(err.get("kind", "adapter"), err.get("message", ""))
    detail = (p.stderr or p.stdout or "").strip().splitlines()
    raise AdapterError("adapter", f"{op} exited {p.returncode}: {detail[-1] if detail else 'no output'}")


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
