"""Resolves worker model and reasoning effort for one coding agent.

    worker_model.py [--home DIR] [--bots-root DIR] [--agent ID]
        [--override-model ID] [--override-effort LEVEL]
        [--format shell|args|json]

Resolution order (set-level replacement, never merging effort across layers):
  1. Caller override
  2. <bot_home>/config/worker-models.yaml
  3. <bots_root>/_orca/worker-models.yaml
  4. Agent only, with no model or effort

Python standard library only.
"""
from __future__ import annotations

import argparse
import json
import os
import shlex
import sys
from dataclasses import dataclass
from typing import Optional

_LIB_DIR = os.path.dirname(os.path.realpath(__file__))
if _LIB_DIR not in sys.path:
    sys.path.insert(0, _LIB_DIR)

from yaml_subset import YamlError, parse_yaml  # noqa: E402

BOT_CONFIG_REL = os.path.join("config", "worker-models.yaml")
GLOBAL_CONFIG_REL = os.path.join("_orca", "worker-models.yaml")
BOT_JSON_REL = "bot.json"
SOURCES = (OVERRIDE_SOURCE, BOT_SOURCE, GLOBAL_SOURCE, DEFAULT_SOURCE) = (
    "override",
    "bot",
    "global",
    "default",
)
_ALLOWED_ENTRY_KEYS = ("model", "effort")


class WorkerModelError(Exception):
    pass


def _validate_non_empty_str(value: object, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise WorkerModelError(f"{label}: must be a non-empty string")
    return value


def _validate_agent(value: object, label: str) -> str:
    if not isinstance(value, str) or not value or any(ch.isspace() for ch in value):
        raise WorkerModelError(f"{label}: must be a non-empty string with no whitespace")
    return value


@dataclass(frozen=True)
class ModelSpec:
    model: str
    effort: Optional[str] = None

    def __post_init__(self) -> None:
        _validate_non_empty_str(self.model, "model")
        if self.effort is not None:
            _validate_non_empty_str(self.effort, "effort")


@dataclass(frozen=True)
class ResolvedWorkerModel:
    agent: str
    model: Optional[str] = None
    effort: Optional[str] = None
    source: str = DEFAULT_SOURCE

    def __post_init__(self) -> None:
        _validate_agent(self.agent, "agent")
        if self.source not in SOURCES:
            raise WorkerModelError(
                f"source: must be one of {list(SOURCES)}, got {self.source!r}"
            )
        if self.model is not None:
            _validate_non_empty_str(self.model, "model")
        if self.effort is not None:
            if self.model is None:
                raise WorkerModelError("effort: cannot be set when model is None")
            _validate_non_empty_str(self.effort, "effort")

    def to_dict(self) -> dict[str, Optional[str]]:
        return {
            "agent": self.agent,
            "model": self.model,
            "effort": self.effort,
            "source": self.source,
        }


def _parse_entry(entry: object, where: str, *, allow_none_effort: bool) -> ModelSpec:
    if not isinstance(entry, dict):
        raise WorkerModelError(f"{where}: must be a mapping with keys {list(_ALLOWED_ENTRY_KEYS)}")
    unknown = sorted(k for k in entry if k not in _ALLOWED_ENTRY_KEYS)
    if unknown:
        raise WorkerModelError(
            f"{where}: unknown keys {unknown}; allowed keys are {list(_ALLOWED_ENTRY_KEYS)}"
        )
    if "model" not in entry:
        raise WorkerModelError(f"{where}: missing required key 'model'")
    model = _validate_non_empty_str(entry["model"], f"{where}: 'model'")
    effort: Optional[str] = None
    if "effort" in entry:
        raw_effort = entry["effort"]
        if raw_effort is None and allow_none_effort:
            effort = None
        else:
            effort = _validate_non_empty_str(raw_effort, f"{where}: 'effort'")
    return ModelSpec(model=model, effort=effort)


def load_worker_models(path: str) -> dict[str, ModelSpec]:
    try:
        with open(path, encoding="utf-8") as f:
            text = f.read()
    except FileNotFoundError:
        return {}
    except (OSError, UnicodeDecodeError) as e:
        raise WorkerModelError(f"{path}: cannot read file: {e}") from None
    try:
        data = parse_yaml(text)
    except YamlError as e:
        raise WorkerModelError(f"{path}: {e}") from None
    specs: dict[str, ModelSpec] = {}
    for agent, entry in data.items():
        where = f"{path}: agent {agent!r}"
        _validate_agent(agent, where)
        specs[agent] = _parse_entry(entry, where, allow_none_effort=False)
    return specs


def resolve_agent(agent: Optional[str] = None, bot_home: Optional[str] = None) -> str:
    if agent is not None:
        return _validate_agent(agent, "agent")
    if bot_home is None:
        raise WorkerModelError("cannot determine agent: pass agent or bot_home")
    path = os.path.join(bot_home, BOT_JSON_REL)
    try:
        with open(path, encoding="utf-8") as f:
            text = f.read()
    except (OSError, UnicodeDecodeError) as e:
        raise WorkerModelError(f"{path}: cannot read bot.json: {e}") from None
    try:
        data = json.loads(text)
    except ValueError as e:
        raise WorkerModelError(f"{path}: invalid JSON: {e}") from None
    if not isinstance(data, dict):
        raise WorkerModelError(f"{path}: expected a JSON object")
    if "agent" not in data:
        raise WorkerModelError(f"{path}: missing required key 'agent'")
    return _validate_agent(data["agent"], f"{path}: 'agent'")


def _parse_override(override: Optional[object], agent: str) -> Optional[ModelSpec]:
    if override is None:
        return None
    if isinstance(override, ModelSpec):
        return override
    if not isinstance(override, dict):
        raise WorkerModelError(
            "override: must be a ModelSpec, a {model, effort} mapping, or an {agent: entry} mapping"
        )
    if not override:
        return None
    values = list(override.values())
    if all(isinstance(v, (dict, ModelSpec)) for v in values):
        specs: dict[str, ModelSpec] = {}
        for key, entry in override.items():
            where = f"override: agent {key!r}"
            _validate_agent(key, where)
            if isinstance(entry, ModelSpec):
                specs[key] = entry
            else:
                specs[key] = _parse_entry(entry, where, allow_none_effort=True)
        return specs.get(agent)
    if any(isinstance(v, (dict, ModelSpec)) for v in values):
        raise WorkerModelError(
            "override: mixed entry shapes; pass either {model, effort} or {agent: entry} for every key"
        )
    return _parse_entry(override, f"override: agent {agent!r}", allow_none_effort=True)


def resolve_worker_model(
    agent: str,
    bot_home: Optional[str] = None,
    bots_root: Optional[str] = None,
    override: Optional[object] = None,
) -> ResolvedWorkerModel:
    _validate_agent(agent, "agent")
    override_spec = _parse_override(override, agent)
    bot_specs = (
        load_worker_models(os.path.join(bot_home, BOT_CONFIG_REL))
        if bot_home is not None
        else {}
    )
    effective_bots_root = (
        bots_root
        if bots_root is not None
        else (os.path.dirname(os.path.abspath(bot_home)) if bot_home is not None else None)
    )
    global_specs = (
        load_worker_models(os.path.join(effective_bots_root, GLOBAL_CONFIG_REL))
        if effective_bots_root is not None
        else {}
    )
    for source, spec in (
        (OVERRIDE_SOURCE, override_spec),
        (BOT_SOURCE, bot_specs.get(agent)),
        (GLOBAL_SOURCE, global_specs.get(agent)),
    ):
        if spec is not None:
            return ResolvedWorkerModel(
                agent=agent,
                model=spec.model,
                effort=spec.effort,
                source=source,
            )
    return ResolvedWorkerModel(agent=agent, source=DEFAULT_SOURCE)


def format_worker_start_args(resolved: ResolvedWorkerModel) -> list[str]:
    args = ["--agent", resolved.agent]
    if resolved.model is not None:
        args += ["--model", resolved.model]
    if resolved.effort is not None:
        args += ["--effort", resolved.effort]
    return args


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="worker_model.py",
        description="Resolve worker model and reasoning effort for one coding agent.",
    )
    parser.add_argument("--home", default=".", metavar="DIR", help="the bot's home directory")
    parser.add_argument(
        "--bots-root",
        default=None,
        metavar="DIR",
        help="the bots root directory (default: ORCA_BOTS_ROOT, else parent of --home)",
    )
    parser.add_argument(
        "--agent",
        default=None,
        metavar="ID",
        help="the coding agent ID (default: read from <home>/bot.json)",
    )
    parser.add_argument("--override-model", default=None, metavar="ID", help="override model ID")
    parser.add_argument(
        "--override-effort",
        default=None,
        metavar="LEVEL",
        help="override reasoning effort (requires --override-model)",
    )
    parser.add_argument(
        "--format",
        choices=("shell", "args", "json"),
        default="shell",
        help="output format (default: shell)",
    )
    args = parser.parse_args(argv)
    try:
        if args.override_effort is not None and args.override_model is None:
            raise WorkerModelError("--override-effort requires --override-model")
        override = (
            {"model": args.override_model, "effort": args.override_effort}
            if args.override_model is not None
            else None
        )
        agent = resolve_agent(args.agent, args.home)
        bots_root = args.bots_root or os.environ.get("ORCA_BOTS_ROOT") or None
        resolved = resolve_worker_model(
            agent,
            bot_home=args.home,
            bots_root=bots_root,
            override=override,
        )
        if args.format == "shell":
            print(shlex.join(format_worker_start_args(resolved)))
        elif args.format == "args":
            print("\n".join(format_worker_start_args(resolved)))
        else:
            print(json.dumps(resolved.to_dict(), ensure_ascii=False))
    except WorkerModelError as e:
        print(f"worker_model: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
