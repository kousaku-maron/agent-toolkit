"""Every automation's config can be edited in Bot Config (orca/plugins/bot-config/)."""
from __future__ import annotations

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
from yaml_subset import parse_yaml  # noqa: E402

# Keys of a config.example.yaml that Bot Config leaves to a text editor, with the reason.
SETUP = "set once at install, together with the connector it names"
NESTED = "a mapping of mappings or lists, which no field type can edit"
ONE_VALUE = "has only one allowed value"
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
    "crazy-diamond": {"replies": NESTED},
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
                    f"{name} has a config.example.yaml but no form: add it to AUTOMATION_SETTINGS_SPECS in orca/lib/bot_config_api.py",
                )
                fields = {f["key"] for f in auto["settingsSchema"]}
                if auto["supportsWorkerModels"]:
                    fields.add("worker_models")
                self.assertEqual(
                    _keys_without_field(parse_yaml(examples[name]), fields),
                    set(KEYS_WITHOUT_FORM.get(name, {})),
                    f"{name}: give each new key a SettingFieldSpec in orca/lib/bot_config_api.py (worker_models: an "
                    "AutomationSpec), or name it in KEYS_WITHOUT_FORM with a reason",
                )


if __name__ == "__main__":
    unittest.main()
