"""Shared parts of hierophant-green: config, the thread registry, the post check, state files, and the adapter runner.

Python standard library only. Every script takes --home DIR (the bot home, default: the current directory),
reads <home>/config/automations/hierophant-green.yaml, and keeps its files in <home>/state/hierophant-green/:

    threads.json    the registrations. Only register.py writes it
    progress.json   per registration: when it was read, when it last changed, what was answered, the ts of
                    each reply it posted, so that its own replies never wake it, and why reading it stopped
    mirror/<id>.json  the thread's messages read so far; each read asks only for newer ones, PAGE at a time
    files/<id>/     the attachments of the messages that woke the agent, as slack.py files saved them for this run;
                    state.py done deletes the folder
    owners.json     the owner's Slack user id per Slack link, as its adapter's own_user told it
    pending.json    what the precheck woke the agent for; state.py done deletes it
    lock            held by whoever reads Slack into a mirror, so that two never overlap
"""
import dataclasses
import datetime
import fcntl
import json
import os
import re
import subprocess
import sys

SCRIPTS_DIR = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.normpath(os.path.join(SCRIPTS_DIR, "..", "..", "..", "lib")))
from yaml_subset import YamlError, parse_yaml  # noqa: E402

CONFIG_REL = os.path.join("config", "automations", "hierophant-green.yaml")
STATE_REL = os.path.join("state", "hierophant-green")
BUNDLED_ADAPTERS = {"codex": "slack_codex.py"}

DEFAULT_FOR = datetime.timedelta(hours=5)
MAX_FOR = datetime.timedelta(days=14)
DEFAULT_MAX_ACTIVE = 5
DEFAULT_QUIET_AFTER = datetime.timedelta(minutes=5)  # no new message seen for this long: the thread is quiet
DEFAULT_QUIET_EVERY = datetime.timedelta(minutes=5)  # a quiet thread is read this often; a busy one every run
PAGE = 15  # messages per read: the most Slack gives an app outside its Marketplace in one call
POSTED_KEPT = 20  # the ts of the latest replies posted, which never wake the agent
RATE_LIMITED = "rate_limited"  # the error kind an adapter gives when Slack refuses for its rate limit
PERMANENT = "permanent"  # the error kind of a failure that retrying does not fix
MAX_FAILURES = 5  # failed runs in a row, other than rate limits, after which a registration stops
FILE_TYPES = ("image/png", "image/jpeg", "image/gif", "image/webp", "application/pdf", "application/json", "text/")
MAX_FILE_BYTES = 10 * 1000 * 1000  # the most Codex's slack_read_file reads; a larger attachment is not saved
FILE_ID = re.compile(r"F[A-Z0-9]+")
TS_FIELD = re.compile(r"""["']ts["']\s*:\s*["'](\d{10}\.\d{6})["']""")
TS_TEXT = re.compile(r"\d+\.\d+")
USER_ID = re.compile(r"[UW][A-Z0-9]+")
RATE_LIMIT_TEXT = re.compile(r"rate.?limit|ratelimited|too many requests|\b429\b", re.I)  # how errors say so
PERMANENT_TEXT = re.compile(r"channel_not_found|not_in_channel|is_archived|thread_not_found|invalid_auth|not_authed|"
                            r"token_revoked|token_expired|account_inactive|missing_scope|no_permission|"
                            r"access_denied|team_access_not_granted|no Slack account named", re.I)

THREAD_LINK = re.compile(r"https://(?P<workspace>[A-Za-z0-9-]+)\.slack\.com/archives/(?P<channel>[A-Z0-9]+)/"
                         r"p(?P<sec>\d{10})(?P<frac>\d{6})(?P<query>\?\S*)?")
THREAD_TS_PARAM = re.compile(r"[?&]thread_ts=(\d{10}\.\d{6})")
DURATION = re.compile(r"(\d+)([mhd])")
WORKSPACE_HOST = re.compile(r"[a-z0-9-]+\.slack\.com")


class Problem(Exception):
    """A config, registry, or input problem, told to the person or the agent as is."""


# ---------------------------------------------------------------- time

def now():
    return datetime.datetime.now(datetime.timezone.utc)


def iso(t):
    return t.astimezone(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_iso(text):
    t = datetime.datetime.fromisoformat(text.replace("Z", "+00:00"))
    if t.tzinfo is None:
        raise ValueError(f"{text}: no time zone")
    return t


def parse_duration(text):
    m = DURATION.fullmatch(text.strip())
    if not m:
        raise Problem(f"{text}: a duration is a number and m, h, or d, such as 90m, 5h, or 3d")
    n, unit = int(m.group(1)), m.group(2)
    return datetime.timedelta(minutes=n) if unit == "m" else datetime.timedelta(hours=n) if unit == "h" \
        else datetime.timedelta(days=n)


def remaining(expires_at, at):
    left = int((parse_iso(expires_at) - at).total_seconds())
    if left <= 0:
        return "expired"
    days, rest = divmod(left, 86400)
    return f"{days}d{rest // 3600}h" if days else f"{rest // 3600}h{rest % 3600 // 60:02d}m"


# ---------------------------------------------------------------- config

@dataclasses.dataclass(frozen=True)
class Link:
    """How hierophant-green reads and posts in one workspace."""
    adapter: str    # "codex" or an executable's path
    link_name: str  # the codex adapter's Slack account in Codex; "" uses Codex's only one


@dataclasses.dataclass(frozen=True)
class Config:
    workspaces: dict         # workspace host, such as example.slack.com -> Link
    ignore_users: frozenset  # Slack user ids whose messages never wake the agent
    reply_to_owner: bool     # whether the owner's own messages wake the agent; a registration can override it
    codex_home: str
    max_active: int
    quiet_after: datetime.timedelta
    quiet_every: datetime.timedelta


def section(data, key, problems, prefix=""):
    value = data.get(key) or {}
    if not isinstance(value, dict):
        problems.append(f"{prefix}{key}: must be a mapping")
        return {}
    return value


def user_ids(data, key, problems):
    value = data.get(key) or []
    if not isinstance(value, list) or not all(isinstance(u, str) and u for u in value):
        problems.append(f"{key}: a list of Slack user ids")
        return frozenset()
    return frozenset(value)


def parse_yes_no(value, what):
    """True or False from a config or command value: true/false or yes/no."""
    text = str(value).strip().lower()
    if text in ("true", "yes"):
        return True
    if text in ("false", "no"):
        return False
    raise Problem(f"{what}: yes or no (true or false), not {value!r}")


def reply_to_owner(cfg, reg):
    """Whether the owner's own messages in this registration's thread wake the agent and may be answered."""
    return cfg.reply_to_owner if reg.get("reply_to_owner") is None else reg["reply_to_owner"]


def link(adapter, link_name, where):
    """A Link, or Problem when the adapter is missing."""
    if not adapter:
        raise Problem(f"{where}adapter: missing (codex or an executable's path)")
    return Link(adapter, link_name)


def parse_workspaces(data, problems):
    links = {}
    for host, entry in data.items():
        where = f"slack.workspaces.{host}"
        if not WORKSPACE_HOST.fullmatch(host):
            problems.append(f"{where}: not a workspace host, such as example.slack.com")
        if not isinstance(entry, dict):
            problems.append(f"{where}: must be a mapping of adapter and link_name")
            continue
        problems += [f"{where}.{k}: unknown key" for k in entry if k not in ("adapter", "link_name")]
        try:
            links[host] = link(entry.get("adapter") or "", entry.get("link_name") or "", f"{where}.")
        except Problem as e:
            problems.append(str(e))
    if not links and not problems:
        problems.append("slack.workspaces: missing; name the adapter of each workspace you register threads in")
    return links


def workspace_host(reg):
    return f"{reg['workspace'].lower()}.slack.com"


def slack_link(cfg, reg):
    """The Link a registration reads and posts with: its own --adapter and --link-name over config
    slack.workspaces for its workspace. Problem, telling what to add to the config, when neither names one."""
    host, own = workspace_host(reg), reg.get("slack") or {}
    base = cfg.workspaces.get(host)
    adapter = own.get("adapter") or (base.adapter if base else "")
    if not adapter:
        raise Problem(f"{host}: no Slack link for this workspace. Add it to config/automations/hierophant-green.yaml, such as "
                      f"slack: workspaces: {host}: adapter: codex, link_name: <the name of Codex's Slack account "
                      "for it>; or register with --adapter")
    if "link_name" in own:
        link_name = own["link_name"]
    else:
        link_name = base.link_name if base and base.adapter == adapter else ""
    return link(adapter, link_name, "")


def load_config(home):
    path = os.path.join(home, CONFIG_REL)
    try:
        with open(path, encoding="utf-8") as f:
            data = parse_yaml(f.read()) or {}
    except FileNotFoundError:
        raise Problem(f"{path}: missing; copy config.example.yaml there") from None
    except YamlError as e:
        raise Problem(f"{path}: {e}") from None
    if not isinstance(data, dict):
        raise Problem(f"{path}: not a mapping")
    known = ("slack", "max_active", "poll", "ignore_users", "reply_to_owner")
    problems = [f"{k}: unknown key" for k in data if k not in known]
    slack, poll = section(data, "slack", problems), section(data, "poll", problems)
    codex = section(slack, "codex", problems, "slack.")
    problems += [f"slack.{k}: unknown key" for k in slack if k not in ("codex", "workspaces")]
    problems += [f"slack.codex.{k}: unknown key" for k in codex if k not in ("home",)]
    workspaces = parse_workspaces(section(slack, "workspaces", problems, "slack."), problems)
    ignore = user_ids(data, "ignore_users", problems)
    try:
        to_owner = parse_yes_no(data.get("reply_to_owner") or "false", "reply_to_owner")
    except Problem as e:
        problems.append(str(e))
        to_owner = False
    try:
        max_active = int(data.get("max_active") or DEFAULT_MAX_ACTIVE)
    except ValueError:
        problems.append("max_active: a whole number")
        max_active = DEFAULT_MAX_ACTIVE
    problems += [f"poll.{k}: unknown key" for k in poll if k not in ("quiet_after", "quiet_every")]
    quiet = {}
    for key, default in (("quiet_after", DEFAULT_QUIET_AFTER), ("quiet_every", DEFAULT_QUIET_EVERY)):
        try:
            quiet[key] = parse_duration(poll[key]) if poll.get(key) else default
        except Problem as e:
            problems.append(f"poll.{key}: {e}")
    if problems:
        raise Problem(f"{path}: " + "; ".join(problems))
    return Config(workspaces, ignore, to_owner, codex.get("home") or "", max_active,
                  quiet.get("quiet_after", DEFAULT_QUIET_AFTER), quiet.get("quiet_every", DEFAULT_QUIET_EVERY))


# ---------------------------------------------------------------- files

def state_path(home, name):
    return os.path.join(home, STATE_REL, name)


def read_json(path, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return default
    except ValueError as e:
        raise Problem(f"{path}: not JSON ({e})") from None


def write_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = f"{path}.{os.getpid()}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
        f.write("\n")
    os.replace(tmp, path)


def remove(path):
    try:
        os.remove(path)
    except FileNotFoundError:
        pass


def lock(home, wait):
    """Holds state/hierophant-green/lock until the returned file is closed, or returns None when another process
    holds it and `wait` is false. The lock ends with its process, so a crash leaves none behind."""
    path = state_path(home, "lock")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    f = open(path, "w")
    try:
        fcntl.flock(f, fcntl.LOCK_EX if wait else fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        f.close()
        return None
    return f


# ---------------------------------------------------------------- registry

def parse_thread_link(url):
    """(workspace, channel, thread_ts) of a Slack message link. A link to a reply names its thread_ts."""
    m = THREAD_LINK.fullmatch(url.strip())
    if not m:
        raise Problem(f"{url}: not a Slack message link (https://<workspace>.slack.com/archives/<channel>/p<ts>)")
    ts = THREAD_TS_PARAM.search(m.group("query") or "")
    return m.group("workspace"), m.group("channel"), ts.group(1) if ts else f"{m.group('sec')}.{m.group('frac')}"


def thread_id(channel, thread_ts):
    return f"{channel}-{thread_ts}"


def load_threads(home):
    data = read_json(state_path(home, "threads.json"), {"threads": []})
    threads = data.get("threads") if isinstance(data, dict) else None
    if not isinstance(threads, list):
        raise Problem(f"{state_path(home, 'threads.json')}: no threads list")
    return threads


def is_active(reg, at):
    return parse_iso(reg["expires_at"]) > at


def find(threads, reg_id):
    return next((r for r in threads if r["id"] == reg_id), None)


def post_refusal(home, channel, thread_ts, at=None):
    """Why a post to (channel, thread_ts) is refused, or None when it is a reply in a registered thread whose
    deadline has not passed and whose reading has not stopped. Every adapter's post_reply calls this right before it sends; a bot's own connector
    guard can call it too."""
    if not channel or not thread_ts:
        return "hierophant-green posts only replies in a registered thread (channel and thread_ts)"
    try:
        threads = load_threads(home)
    except Problem as e:
        return f"cannot read the registrations: {e}"
    reg = find(threads, thread_id(str(channel), str(thread_ts)))
    if reg is None:
        return f"thread {channel} {thread_ts} is not registered with /emerald-splash"
    if not is_active(reg, at or now()):
        return f"thread {channel} {thread_ts}: the registration expired at {reg['expires_at']}"
    try:
        stopped = load_progress(home).get(reg["id"], {}).get("stopped")
    except Problem as e:
        return f"cannot read the progress: {e}"
    if stopped:
        return f"thread {channel} {thread_ts}: stopped at {stopped['at']}: {stopped['reason']}"
    return None


# ---------------------------------------------------------------- adapter

class AdapterError(Exception):
    def __init__(self, kind, message):
        super().__init__(f"{kind}: {message}")
        self.kind = kind
        self.message = message


def adapter_command(home, adapter):
    bundled = BUNDLED_ADAPTERS.get(adapter)
    if bundled:
        return [sys.executable, os.path.join(SCRIPTS_DIR, bundled)]
    return [adapter if os.path.isabs(adapter) else os.path.join(home, adapter)]


def run_adapter(home, cfg, reg, op, payload):
    """Runs the registration's adapter as `<adapter> --home DIR <op>`, with JSON on stdin and the Link's link_name
    in it; returns its JSON or raises AdapterError."""
    try:
        chosen = slack_link(cfg, reg)
    except Problem as e:
        raise AdapterError(PERMANENT, str(e)) from None
    payload = dict(thread_payload(reg), link_name=chosen.link_name, **payload)
    cmd = adapter_command(home, chosen.adapter) + ["--home", home, op]
    try:
        p = subprocess.run(cmd, input=json.dumps(payload, ensure_ascii=False), capture_output=True, text=True,
                           timeout=120)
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


def owner_key(cfg, reg):
    """The owners.json key of the Slack link a registration reads with; Problem as slack_link gives it."""
    chosen = slack_link(cfg, reg)
    return f"{workspace_host(reg)} {chosen.adapter} {chosen.link_name}"


def known_owner(home, cfg, reg):
    """The owner's Slack user id through this registration's Slack link, or None when not learned yet."""
    try:
        key = owner_key(cfg, reg)
    except Problem:
        return None
    return load_owners(home).get(key)


def load_owners(home):
    path = state_path(home, "owners.json")
    owners = read_json(path, {})
    if not isinstance(owners, dict):
        raise Problem(f"{path}: not a mapping of Slack links to user ids")
    return owners


def learn_owner(home, cfg, reg):
    """The owner's Slack user id through this registration's Slack link: from owners.json, or else from the
    adapter's own_user, kept in owners.json. Hold lock() first. AdapterError when the adapter cannot tell it."""
    owner = known_owner(home, cfg, reg)
    if owner:
        return owner
    try:
        out = run_adapter(home, cfg, reg, "own_user", {})
    except AdapterError as e:
        raise AdapterError(e.kind, f"cannot learn the owner's Slack user id: {e.message}") from None
    owner = out.get("user")
    if not isinstance(owner, str) or not USER_ID.fullmatch(owner):
        raise AdapterError(PERMANENT, f"cannot learn the owner's Slack user id: own_user answered {owner!r}")
    write_json(state_path(home, "owners.json"), dict(load_owners(home), **{owner_key(cfg, reg): owner}))
    return owner


def error_kind(message):
    """The kind of a failed Slack call, from its message: rate_limited, permanent, or slack."""
    if RATE_LIMIT_TEXT.search(message):
        return RATE_LIMITED
    return PERMANENT if PERMANENT_TEXT.search(message) else "slack"


def classify(error):
    """rate_limited, permanent, or slack for an AdapterError: its kind, or else what its message names, for an
    adapter of your own that does not tell the kinds apart."""
    return error.kind if error.kind in (RATE_LIMITED, PERMANENT) else error_kind(str(error))


def emit_error(kind, message):
    """What an adapter prints on failure: {"error": {"kind", "message"}} and exit 1."""
    print(json.dumps({"error": {"kind": kind, "message": message}}, ensure_ascii=False))
    return 1


def posted_ts(text, channel, thread_ts):
    """The ts of the reply a post answer names: its first "ts" field, or else the first link to a message in
    that channel other than the thread's parent. "" when it names neither: the posted text can hold other links,
    so no other ts in the answer is trusted."""
    field = TS_FIELD.search(text or "")
    if field and field.group(1) != thread_ts:
        return field.group(1)
    for a, b in re.findall(rf"/archives/{re.escape(channel)}/p(\d{{10}})(\d{{6}})", text or ""):
        if f"{a}.{b}" != thread_ts:
            return f"{a}.{b}"
    return ""


SIGNATURE = re.compile(r"\s*\n\s*Sent using @[^\n]*\s*$")  # the line Slack adds to a post an app makes


def same_text(a, b):
    """Whether two message texts are the same reply, after Slack's formatting and the "Sent using @..." line it
    adds at the end of a post made through an app: only letters and digits compared."""
    def plain(text):
        return re.sub(r"\W+", "", SIGNATURE.sub("", text or "")).lower()
    return bool(plain(a)) and plain(a) == plain(b)


def thread_payload(reg):
    return {k: reg[k] for k in ("workspace", "channel", "thread_ts", "url")}


def load_progress(home):
    path = state_path(home, "progress.json")
    progress = read_json(path, {})
    if not isinstance(progress, dict) or not all(isinstance(p, dict) for p in progress.values()):
        raise Problem(f"{path}: not a mapping of registrations")
    return progress


def update_progress(home, reg_id, **fields):
    """Sets fields of one registration's progress; a None value deletes the field. Hold lock() first."""
    path = state_path(home, "progress.json")
    progress = load_progress(home)
    progress[reg_id] = {k: v for k, v in dict(progress.get(reg_id, {}), **fields).items() if v is not None}
    write_json(path, progress)
    return progress[reg_id]


def read_fields(at, pages, added, done):
    """The progress fields a refresh() sets: when the thread was read, whether its mirror is complete, and
    when a new message was last seen. A successful read also ends a rate-limit backoff and the count of failures."""
    fields = dict(read_at=iso(at), complete=done, rate_limited=None, backoff_until=None, failures=None) if pages \
        else {}
    return dict(fields, changed_at=iso(at)) if added else fields


# ---------------------------------------------------------------- mirror

def mirror_path(home, reg_id):
    return state_path(home, os.path.join("mirror", f"{reg_id}.json"))


def mirrored(home, reg_id):
    return read_json(mirror_path(home, reg_id), {"messages": []})["messages"]


def refresh(home, cfg, reg, max_pages):
    """Reads the messages newer than the mirror's newest, a PAGE at a time, into the mirror. Hold lock() first.
    Returns (pages read, added, done, error): done is false while more pages remain, and error is the
    AdapterError that stopped it, or None."""
    messages = {m["ts"]: m for m in mirrored(home, reg["id"])}
    cursor = max(messages, key=float, default="")
    pages, added, error = 0, 0, None
    while pages < max_pages:
        try:
            out = run_adapter(home, cfg, reg, "read_thread", dict(cursor=cursor, limit=PAGE))
            page, next_cursor = checked_page(out, cursor)
        except AdapterError as e:
            error = e
            break
        pages += 1
        for m in page:
            if m["ts"] not in messages:
                messages[m["ts"]] = m
                added += 1
        write_json(mirror_path(home, reg["id"]), {"messages": sorted(messages.values(), key=lambda m: float(m["ts"]))})
        cursor = next_cursor
        if not cursor:
            return pages, added, True, None
    return pages, added, False, error


def checked_page(out, cursor):
    """The messages and next cursor of one read_thread answer, or AdapterError when it is malformed."""
    rows, next_cursor = out.get("messages"), out.get("next_cursor") or ""
    if not isinstance(rows, list):
        raise AdapterError("adapter", "read_thread: no list of messages")
    page = []
    for m in rows:
        if not isinstance(m, dict) or not isinstance(m.get("ts"), str) or not TS_TEXT.fullmatch(m["ts"]):
            raise AdapterError("adapter", f"read_thread: a message with no ts: {json.dumps(m)[:200]}")
        page.append({"ts": m["ts"], "user": str(m.get("user") or ""), "text": str(m.get("text") or "")})
    if next_cursor and (not TS_TEXT.fullmatch(str(next_cursor)) or float(next_cursor) <= float(cursor or 0)):
        raise AdapterError("adapter", f"read_thread: next_cursor {next_cursor!r} does not move past {cursor!r}")
    return page, next_cursor


# ---------------------------------------------------------------- attachments

def checked_file(f, ts):
    """One attachment a list_files message lists: {"id", "name", "mime_type", "size"}, size in bytes or None."""
    if not isinstance(f, dict) or not FILE_ID.fullmatch(str(f.get("id") or "")) or \
            not (f.get("size") is None or isinstance(f["size"], int)):
        raise AdapterError("adapter", f"list_files: message {ts} lists a malformed file: {json.dumps(f)[:200]}")
    return {"id": f["id"], "name": str(f.get("name") or f["id"]), "mime_type": str(f.get("mime_type") or ""),
            "size": f.get("size")}


def attachments(home, cfg, reg, messages):
    """{ts: [file]} for these messages, from the adapter's list_files, read from the mirrored message just before
    the first of them, PAGE at a time. AdapterError when a page fails."""
    wanted = {m["ts"] for m in messages}
    first, last = min(map(float, wanted)), max(map(float, wanted))
    cursor = max((m["ts"] for m in mirrored(home, reg["id"]) if float(m["ts"]) < first), key=float, default="")
    found = {}
    while True:
        out = run_adapter(home, cfg, reg, "list_files", dict(cursor=cursor, limit=PAGE))
        rows, next_cursor = out.get("messages"), out.get("next_cursor") or ""
        if not isinstance(rows, list) or not all(isinstance(m, dict) and m.get("ts") for m in rows):
            raise AdapterError("adapter", "list_files: no list of messages with a ts")
        for m in rows:
            if m["ts"] in wanted:
                found[m["ts"]] = [checked_file(f, m["ts"]) for f in m.get("files") or []]
        if not next_cursor or float(next_cursor) >= last or float(next_cursor) <= float(cursor or 0):
            return found
        cursor = next_cursor

def files_dir(home, reg_id=None):
    return state_path(home, "files" if reg_id is None else os.path.join("files", reg_id))


def file_skip(f):
    """Why an attachment is not saved for the agent, or None: a type it cannot read, or too large."""
    if not f["mime_type"].lower().startswith(FILE_TYPES):
        return f"type {f['mime_type'] or 'unknown'} is not an image, PDF, or text"
    if f["size"] is not None and f["size"] > MAX_FILE_BYTES:
        return f"larger than {MAX_FILE_BYTES // 1000 // 1000} MB"
    return None


# ---------------------------------------------------------------- CLI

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
