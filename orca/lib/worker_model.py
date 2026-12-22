"""Resolves worker model and reasoning effort for one coding agent.

    worker_model.py [--home DIR] [--bots-root DIR] [--agent ID]
        [--override-model ID] [--override-effort LEVEL]
        [--no-quota-check] [--format shell|args|json]

Resolution order (set-level replacement, never merging across layers):
  1. Caller override
  2. <bot_home>/config/worker-models.yaml
  3. <bots_root>/_orca/worker-models.yaml
  4. Agent only, with no model or effort

For antigravity entries with `fallbacks`, quota is checked via `agy usage --json`
unless `--no-quota-check` or `check_quota=False` is passed. One process reads it at most
once, so resolving many workers waits at most QUOTA_TIMEOUT_SECONDS. When a quota cannot be
read, the primary model stays and stderr says why.

Python standard library only.
"""
from __future__ import annotations

import argparse
from decimal import Decimal
import functools
import json
import math
import os
import re
import shlex
import subprocess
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
ANTIGRAVITY_AGENT = "antigravity"
DEFAULT_MIN_REMAINING_PERCENT = 5
# `agy usage --json` answers in 5 to 7 seconds, and the shortest Automation precheck may take 60 in all.
QUOTA_TIMEOUT_SECONDS = 20
AGY_CLI_ENV = "AGY_CLI_COMMAND"
DEFAULT_AGY_CLI = "agy"
ALLOWED_ENTRY_KEYS = ("model", "effort", "fallbacks", "min_remaining_percent")
_QUOTA_GROUP_PREFIXES: tuple[tuple[tuple[str, ...], str], ...] = (
    (("gemini-",), "Gemini Models"),
    (("claude-", "gpt-"), "Claude and GPT models"),
)
_NUMERIC_STR_RE = re.compile(r"[0-9]+")


class WorkerModelError(Exception):
    pass


class _QuotaUnreadable(Exception):
    pass


def _validate_non_empty_str(value: object, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise WorkerModelError(f"{label}: must be a non-empty string")
    return value


def _validate_agent(value: object, label: str) -> str:
    if not isinstance(value, str) or not value or any(ch.isspace() for ch in value):
        raise WorkerModelError(f"{label}: must be a non-empty string with no whitespace")
    return value


def parse_min_remaining_percent(
    value: object,
    label: str,
    *,
    allow_numeric_str: bool = False,
) -> int:
    if isinstance(value, bool):
        raise WorkerModelError(f"{label}: must be an integer from 0 to 100")
    if isinstance(value, int):
        parsed = value
    elif allow_numeric_str and isinstance(value, str) and _NUMERIC_STR_RE.fullmatch(value):
        parsed = int(value)
    else:
        raise WorkerModelError(f"{label}: must be an integer from 0 to 100")
    if not (0 <= parsed <= 100):
        raise WorkerModelError(f"{label}: must be an integer from 0 to 100")
    return parsed


def parse_fallbacks(value: object, label: str) -> tuple[str, ...]:
    if not isinstance(value, (list, tuple)):
        raise WorkerModelError(f"{label}: must be a non-empty list of model IDs")
    if not value:
        raise WorkerModelError(f"{label}: must not be empty")
    items: list[str] = []
    seen: set[str] = set()
    for idx, raw in enumerate(value):
        item = _validate_non_empty_str(raw, f"{label}[{idx}]")
        if item in seen:
            raise WorkerModelError(f"{label}[{idx}]: duplicate fallback model {item!r}")
        seen.add(item)
        items.append(item)
    return tuple(items)


def validate_fallback_fields(
    agent: Optional[str],
    model: str,
    fallbacks: tuple[str, ...],
    min_remaining_percent: Optional[int],
    where: str,
) -> None:
    if not fallbacks and min_remaining_percent is None:
        return
    if agent != ANTIGRAVITY_AGENT:
        raise WorkerModelError(
            f"{where}: 'fallbacks' and 'min_remaining_percent' are only supported for agent {ANTIGRAVITY_AGENT!r}"
        )
    if fallbacks:
        checked = parse_fallbacks(fallbacks, f"{where}: 'fallbacks'")
        for idx, fb in enumerate(checked):
            if fb == model:
                raise WorkerModelError(f"{where}: 'fallbacks[{idx}]' must differ from 'model'")
    if min_remaining_percent is not None:
        if not fallbacks:
            raise WorkerModelError(f"{where}: 'min_remaining_percent' requires 'fallbacks'")
        parse_min_remaining_percent(
            min_remaining_percent, f"{where}: 'min_remaining_percent'", allow_numeric_str=False
        )


def _quota_group_for_model(model: str) -> Optional[str]:
    for prefixes, group_name in _QUOTA_GROUP_PREFIXES:
        if any(model.startswith(prefix) for prefix in prefixes):
            return group_name
    return None


@functools.lru_cache(maxsize=None)
def _warn_once(message: str) -> None:
    print(f"worker_model: {message}", file=sys.stderr)


@functools.lru_cache(maxsize=None)
def _read_quota_groups() -> Optional[dict[str, Decimal]]:
    """The lowest remaining percent of each quota group, or None after a warning. Read once per process."""
    try:
        return _parse_quota_groups(_run_agy_usage())
    except _QuotaUnreadable as e:
        _warn_once(f"cannot read the {ANTIGRAVITY_AGENT} quota ({e}); keeping the primary model")
        return None


def _run_agy_usage() -> str:
    cmd = os.environ.get(AGY_CLI_ENV) or DEFAULT_AGY_CLI
    try:
        proc = subprocess.run(
            [cmd, "usage", "--json"],
            capture_output=True,
            text=True,
            timeout=QUOTA_TIMEOUT_SECONDS,
        )
    except subprocess.TimeoutExpired:
        raise _QuotaUnreadable(f"no answer within {QUOTA_TIMEOUT_SECONDS} seconds") from None
    except OSError as e:
        raise _QuotaUnreadable(f"cannot run agy: {e.strerror}") from None
    if proc.returncode != 0:
        raise _QuotaUnreadable(f"agy usage ended with exit code {proc.returncode}")
    return proc.stdout


def _parse_quota_groups(text: str) -> dict[str, Decimal]:
    unexpected = _QuotaUnreadable("the answer is not the expected JSON")
    try:
        envelope = json.loads(text)
    except ValueError:
        raise unexpected from None
    if not isinstance(envelope, dict) or envelope.get("status") != "SUCCESS":
        raise unexpected
    command = envelope.get("command")
    if not isinstance(command, dict) or command.get("name") != "usage":
        raise unexpected
    data = command.get("data")
    if not isinstance(data, dict):
        raise unexpected
    groups = data.get("groups")
    if not isinstance(groups, list):
        raise unexpected

    result: dict[str, Decimal] = {}
    for group in groups:
        if not isinstance(group, dict):
            continue
        name = group.get("name")
        buckets = group.get("buckets")
        if not isinstance(name, str) or not isinstance(buckets, list) or not buckets:
            continue
        fractions: list[Decimal] = []
        valid = True
        for bucket in buckets:
            if not isinstance(bucket, dict):
                valid = False
                break
            rf = bucket.get("remaining_fraction")
            if isinstance(rf, bool) or not isinstance(rf, (int, float)) or not math.isfinite(rf):
                valid = False
                break
            fractions.append(Decimal(str(rf)))
        if valid:
            result[name] = min(fractions) * Decimal(100)
    return result


def _select_model_for_quota(spec: ModelSpec) -> tuple[str, bool, Optional[str]]:
    if not spec.fallbacks:
        return spec.model, False, None
    primary_group = _quota_group_for_model(spec.model)
    if primary_group is None:
        return spec.model, False, None
    groups = _read_quota_groups()
    if groups is None:
        return spec.model, False, None
    primary_pct = groups.get(primary_group)
    if primary_pct is None:
        _warn_once(f"agy usage gives no remaining quota for {primary_group!r}; keeping the primary model")
        return spec.model, False, None
    threshold = Decimal(
        spec.min_remaining_percent
        if spec.min_remaining_percent is not None
        else DEFAULT_MIN_REMAINING_PERCENT
    )
    best_model = spec.model
    best_pct = primary_pct
    for candidate in (spec.model, *spec.fallbacks):
        group = _quota_group_for_model(candidate)
        if group is None:
            fallback_used = candidate != spec.model
            return candidate, fallback_used, (spec.model if fallback_used else None)
        pct = groups.get(group)
        if pct is None:
            _warn_once(f"agy usage gives no remaining quota for {group!r}; skipping its models")
            continue
        if pct >= threshold:
            fallback_used = candidate != spec.model
            return candidate, fallback_used, (spec.model if fallback_used else None)
        if pct > best_pct:
            best_model = candidate
            best_pct = pct
    fallback_used = best_model != spec.model
    return best_model, fallback_used, (spec.model if fallback_used else None)


@dataclass(frozen=True)
class ModelSpec:
    model: str
    effort: Optional[str] = None
    fallbacks: tuple[str, ...] = ()
    min_remaining_percent: Optional[int] = None

    def __post_init__(self) -> None:
        _validate_non_empty_str(self.model, "model")
        if self.effort is not None:
            _validate_non_empty_str(self.effort, "effort")
        if not isinstance(self.fallbacks, tuple):
            raise WorkerModelError("fallbacks: must be a tuple of non-empty strings")
        if self.fallbacks:
            checked = parse_fallbacks(self.fallbacks, "fallbacks")
            for idx, fb in enumerate(checked):
                if fb == self.model:
                    raise WorkerModelError(f"fallbacks[{idx}]: must differ from 'model'")
        if self.min_remaining_percent is not None:
            if not self.fallbacks:
                raise WorkerModelError("min_remaining_percent: requires 'fallbacks'")
            parse_min_remaining_percent(
                self.min_remaining_percent, "min_remaining_percent", allow_numeric_str=False
            )


@dataclass(frozen=True)
class ResolvedWorkerModel:
    agent: str
    model: Optional[str] = None
    effort: Optional[str] = None
    source: str = DEFAULT_SOURCE
    fallback_used: bool = False
    primary_model: Optional[str] = None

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
        if not isinstance(self.fallback_used, bool):
            raise WorkerModelError("fallback_used: must be a boolean")
        if self.fallback_used:
            if self.model is None:
                raise WorkerModelError("fallback_used: cannot be True when model is None")
            _validate_non_empty_str(self.primary_model, "primary_model")
            if self.primary_model == self.model:
                raise WorkerModelError("primary_model: must differ from 'model' when fallback_used is True")
        elif self.primary_model is not None:
            raise WorkerModelError("primary_model: cannot be set when fallback_used is False")

    def to_dict(self) -> dict[str, object]:
        out: dict[str, object] = {
            "agent": self.agent,
            "model": self.model,
            "effort": self.effort,
            "source": self.source,
        }
        if self.fallback_used:
            out["fallback_used"] = True
            out["primary_model"] = self.primary_model
        return out


def _parse_entry(
    entry: object,
    where: str,
    *,
    agent: Optional[str],
    allow_none_optional: bool,
    allow_numeric_str: bool,
) -> ModelSpec:
    if not isinstance(entry, dict):
        raise WorkerModelError(f"{where}: must be a mapping with keys {list(ALLOWED_ENTRY_KEYS)}")
    unknown = sorted(k for k in entry if k not in ALLOWED_ENTRY_KEYS)
    if unknown:
        raise WorkerModelError(
            f"{where}: unknown keys {unknown}; allowed keys are {list(ALLOWED_ENTRY_KEYS)}"
        )
    if "model" not in entry:
        raise WorkerModelError(f"{where}: missing required key 'model'")
    model = _validate_non_empty_str(entry["model"], f"{where}: 'model'")
    effort: Optional[str] = None
    if "effort" in entry:
        raw_effort = entry["effort"]
        if raw_effort is None and allow_none_optional:
            effort = None
        else:
            effort = _validate_non_empty_str(raw_effort, f"{where}: 'effort'")
    fallbacks: tuple[str, ...] = ()
    if "fallbacks" in entry:
        raw_fallbacks = entry["fallbacks"]
        if raw_fallbacks is None and allow_none_optional:
            fallbacks = ()
        else:
            fallbacks = parse_fallbacks(raw_fallbacks, f"{where}: 'fallbacks'")
    min_remaining_percent: Optional[int] = None
    if "min_remaining_percent" in entry:
        raw_min = entry["min_remaining_percent"]
        if raw_min is None and allow_none_optional:
            min_remaining_percent = None
        else:
            min_remaining_percent = parse_min_remaining_percent(
                raw_min,
                f"{where}: 'min_remaining_percent'",
                allow_numeric_str=allow_numeric_str,
            )
    validate_fallback_fields(agent, model, fallbacks, min_remaining_percent, where)
    return ModelSpec(
        model=model,
        effort=effort,
        fallbacks=fallbacks,
        min_remaining_percent=min_remaining_percent,
    )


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
        specs[agent] = _parse_entry(
            entry,
            where,
            agent=agent,
            allow_none_optional=False,
            allow_numeric_str=True,
        )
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
        validate_fallback_fields(
            agent, override.model, override.fallbacks, override.min_remaining_percent, f"override: agent {agent!r}"
        )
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
                validate_fallback_fields(
                    key, entry.model, entry.fallbacks, entry.min_remaining_percent, where
                )
                specs[key] = entry
            else:
                specs[key] = _parse_entry(
                    entry,
                    where,
                    agent=key,
                    allow_none_optional=True,
                    allow_numeric_str=False,
                )
        return specs.get(agent)
    if any(isinstance(v, (dict, ModelSpec)) for v in values):
        raise WorkerModelError(
            "override: mixed entry shapes; pass either {model, effort} or {agent: entry} for every key"
        )
    return _parse_entry(
        override,
        f"override: agent {agent!r}",
        agent=agent,
        allow_none_optional=True,
        allow_numeric_str=False,
    )


def resolve_worker_model(
    agent: str,
    bot_home: Optional[str] = None,
    bots_root: Optional[str] = None,
    override: Optional[object] = None,
    *,
    check_quota: bool = True,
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
            selected_model = spec.model
            fallback_used = False
            primary_model: Optional[str] = None
            if check_quota and agent == ANTIGRAVITY_AGENT and spec.fallbacks:
                selected_model, fallback_used, primary_model = _select_model_for_quota(spec)
            return ResolvedWorkerModel(
                agent=agent,
                model=selected_model,
                effort=spec.effort,
                source=source,
                fallback_used=fallback_used,
                primary_model=primary_model,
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
        "--no-quota-check",
        action="store_true",
        help="skip checking antigravity quota via agy usage --json",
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
            check_quota=not args.no_quota_check,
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
