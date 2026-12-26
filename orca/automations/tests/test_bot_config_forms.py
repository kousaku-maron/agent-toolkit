"""Every automation's config can be edited in Bot Config (orca/plugins/bot-config/)."""
from __future__ import annotations

import copy
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest

AUTOMATIONS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
LIB_DIR = os.path.join(AUTOMATIONS_DIR, "..", "lib")
sys.path.insert(0, LIB_DIR)
from automation_settings import SettingsError, load_automation_settings  # noqa: E402
from yaml_subset import parse_yaml  # noqa: E402

# Keys of a config.example.yaml that Bot Config leaves to a text editor, with the reason.
SETUP = "set once at install, together with the connector it names"
NESTED = "a mapping of mappings or lists, which no field type can edit"
ONE_VALUE = "has only one allowed value"
COPIED = "a text copied from a reviewer's comments, set once per reviewer"
NOT_YET = "a form could edit it, and nobody needed one yet"
KEYS_WITHOUT_FORM = {
    "aerosmith": {
        "codex": SETUP,
        "notion.title_property": SETUP,
        "notion.status_property": SETUP,
        "notion.assignee_property": SETUP,
        "notion.include": NESTED,
        "notion.exclude": NESTED,
        "labels": NESTED,
    },
    "crazy-diamond": {
        **{f"replies.{cls}.{key}": COPIED for cls, key in (("machine", "include"), ("human", "exclude"))},
        **{f"replies.{cls}.{kind}": NOT_YET for cls, kind in (
            ("machine", "fixed"), ("machine", "wont_fix"), ("machine", "needs_owner"), ("machine", "agree"),
            ("human", "fixed"), ("human", "agree"))},
        "replies.overrides": NESTED,
    },
    "harvest": {
        "repositories": NESTED,
        "tracker.adapter": SETUP,
        "tracker.codex": SETUP,
        "tracker.title_property": SETUP,
        "tracker.status_property": SETUP,
        "masters.status": ONE_VALUE,
        "masters.link": ONE_VALUE,
        "status_map": NESTED,
        "hooks": NESTED,
        "ignored_setters": NESTED,
    },
    "hierophant-green": {"slack.workspaces": NESTED},
}

_COMMENTED_OPTION_RE = re.compile(
    r"""
    ^([ ]{0,8})\#[ ]?                 # further right, the comment only continues the one on the line above
    ([ ]*(?:[A-Za-z0-9_./-]+:|-)      # a key or a list item
     (?:[ ]+(?:"[^"]*"|'[^']*'|\[[^\]]*\]|[^\s"'\[#]+))?  # with at most one value: more words are prose
     [ ]*(?:\#.*)?)$
    """,
    re.VERBOSE,
)


def _example_with_options_on(text: str) -> str:
    """The example with its commented-out keys and list items uncommented.

    Comments in prose stay, and so does another value for a top-level key that is already set."""
    set_keys = {line.split(":")[0] for line in text.splitlines() if re.match(r"[a-z]", line)}
    lines = []
    for line in text.splitlines():
        uncommented = _COMMENTED_OPTION_RE.sub(r"\1\2", line)
        lines.append(line if uncommented.split(":")[0] in set_keys else uncommented)
    return "\n".join(lines) + "\n"


def _keys_without_field(data: dict, fields: set[str], prefix: str = "") -> set[str]:
    out: set[str] = set()
    for key, value in data.items():
        dotted = prefix + key
        if dotted in fields:
            continue
        if isinstance(value, dict) and any(f.startswith(dotted + ".") for f in fields):
            out |= _keys_without_field(value, fields, dotted + ".")
        else:
            out.add(dotted)
    return out


class BotConfigFormsTest(unittest.TestCase):
    def test_every_example_config_key_has_a_form_field(self) -> None:
        examples = {}
        with tempfile.TemporaryDirectory() as bots_root:
            config_dir = os.path.join(bots_root, "alpha", "config", "automations")
            os.makedirs(config_dir)
            with open(os.path.join(bots_root, "alpha", "bot.json"), "w", encoding="utf-8") as f:
                json.dump({"agent": "claude"}, f)
            for name in sorted(os.listdir(AUTOMATIONS_DIR)):
                path = os.path.join(AUTOMATIONS_DIR, name, "config.example.yaml")
                if not os.path.isfile(path):
                    continue
                with open(path, encoding="utf-8") as f:
                    examples[name] = _example_with_options_on(f.read())
                with open(os.path.join(config_dir, f"{name}.yaml"), "w", encoding="utf-8") as f:
                    f.write(examples[name])
            api = os.path.join(LIB_DIR, "bot_config_api.py")
            out = subprocess.run(
                [sys.executable, api, "snapshot", "--bots-root", bots_root, "--skip-catalog"],
                capture_output=True, text=True, check=True,
            ).stdout
        self.assertIn("verifier_artifacts_dir", parse_yaml(examples["crazy-diamond"]))  # commented out in the example

        for auto in json.loads(out)["bots"][0]["automations"]:
            name = auto["name"]
            with self.subTest(automation=name):
                self.assertTrue(
                    auto["supportsSettings"],
                    f"{name} has a config.example.yaml but no form: write orca/automations/{name}/settings.py",
                )
                fields = {f["key"] for f in auto["settingsSchema"]}
                if auto["supportsWorkerModels"]:
                    fields.add("worker_models")
                self.assertEqual(
                    _keys_without_field(parse_yaml(examples[name]), fields),
                    set(KEYS_WITHOUT_FORM.get(name, {})),
                    f"{name}: give each new key a SettingFieldSpec in the settings.py of {name} (worker_models: a "
                    "WorkerModelsSpec), or name it in KEYS_WITHOUT_FORM with a reason",
                )


SETTINGS = load_automation_settings()
# Numbers below the form's lowest one that the automation takes when a person writes them by hand.
TAKES_LOWER_NUMBERS = {"hierophant-green: max_active": "0 refuses every new registration"}


def _put(data: dict, path: tuple[str, ...], value) -> dict:
    """A copy of data with the value at path, or without the key when value is None."""
    out = copy.deepcopy(data)
    section = out
    for segment in path[:-1]:
        section = section.setdefault(segment, {})
    section.pop(path[-1], None)
    if value is not None:
        section[path[-1]] = value
    return out


def _yaml(value) -> object:
    """What the YAML parser would return for a value of a setting."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (tuple, list)):
        return list(value)
    return str(value)


def _dump(data: dict, indent: int = 0) -> str:
    lines = []
    for key, value in data.items():
        head = f"{' ' * indent}{key}:"
        if isinstance(value, dict):
            lines.append(f"{head}\n{_dump(value, indent + 2)}" if value else "")
        elif isinstance(value, list):
            lines.append(f"{head} []\n" if not value else f"{head}\n" + "".join(
                f"{' ' * indent}  - {json.dumps(item)}\n" for item in value))
        else:
            lines.append(f"{head} {json.dumps(value)}\n")
    return "".join(lines)


class SettingsAgreeWithTheAutomationTest(unittest.TestCase):
    """A field's default and checks are also in the automation's config parser. These fail when the two differ."""

    def each_field(self):
        for name, spec in SETTINGS.items():
            with open(os.path.join(AUTOMATIONS_DIR, name, "config.example.yaml"), encoding="utf-8") as f:
                example = parse_yaml(f.read())
            example.pop("hooks", None)  # they name skills that a real bot home has
            for field in spec.fields:
                yield f"{name}: {field.key}", spec, field, example

    def read(self, spec, data):
        return spec.read_config(_dump(data), "/bot", "config.yaml")

    def accepts(self, spec, data) -> bool:
        try:
            self.read(spec, data)
        except SettingsError:
            return False
        return True

    def test_every_default_is_what_the_automation_uses_without_the_key(self) -> None:
        for where, spec, field, example in self.each_field():
            with self.subTest(where):
                if field.required and not field.default:
                    self.assertFalse(self.accepts(spec, _put(example, field.path(), None)))
                elif field.path()[0] in spec.exhaustive_sections:
                    section = field.path()[0]
                    defaults = {f.path()[1]: _yaml(f.default) for f in spec.fields if f.path()[0] == section}
                    self.assertEqual(self.read(spec, _put(example, (section,), defaults)),
                                     self.read(spec, _put(example, (section,), None)))
                elif field.default not in ("", (), {}):
                    self.assertEqual(self.read(spec, _put(example, field.path(), _yaml(field.default))),
                                     self.read(spec, _put(example, field.path(), None)))

    def test_the_automation_takes_every_choice_and_refuses_another(self) -> None:
        for where, spec, field, example in self.each_field():
            with self.subTest(where):
                for option in field.options:
                    self.assertTrue(self.accepts(spec, _put(example, field.path(), option)), option)
                if field.options:
                    self.assertFalse(self.accepts(spec, _put(example, field.path(), "no-such-choice")))

    def test_the_automation_has_the_same_lowest_number(self) -> None:
        for where, spec, field, example in self.each_field():
            with self.subTest(where):
                if field.field_type == "number":
                    self.assertTrue(self.accepts(spec, _put(example, field.path(), str(field.min_value))))
                    self.assertEqual(self.accepts(spec, _put(example, field.path(), str(field.min_value - 1))),
                                     where in TAKES_LOWER_NUMBERS)

    def test_the_automation_refuses_what_a_pattern_refuses(self) -> None:
        samples = ("2026-01-02", "2026-1-2", "90m", "5", "acme/app", "acme", "a b/c", "x")
        for where, spec, field, example in self.each_field():
            with self.subTest(where):
                pattern = field.pattern or field.item_pattern
                for sample in samples if pattern else ():
                    value = [sample] if field.item_pattern else sample
                    self.assertEqual(self.accepts(spec, _put(example, field.path(), value)),
                                     re.fullmatch(pattern, sample) is not None, sample)


if __name__ == "__main__":
    unittest.main()
