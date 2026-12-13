"""Shared parts of caporegime-notion-ticket: config, tickets, state files, and the adapter runner.

Python standard library only. Every script takes --home DIR (the bot home, default: the current
directory) and reads <home>/config/caporegime-notion-ticket.yaml.
"""
import dataclasses
import datetime
import json
import os
import re
import subprocess
import sys
import urllib.parse

SCRIPTS_DIR = os.path.dirname(os.path.realpath(__file__))
LIB_DIR = os.path.normpath(os.path.join(SCRIPTS_DIR, "..", "..", "..", "lib"))
CONFIG_REL = os.path.join("config", "caporegime-notion-ticket.yaml")
DEFAULT_STATE_DIR = os.path.join("state", "caporegime-notion-ticket")
BUNDLED_ADAPTER = os.path.join(SCRIPTS_DIR, "notion_codex_adapter.py")

IN_PROGRESS, DONE, STOPPED, SKIPPED = "in_progress", "done", "stopped", "skipped"
OUTCOMES = (IN_PROGRESS, DONE, STOPPED)  # what `state.py mark` sets; SKIPPED comes from a label whose action is skip
BASELINE = "baseline"  # a ticket that was already there when `precheck.py --baseline` ran; never picked

DEFAULT_MAX_PARALLEL_WORKERS = 2
QUEUED, RUNNING = "queued", "running"  # record["worker"]["state"] of a ticket labeled fix or improve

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


# ---------------------------------------------------------------- YAML subset

class YamlError(Exception):
    pass


def _strip_comment(text, lineno):
    """Drops an unquoted `#` comment that starts the line or follows whitespace."""
    quote = None
    for i, c in enumerate(text):
        if quote:
            if c == quote:
                quote = None
        elif c in "\"'" and (i == 0 or text[i - 1] in " \t:-"):
            quote = c
        elif c == "#" and (i == 0 or text[i - 1] in " \t"):
            return text[:i].rstrip()
    if quote:
        raise YamlError(f"line {lineno}: unclosed quote")
    return text.rstrip()


def _scalar(text, lineno):
    if not text:
        return None
    if text[0] == '"':
        if len(text) < 2 or text[-1] != '"':
            raise YamlError(f"line {lineno}: text after a closing quote")
        try:
            return json.loads(text)
        except ValueError:
            raise YamlError(f"line {lineno}: bad double-quoted string") from None
    if text[0] == "'":
        if len(text) < 2 or text[-1] != "'":
            raise YamlError(f"line {lineno}: text after a closing quote")
        return text[1:-1].replace("''", "'")
    return text


def parse_yaml(text):
    """Parses nested mappings, `- scalar` lists, quoted and bare scalars (all strings), and comments."""
    lines = []
    for n, raw in enumerate(text.splitlines(), 1):
        body = _strip_comment(raw, n)
        if not body.strip():
            continue
        indent = len(body) - len(body.lstrip(" "))
        if body[indent] == "\t":
            raise YamlError(f"line {n}: indent with spaces, not tabs")
        lines.append((n, indent, body[indent:]))

    def is_item(content):
        return content == "-" or content.startswith("- ")

    def block(i, indent):
        n, _, content = lines[i]
        if is_item(content):
            items = []
            while i < len(lines) and lines[i][1] == indent and is_item(lines[i][2]):
                n, _, content = lines[i]
                value = content[1:].strip()
                if value.endswith(":") or re.match(r"^[^\"'][^:]*:\s", value):
                    raise YamlError(f"line {n}: list items must be scalars")
                items.append(_scalar(value, n))
                i += 1
            return items, i
        mapping = {}
        while i < len(lines) and lines[i][1] == indent:
            n, _, content = lines[i]
            if is_item(content):
                raise YamlError(f"line {n}: a list item where a key was expected")
            m = re.match(r"^([^\"'#:][^:]*):(?:\s+(.*))?$", content)
            if not m:
                raise YamlError(f"line {n}: expected 'key: value'")
            key, rest = m.group(1).strip(), (m.group(2) or "").strip()
            if key in mapping:
                raise YamlError(f"line {n}: duplicate key {key!r}")
            i += 1
            if rest:
                mapping[key] = _scalar(rest, n)
            elif i < len(lines) and lines[i][1] > indent:
                mapping[key], i = block(i, lines[i][1])
            else:
                mapping[key] = None
        if i < len(lines) and lines[i][1] > indent:
            raise YamlError(f"line {lines[i][0]}: unexpected indentation")
        return mapping, i

    if not lines:
        return {}
    if lines[0][1] != 0:
        raise YamlError(f"line {lines[0][0]}: unexpected indentation")
    value, i = block(0, 0)
    if i < len(lines):
        raise YamlError(f"line {lines[i][0]}: unexpected indentation")
    if not isinstance(value, dict):
        raise YamlError("the top level must be a mapping")
    return value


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
    repository: str
    state_dir: str
    max_parallel_workers: int
    labels: tuple  # Label, in the configured order
    jev: Jev
    adapter: str

    def label(self, name):
        return next((lab for lab in self.labels if lab.name == name), None)


_KNOWN = {
    "": {"codex", "notion", "repository", "state_dir", "max_parallel_workers", "labels", "jev", "adapter"},
    "codex": {"home", "link_name", "workspace_name"},
    "notion": {"data_source_id", "title_property", "status_property", "assignee_property",
               "assignee_user_id", "exclude_statuses", "include", "exclude"},
    "jev": {"enabled", "api_key_file", "url", "model", "timeout_seconds"},
}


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

    sections = {"": data, "codex": section("codex"), "notion": section("notion"), "jev": section("jev")}
    for name, keys in _KNOWN.items():
        for key in sections[name]:
            if key == "ask" and not name:
                problems.append("ask: no longer used; remove it (labels and their actions decide what happens)")
            elif key not in keys:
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
        repository=text("", "repository"),
        state_dir=os.path.join(home, text("", "state_dir", required=False, default=DEFAULT_STATE_DIR)),
        max_parallel_workers=int(max_workers),
        labels=tuple(labels),
        jev=jev,
        adapter=text("", "adapter", required=False),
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


def resolve_state_dir(home):
    """The configured state dir, or the default one when the config cannot be read."""
    try:
        return load_config(home).state_dir
    except ConfigError:
        return os.path.join(home, DEFAULT_STATE_DIR)


# ---------------------------------------------------------------- tickets

def normalize_id(value):
    """The 32-hex page id in a Notion URL or id, lowercased, or None."""
    runs = re.findall(r"[0-9a-f]{32}", str(value).replace("-", "").lower())
    return runs[-1] if runs else None


def normalize_user(value):
    return str(value).replace("user://", "").lower()


def property_values(value):
    """A Notion property value as a list of strings: a multi-value property comes as a list or as a
    JSON string of one; an empty property is []."""
    if isinstance(value, str) and value.strip().startswith("["):
        try:
            value = json.loads(value)
        except ValueError:
            pass
    if not isinstance(value, list):
        value = [value]
    return [str(v) for v in value if v not in (None, "")]


@dataclasses.dataclass(frozen=True)
class Ticket:
    id: str
    url: str
    title: str
    status: str
    assignees: tuple
    properties: dict = dataclasses.field(default_factory=dict)  # the include/exclude properties only

    def to_dict(self):
        return {"id": self.id, "url": self.url, "title": self.title, "status": self.status,
                "assignees": list(self.assignees), "properties": self.properties}

    @classmethod
    def from_dict(cls, d):
        return cls(id=normalize_id(d["id"]), url=d.get("url", ""), title=d.get("title", ""),
                   status=d.get("status", ""),
                   assignees=tuple(sorted(normalize_user(a) for a in d.get("assignees", []))),
                   properties={k: property_values(v) for k, v in (d.get("properties") or {}).items()})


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
        self.processed = os.path.join(state_dir, "processed.json")
        self.pending = os.path.join(state_dir, "pending.json")
        self.processing = os.path.join(state_dir, "processing.json")
        self.stop = os.path.join(state_dir, "stop.json")
        self.baseline = os.path.join(state_dir, "baseline.json")


def workers(processed, state):
    """[(id, record)] of in_progress tickets whose worker is in `state`, oldest queued first."""
    found = [(tid, r) for tid, r in processed.items()
             if r.get("outcome") == IN_PROGRESS and (r.get("worker") or {}).get("state") == state]
    return sorted(found, key=lambda kv: kv[1]["worker"]["seq"])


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


def usage_exit(message):
    print(message, file=sys.stderr)
    return 2
