"""Installs an automation from orca/automations/<name>/, or a bot template from orca/bots/<name>/, into an Orca bot home.

    install.py automation <automation dir> <bot home> --bot <name>
        [--name <automation name>] [--set <input>=<value>]... [--update] [--dry-run]
    install.py bot <template dir> <bot home> --bot <name> [--set <input>=<value>]... [--update] [--dry-run]

It links the automation's skills and scripts into the bot home, copies its
example config when the bot has none, and registers its Automation on the bot,
disabled, from automation.json and prompt.md. Run it again and nothing changes:
an Automation with the same name on that bot is reused, never duplicated. A
reused Automation is left as it is, and each setting that differs from
automation.json is printed; --update edits those settings, except one that
needs an input you did not pass. It never enables or disables an Automation.
A bot template also seeds SOUL.md, MEMORY.md and memory/ where the home has
none, links its own skills, and installs each automation its bot.json names.
Python standard library only.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
from dataclasses import dataclass
from typing import Callable, Optional

PLACEHOLDER = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*)\}")
BUILTINS = ("home", "bot")
RUNS_IN = re.compile(r"^(new|chat|chat:\S+)$")
RESULTS_TO = re.compile(r"^(chat|thread|none|channel:\S+)$")
CRON = re.compile(r"^\S+(\s+\S+){4}$")
MAX_PRECHECK_SECONDS = 600


class InstallError(Exception):
    pass


@dataclass(frozen=True)
class Input:
    name: str
    description: str
    default: Optional[str]


@dataclass(frozen=True)
class Automation:
    """automation.json and prompt.md of one folder in orca/automations/."""
    folder: str
    name: str
    display_name: str
    schedule: Optional[str]
    on: tuple
    timezone: Optional[str]
    precheck: Optional[str]
    precheck_timeout: Optional[int]
    runs_in: str
    results_to: str
    prompt: str
    inputs: dict

    def templates(self):
        """Every field that may hold {placeholders}, by setting name."""
        fields = {"display_name": self.display_name, "schedule": self.schedule,
                  "timezone": self.timezone, "precheck": self.precheck}
        fields.update({f"on[{i}]": rule for i, rule in enumerate(self.on)})
        return {k: v for k, v in fields.items() if v is not None}


def _require(cond, path, message):
    if not cond:
        raise InstallError(f"{path}: {message}")


def _string(obj, key, path, required=True):
    value = obj.get(key)
    if value is None and not required:
        return None
    _require(isinstance(value, str) and value.strip(), path, f"`{key}` must be a non-empty string")
    return value


def _keys(obj, allowed, path, where):
    _require(isinstance(obj, dict), path, f"{where} must be an object")
    unknown = sorted(set(obj) - set(allowed))
    _require(not unknown, path, f"{where} has unknown keys {unknown}; it takes {list(allowed)}")


def load_automation(folder):
    """Reads and checks <folder>/automation.json and <folder>/prompt.md."""
    folder = os.path.abspath(folder)
    path = os.path.join(folder, "automation.json")
    try:
        with open(path, encoding="utf-8") as f:
            spec = json.load(f)
    except FileNotFoundError:
        raise InstallError(f"{path}: missing") from None
    except ValueError as e:
        raise InstallError(f"{path}: not JSON: {e}") from None
    _keys(spec, ("name", "displayName", "trigger", "timezone", "precheck", "runsIn", "resultsTo", "inputs"),
          path, "automation.json")

    name = _string(spec, "name", path)
    _require(name == os.path.basename(folder), path, f"`name` is {name!r}, not the folder's name")

    trigger = spec.get("trigger")
    _keys(trigger, ("schedule", "on"), path, "`trigger`")
    _require(("schedule" in trigger) != ("on" in trigger), path,
             "`trigger` takes exactly one of `schedule` (cron, preset or RRULE) or `on` (event rules)")
    schedule = _string(trigger, "schedule", path, required=False)
    on = trigger.get("on")
    if on is not None:
        _require(isinstance(on, list) and on and all(isinstance(r, str) and r.strip() for r in on), path,
                 "`trigger.on` must be a non-empty list of rules such as \"github.pr_opened in=example-org/example-app\"")

    precheck = spec.get("precheck")
    command = timeout = None
    if precheck is not None:
        _keys(precheck, ("command", "timeoutSeconds"), path, "`precheck`")
        command = _string(precheck, "command", path)
        timeout = precheck.get("timeoutSeconds")
        _require(timeout is None or (type(timeout) is int and 0 < timeout <= MAX_PRECHECK_SECONDS), path,
                 f"`precheck.timeoutSeconds` must be a positive integer of at most {MAX_PRECHECK_SECONDS}")

    runs_in = spec.get("runsIn", "new")
    _require(isinstance(runs_in, str) and RUNS_IN.match(runs_in), path, "`runsIn` must be new, chat or chat:<id>")
    results_to = spec.get("resultsTo", "chat")
    _require(isinstance(results_to, str) and RESULTS_TO.match(results_to), path,
             "`resultsTo` must be chat, thread, none or channel:<channel>")

    raw_inputs = spec.get("inputs", {})
    _require(isinstance(raw_inputs, dict), path, "`inputs` must be an object")
    inputs = {}
    for key, value in raw_inputs.items():
        _require(re.fullmatch(r"[a-z][a-z0-9_]*", key) and key not in BUILTINS, path,
                 f"input {key!r} must be lowercase snake_case and not {' or '.join(BUILTINS)}")
        _keys(value, ("description", "default"), path, f"input `{key}`")
        default = value.get("default")
        _require(default is None or (isinstance(default, str) and default), path,
                 f"input `{key}`: `default` must be a non-empty string")
        inputs[key] = Input(key, _string(value, "description", path), default)

    prompt_path = os.path.join(folder, "prompt.md")
    try:
        with open(prompt_path, encoding="utf-8") as f:
            prompt = f.read().strip()
    except FileNotFoundError:
        raise InstallError(f"{prompt_path}: missing; it holds the Automation's prompt") from None
    _require(prompt, prompt_path, "empty")

    a = Automation(folder, name, _string(spec, "displayName", path), schedule, tuple(on or ()),
                   _string(spec, "timezone", path, required=False), command, timeout, runs_in, results_to,
                   prompt, inputs)
    if schedule is not None and not PLACEHOLDER.search(schedule):
        try:
            normal_schedule(schedule)
        except InstallError as e:
            raise InstallError(f"{path}: {e}") from None
    used = set()
    for field, text in a.templates().items():
        for ph in PLACEHOLDER.findall(text):
            _require(ph in BUILTINS or ph in inputs, path,
                     f"{field} uses {{{ph}}}, which is neither an input nor one of {{home}} {{bot}}")
            used.add(ph)
    unused = sorted(set(inputs) - used)
    _require(not unused, path, f"inputs {unused} are not used by any field")
    return a


def normal_schedule(text):
    """A cron expression as given, or an RRULE upper-cased, as Orca stores them.

    Orca stores a preset such as `hourly` as an RRULE, so a preset could never
    match the saved schedule; it is refused."""
    if CRON.match(text):
        return text
    if text.upper().startswith("FREQ="):
        return text.upper()
    raise InstallError(f"schedule {text!r} is neither a 5-field cron expression nor an RRULE "
                       "such as FREQ=DAILY;BYHOUR=9;BYMINUTE=0")


def render(text, values):
    """Fills {placeholders} from values; returns None when one has no value."""
    missing = [ph for ph in PLACEHOLDER.findall(text) if ph not in values]
    if missing:
        return None
    return PLACEHOLDER.sub(lambda m: values[m.group(1)], text)


# --- Orca --------------------------------------------------------------------

def orca(*args):
    """Runs the orca CLI with --json and returns its `result`."""
    cmd = ["orca", *args, "--json"]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True)
    except FileNotFoundError:
        raise InstallError("orca is not on PATH; install the Orca CLI") from None
    if r.returncode != 0:
        raise InstallError(f"{shlex.join(cmd[:3])} failed ({r.returncode}): {(r.stderr or r.stdout).strip()}")
    try:
        out = json.loads(r.stdout)
    except ValueError:
        raise InstallError(f"{shlex.join(cmd[:3])} printed no JSON: {r.stdout[:200]}") from None
    return out.get("result", out) if isinstance(out, dict) else out


def bot_id(name):
    bots = orca("bot", "list").get("bots", [])
    ids = [b["id"] for b in bots if b.get("name") == name]
    if not ids:
        names = ", ".join(repr(b.get("name")) for b in bots)
        raise InstallError(f"no bot named {name!r} on this computer. `orca bot list` shows: {names}")
    if len(ids) > 1:
        raise InstallError(f"{len(ids)} bots are named {name!r}; rename one in Orca first")
    return ids[0]


def automations_named(bot, name):
    listed = orca("automations", "list").get("automations", [])
    return [a for a in listed if (a.get("bot") or {}).get("botId") == bot and a.get("name") == name]


@dataclass(frozen=True)
class Setting:
    """One Automation setting: its create/edit flag and how `automations list` shows it."""
    field: str
    flag: str
    saved: Callable


SETTINGS = (
    Setting("schedule", "--trigger", lambda s: s.get("rrule")),
    Setting("timezone", "--timezone", lambda s: s.get("timezone")),
    Setting("precheck", "--precheck", lambda s: (s.get("precheck") or {}).get("command")),
    Setting("precheck_timeout", "--precheck-timeout",
            lambda s: str((s.get("precheck") or {}).get("timeoutSeconds") or "") or None),
    Setting("runs_in", "--runs-in", lambda s: (s.get("bot") or {}).get("runsIn")),
    Setting("results_to", "--results-to", lambda s: (s.get("bot") or {}).get("resultsTo")),
    Setting("prompt", "--prompt", lambda s: s.get("prompt")),
)


def wanted(a, values):
    """The value of each setting automation.json fixes, or None where it needs an input not given."""
    out = {
        "schedule": a.schedule and render(a.schedule, values) and normal_schedule(render(a.schedule, values)),
        "timezone": a.timezone and render(a.timezone, values),
        "precheck": a.precheck and render(a.precheck, {k: shlex.quote(v) for k, v in values.items()}),
        "precheck_timeout": str(a.precheck_timeout) if a.precheck_timeout else None,
        "runs_in": a.runs_in,
        "results_to": a.results_to,
        "prompt": a.prompt,
    }
    return {k: v for k, v in out.items() if v is not None}


# --- install -----------------------------------------------------------------

class Home:
    """The bot home, written only through here so --dry-run touches nothing."""

    def __init__(self, path, dry_run):
        self.path, self.dry_run = path, dry_run

    ACTIONS = {"link": "linked", "copy": "copied", "create": "created", "edit": "updated"}

    def say(self, verb, text):
        if verb in self.ACTIONS:
            verb = f"would {verb}" if self.dry_run else self.ACTIONS[verb]
        print(f"{'kept' if verb == 'keep' else verb:<14}{text}")

    def link(self, target, rel):
        path = os.path.join(self.path, rel)
        if os.path.islink(path) and os.readlink(path) == target:
            self.say("ok", path)
            return
        if os.path.lexists(path):
            raise InstallError(f"{path} exists and is not a link to {target}; move it away and rerun")
        self.say("link", f"{path} -> {target}")
        if not self.dry_run:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            os.symlink(target, path)

    def seed(self, source, rel, note=""):
        path = os.path.join(self.path, rel)
        if os.path.lexists(path):
            self.say("keep", path)
            return
        self.say("copy", path + note)
        if not self.dry_run:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            shutil.copyfile(source, path)


def resolve_inputs(a, given, ask):
    """Every input's value for a new Automation: given, else default, else asked, else an error."""
    values = {}
    for key, inp in a.inputs.items():
        if key in given:
            values[key] = given[key]
        elif inp.default is not None:
            values[key] = inp.default
        elif ask is not None:
            values[key] = ask(inp)
        else:
            raise InstallError(f"{a.name} needs the input `{key}` ({inp.description}). "
                               f"Pass --set {key}=<value>, or run it in a terminal to be asked")
    return values


def ask_terminal(inp):
    while True:
        answer = input(f"{inp.name} ({inp.description}): ").strip()
        if answer:
            return answer


def plan_registration(a, home, bot_name, given, ask, name=None, update=False):
    """Reads Orca and returns (orca args or None, kind, title or status). Changes nothing."""
    builtins = {"home": home.path, "bot": bot_name}
    resolved = {}

    def all_inputs():
        if not resolved:
            resolved.update(builtins, **resolve_inputs(a, given, ask))
        return resolved

    title = name or render(a.display_name, {**builtins, **given}) or render(a.display_name, all_inputs())
    bot = bot_id(bot_name)
    found = automations_named(bot, title)
    if len(found) > 1:
        ids = " ".join(s["id"] for s in found)
        raise InstallError(f"bot {bot_name!r} has {len(found)} Automations named {title!r} ({ids}). "
                           "Keep one and remove the others with `orca automations remove <id>`, then rerun")

    if not found:
        values = all_inputs()
        want = wanted(a, values)
        cmd = ["automations", "create", "--bot", bot_name, "--name", title]
        for rule in a.on:
            cmd += ["--on", render(rule, values)]
        cmd += [arg for s in SETTINGS if s.field in want for arg in (s.flag, want[s.field])]
        return cmd + ["--disabled"], "create", title

    saved = found[0]
    want = wanted(a, {**builtins, **given})
    edits = [s for s in SETTINGS if s.field in want and s.saved(saved) != want[s.field]]
    status = f"automation {saved['id']} {title!r} ({'enabled' if saved.get('enabled') else 'disabled'})"
    if not edits:
        return None, "ok", status
    if not update:
        return None, "keep", f"{status}; differs from automation.json in {', '.join(s.field for s in edits)} (--update applies it)"
    cmd = ["automations", "edit", saved["id"]] + [arg for s in edits for arg in (s.flag, want[s.field])]
    return cmd, "edit", f"{status}: {', '.join(s.field for s in edits)}"


def check_inputs(a, given):
    unknown = sorted(set(given) - set(a.inputs))
    if unknown:
        raise InstallError(f"{a.name} has no inputs {unknown}; it takes {sorted(a.inputs) or 'none'}")


def link_files(a, home):
    skills = os.path.join(a.folder, "skills")
    for skill in sorted(os.listdir(skills)) if os.path.isdir(skills) else ():
        home.link(os.path.join(skills, skill), os.path.join("skills", skill))
    if os.path.isdir(os.path.join(a.folder, "scripts")):
        home.link(os.path.join(a.folder, "scripts"), os.path.join("scripts", a.name))
    example = os.path.join(a.folder, "config.example.yaml")
    if os.path.isfile(example):
        home.seed(example, os.path.join("config", f"{a.name}.yaml"), " (edit it before the first run)")


def apply_registration(home, bot_name, plan):
    cmd, kind, text = plan
    if cmd is None:
        home.say(kind, text)
    elif home.dry_run:
        home.say(kind, "orca " + shlex.join(cmd))
    elif kind == "edit":
        orca(*cmd)
        home.say("edit", text)
    else:
        orca(*cmd)
        created = automations_named(bot_id(bot_name), text)
        ident = created[0]["id"] if len(created) == 1 else "<id from orca automations list>"
        home.say("create", f"automation {ident} {text!r}, disabled. "
                           f"Enable it with: orca automations edit {ident} --enabled")


def install_automation(a, home, bot_name, given, ask, name=None, update=False):
    check_inputs(a, given)
    plan = plan_registration(a, home, bot_name, given, ask, name, update)
    link_files(a, home)
    apply_registration(home, bot_name, plan)


# --- bot templates -----------------------------------------------------------

@dataclass(frozen=True)
class Bot:
    """bot.json of one folder in orca/bots/, with the automations it names."""
    folder: str
    name: str
    display_name: str
    purpose: str
    plugins: tuple
    getting_started: str
    skills: tuple
    automations: tuple


SEEDS = ("SOUL.md", "MEMORY.md", "memory")


def load_bot(folder, automations_dir):
    """Reads and checks <folder>/bot.json and loads each automation it names from automations_dir."""
    folder = os.path.abspath(folder)
    path = os.path.join(folder, "bot.json")
    try:
        with open(path, encoding="utf-8") as f:
            spec = json.load(f)
    except FileNotFoundError:
        raise InstallError(f"{path}: missing") from None
    except ValueError as e:
        raise InstallError(f"{path}: not JSON: {e}") from None
    _keys(spec, ("name", "displayName", "purpose", "requires", "gettingStarted", "skills", "automations", "source"),
          path, "bot.json")
    name = _string(spec, "name", path)
    _require(name == os.path.basename(folder), path, f"`name` is {name!r}, not the folder's name")

    def names(value, key):
        _require(isinstance(value, list) and all(isinstance(v, str) and v for v in value)
                 and len(set(value)) == len(value), path, f"`{key}` must be a list of distinct names")
        return tuple(value)

    requires = spec.get("requires", {})
    _keys(requires, ("plugins",), path, "`requires`")
    plugins = names(requires.get("plugins", []), "requires.plugins")
    skills = names(spec.get("skills", []), "skills")
    on_disk = sorted(os.listdir(os.path.join(folder, "skills"))) if os.path.isdir(os.path.join(folder, "skills")) else []
    _require(sorted(skills) == on_disk, path, f"`skills` is {sorted(skills)}, but skills/ holds {on_disk}")
    for skill in skills:
        _require(os.path.isfile(os.path.join(folder, "skills", skill, "SKILL.md")), path,
                 f"skills/{skill}/SKILL.md is missing")
    parts = tuple(load_automation(os.path.join(automations_dir, n)) for n in names(spec.get("automations", []), "automations"))
    getting_started = _string(spec, "gettingStarted", path)
    every_skill = list(skills)
    for a in parts:
        part_skills = os.path.join(a.folder, "skills")
        every_skill += sorted(os.listdir(part_skills)) if os.path.isdir(part_skills) else []
    clashes = sorted({s for s in every_skill if every_skill.count(s) > 1})
    _require(not clashes, path, f"skills {clashes} come from more than one place; each skill links to one folder")
    _require(getting_started in every_skill, path,
             f"`gettingStarted` names {getting_started!r}, which is not one of the bot's skills {sorted(every_skill)}")
    for seed in ("SOUL.md", "MEMORY.md"):
        _require(os.path.isfile(os.path.join(folder, seed)), path, f"{seed} is missing beside it")

    source = spec.get("source")
    if source is not None:
        _keys(source, ("repository", "commit", "path", "license", "creator"), path, "`source`")
        for key in ("repository", "commit", "path", "license"):
            _string(source, key, path)
        _require(re.fullmatch(r"[0-9a-f]{40}", source["commit"]), path, "`source.commit` must be a full commit SHA")
    return Bot(folder, name, _string(spec, "displayName", path), _string(spec, "purpose", path), plugins,
               getting_started, skills, parts)


def seed_files(bot):
    """(source, path in the home) for SOUL.md, MEMORY.md and every file under memory/."""
    out = []
    for seed in SEEDS:
        src = os.path.join(bot.folder, seed)
        if os.path.isfile(src):
            out.append((src, seed))
        for root, _, files in os.walk(src) if os.path.isdir(src) else ():
            for f in sorted(files):
                full = os.path.join(root, f)
                out.append((full, os.path.relpath(full, bot.folder)))
    return out


def install_bot(bot, home, bot_name, given, ask, update=False):
    wanted_inputs = {k for a in bot.automations for k in a.inputs}
    unknown = sorted(set(given) - wanted_inputs)
    if unknown:
        raise InstallError(f"{bot.name}'s automations have no inputs {unknown}; they take {sorted(wanted_inputs) or 'none'}")
    answers = {}

    def ask_once(inp):
        if inp.name not in answers:
            answers[inp.name] = ask(inp)
        return answers[inp.name]

    plans = [(a, plan_registration(a, home, bot_name, {k: v for k, v in given.items() if k in a.inputs},
                                   ask_once if ask else None, update=update))
             for a in bot.automations]

    for src, rel in seed_files(bot):
        if os.path.lexists(os.path.join(home.path, rel)) and rel in ("SOUL.md", "MEMORY.md"):
            home.say("keep", f"{os.path.join(home.path, rel)} (the template's is {src})")
        else:
            home.seed(src, rel)
    for skill in bot.skills:
        home.link(os.path.join(bot.folder, "skills", skill), os.path.join("skills", skill))
    for a, plan in plans:
        link_files(a, home)
        apply_registration(home, bot_name, plan)
    for plugin in bot.plugins:
        home.say("needs", f"the {plugin} plugin for the bot's agent; install it there if it is missing")
    soul = os.path.join(bot.folder, "SOUL.md")
    with open(soul, encoding="utf-8") as f:
        ours = f.read()
    try:
        with open(os.path.join(home.path, "SOUL.md"), encoding="utf-8") as f:
            theirs = f.read()
    except FileNotFoundError:
        theirs = ours
    if theirs != ours:
        home.say("next", f"the home's SOUL.md is not the template's; compare them, and to use the template's: "
                         f"cp {shlex.quote(soul)} {shlex.quote(os.path.join(home.path, 'SOUL.md'))}")
    home.say("next", f"say hello to the bot; the template's SOUL.md starts it with skills/{bot.getting_started}/SKILL.md")


def parse_sets(pairs):
    given = {}
    for pair in pairs:
        key, sep, value = pair.partition("=")
        if not sep or not key or not value:
            raise InstallError(f"--set takes <input>=<value>, not {pair!r}")
        if key in given:
            raise InstallError(f"--set gives {key} twice")
        given[key] = value
    return given


def main(argv=None):
    p = argparse.ArgumentParser(prog="install.sh", description=__doc__.split("\n\n")[0])
    sub = p.add_subparsers(dest="kind", required=True)
    one = sub.add_parser("automation")
    one.add_argument("source", help="the automation's folder in orca/automations/")
    one.add_argument("home", help="the bot's home folder")
    one.add_argument("--bot", required=True, help="the bot's name, as `orca bot list` shows it")
    one.add_argument("--name", help="the Automation's name on the bot, to reuse one named otherwise "
                     "(default: displayName in automation.json)")
    one.add_argument("--set", action="append", default=[], metavar="INPUT=VALUE", help="an input's value")
    one.add_argument("--update", action="store_true",
                     help="edit a reused Automation's settings that differ from automation.json")
    one.add_argument("--dry-run", action="store_true", help="print what it would do and change nothing")
    many = sub.add_parser("bot")
    many.add_argument("source", help="the template's folder in orca/bots/")
    many.add_argument("home", help="the bot's home folder")
    many.add_argument("--bot", required=True, help="the bot's name, as `orca bot list` shows it")
    many.add_argument("--set", action="append", default=[], metavar="INPUT=VALUE",
                      help="an input's value, for every automation that takes it")
    many.add_argument("--update", action="store_true",
                      help="edit reused Automations' settings that differ from their automation.json")
    many.add_argument("--dry-run", action="store_true", help="print what it would do and change nothing")
    args = p.parse_args(argv)
    try:
        if not os.path.isdir(args.home):
            raise InstallError(f"{args.home} is not a directory. Create the bot in Orca first")
        home = Home(os.path.abspath(args.home), args.dry_run)
        ask = ask_terminal if sys.stdin.isatty() else None
        given = parse_sets(args.set)
        if args.kind == "bot":
            automations_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(args.source))), "automations")
            install_bot(load_bot(args.source, automations_dir), home, args.bot, given, ask, args.update)
        else:
            install_automation(load_automation(args.source), home, args.bot, given, ask, args.name, args.update)
    except InstallError as e:
        print(f"install: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
