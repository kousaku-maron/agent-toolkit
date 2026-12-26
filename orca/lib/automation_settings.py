"""The settings each automation shows in Bot Config, found in orca/automations/*/settings.py.

An automation's settings.py sets SETTINGS to an AutomationSettingsSpec: its fields with their type, default, checks,
and Japanese labels, and its own config parser. It imports the automation's modules in scripts/ by name, so that a
default or a list of choices stays in the one place the automation reads it from.
"""
from __future__ import annotations

import dataclasses
import glob
import importlib.util
import os
import sys
from typing import Any, Callable, Mapping, Optional

from yaml_subset import YamlError, parse_yaml

_ORCA_DIR = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))


class SettingsError(Exception):
    """An automation refuses its config file; the text names the file and every problem."""


@dataclasses.dataclass(frozen=True)
class SettingFieldSpec:
    key: str
    label: str
    group: str
    field_type: str  # bool | enum | number | string | string_list | int_map (a GitHub login to a count)
    default: Any
    hint: Optional[str] = None
    options: tuple[str, ...] = ()
    option_labels: Mapping[str, str] = dataclasses.field(default_factory=dict)  # one per option and for extra_prefix
    option_descriptions: Mapping[str, str] = dataclasses.field(default_factory=dict)
    extra_pattern: Optional[str] = None
    extra_prefix: Optional[str] = None  # what every extra_pattern value starts with; the rest is a typed name
    extra_name_label: Optional[str] = None  # the label of the input for that name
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
    # Of an enum: left out, it takes the value of this key, and saving "" drops the key. option_labels then also has the
    # values that only the other key takes, and option_descriptions may have "".
    inherits: Optional[str] = None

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
            "label": self.label,
            "group": self.group,
            "type": self.field_type,
            "default": default_val,
            "required": self.required,
        }
        if self.hint:
            out["hint"] = self.hint
        if self.options:
            out["options"] = list(self.options)
            shown = self.options + ((self.extra_prefix,) if self.extra_prefix else ())
            if self.inherits:
                shown += tuple(value for value in self.option_labels if value not in shown)
            out["optionLabels"] = {value: self.option_labels[value] for value in shown}
        if self.option_descriptions:
            out["optionDescriptions"] = dict(self.option_descriptions)
        if self.extra_pattern:
            out["extraPattern"] = self.extra_pattern
        if self.extra_prefix:
            out["extraPrefix"] = self.extra_prefix
        if self.extra_name_label:
            out["extraNameLabel"] = self.extra_name_label
        if self.pattern:
            out["pattern"] = self.pattern
        if self.item_pattern:
            out["itemPattern"] = self.item_pattern
        if self.key_pattern:
            out["keyPattern"] = self.key_pattern
        if self.min_value is not None:
            out["min"] = self.min_value
        if self.inherits:
            out["inherits"] = self.inherits
        return out


@dataclasses.dataclass(frozen=True)
class WorkerModelsSpec:
    """The automation takes `worker_models`. parse(value, problems) returns {agent: ModelSpec}, or, for an automation
    with events, an object with `default`, `by_event`, and `override_for(agent, events)`."""
    parse: Callable[[Any, list[str]], Any]
    events: tuple[str, ...] = ()


@dataclasses.dataclass(frozen=True)
class AutomationSettingsSpec:
    fields: tuple[SettingFieldSpec, ...]
    # read_config(text, bot_home, path): the automation's own config from a file's text, or SettingsError.
    read_config: Callable[[str, str, str], Any]
    worker_models: Optional[WorkerModelsSpec] = None
    # Top-level sections of bools that replace all their defaults once written: a key left out is then false.
    exhaustive_sections: tuple[str, ...] = ()
    name: str = ""  # its folder's name; load_automation_settings sets it

    def field_map(self) -> dict[str, SettingFieldSpec]:
        return {field.key: field for field in self.fields}


def reader(parse_config: Callable[[dict[str, Any], str], Any], error: type[Exception]) -> Callable[[str, str, str], Any]:
    """read_config for an automation whose parse_config(data, bot_home) raises `error`."""
    def read_config(text: str, bot_home: str, path: str) -> Any:
        try:
            return parse_config(parse_yaml(text), bot_home)
        except (YamlError, error) as e:
            raise SettingsError(f"{path}: {e}") from None
    return read_config


def load_automation_settings() -> dict[str, AutomationSettingsSpec]:
    """{automation: its settings} for every automation that has a settings.py. The name is its folder's."""
    found = [_load(path) for path in sorted(glob.glob(os.path.join(_ORCA_DIR, "automations", "*", "settings.py")))]
    return {spec.name: spec for spec in found}


def _load(path: str) -> AutomationSettingsSpec:
    folder = os.path.dirname(path)
    scripts = os.path.join(folder, "scripts")
    spec = importlib.util.spec_from_file_location("settings", path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    before = set(sys.modules)
    sys.path.insert(0, scripts)
    try:
        spec.loader.exec_module(module)
    finally:
        sys.path.remove(scripts)
        # Automations name their modules alike, such as state.py, and the next one must get its own.
        for name in set(sys.modules) - before:
            if (getattr(sys.modules[name], "__file__", None) or "").startswith(folder + os.sep):
                del sys.modules[name]
    return dataclasses.replace(module.SETTINGS, name=os.path.basename(folder))
