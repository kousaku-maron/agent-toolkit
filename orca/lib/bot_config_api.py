#!/usr/bin/env python3
"""JSON CLI backend for inspecting and safely editing Orca bot worker model and automation configs.

    bot_config_api.py snapshot [--bots-root DIR] [--orca-cmd CMD] [--skip-catalog] [--framed]
    bot_config_api.py preview  [--bots-root DIR] [--payload-file FILE | --payload-b64 B64] [--skip-catalog] [--framed]
    bot_config_api.py save     [--bots-root DIR] [--orca-cmd CMD] [--payload-file FILE | --payload-b64 B64] [--skip-catalog] [--framed]

snapshot returns every config with its SHA-256, the models it resolves to, and the model catalogs of `orca agent
models`. preview checks a payload and returns a unified diff. save checks it, replaces the file atomically, and
returns a new snapshot. The payload comes from --payload-file, --payload-b64, or stdin, and its `target.kind` is
one of these (paths are under --bots-root):

    global_worker_models      _orca/worker-models.yaml                        agents
    bot_worker_models         <botDir>/config/worker-models.yaml              agents, optional deleteWhenEmpty
    automation_worker_models  <botDir>/config/automations/<automation>.yaml   workerModels
    automation_settings       <botDir>/config/automations/<automation>.yaml   patch, keyed by dotted setting

Every payload also carries `expectedSha256`, null for a file that should not exist. When the file on disk differs,
the answer is `ok: false` with `code: "conflict"`. A payload or a resulting YAML that fails a check gives
`code: "validation_error"`. Neither writes anything. The two
automation_* kinds keep the comments and the keys an edit does not name. The two others rewrite the whole file
from `agents`, so comments, and agents left out, are lost.

--framed prints the JSON gzipped, as Base64 in lines of 76 characters between FRAME_BEGIN and FRAME_END, so it
survives a terminal.

Reuses worker_model.py, yaml_subset.py, and the automation config parsers.
Python standard library only.
"""
from __future__ import annotations

import argparse
import base64
import dataclasses
import difflib
import gzip
import hashlib
import importlib.util
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
from typing import Any, Callable, Optional

_LIB_DIR = os.path.dirname(os.path.realpath(__file__))
_ORCA_DIR = os.path.dirname(_LIB_DIR)
if _LIB_DIR not in sys.path:
    sys.path.insert(0, _LIB_DIR)

from worker_model import (  # noqa: E402
    BOT_CONFIG_REL,
    BOT_JSON_REL,
    GLOBAL_CONFIG_REL,
    ModelSpec,
    WorkerModelError,
    format_worker_start_args,
    load_worker_models,
    parse_fallbacks,
    parse_min_remaining_percent,
    resolve_worker_model,
    validate_fallback_fields,
)
from yaml_subset import YamlError, parse_yaml  # noqa: E402

FRAME_BEGIN = "<<<ORCA_BOT_CONFIG_BEGIN>>>"
FRAME_END = "<<<ORCA_BOT_CONFIG_END>>>"

DEFAULT_CATALOG_AGENTS = ("claude", "antigravity", "codex")
NO_EFFORT_AGENTS = frozenset({"antigravity"})
AUTOMATIONS_REL = os.path.join("config", "automations")
CATALOG_TIMEOUT_SECONDS = 20
_SAFE_SCALAR_RE = re.compile(r"^[A-Za-z0-9._/@+-]+$")
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_WORKER_MODELS_TOP_KEY_RE = re.compile(r"^worker_models:(?:[ \t]+.*)?$")


class ApiError(Exception):
    def __init__(self, code: str, message: str, extra: Optional[dict[str, Any]] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.extra = extra or {}


def _load_automation_module(module_name: str, automation_name: str) -> Any:
    path = os.path.join(_ORCA_DIR, "automations", automation_name, "scripts", f"{module_name}.py")
    spec = importlib.util.spec_from_file_location(f"_orca_bot_config_{module_name}", path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load automation module from {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


_crazy_diamond = _load_automation_module("crazy_diamond", "crazy-diamond")
_aerosmith = _load_automation_module("aerosmith", "aerosmith")
_harvest = _load_automation_module("harvest", "harvest")
_hierophant = _load_automation_module("hierophant", "hierophant-green")
_moody_blues = _load_automation_module("moody_blues", "moody-blues")


@dataclasses.dataclass(frozen=True)
class SettingFieldSpec:
    key: str
    group: str
    field_type: str  # bool | enum | number | string | string_list | int_map
    default: Any
    options: tuple[str, ...] = ()
    extra_pattern: Optional[str] = None
    extra_prefix: Optional[str] = None  # what every extra_pattern value starts with; the rest is a typed name
    pattern: Optional[str] = None
    item_pattern: Optional[str] = None
    key_pattern: Optional[str] = None
    normalize_key: Optional[Callable[[str], str]] = None
    required: bool = False
    min_value: Optional[int] = None
    quote_bool: bool = True
    quote_number: bool = False
    quote_string: bool = True
    empty_list_as_default: bool = False
    empty_removes_key: bool = False  # the automation refuses an empty value, so clearing the field drops the key

    def path(self) -> tuple[str, ...]:
        return tuple(self.key.split("."))

    def to_schema_dict(self) -> dict[str, Any]:
        default_val: Any
        if isinstance(self.default, (list, tuple)):
            default_val = list(self.default)
        elif isinstance(self.default, dict):
            default_val = dict(self.default)
        else:
            default_val = self.default
        out: dict[str, Any] = {
            "key": self.key,
            "group": self.group,
            "type": self.field_type,
            "default": default_val,
            "required": self.required,
        }
        if self.options:
            out["options"] = list(self.options)
        if self.extra_pattern:
            out["extraPattern"] = self.extra_pattern
        if self.extra_prefix:
            out["extraPrefix"] = self.extra_prefix
        if self.pattern:
            out["pattern"] = self.pattern
        if self.item_pattern:
            out["itemPattern"] = self.item_pattern
        if self.key_pattern:
            out["keyPattern"] = self.key_pattern
        if self.min_value is not None:
            out["min"] = self.min_value
        return out


@dataclasses.dataclass(frozen=True)
class AutomationSettingsSpec:
    name: str
    fields: tuple[SettingFieldSpec, ...]
    validate_full: Callable[[str, str, str], None]
    # Top-level sections of bools that replace all their defaults once written: a key left out is then false.
    exhaustive_sections: tuple[str, ...] = ()

    def field_map(self) -> dict[str, SettingFieldSpec]:
        return {field.key: field for field in self.fields}


def _validate_via_parse_config(parser_fn: Callable[[dict[str, Any], str], Any], err_cls: type[Exception]) -> Callable[[str, str, str], None]:
    def _validate(text: str, bot_home: str, label: str) -> None:
        try:
            data = parse_yaml(text)
        except YamlError as e:
            raise ApiError("validation_error", f"{label}: {e}") from None
        try:
            parser_fn(data, bot_home)
        except err_cls as e:
            raise ApiError("validation_error", f"{label}: {e}") from None
    return _validate


def _validate_hierophant_full(text: str, _bot_home: str, label: str) -> None:
    try:
        parse_yaml(text)
    except YamlError as e:
        raise ApiError("validation_error", f"{label}: {e}") from None
    with tempfile.TemporaryDirectory() as tmpdir:
        cfg_dir = os.path.join(tmpdir, AUTOMATIONS_REL)
        os.makedirs(cfg_dir, exist_ok=True)
        cfg_path = os.path.join(cfg_dir, "hierophant-green.yaml")
        with open(cfg_path, "w", encoding="utf-8") as f:
            f.write(text)
        try:
            _hierophant.load_config(tmpdir)
        except _hierophant.Problem as e:
            msg = str(e).replace(cfg_path, label)
            raise ApiError("validation_error", msg) from None


_HARVEST_ACTION_OPTIONS = tuple(_harvest.ACTIONS)
_HARVEST_FIX_OPTIONS = tuple(_harvest.FIX_MODES)
_HARVEST_FIELDS: tuple[SettingFieldSpec, ...] = (
    *(
        SettingFieldSpec(
            key=f"fix_status.{cause}",
            group="fix_status",
            field_type="enum",
            default=_harvest.ASK,
            options=_HARVEST_FIX_OPTIONS,
        )
        for cause in _harvest.FIX_CAUSES
    ),
    *(
        SettingFieldSpec(
            key=f"actions.{kind}",
            group="actions",
            field_type="enum",
            default=default_action,
            options=_HARVEST_ACTION_OPTIONS,
        )
        for kind, (_, default_action) in _harvest.KINDS.items()
    ),
    SettingFieldSpec(key="follow_parent_pr", group="general", field_type="bool", default=True, quote_bool=True),
    SettingFieldSpec(key="tracker.append_links", group="tracker", field_type="bool", default=False, quote_bool=True),
    SettingFieldSpec(
        key="masters.existence",
        group="masters",
        field_type="enum",
        default=_harvest.DEFAULT_MASTERS["existence"],
        options=tuple(_harvest.MASTERS["existence"]),
    ),
    SettingFieldSpec(
        key="landed_bases",
        group="general",
        field_type="string_list",
        default=("^main$",),
        empty_list_as_default=True,
    ),
    SettingFieldSpec(key="untracked_statuses", group="general", field_type="string_list", default=()),
    SettingFieldSpec(
        key="ask_from",
        group="general",
        field_type="string",
        default="",
        pattern=r"^\d{4}-\d{2}-\d{2}$",
    ),
    SettingFieldSpec(key="tracker.scope.view_url", group="tracker", field_type="string", default="", required=True),
    SettingFieldSpec(key="tracker.url_properties", group="tracker", field_type="string_list", default=()),
    SettingFieldSpec(key="state_dir", group="general", field_type="string", default=_harvest.DEFAULT_STATE_DIR),
)

_CRAZY_DIAMOND_FIELDS: tuple[SettingFieldSpec, ...] = (
    SettingFieldSpec(
        key="repositories",
        group="general",
        field_type="string_list",
        default=(),
        required=True,
        item_pattern=f"^{_crazy_diamond.REPO_RE}$",
        quote_string=False,
    ),
    *(
        SettingFieldSpec(
            key=f"actions.{kind}",
            group="actions",
            field_type="enum",
            default=_crazy_diamond.DEFAULT_ACTIONS[kind],
            options=_crazy_diamond.fixed_actions(kind),
            extra_pattern=f"^{_crazy_diamond.SKILL_ACTION_RE}$",
            extra_prefix=_crazy_diamond.SKILL_PREFIX,
            quote_string=False,
        )
        for kind in _crazy_diamond.KINDS
    ),
    SettingFieldSpec(
        key="max_parallel_workers",
        group="general",
        field_type="number",
        default=_crazy_diamond.DEFAULT_MAX_PARALLEL_WORKERS,
        min_value=1,
    ),
    SettingFieldSpec(key="exclude.drafts", group="exclude", field_type="bool", default=False, quote_bool=True),
    SettingFieldSpec(key="exclude.labels", group="exclude", field_type="string_list", default=(), quote_string=False),
    SettingFieldSpec(key="exclude.branches", group="exclude", field_type="string_list", default=(), quote_string=False),
    SettingFieldSpec(key="comment_authors", group="general", field_type="string_list", default=(), quote_string=False),
    SettingFieldSpec(
        key="round_limits.conflict",
        group="round_limits",
        field_type="number",
        default=_crazy_diamond.DEFAULT_ROUND_LIMITS["conflict"],
        min_value=1,
    ),
    SettingFieldSpec(
        key="round_limits.ci_failed",
        group="round_limits",
        field_type="number",
        default=_crazy_diamond.DEFAULT_ROUND_LIMITS["ci_failed"],
        min_value=1,
    ),
    SettingFieldSpec(
        key="round_limits.comment.machine",
        group="round_limits",
        field_type="number",
        default=_crazy_diamond.DEFAULT_ROUND_LIMITS["comment_machine"],
        min_value=1,
    ),
    SettingFieldSpec(
        key="round_limits.comment.human",
        group="round_limits",
        field_type="number",
        default=_crazy_diamond.DEFAULT_ROUND_LIMITS["comment_human"],
        min_value=1,
    ),
    SettingFieldSpec(
        key="round_limits.verifier",
        group="round_limits",
        field_type="number",
        default=_crazy_diamond.DEFAULT_ROUND_LIMITS["verifier"],
        min_value=1,
    ),
    SettingFieldSpec(
        key="round_limits.total",
        group="round_limits",
        field_type="number",
        default=_crazy_diamond.DEFAULT_ROUND_LIMITS["total"],
        min_value=1,
    ),
    SettingFieldSpec(
        key="round_limits.comment.overrides",
        group="round_limits",
        field_type="int_map",
        default={},
        key_pattern=f"^{_crazy_diamond.LOGIN_RE}$",
        min_value=1,
        normalize_key=_crazy_diamond.norm_login,
    ),
    SettingFieldSpec(
        key="verifier_artifacts_dir",
        group="general",
        field_type="string",
        default="",
        empty_removes_key=True,
    ),
    SettingFieldSpec(
        key="publish_pr_artifact",
        group="general",
        field_type="bool",
        default=_crazy_diamond.DEFAULT_PUBLISH_PR_ARTIFACT,
        quote_bool=False,
    ),
    SettingFieldSpec(
        key="state_dir",
        group="general",
        field_type="string",
        default=_crazy_diamond.DEFAULT_STATE_DIR,
    ),
)

_AEROSMITH_MERGE_OPTIONS = (_aerosmith.AUTO, _aerosmith.ASK)
_AEROSMITH_FIELDS: tuple[SettingFieldSpec, ...] = (
    SettingFieldSpec(key="repository", group="general", field_type="string", default="", required=True),
    *(
        SettingFieldSpec(
            key=f"merge.{state}",
            group="merge",
            field_type="enum",
            default=_aerosmith.DEFAULT_MERGE[state],
            options=_AEROSMITH_MERGE_OPTIONS,
        )
        for state in _aerosmith.MERGE_STATES
    ),
    SettingFieldSpec(key="jev.enabled", group="jev", field_type="bool", default=False, quote_bool=False),
    SettingFieldSpec(
        key="jev.timeout_seconds",
        group="jev",
        field_type="number",
        default=_aerosmith.JEV_TIMEOUT_SECONDS,
        min_value=1,
    ),
    SettingFieldSpec(key="jev.api_key_file", group="jev", field_type="string", default=_aerosmith.JEV_KEY_FILE),
    SettingFieldSpec(
        key="max_parallel_workers",
        group="general",
        field_type="number",
        default=_aerosmith.DEFAULT_MAX_PARALLEL_WORKERS,
        min_value=1,
    ),
    SettingFieldSpec(key="post_fix_comments", group="general", field_type="bool", default=False, quote_bool=False),
    SettingFieldSpec(key="notion.exclude_statuses", group="notion", field_type="string_list", default=(), quote_string=False),
    SettingFieldSpec(key="notion.url_properties", group="notion", field_type="string_list", default=()),
    SettingFieldSpec(key="notion.data_source_id", group="notion", field_type="string", default="", required=True),
    SettingFieldSpec(key="notion.assignee_user_id", group="notion", field_type="string", default="", required=True),
    SettingFieldSpec(key="adapter", group="general", field_type="string", default=""),
    SettingFieldSpec(key="state_dir", group="general", field_type="string", default=_aerosmith.DEFAULT_STATE_DIR),
)

_HIEROPHANT_FIELDS: tuple[SettingFieldSpec, ...] = (
    SettingFieldSpec(key="reply_to_owner", group="general", field_type="bool", default=False, quote_bool=True),
    SettingFieldSpec(key="ignore_users", group="general", field_type="string_list", default=()),
    SettingFieldSpec(
        key="max_active",
        group="general",
        field_type="number",
        default=_hierophant.DEFAULT_MAX_ACTIVE,
        min_value=1,
        quote_number=True,
    ),
    SettingFieldSpec(
        key="poll.quiet_after",
        group="poll",
        field_type="string",
        default="5m",
        pattern=r"^\d+[mhd]$",
    ),
    SettingFieldSpec(
        key="poll.quiet_every",
        group="poll",
        field_type="string",
        default="5m",
        pattern=r"^\d+[mhd]$",
    ),
    SettingFieldSpec(key="slack.codex.home", group="slack", field_type="string", default=""),
)

_MOODY_BLUES_FIELDS: tuple[SettingFieldSpec, ...] = (
    SettingFieldSpec(
        key="repositories",
        group="general",
        field_type="string_list",
        default=(),
        required=True,
        item_pattern=_moody_blues.REPO_RE.pattern,
        quote_string=False,
    ),
    *(
        SettingFieldSpec(
            key=f"checks.{check}",
            group="checks",
            field_type="bool",
            default=_moody_blues.DEFAULT_CHECKS[check],
            quote_bool=False,
        )
        for check in _moody_blues.CHECKS
    ),
    SettingFieldSpec(
        key="require_ci_green",
        group="general",
        field_type="bool",
        default=_moody_blues.DEFAULT_REQUIRE_CI_GREEN,
        quote_bool=False,
    ),
    SettingFieldSpec(key="path_globs", group="general", field_type="string_list", default=(), empty_removes_key=True),
    SettingFieldSpec(key="exclude.drafts", group="exclude", field_type="bool", default=False, quote_bool=True),
    SettingFieldSpec(key="exclude.labels", group="exclude", field_type="string_list", default=(), quote_string=False),
    SettingFieldSpec(key="exclude.branches", group="exclude", field_type="string_list", default=(), quote_string=False),
    SettingFieldSpec(
        key="max_parallel_workers",
        group="general",
        field_type="number",
        default=_moody_blues.DEFAULT_MAX_PARALLEL_WORKERS,
        min_value=1,
    ),
    SettingFieldSpec(
        key="crazy_diamond_outlook",
        group="general",
        field_type="string",
        default="",
        empty_removes_key=True,
    ),
    SettingFieldSpec(
        key="publish_pr_artifact",
        group="general",
        field_type="bool",
        default=_moody_blues.DEFAULT_PUBLISH_PR_ARTIFACT,
        quote_bool=False,
    ),
    SettingFieldSpec(
        key="artifacts_dir",
        group="general",
        field_type="string",
        default=_moody_blues.DEFAULT_ARTIFACTS_DIR,
        required=True,
    ),
    SettingFieldSpec(
        key="state_dir",
        group="general",
        field_type="string",
        default=_moody_blues.DEFAULT_STATE_DIR,
        required=True,
    ),
)

AUTOMATION_SETTINGS_SPECS: dict[str, AutomationSettingsSpec] = {
    "harvest": AutomationSettingsSpec(
        name="harvest",
        fields=_HARVEST_FIELDS,
        validate_full=_validate_via_parse_config(_harvest.parse_config, _harvest.ConfigError),
    ),
    "crazy-diamond": AutomationSettingsSpec(
        name="crazy-diamond",
        fields=_CRAZY_DIAMOND_FIELDS,
        validate_full=_validate_via_parse_config(_crazy_diamond.parse_config, _crazy_diamond.ConfigError),
    ),
    "aerosmith": AutomationSettingsSpec(
        name="aerosmith",
        fields=_AEROSMITH_FIELDS,
        validate_full=_validate_via_parse_config(_aerosmith.parse_config, _aerosmith.ConfigError),
    ),
    "hierophant-green": AutomationSettingsSpec(
        name="hierophant-green",
        fields=_HIEROPHANT_FIELDS,
        validate_full=_validate_hierophant_full,
    ),
    "moody-blues": AutomationSettingsSpec(
        name="moody-blues",
        fields=_MOODY_BLUES_FIELDS,
        validate_full=_validate_via_parse_config(_moody_blues.parse_config, _moody_blues.ConfigError),
        exhaustive_sections=("checks",),
    ),
}


@dataclasses.dataclass(frozen=True)
class AutomationSpec:
    name: str
    supports_by_event: bool
    supported_events: tuple[str, ...]
    parse_raw: Callable[[Any], Any]
    to_dict: Callable[[Any], dict[str, Any]]
    override_for: Callable[[Any, str, Optional[str]], Optional[ModelSpec]]


def _worker_models_parser(parse_fn: Callable[[Any, list[str]], Any]) -> Callable[[Any], Any]:
    def _parse(value: Any) -> Any:
        problems: list[str] = []
        parsed = parse_fn(value, problems)
        if problems:
            raise ApiError("validation_error", "; ".join(problems))
        return parsed
    return _parse


def _spec_to_dict(spec: ModelSpec) -> dict[str, Any]:
    out: dict[str, Any] = {"model": spec.model, "effort": spec.effort}
    if spec.fallbacks:
        out["fallbacks"] = list(spec.fallbacks)
    if spec.min_remaining_percent is not None:
        out["minRemainingPercent"] = spec.min_remaining_percent
    return out


def _specs_map_to_dict(specs: dict[str, ModelSpec]) -> dict[str, dict[str, Any]]:
    return {agent: _spec_to_dict(spec) for agent, spec in specs.items()}


def _default_only_spec(name: str, module: Any) -> AutomationSpec:
    return AutomationSpec(
        name=name,
        supports_by_event=False,
        supported_events=(),
        parse_raw=_worker_models_parser(module.parse_worker_models),
        to_dict=lambda parsed: {"default": _specs_map_to_dict(parsed)},
        override_for=lambda parsed, agent, _event: parsed.get(agent),
    )


AUTOMATION_SPECS: dict[str, AutomationSpec] = {
    "crazy-diamond": AutomationSpec(
        name="crazy-diamond",
        supports_by_event=True,
        supported_events=tuple(_crazy_diamond.KINDS),
        parse_raw=_worker_models_parser(_crazy_diamond.parse_worker_models),
        to_dict=lambda parsed: {
            "default": _specs_map_to_dict(parsed.default),
            "by_event": {event: _specs_map_to_dict(specs) for event, specs in parsed.by_event.items()},
        },
        override_for=lambda parsed, agent, event: parsed.override_for(agent, (event,) if event else ()),
    ),
    "aerosmith": _default_only_spec("aerosmith", _aerosmith),
    "moody-blues": _default_only_spec("moody-blues", _moody_blues),
}


# ---------------------------------------------------------------- framing & IO helpers

def _emit(payload: dict[str, Any], *, framed: bool) -> None:
    if framed:
        raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        compressed = gzip.compress(raw, compresslevel=6, mtime=0)
        encoded = base64.encodebytes(compressed).decode("ascii")
        print(FRAME_BEGIN)
        print(encoded, end="")
        print(FRAME_END)
    else:
        print(json.dumps(payload, ensure_ascii=False, indent=2))


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _resolve_bots_root(arg_value: Optional[str]) -> str:
    raw = arg_value or os.environ.get("ORCA_BOTS_ROOT") or os.path.join(os.path.expanduser("~"), ".orca", "bots")
    return os.path.realpath(os.path.abspath(raw))


def _resolve_orca_cmd(arg_value: Optional[str]) -> str:
    return arg_value or os.environ.get("ORCA_CLI_COMMAND") or "orca"


def _is_within_root(real_root: str, target_path: str) -> bool:
    real_target = os.path.realpath(target_path)
    try:
        return os.path.commonpath([real_root, real_target]) == real_root and real_target != real_root
    except ValueError:
        return False


def _ensure_within_root(real_root: str, target_path: str, label: str) -> str:
    if not _is_within_root(real_root, target_path):
        raise ApiError("validation_error", f"{label}: path escapes bots root")
    return os.path.realpath(target_path)


def _validate_safe_name(value: Any, label: str) -> str:
    if not isinstance(value, str) or not value:
        raise ApiError("validation_error", f"{label}: must be a non-empty string")
    if value in (".", "..") or "/" in value or "\\" in value or "\x00" in value:
        raise ApiError("validation_error", f"{label}: invalid path segment {value!r}")
    return value


def _validate_yaml_agent_id(agent: Any, where: str) -> str:
    if not isinstance(agent, str) or not agent or any(ch.isspace() for ch in agent):
        raise ApiError("validation_error", f"{where}: agent must be a non-empty string with no whitespace")
    if agent[0] in "\"'#:" or ":" in agent:
        raise ApiError("validation_error", f"{where}: agent {agent!r} contains characters unsupported by yaml_subset")
    return agent


def _read_file_bytes(path: str) -> tuple[bool, Optional[bytes], Optional[str]]:
    """Returns (exists, raw_bytes_or_none, error_or_none)."""
    try:
        with open(path, "rb") as f:
            return True, f.read(), None
    except FileNotFoundError:
        return False, None, None
    except OSError as e:
        return True, None, f"{path}: cannot read file: {e}"


def _fsync_dir(dir_path: str) -> None:
    try:
        fd = os.open(dir_path, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


def _atomic_write_text(target_path: str, text: str) -> None:
    parent = os.path.dirname(target_path)
    existing_mode: Optional[int] = None
    try:
        existing_mode = stat.S_IMODE(os.stat(target_path).st_mode)
    except FileNotFoundError:
        existing_mode = None
    data = text.encode("utf-8")
    tmp_path: Optional[str] = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb",
            dir=parent,
            prefix=f".{os.path.basename(target_path)}.",
            suffix=".tmp",
            delete=False,
        ) as f:
            tmp_path = f.name
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        if existing_mode is not None:
            os.chmod(tmp_path, existing_mode)
        os.replace(tmp_path, target_path)
        tmp_path = None
    finally:
        if tmp_path is not None:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
    _fsync_dir(parent)


# ---------------------------------------------------------------- YAML rendering & patching

def _format_scalar(value: str) -> str:
    if _SAFE_SCALAR_RE.fullmatch(value) and not value.startswith("-"):
        return value
    return json.dumps(value, ensure_ascii=False)


def _render_model_spec_lines(agent: str, spec: ModelSpec, indent: str = "") -> list[str]:
    lines = [f"{indent}{agent}:", f"{indent}  model: {_format_scalar(spec.model)}"]
    if spec.effort is not None:
        lines.append(f"{indent}  effort: {_format_scalar(spec.effort)}")
    if spec.fallbacks:
        lines.append(f"{indent}  fallbacks:")
        for fb in spec.fallbacks:
            lines.append(f"{indent}    - {_format_scalar(fb)}")
    if spec.min_remaining_percent is not None:
        lines.append(f"{indent}  min_remaining_percent: {spec.min_remaining_percent}")
    return lines


def _render_agent_entries(agents: dict[str, ModelSpec], indent: str = "") -> list[str]:
    lines: list[str] = []
    for agent in sorted(agents):
        lines.extend(_render_model_spec_lines(agent, agents[agent], indent=indent))
    return lines


def _render_worker_models_file(agents: dict[str, ModelSpec]) -> str:
    if not agents:
        return ""
    blocks = ["\n".join(_render_model_spec_lines(agent, agents[agent])) for agent in sorted(agents)]
    return "\n\n".join(blocks) + "\n"


def _render_automation_worker_models_block(
    default_specs: dict[str, ModelSpec],
    by_event_specs: dict[str, dict[str, ModelSpec]],
    newline: str,
) -> list[str]:
    lines = ["worker_models:"]
    if default_specs:
        lines.append("  default:")
        lines.extend(_render_agent_entries(default_specs, indent="    "))
    non_empty_events = {ev: specs for ev, specs in by_event_specs.items() if specs}
    if non_empty_events:
        lines.append("  by_event:")
        for ev in sorted(non_empty_events):
            lines.append(f"    {ev}:")
            lines.extend(_render_agent_entries(non_empty_events[ev], indent="      "))
    return [line + newline for line in lines]


def _find_worker_models_block(lines: list[str]) -> Optional[tuple[int, int]]:
    """Finds (start, end) line slice of top-level `worker_models:` block, excluding trailing blanks/comments."""
    for i, line in enumerate(lines):
        stripped = line.rstrip("\r\n")
        if _WORKER_MODELS_TOP_KEY_RE.match(stripped):
            end = i + 1
            j = i + 1
            while j < len(lines):
                body = lines[j].rstrip("\r\n")
                if not body.strip():
                    j += 1
                    continue
                if body[0] in (" ", "\t"):
                    end = j + 1
                    j += 1
                    continue
                break
            return i, end
    return None


_KEY_LINE_RE = re.compile(r"^([^\"'#:][^:]*):(?:[ \t]+(.*))?$")


def _split_line_comment(raw_no_eol: str) -> tuple[str, str]:
    """Splits a line (without EOL) into (body_without_trailing_ws, trailing_ws_and_comment)."""
    quote: Optional[str] = None
    flow = False
    for i, c in enumerate(raw_no_eol):
        if quote:
            if c == quote:
                quote = None
        elif c in "\"'" and (i == 0 or raw_no_eol[i - 1] in " \t:-" or (flow and raw_no_eol[i - 1] in "[,")):
            quote = c
        elif c == "[" and i > 0 and raw_no_eol[i - 1] in " \t":
            flow = True
        elif c == "#" and (i == 0 or raw_no_eol[i - 1] in " \t"):
            body = raw_no_eol[:i].rstrip(" \t")
            return body, raw_no_eol[len(body):]
    body = raw_no_eol.rstrip(" \t")
    return body, raw_no_eol[len(body):]


def _is_blank_or_comment(line: str) -> bool:
    stripped = line.strip()
    return not stripped or stripped.startswith("#")


def _line_indent(line: str) -> int:
    body = line.rstrip("\r\n")
    return len(body) - len(body.lstrip(" "))


def _parse_key_line(line: str) -> Optional[tuple[int, str, str, str]]:
    raw = line.rstrip("\r\n")
    body, trailing = _split_line_comment(raw)
    if not body.strip():
        return None
    indent = len(body) - len(body.lstrip(" "))
    content = body[indent:]
    if content == "-" or content.startswith("- ") or content.startswith("\t"):
        return None
    m = _KEY_LINE_RE.match(content)
    if not m:
        return None
    return indent, m.group(1).strip(), (m.group(2) or "").strip(), trailing


def _find_block_children(
    lines: list[str],
    start: int,
    end: int,
    parent_indent: int,
    target_key: str,
) -> tuple[Optional[tuple[int, int, int, str, str]], int, int]:
    """Scans mapping lines [start, end) for `target_key`.

    Returns (found_or_none, child_indent, content_end) where found_or_none is
    (key_idx, val_end, key_indent, rest, trailing_ws_and_comment).
    """
    child_indent: Optional[int] = None
    content_end = start
    found: Optional[tuple[int, int, int, str, str]] = None
    i = start
    while i < end:
        line = lines[i]
        if _is_blank_or_comment(line):
            i += 1
            continue
        ind = _line_indent(line)
        if ind <= parent_indent:
            break
        if child_indent is None:
            child_indent = ind
        if ind > child_indent:
            content_end = i + 1
            i += 1
            continue
        parsed = _parse_key_line(line)
        val_end = i + 1
        j = i + 1
        while j < end:
            if _is_blank_or_comment(lines[j]):
                j += 1
                continue
            if _line_indent(lines[j]) > ind:
                val_end = j + 1
                j += 1
                continue
            break
        content_end = max(content_end, val_end)
        if found is None and parsed is not None and parsed[1] == target_key:
            found = (i, val_end, ind, parsed[2], parsed[3])
        i = j
    return found, (child_indent if child_indent is not None else parent_indent + 2), content_end


def _render_setting_value(field: SettingFieldSpec, value: Any) -> tuple[Optional[str], Optional[list[str]]]:
    if field.field_type == "bool":
        raw = "true" if value else "false"
        return (f'"{raw}"' if field.quote_bool else raw), None
    if field.field_type == "number":
        return (json.dumps(str(value)) if field.quote_number else str(value)), None
    if field.field_type in ("enum", "string"):
        if value == "":
            return '""', None
        if field.quote_string:
            return json.dumps(value, ensure_ascii=False), None
        return _format_scalar(value), None
    if field.field_type == "string_list":
        if not value:
            return "[]", None
        items = [
            json.dumps(item, ensure_ascii=False) if field.quote_string else _format_scalar(item)
            for item in value
        ]
        return None, items
    raise ApiError("validation_error", f"{field.key}: unsupported field type {field.field_type!r}")


def _build_entry_lines(
    key: str,
    indent: int,
    inline_val: Optional[str],
    list_items: Optional[list[str]],
    trailing: str,
    newline: str,
) -> list[str]:
    pad = " " * indent
    if inline_val is not None:
        return [f"{pad}{key}: {inline_val}{trailing}{newline}"]
    out = [f"{pad}{key}:{trailing}{newline}"]
    for item in list_items or []:
        out.append(f"{pad}  - {item}{newline}")
    return out


def _build_map_entry_lines(
    key: str,
    indent: int,
    map_items: list[tuple[str, int]],
    trailing: str,
    newline: str,
) -> list[str]:
    pad = " " * indent
    out = [f"{pad}{key}:{trailing}{newline}"]
    for item_key, item_val in map_items:
        out.append(f"{pad}  {item_key}: {item_val}{newline}")
    return out


def _ensure_trailing_newline(lines: list[str], idx: int, newline: str) -> None:
    if 0 < idx <= len(lines) and not lines[idx - 1].endswith(("\n", "\r\n")):
        lines[idx - 1] = lines[idx - 1] + newline


def _set_yaml_path(
    text: str,
    field: SettingFieldSpec,
    value: Any,
) -> str:
    newline = "\r\n" if "\r\n" in text else "\n"
    lines = text.splitlines(keepends=True)
    path = field.path()
    is_int_map = field.field_type == "int_map"
    map_items: list[tuple[str, int]] = (
        [(k, value[k]) for k in sorted(value)] if is_int_map else []
    )
    inline_val: Optional[str] = None
    list_items: Optional[list[str]] = None
    if not is_int_map:
        inline_val, list_items = _render_setting_value(field, value)
    removes_key = not value and (is_int_map or field.empty_removes_key)

    start, end, parent_indent = 0, len(lines), -1
    depth = 0
    while depth < len(path):
        segment = path[depth]
        found, child_indent, content_end = _find_block_children(lines, start, end, parent_indent, segment)
        is_leaf = depth == len(path) - 1
        if found is None:
            if removes_key:
                return text
            new_lines: list[str] = []
            cur_indent = child_indent
            for missing_key in path[depth:-1]:
                new_lines.append(f"{' ' * cur_indent}{missing_key}:{newline}")
                cur_indent += 2
            if is_int_map:
                new_lines.extend(_build_map_entry_lines(path[-1], cur_indent, map_items, "", newline))
            else:
                new_lines.extend(_build_entry_lines(path[-1], cur_indent, inline_val, list_items, "", newline))

            if depth == 0:
                wm_block = _find_worker_models_block(lines)
                if wm_block is not None:
                    insert_at = wm_block[0]
                    while insert_at > 0 and not lines[insert_at - 1].strip():
                        insert_at -= 1
                    _ensure_trailing_newline(lines, insert_at, newline)
                    prefix = [newline] if insert_at > 0 and lines[insert_at - 1].strip() else []
                    return "".join(lines[:insert_at] + prefix + new_lines + [newline] + lines[wm_block[0]:])
                insert_at = len(lines)
                _ensure_trailing_newline(lines, insert_at, newline)
                prefix = [newline] if insert_at > 0 and lines[insert_at - 1].strip() else []
                return "".join(lines + prefix + new_lines)

            _ensure_trailing_newline(lines, content_end, newline)
            return "".join(lines[:content_end] + new_lines + lines[content_end:])

        key_idx, val_end, key_indent, rest, trailing = found
        if is_leaf:
            if removes_key:
                replacement = [f"{' ' * key_indent}{segment}:{trailing}{newline}"] if trailing else []
            elif is_int_map:
                replacement = _build_map_entry_lines(segment, key_indent, map_items, trailing, newline)
            else:
                replacement = _build_entry_lines(segment, key_indent, inline_val, list_items, trailing, newline)
            return "".join(lines[:key_idx] + replacement + lines[val_end:])

        if rest:
            raise ApiError(
                "validation_error",
                f"{'.'.join(path[:depth + 1])}: must be a mapping",
            )
        start, end, parent_indent = key_idx + 1, val_end, key_indent
        depth += 1

    return text


def _patch_automation_settings(
    original_text: str,
    spec: AutomationSettingsSpec,
    patch: dict[str, Any],
) -> str:
    field_map = spec.field_map()
    data = parse_yaml(original_text)
    for section in spec.exhaustive_sections:
        keys = [field.key for field in spec.fields if field.path()[0] == section]
        if not isinstance(data.get(section), dict) and any(key in patch for key in keys):
            patch = {**{key: field_map[key].default for key in keys}, **patch}
    updated = original_text
    for key, value in patch.items():
        field = field_map[key]
        updated = _set_yaml_path(updated, field, value)
    return updated


def _read_yaml_path(data: dict[str, Any], path: tuple[str, ...]) -> Any:
    cur: Any = data
    for segment in path:
        if not isinstance(cur, dict):
            return None
        cur = cur.get(segment)
    return cur


def _coerce_setting_from_yaml(field: SettingFieldSpec, raw: Any) -> Any:
    if field.field_type == "bool":
        if raw is None or raw == "":
            return bool(field.default)
        text = str(raw).strip().lower()
        if text in ("true", "yes"):
            return True
        if text in ("false", "no"):
            return False
        return str(raw)
    if field.field_type == "number":
        if raw is None or raw == "":
            return field.default
        if isinstance(raw, str) and raw.isdigit():
            return int(raw)
        return raw
    if field.field_type == "enum":
        if raw is None or raw == "":
            return field.default
        return str(raw)
    if field.field_type == "string":
        if raw is None:
            return field.default
        return str(raw)
    if field.field_type == "string_list":
        if raw is None:
            return list(field.default)
        if isinstance(raw, list):
            items = [str(v) for v in raw if v is not None]
            if not items and field.empty_list_as_default:
                return list(field.default)
            return items
        return list(field.default)
    if field.field_type == "int_map":
        if not isinstance(raw, dict):
            return dict(field.default)
        out: dict[str, Any] = {}
        for raw_key, raw_val in raw.items():
            key_str = str(raw_key)
            if field.normalize_key is not None and (not field.key_pattern or re.fullmatch(field.key_pattern, key_str)):
                norm_key = field.normalize_key(key_str)
            else:
                norm_key = key_str
            dest_key = norm_key if norm_key not in out else key_str
            if isinstance(raw_val, str) and raw_val.isdigit():
                out[dest_key] = int(raw_val)
            else:
                out[dest_key] = raw_val
        return out
    return raw


def _extract_automation_settings(data: dict[str, Any], spec: AutomationSettingsSpec) -> tuple[dict[str, Any], list[str]]:
    settings: dict[str, Any] = {}
    explicit_keys: list[str] = []
    for field in spec.fields:
        raw = _read_yaml_path(data, field.path())
        section = field.path()[0]
        if raw is None and section in spec.exhaustive_sections and isinstance(data.get(section), dict):
            raw = False
        if raw is not None and raw != "":
            explicit_keys.append(field.key)
        settings[field.key] = _coerce_setting_from_yaml(field, raw)
    return settings, explicit_keys


def _validate_settings_patch(spec: AutomationSettingsSpec, raw_patch: Any) -> dict[str, Any]:
    if not isinstance(raw_patch, dict) or not raw_patch:
        raise ApiError("validation_error", "patch must be a non-empty object")
    field_map = spec.field_map()
    validated: dict[str, Any] = {}
    for key, value in raw_patch.items():
        field = field_map.get(key)
        if field is None:
            raise ApiError("validation_error", f"patch.{key}: unknown setting key for {spec.name}")
        if field.field_type == "bool":
            if not isinstance(value, bool):
                raise ApiError("validation_error", f"patch.{key}: must be a boolean")
            validated[key] = value
        elif field.field_type == "enum":
            if not isinstance(value, str):
                raise ApiError("validation_error", f"patch.{key}: must be a string")
            if value not in field.options and not (field.extra_pattern and re.fullmatch(field.extra_pattern, value)):
                allowed = ", ".join(field.options)
                extra_note = f" or match {field.extra_pattern}" if field.extra_pattern else ""
                raise ApiError("validation_error", f"patch.{key}: {value!r} must be one of {allowed}{extra_note}")
            validated[key] = value
        elif field.field_type == "number":
            if not isinstance(value, int) or isinstance(value, bool):
                raise ApiError("validation_error", f"patch.{key}: must be an integer")
            if field.min_value is not None and value < field.min_value:
                raise ApiError("validation_error", f"patch.{key}: must be >= {field.min_value}")
            validated[key] = value
        elif field.field_type == "string":
            if not isinstance(value, str):
                raise ApiError("validation_error", f"patch.{key}: must be a string")
            if field.required and not value.strip():
                raise ApiError("validation_error", f"patch.{key}: cannot be empty")
            if value and field.pattern and not re.fullmatch(field.pattern, value):
                raise ApiError("validation_error", f"patch.{key}: {value!r} does not match {field.pattern}")
            validated[key] = value
        elif field.field_type == "string_list":
            if not isinstance(value, list) or not all(isinstance(v, str) and bool(v) for v in value):
                raise ApiError("validation_error", f"patch.{key}: must be a list of non-empty strings")
            if field.required and not value:
                raise ApiError("validation_error", f"patch.{key}: list cannot be empty")
            if field.item_pattern:
                for item in value:
                    if not re.fullmatch(field.item_pattern, item):
                        raise ApiError("validation_error", f"patch.{key}: {item!r} does not match {field.item_pattern}")
            validated[key] = list(value)
        elif field.field_type == "int_map":
            if not isinstance(value, dict):
                raise ApiError("validation_error", f"patch.{key}: must be an object mapping keys to integers")
            normalized_map: dict[str, int] = {}
            seen_keys: dict[str, str] = {}
            for raw_item_key, raw_item_val in value.items():
                where = f"patch.{key}.{raw_item_key}"
                if not isinstance(raw_item_key, str) or not raw_item_key:
                    raise ApiError("validation_error", f"{where}: key must be a non-empty string")
                if field.key_pattern and not re.fullmatch(field.key_pattern, raw_item_key):
                    raise ApiError("validation_error", f"{where}: {raw_item_key!r} does not match {field.key_pattern}")
                norm_key = field.normalize_key(raw_item_key) if field.normalize_key else raw_item_key
                if norm_key in seen_keys:
                    raise ApiError(
                        "validation_error",
                        f"{where}: duplicate key {norm_key!r} (conflicts with {seen_keys[norm_key]!r})",
                    )
                if not isinstance(raw_item_val, int) or isinstance(raw_item_val, bool):
                    raise ApiError("validation_error", f"{where}: must be an integer")
                if field.min_value is not None and raw_item_val < field.min_value:
                    raise ApiError("validation_error", f"{where}: must be >= {field.min_value}")
                seen_keys[norm_key] = raw_item_key
                normalized_map[norm_key] = raw_item_val
            validated[key] = normalized_map
    return validated


def _patch_automation_worker_models(
    original_text: str,
    default_specs: dict[str, ModelSpec],
    by_event_specs: dict[str, dict[str, ModelSpec]],
) -> str:
    newline = "\r\n" if "\r\n" in original_text else "\n"
    lines = original_text.splitlines(keepends=True)
    has_content = bool(default_specs) or any(by_event_specs.values())
    found = _find_worker_models_block(lines)

    if not has_content:
        if found is None:
            return original_text
        start, end = found
        # Drop trailing blank lines immediately before a deleted EOF block, or collapse double blank lines.
        if end == len(lines):
            while start > 0 and not lines[start - 1].strip():
                start -= 1
            new_lines = lines[:start]
        else:
            if start > 0 and not lines[start - 1].strip() and not lines[end].strip():
                end += 1
            new_lines = lines[:start] + lines[end:]
        return "".join(new_lines)

    block_lines = _render_automation_worker_models_block(default_specs, by_event_specs, newline)
    if found is not None:
        start, end = found
        return "".join(lines[:start] + block_lines + lines[end:])

    if not lines:
        return "".join(block_lines)
    prefix = list(lines)
    if not prefix[-1].endswith(("\n", "\r\n")):
        prefix[-1] = prefix[-1] + newline
    if prefix[-1].strip():
        prefix.append(newline)
    return "".join(prefix + block_lines)


# ---------------------------------------------------------------- payload validation

_PAYLOAD_ENTRY_KEYS = ("model", "effort", "fallbacks", "minRemainingPercent")


def _parse_agent_specs_payload(raw_agents: Any, where: str) -> dict[str, ModelSpec]:
    if raw_agents is None:
        return {}
    if not isinstance(raw_agents, dict):
        raise ApiError("validation_error", f"{where}: must be a mapping")
    specs: dict[str, ModelSpec] = {}
    for agent, entry in raw_agents.items():
        agent_where = f"{where}.{agent}"
        _validate_yaml_agent_id(agent, agent_where)
        if not isinstance(entry, dict):
            raise ApiError(
                "validation_error",
                f"{agent_where}: must be a mapping with keys {list(_PAYLOAD_ENTRY_KEYS)}",
            )
        unknown = sorted(k for k in entry if k not in _PAYLOAD_ENTRY_KEYS)
        if unknown:
            raise ApiError(
                "validation_error",
                f"{agent_where}: unknown keys {unknown}; allowed keys are {list(_PAYLOAD_ENTRY_KEYS)}",
            )
        if "model" not in entry:
            raise ApiError("validation_error", f"{agent_where}: missing required key 'model'")
        model = entry["model"]
        if not isinstance(model, str) or not model.strip():
            raise ApiError("validation_error", f"{agent_where}.model: must be a non-empty string")
        effort: Optional[str] = None
        if "effort" in entry and entry["effort"] is not None:
            raw_effort = entry["effort"]
            if not isinstance(raw_effort, str) or not raw_effort.strip():
                raise ApiError("validation_error", f"{agent_where}.effort: must be a non-empty string")
            if agent in NO_EFFORT_AGENTS:
                raise ApiError(
                    "validation_error",
                    f"{agent_where}.effort: agent {agent!r} does not accept --effort; encode effort in model ID instead",
                )
            effort = raw_effort
        fallbacks: tuple[str, ...] = ()
        min_remaining_percent: Optional[int] = None
        try:
            if "fallbacks" in entry and entry["fallbacks"] is not None:
                fallbacks = parse_fallbacks(entry["fallbacks"], f"{agent_where}.fallbacks")
            if "minRemainingPercent" in entry and entry["minRemainingPercent"] is not None:
                min_remaining_percent = parse_min_remaining_percent(
                    entry["minRemainingPercent"],
                    f"{agent_where}.minRemainingPercent",
                    allow_numeric_str=False,
                )
            validate_fallback_fields(agent, model, fallbacks, min_remaining_percent, agent_where)
        except WorkerModelError as e:
            raise ApiError("validation_error", str(e)) from None
        specs[agent] = ModelSpec(
            model=model,
            effort=effort,
            fallbacks=fallbacks,
            min_remaining_percent=min_remaining_percent,
        )
    return specs


def _validate_worker_models_file_text(text: str, label: str) -> None:
    if not text.strip():
        return
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp_path = os.path.join(tmpdir, "worker-models.yaml")
        with open(tmp_path, "w", encoding="utf-8") as f:
            f.write(text)
        try:
            load_worker_models(tmp_path)
        except WorkerModelError as e:
            msg = str(e).replace(tmp_path, label)
            raise ApiError("validation_error", msg) from None


def _validate_automation_file_text(text: str, spec: AutomationSpec, label: str) -> None:
    try:
        parsed = parse_yaml(text)
    except YamlError as e:
        raise ApiError("validation_error", f"{label}: {e}") from None
    spec.parse_raw(parsed.get("worker_models"))


# ---------------------------------------------------------------- snapshot builders

def _read_worker_models_state(real_root: str, path: str) -> dict[str, Any]:
    if not _is_within_root(real_root, path):
        return {
            "exists": os.path.lexists(path),
            "path": path,
            "sha256": None,
            "raw": "",
            "agents": {},
            "error": f"{path}: path escapes bots root",
        }
    exists, raw_bytes, read_err = _read_file_bytes(path)
    if not exists:
        return {
            "exists": False,
            "path": path,
            "sha256": None,
            "raw": "",
            "agents": {},
            "error": None,
        }
    if read_err is not None or raw_bytes is None:
        return {
            "exists": True,
            "path": path,
            "sha256": None,
            "raw": "",
            "agents": {},
            "error": read_err,
        }
    sha = _sha256_bytes(raw_bytes)
    try:
        raw_text = raw_bytes.decode("utf-8")
    except UnicodeDecodeError as e:
        return {
            "exists": True,
            "path": path,
            "sha256": sha,
            "raw": "",
            "agents": {},
            "error": f"{path}: cannot decode UTF-8: {e}",
        }
    try:
        specs = load_worker_models(path)
    except WorkerModelError as e:
        return {
            "exists": True,
            "path": path,
            "sha256": sha,
            "raw": raw_text,
            "agents": {},
            "error": str(e),
        }
    return {
        "exists": True,
        "path": path,
        "sha256": sha,
        "raw": raw_text,
        "agents": _specs_map_to_dict(specs),
        "error": None,
    }


def _winning_spec_dict(
    source: str,
    agent: str,
    global_agents: dict[str, Any],
    bot_agents: dict[str, Any],
    override_spec: Optional[ModelSpec],
) -> Optional[dict[str, Any]]:
    if source == "override":
        return _spec_to_dict(override_spec) if override_spec is not None else None
    if source == "bot":
        return bot_agents.get(agent)
    if source == "global":
        return global_agents.get(agent)
    return None


def _resolved_to_effective(resolved: Any, source_spec: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    out = resolved.to_dict()
    out["worker_start_args"] = format_worker_start_args(resolved)
    if source_spec is not None and "fallbacks" in source_spec:
        out["fallbacks"] = list(source_spec["fallbacks"])
        if "minRemainingPercent" in source_spec:
            out["minRemainingPercent"] = source_spec["minRemainingPercent"]
    return out


def _read_bot_json(real_root: str, bot_dir_path: str) -> tuple[Optional[str], Optional[str], Optional[str]]:
    """Returns (name, agent, error)."""
    bot_json_path = os.path.join(bot_dir_path, BOT_JSON_REL)
    if not _is_within_root(real_root, bot_json_path):
        return None, None, f"{bot_json_path}: path escapes bots root"
    exists, raw_bytes, read_err = _read_file_bytes(bot_json_path)
    if not exists or read_err is not None or raw_bytes is None:
        return None, None, read_err or f"{bot_json_path}: missing bot.json"
    try:
        data = json.loads(raw_bytes.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as e:
        return None, None, f"{bot_json_path}: invalid JSON: {e}"
    if not isinstance(data, dict):
        return None, None, f"{bot_json_path}: expected a JSON object"
    name = data.get("name") if isinstance(data.get("name"), str) and data["name"].strip() else None
    agent = data.get("agent")
    if not isinstance(agent, str) or not agent or any(ch.isspace() for ch in agent):
        return name, None, f"{bot_json_path}: 'agent' must be a non-empty string with no whitespace"
    return name, agent, None


def _read_automation_entry(real_root: str, file_path: str, bot_home: str) -> tuple[dict[str, Any], Optional[Any]]:
    file_name = os.path.basename(file_path)
    name = file_name[:-5]
    spec = AUTOMATION_SPECS.get(name)
    settings_spec = AUTOMATION_SETTINGS_SPECS.get(name)
    entry: dict[str, Any] = {
        "name": name,
        "fileName": file_name,
        "path": file_path,
        "sha256": None,
        "supportsWorkerModels": spec is not None,
        "supportsByEvent": spec.supports_by_event if spec else False,
        "supportedEvents": list(spec.supported_events) if spec else [],
        "workerModels": None,
        "supportsSettings": settings_spec is not None,
        "settings": None,
        "settingsExplicitKeys": None,
        "settingsSchema": [f.to_schema_dict() for f in settings_spec.fields] if settings_spec else None,
        "settingsError": None,
        "error": None,
    }
    if not _is_within_root(real_root, file_path):
        entry["error"] = f"{file_path}: path escapes bots root"
        return entry, None
    exists, raw_bytes, read_err = _read_file_bytes(file_path)
    if not exists or read_err is not None or raw_bytes is None:
        entry["error"] = read_err or f"{file_path}: file missing"
        return entry, None
    entry["sha256"] = _sha256_bytes(raw_bytes)
    if spec is None and settings_spec is None:
        return entry, None
    try:
        text = raw_bytes.decode("utf-8")
        data = parse_yaml(text)
    except (UnicodeDecodeError, YamlError) as e:
        entry["error"] = f"{file_path}: {e}"
        return entry, None
    if settings_spec is not None:
        settings, explicit_keys = _extract_automation_settings(data, settings_spec)
        entry["settings"] = settings
        entry["settingsExplicitKeys"] = explicit_keys
        try:
            settings_spec.validate_full(text, bot_home, file_path)
        except ApiError as e:
            entry["settingsError"] = e.message
    if spec is None:
        return entry, None
    try:
        parsed = spec.parse_raw(data.get("worker_models"))
    except ApiError as e:
        entry["error"] = f"{file_path}: {e.message}"
        return entry, None
    entry["workerModels"] = spec.to_dict(parsed)
    return entry, parsed


def _build_effective_for_bot(
    agent: Optional[str],
    agent_error: Optional[str],
    bot_home: str,
    real_root: str,
    global_agents: dict[str, Any],
    bot_agents: dict[str, Any],
    parsed_automations: dict[str, tuple[AutomationSpec, Any, Optional[str]]],
) -> dict[str, Any]:
    if agent is None:
        err = {"error": agent_error or "missing agent"}
        auto_eff = {name: {"default": err} for name in parsed_automations}
        return {"default": err, "automations": auto_eff}

    try:
        default_resolved = resolve_worker_model(
            agent, bot_home=bot_home, bots_root=real_root, check_quota=False
        )
        default_spec = _winning_spec_dict(default_resolved.source, agent, global_agents, bot_agents, None)
        default_eff = _resolved_to_effective(default_resolved, default_spec)
    except WorkerModelError as e:
        default_eff = {"agent": agent, "error": str(e)}

    auto_eff: dict[str, Any] = {}
    for name, (spec, parsed, parse_error) in parsed_automations.items():
        if parse_error is not None or parsed is None:
            auto_eff[name] = {"default": {"agent": agent, "error": parse_error or "invalid automation config"}}
            continue
        try:
            override_spec = spec.override_for(parsed, agent, None)
            res = resolve_worker_model(
                agent,
                bot_home=bot_home,
                bots_root=real_root,
                override=override_spec,
                check_quota=False,
            )
            win_spec = _winning_spec_dict(res.source, agent, global_agents, bot_agents, override_spec)
            item: dict[str, Any] = {"default": _resolved_to_effective(res, win_spec)}
        except WorkerModelError as e:
            item = {"default": {"agent": agent, "error": str(e)}}
        if spec.supports_by_event:
            by_event: dict[str, Any] = {}
            for ev in spec.supported_events:
                try:
                    ev_override = spec.override_for(parsed, agent, ev)
                    ev_res = resolve_worker_model(
                        agent,
                        bot_home=bot_home,
                        bots_root=real_root,
                        override=ev_override,
                        check_quota=False,
                    )
                    ev_win_spec = _winning_spec_dict(ev_res.source, agent, global_agents, bot_agents, ev_override)
                    by_event[ev] = _resolved_to_effective(ev_res, ev_win_spec)
                except WorkerModelError as e:
                    by_event[ev] = {"agent": agent, "error": str(e)}
            item["by_event"] = by_event
        auto_eff[name] = item

    return {"default": default_eff, "automations": auto_eff}


def _normalize_catalog_models(agent: str, raw_models: list[Any]) -> tuple[bool, list[dict[str, Any]]]:
    supports_effort = agent not in NO_EFFORT_AGENTS
    models: list[dict[str, Any]] = []
    for raw in raw_models:
        if not isinstance(raw, dict):
            continue
        model_id = raw.get("id")
        if not isinstance(model_id, str) or not model_id:
            continue
        label = raw.get("label") if isinstance(raw.get("label"), str) and raw["label"] else model_id
        is_default = bool(raw.get("isDefault"))
        default_effort = raw.get("defaultEffort") if isinstance(raw.get("defaultEffort"), str) else None
        raw_efforts = raw.get("efforts") if isinstance(raw.get("efforts"), list) else []
        efforts = [
            {"value": e["value"], "label": e["label"] if isinstance(e.get("label"), str) and e["label"] else e["value"]}
            for e in raw_efforts
            if isinstance(e, dict) and isinstance(e.get("value"), str) and e["value"]
        ]
        if supports_effort:
            models.append({
                "id": model_id,
                "label": label,
                "isDefault": is_default,
                "efforts": efforts,
                "defaultEffort": default_effort,
            })
        elif efforts:
            for eff in efforts:
                models.append({
                    "id": f"{model_id}-{eff['value']}",
                    "label": f"{label} ({eff['label']})",
                    "isDefault": bool(is_default and eff["value"] == default_effort),
                    "efforts": [],
                    "defaultEffort": None,
                })
        else:
            models.append({
                "id": model_id,
                "label": label,
                "isDefault": is_default,
                "efforts": [],
                "defaultEffort": None,
            })
    return supports_effort, models


def _fetch_agent_catalog(orca_cmd: str, agent: str) -> dict[str, Any]:
    cmd = [orca_cmd, "agent", "models", "--agent", agent, "--json"]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=CATALOG_TIMEOUT_SECONDS)
    except (OSError, subprocess.SubprocessError) as e:
        return {"ok": False, "error": f"failed to run {orca_cmd!r}: {e}"}
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip()
        return {"ok": False, "error": detail or f"{orca_cmd} exited {proc.returncode}"}
    try:
        envelope = json.loads(proc.stdout)
    except ValueError as e:
        return {"ok": False, "error": f"invalid JSON from {orca_cmd}: {e}"}
    if not isinstance(envelope, dict) or envelope.get("ok") is not True:
        err = envelope.get("error") if isinstance(envelope, dict) else None
        return {"ok": False, "error": str(err or f"unexpected response from {orca_cmd}")}
    result = envelope.get("result")
    raw_models = result.get("models") if isinstance(result, dict) else None
    if not isinstance(raw_models, list):
        return {"ok": False, "error": f"missing result.models from {orca_cmd}"}
    supports_effort, models = _normalize_catalog_models(agent, raw_models)
    return {
        "ok": True,
        "supportsEffort": supports_effort,
        "models": models,
    }


def build_snapshot(bots_root: str, *, orca_cmd: str, skip_catalog: bool) -> dict[str, Any]:
    real_root = os.path.realpath(bots_root)
    global_path = os.path.join(real_root, GLOBAL_CONFIG_REL)
    global_state = _read_worker_models_state(real_root, global_path)

    bots: list[dict[str, Any]] = []
    catalog_agents: list[str] = list(DEFAULT_CATALOG_AGENTS)

    if os.path.isdir(real_root):
        try:
            entries = sorted(os.listdir(real_root))
        except OSError:
            entries = []
        for entry_name in entries:
            if entry_name == "_orca":
                continue
            bot_dir = os.path.join(real_root, entry_name)
            if not _is_within_root(real_root, bot_dir) or not os.path.isdir(bot_dir):
                continue
            if not os.path.lexists(os.path.join(bot_dir, BOT_JSON_REL)):
                continue
            real_bot_dir = os.path.realpath(bot_dir)
            bot_name, agent, agent_error = _read_bot_json(real_root, real_bot_dir)
            if agent and agent not in catalog_agents:
                catalog_agents.append(agent)
            bot_wm = _read_worker_models_state(real_root, os.path.join(real_bot_dir, BOT_CONFIG_REL))

            automations: list[dict[str, Any]] = []
            parsed_automations: dict[str, tuple[AutomationSpec, Any, Optional[str]]] = {}
            auto_dir = os.path.join(real_bot_dir, AUTOMATIONS_REL)
            if _is_within_root(real_root, auto_dir) and os.path.isdir(auto_dir):
                try:
                    auto_files = sorted(os.listdir(auto_dir))
                except OSError:
                    auto_files = []
                for fname in auto_files:
                    if not fname.endswith(".yaml"):
                        continue
                    fpath = os.path.join(auto_dir, fname)
                    if os.path.isdir(fpath) and not os.path.islink(fpath):
                        continue
                    auto_entry, parsed = _read_automation_entry(real_root, fpath, real_bot_dir)
                    automations.append(auto_entry)
                    if auto_entry["supportsWorkerModels"]:
                        parsed_automations[auto_entry["name"]] = (
                            AUTOMATION_SPECS[auto_entry["name"]],
                            parsed,
                            auto_entry["error"],
                        )

            effective = _build_effective_for_bot(
                agent,
                agent_error,
                real_bot_dir,
                real_root,
                global_state["agents"],
                bot_wm["agents"],
                parsed_automations,
            )
            bot_record: dict[str, Any] = {
                "dirName": entry_name,
                "name": bot_name or entry_name,
                "agent": agent,
                "workerModels": bot_wm,
                "automations": automations,
                "effective": effective,
            }
            if agent_error is not None:
                bot_record["agentError"] = agent_error
            bots.append(bot_record)

    catalog: dict[str, Any] = {}
    if not skip_catalog:
        for agent in catalog_agents:
            catalog[agent] = _fetch_agent_catalog(orca_cmd, agent)

    return {
        "ok": True,
        "botsRoot": real_root,
        "globalWorkerModels": global_state,
        "bots": bots,
        "catalog": catalog,
    }


# ---------------------------------------------------------------- preview & save

def _load_payload(args: argparse.Namespace) -> dict[str, Any]:
    if args.payload_file and args.payload_b64:
        raise ApiError("validation_error", "pass at most one of --payload-file and --payload-b64")
    if args.payload_file:
        try:
            with open(args.payload_file, encoding="utf-8") as f:
                raw_text = f.read()
        except (OSError, UnicodeDecodeError) as e:
            raise ApiError("validation_error", f"cannot read --payload-file: {e}") from None
    elif args.payload_b64 is not None:
        try:
            raw_text = base64.b64decode(args.payload_b64.encode("ascii"), validate=True).decode("utf-8")
        except (ValueError, UnicodeDecodeError) as e:
            raise ApiError("validation_error", f"invalid --payload-b64: {e}") from None
    else:
        raw_text = sys.stdin.read()
    try:
        payload = json.loads(raw_text)
    except ValueError as e:
        raise ApiError("validation_error", f"invalid JSON payload: {e}") from None
    if not isinstance(payload, dict):
        raise ApiError("validation_error", "payload must be a JSON object")
    return payload


def _parse_expected_sha(payload: dict[str, Any]) -> Optional[str]:
    if "expectedSha256" not in payload:
        raise ApiError("validation_error", "payload is missing required key 'expectedSha256'")
    val = payload["expectedSha256"]
    if val is None:
        return None
    if not isinstance(val, str) or not _SHA256_RE.fullmatch(val):
        raise ApiError("validation_error", "expectedSha256 must be a 64-character lowercase hex SHA-256 or null")
    return val


def _resolve_target_path(
    real_root: str,
    target: Any,
) -> tuple[str, dict[str, str], Optional[AutomationSpec], Optional[AutomationSettingsSpec]]:
    if not isinstance(target, dict):
        raise ApiError("validation_error", "payload.target must be an object")
    kind = target.get("kind")
    if kind == "global_worker_models":
        path = _ensure_within_root(real_root, os.path.join(real_root, GLOBAL_CONFIG_REL), "global_worker_models")
        return path, {"kind": kind}, None, None

    if kind == "bot_worker_models":
        bot_dir = _validate_safe_name(target.get("botDir"), "target.botDir")
        if bot_dir == "_orca":
            raise ApiError("validation_error", "target.botDir: '_orca' is reserved")
        bot_path = _ensure_within_root(real_root, os.path.join(real_root, bot_dir), "target.botDir")
        if not os.path.isdir(bot_path):
            raise ApiError("validation_error", f"bot directory does not exist: {bot_dir}")
        if not os.path.lexists(os.path.join(bot_path, BOT_JSON_REL)):
            raise ApiError("validation_error", f"bot.json does not exist in: {bot_dir}")
        path = _ensure_within_root(real_root, os.path.join(bot_path, BOT_CONFIG_REL), "bot_worker_models")
        return path, {"kind": kind, "botDir": bot_dir}, None, None

    if kind == "automation_worker_models":
        bot_dir = _validate_safe_name(target.get("botDir"), "target.botDir")
        if bot_dir == "_orca":
            raise ApiError("validation_error", "target.botDir: '_orca' is reserved")
        auto_name = _validate_safe_name(target.get("automation"), "target.automation")
        spec = AUTOMATION_SPECS.get(auto_name)
        if spec is None:
            raise ApiError(
                "validation_error",
                f"target.automation: {auto_name!r} does not support worker_models editing "
                f"(supported: {', '.join(sorted(AUTOMATION_SPECS))})",
            )
        bot_path = _ensure_within_root(real_root, os.path.join(real_root, bot_dir), "target.botDir")
        if not os.path.isdir(bot_path):
            raise ApiError("validation_error", f"bot directory does not exist: {bot_dir}")
        auto_path = _ensure_within_root(
            real_root,
            os.path.join(bot_path, AUTOMATIONS_REL, f"{auto_name}.yaml"),
            "automation_worker_models",
        )
        return auto_path, {"kind": kind, "botDir": bot_dir, "automation": auto_name}, spec, None

    if kind == "automation_settings":
        bot_dir = _validate_safe_name(target.get("botDir"), "target.botDir")
        if bot_dir == "_orca":
            raise ApiError("validation_error", "target.botDir: '_orca' is reserved")
        auto_name = _validate_safe_name(target.get("automation"), "target.automation")
        settings_spec = AUTOMATION_SETTINGS_SPECS.get(auto_name)
        if settings_spec is None:
            raise ApiError(
                "validation_error",
                f"target.automation: {auto_name!r} does not support settings editing "
                f"(supported: {', '.join(sorted(AUTOMATION_SETTINGS_SPECS))})",
            )
        bot_path = _ensure_within_root(real_root, os.path.join(real_root, bot_dir), "target.botDir")
        if not os.path.isdir(bot_path):
            raise ApiError("validation_error", f"bot directory does not exist: {bot_dir}")
        auto_path = _ensure_within_root(
            real_root,
            os.path.join(bot_path, AUTOMATIONS_REL, f"{auto_name}.yaml"),
            "automation_settings",
        )
        return auto_path, {"kind": kind, "botDir": bot_dir, "automation": auto_name}, None, settings_spec

    raise ApiError("validation_error", f"target.kind: unsupported kind {kind!r}")


def _make_diff(old_text: Optional[str], new_text: Optional[str], display_path: str) -> str:
    from_file = "/dev/null" if old_text is None else f"a/{display_path}"
    to_file = "/dev/null" if new_text is None else f"b/{display_path}"
    old_lines = [] if old_text is None else old_text.splitlines(keepends=True)
    new_lines = [] if new_text is None else new_text.splitlines(keepends=True)
    return "".join(difflib.unified_diff(old_lines, new_lines, fromfile=from_file, tofile=to_file))


def _prepare_edit(
    real_root: str,
    payload: dict[str, Any],
) -> tuple[str, dict[str, str], str, Optional[str], Optional[str], Optional[str], Optional[str]]:
    """Validates payload, checks optimistic lock, generates and validates next content.

    Returns (target_path, normalized_target, action, prev_sha, next_sha, diff, new_text).
    """
    expected_sha = _parse_expected_sha(payload)
    target_path, norm_target, auto_spec, settings_spec = _resolve_target_path(real_root, payload.get("target"))

    exists, raw_bytes, read_err = _read_file_bytes(target_path)
    if read_err is not None:
        raise ApiError("validation_error", read_err)
    prev_sha = _sha256_bytes(raw_bytes) if exists and raw_bytes is not None else None

    if prev_sha != expected_sha:
        raise ApiError(
            "conflict",
            "file changed on disk since snapshot was loaded",
            {"expectedSha256": expected_sha, "currentSha256": prev_sha, "path": target_path},
        )

    old_text: Optional[str] = None
    if exists and raw_bytes is not None:
        try:
            old_text = raw_bytes.decode("utf-8")
        except UnicodeDecodeError as e:
            raise ApiError("validation_error", f"{target_path}: cannot decode UTF-8: {e}") from None

    kind = norm_target["kind"]
    rel_display = os.path.relpath(target_path, real_root)

    if kind in ("global_worker_models", "bot_worker_models"):
        if "agents" not in payload:
            raise ApiError("validation_error", "payload is missing required key 'agents'")
        specs = _parse_agent_specs_payload(payload["agents"], "agents")
        delete_when_empty = payload.get("deleteWhenEmpty", False)
        if not isinstance(delete_when_empty, bool):
            raise ApiError("validation_error", "deleteWhenEmpty must be a boolean")
        if not specs and kind == "bot_worker_models" and delete_when_empty:
            new_text: Optional[str] = None
        else:
            new_text = _render_worker_models_file(specs)
            _validate_worker_models_file_text(new_text, target_path)
    elif kind == "automation_settings":
        assert settings_spec is not None
        if not exists or old_text is None:
            raise ApiError("validation_error", f"automation config does not exist: {target_path}")
        try:
            parse_yaml(old_text)
        except YamlError as e:
            raise ApiError("validation_error", f"{target_path}: {e}") from None
        patch = _validate_settings_patch(settings_spec, payload.get("patch"))
        new_text = _patch_automation_settings(old_text, settings_spec, patch)
        bot_path = _ensure_within_root(real_root, os.path.join(real_root, norm_target["botDir"]), "target.botDir")
        settings_spec.validate_full(new_text, bot_path, target_path)
    else:
        assert auto_spec is not None
        if not exists or old_text is None:
            raise ApiError("validation_error", f"automation config does not exist: {target_path}")
        raw_wm = payload.get("workerModels")
        if raw_wm is None:
            default_specs: dict[str, ModelSpec] = {}
            by_event_specs: dict[str, dict[str, ModelSpec]] = {}
        elif not isinstance(raw_wm, dict):
            raise ApiError("validation_error", "workerModels must be an object or null")
        else:
            allowed_keys = ("default", "by_event") if auto_spec.supports_by_event else ("default",)
            unknown = sorted(k for k in raw_wm if k not in allowed_keys)
            if unknown:
                raise ApiError(
                    "validation_error",
                    f"workerModels: unknown keys {unknown}; allowed keys are {list(allowed_keys)}",
                )
            default_specs = _parse_agent_specs_payload(raw_wm.get("default"), "workerModels.default")
            by_event_specs = {}
            raw_by_event = raw_wm.get("by_event")
            if raw_by_event is not None:
                if not isinstance(raw_by_event, dict):
                    raise ApiError("validation_error", "workerModels.by_event must be a mapping")
                for event_name, raw_agents in raw_by_event.items():
                    if event_name not in auto_spec.supported_events:
                        raise ApiError(
                            "validation_error",
                            f"workerModels.by_event.{event_name}: unknown event; "
                            f"allowed events are {list(auto_spec.supported_events)}",
                        )
                    parsed_ev = _parse_agent_specs_payload(raw_agents, f"workerModels.by_event.{event_name}")
                    if parsed_ev:
                        by_event_specs[event_name] = parsed_ev
        new_text = _patch_automation_worker_models(old_text, default_specs, by_event_specs)
        _validate_automation_file_text(new_text, auto_spec, target_path)

    next_sha = _sha256_bytes(new_text.encode("utf-8")) if new_text is not None else None
    if new_text is None:
        action = "delete" if exists else "noop"
    elif exists and new_text == old_text:
        action = "noop"
    else:
        action = "write"
    diff = _make_diff(old_text, new_text if action != "delete" else None, rel_display)
    return target_path, norm_target, action, prev_sha, next_sha, diff, new_text


# ---------------------------------------------------------------- CLI

def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="bot_config_api.py",
        description="JSON CLI backend for Orca bot worker model configs.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_snap = sub.add_parser("snapshot", help="Read bot worker model configs, effective values, and catalog.")
    p_snap.add_argument("--bots-root", default=None, metavar="DIR")
    p_snap.add_argument("--orca-cmd", default=None, metavar="CMD")
    p_snap.add_argument("--skip-catalog", action="store_true")
    p_snap.add_argument("--framed", action="store_true")

    for name, help_text in (
        ("preview", "Validate an edit and print the unified diff without writing."),
        ("save", "Validate an edit, atomically save it, and return the updated snapshot."),
    ):
        p = sub.add_parser(name, help=help_text)
        p.add_argument("--bots-root", default=None, metavar="DIR")
        p.add_argument("--orca-cmd", default=None, metavar="CMD")
        p.add_argument("--payload-file", default=None, metavar="PATH")
        p.add_argument("--payload-b64", default=None, metavar="BASE64")
        p.add_argument("--skip-catalog", action="store_true")
        p.add_argument("--framed", action="store_true")

    return parser


def main(argv: Optional[list[str]] = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    framed = bool(args.framed)
    try:
        bots_root = _resolve_bots_root(args.bots_root)
        orca_cmd = _resolve_orca_cmd(args.orca_cmd)

        if args.command == "snapshot":
            result = build_snapshot(bots_root, orca_cmd=orca_cmd, skip_catalog=args.skip_catalog)
            _emit(result, framed=framed)
            return 0

        payload = _load_payload(args)
        target_path, norm_target, action, prev_sha, next_sha, diff, new_text = _prepare_edit(bots_root, payload)

        if args.command == "preview":
            _emit({
                "ok": True,
                "action": action,
                "path": target_path,
                "target": norm_target,
                "previousSha256": prev_sha,
                "nextSha256": next_sha,
                "changed": action != "noop",
                "diff": diff,
                "content": new_text,
            }, framed=framed)
            return 0

        if action == "write":
            assert new_text is not None
            parent = os.path.dirname(target_path)
            os.makedirs(parent, exist_ok=True)
            _ensure_within_root(bots_root, parent, norm_target["kind"])
            _atomic_write_text(target_path, new_text)
        elif action == "delete":
            os.unlink(target_path)
            _fsync_dir(os.path.dirname(target_path))

        snapshot = build_snapshot(bots_root, orca_cmd=orca_cmd, skip_catalog=args.skip_catalog)
        _emit({
            "ok": True,
            "action": action,
            "path": target_path,
            "target": norm_target,
            "previousSha256": prev_sha,
            "sha256": next_sha,
            "changed": action != "noop",
            "deleted": action == "delete",
            "diff": diff,
            "snapshot": snapshot,
        }, framed=framed)
        return 0

    except ApiError as e:
        body: dict[str, Any] = {"ok": False, "code": e.code, "error": e.message}
        body.update(e.extra)
        _emit(body, framed=framed)
        return 1


if __name__ == "__main__":
    sys.exit(main())
