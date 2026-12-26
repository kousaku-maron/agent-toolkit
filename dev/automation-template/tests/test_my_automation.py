"""Tests for the config and the precheck of my-automation, in a temporary bot home."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

FOLDER = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(FOLDER, "scripts"))
import my_automation  # noqa: E402
import precheck  # noqa: E402


class PrecheckTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = tmp.name
        self.config = os.path.join(self.home, my_automation.CONFIG_REL)
        self.pending = os.path.join(self.home, my_automation.STATE_REL, "pending.json")
        os.makedirs(os.path.dirname(self.config))
        shutil.copy(os.path.join(FOLDER, "config.example.yaml"), self.config)

    def run_precheck(self):
        command = os.path.join(FOLDER, "scripts", "automation-precheck.sh")
        return subprocess.run([command, self.home], capture_output=True, text=True)

    def test_nothing_to_do_wakes_nobody_and_writes_nothing(self):
        r = self.run_precheck()
        self.assertEqual((r.returncode, r.stdout), (1, "nothing to do\n"), r.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.home, "state")))

    def test_work_wakes_the_agent_with_the_items(self):
        with mock.patch.object(precheck, "find_work", return_value=["an item"]):
            self.assertEqual(precheck.main(["--home", self.home]), 0)
        with open(self.pending, encoding="utf-8") as f:
            self.assertEqual(json.load(f), {"items": ["an item"]})

    def test_a_wrong_config_stops_with_every_problem(self):
        with open(self.config, "w", encoding="utf-8") as f:
            f.write("repositories:\n  - no-slash\nrepos: x\n")
        r = self.run_precheck()
        self.assertEqual(r.returncode, 10)
        for text in (self.config, "'no-slash' is not OWNER/REPO", "repos: unknown key"):
            self.assertIn(text, r.stderr)

    def test_a_missing_config_says_what_to_copy(self):
        os.remove(self.config)
        r = self.run_precheck()
        self.assertEqual(r.returncode, 10)
        self.assertIn("copy config.example.yaml there", r.stderr)


if __name__ == "__main__":
    unittest.main()
