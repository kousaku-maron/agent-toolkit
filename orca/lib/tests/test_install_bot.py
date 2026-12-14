"""Tests for installing a bot template from orca/bots/ through orca/bots/install.sh, against tests/fake_orca.py."""
import os
import re
import shutil
import subprocess
import sys
import unittest

TESTS = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, TESTS)
sys.path.insert(0, os.path.dirname(TESTS))
import install  # noqa: E402
from test_install import BOT, Sandbox  # noqa: E402

ORCA = os.path.dirname(os.path.dirname(TESTS))
BOTS = os.path.join(ORCA, "bots")
AUTOMATIONS = os.path.join(ORCA, "automations")
TEMPLATES = sorted(d for d in os.listdir(BOTS) if os.path.isfile(os.path.join(BOTS, d, "bot.json")))


class BotSandbox(Sandbox):
    def install_bot(self, template, *args):
        return subprocess.run([os.path.join(BOTS, "install.sh"), self.home, template, "--bot", BOT, *args],
                              capture_output=True, text=True, env=self.env, stdin=subprocess.DEVNULL)

    def read(self, rel):
        with open(os.path.join(self.home, rel), encoding="utf-8") as f:
            return f.read()


class FreshInstall(BotSandbox):
    def test_seeds_links_and_registers_each_automation_disabled(self):
        for template in TEMPLATES:
            with self.subTest(template=template):
                shutil.rmtree(self.home)
                os.makedirs(self.home)
                bot = install.load_bot(os.path.join(BOTS, template), AUTOMATIONS)
                before = len(self.read_state()["automations"])
                sets = ["--set", "timezone=Asia/Tokyo"] if bot.automations else []
                r = self.install_bot(template, *sets)
                self.assertEqual(r.returncode, 0, r.stderr)
                for seed in ("SOUL.md", "MEMORY.md"):
                    with open(os.path.join(bot.folder, seed), encoding="utf-8") as f:
                        self.assertEqual(self.read(seed), f.read())
                for skill in bot.skills:
                    self.assertEqual(os.path.realpath(os.path.join(self.home, "skills", skill)),
                                     os.path.realpath(os.path.join(bot.folder, "skills", skill)))
                created = self.read_state()["automations"][before:]
                self.assertEqual([c["name"] for c in created], [a.display_name for a in bot.automations])
                self.assertTrue(all(not c["enabled"] and c["timezone"] == "Asia/Tokyo" for c in created))
                for c in self.calls():
                    self.assertEqual(c[:2], ["automations", "create"])
                    self.assertIn("--disabled", c)
                self.assertIn(f"skills/{bot.getting_started}/SKILL.md", r.stdout)

    def test_dr_eggbot_gets_its_memory_and_both_healthchecks(self):
        r = self.install_bot("dr-eggbot", "--set", "timezone=UTC")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("# dr eggbot", self.read("memory/dr-eggbot.md"))
        for skill in ("design-orca-bot", "make-bot-ui", "automation-healthcheck", "transcript-healthcheck"):
            self.assertTrue(os.path.isfile(os.path.join(self.home, "skills", skill, "SKILL.md")), skill)
        schedules = {a["name"]: a["rrule"] for a in self.read_state()["automations"]}
        self.assertEqual(schedules, {"transcript-healthcheck": "44 8 * * 1-5", "routine-healthcheck": "49 8 * * 1"})

    def test_a_missing_input_fails_before_anything_changes(self):
        r = self.install_bot("dr-eggbot")
        self.assertEqual(r.returncode, 1)
        self.assertIn("needs the input `timezone`", r.stderr)
        self.assertEqual(self.snapshot(), {})
        self.assertEqual(self.calls(), [])

    def test_an_unknown_template_is_refused(self):
        r = self.install_bot("../automations")
        self.assertEqual(r.returncode, 2)
        self.assertIn("no template named", r.stderr)


class Reinstall(BotSandbox):
    def test_a_second_install_changes_nothing(self):
        self.assertEqual(self.install_bot("dr-eggbot", "--set", "timezone=UTC").returncode, 0)
        before, state = self.snapshot(), self.read_state()
        self.calls()
        r = self.install_bot("dr-eggbot")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.calls(), [])
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.read_state(), state)
        for line in r.stdout.splitlines():
            self.assertRegex(line, r"^(ok|kept|needs|next) ", line)

    def test_an_existing_soul_and_memory_are_kept(self):
        for name, text in (("SOUL.md", "# my bot\n\nWatches one thing.\n"), ("MEMORY.md", "# Memory\n\n- a fact\n")):
            with open(os.path.join(self.home, name), "w") as f:
                f.write(text)
        r = self.install_bot("dr-eggbot", "--set", "timezone=UTC")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.read("SOUL.md"), "# my bot\n\nWatches one thing.\n")
        self.assertEqual(self.read("MEMORY.md"), "# Memory\n\n- a fact\n")
        self.assertIn(f"(the template's is {os.path.join(BOTS, 'dr-eggbot', 'SOUL.md')})", r.stdout)
        self.assertIn("the home's SOUL.md is not the template's", r.stdout)
        self.assertTrue(os.path.isfile(os.path.join(self.home, "memory", "dr-eggbot.md")))


class Templates(unittest.TestCase):
    def test_every_template_loads_and_its_soul_names_each_skill(self):
        self.assertEqual(TEMPLATES, ["dr-eggbot", "samwise"])
        for template in TEMPLATES:
            bot = install.load_bot(os.path.join(BOTS, template), AUTOMATIONS)
            with open(os.path.join(bot.folder, "SOUL.md"), encoding="utf-8") as f:
                soul = f.read()
            skills = set(bot.skills) | {s for a in bot.automations for s in os.listdir(os.path.join(a.folder, "skills"))}
            self.assertEqual(set(re.findall(r"`skills/([^/`]+)/SKILL\.md`", soul)), skills, template)
            self.assertIn(f"On first use, read `skills/{bot.getting_started}/SKILL.md`.", soul)
            self.assertIn("pstack", bot.plugins)

    def test_rejects_a_template_the_installer_cannot_use(self):
        import json
        import tempfile
        root = tempfile.mkdtemp(prefix="orca-bot-schema.")
        self.addCleanup(shutil.rmtree, root)
        folder = os.path.join(root, "probe")
        os.makedirs(os.path.join(folder, "skills", "hello"))
        for name in ("SOUL.md", "MEMORY.md", "skills/hello/SKILL.md"):
            with open(os.path.join(folder, name), "w") as f:
                f.write("x\n")
        base = {"name": "probe", "displayName": "Probe", "purpose": "Says hello.", "gettingStarted": "hello",
                "skills": ["hello"]}
        cases = [
            ({**base, "skills": []}, "skills/ holds ['hello']"),
            ({**base, "gettingStarted": "goodbye"}, "not one of the bot's skills"),
            ({**base, "automations": ["no-such-automation"]}, "automation.json: missing"),
            ({**base, "source": {"repository": "r", "commit": "807086a", "path": "p", "license": "MIT"}}, "full commit SHA"),
            ({**base, "colour": "red"}, "unknown keys ['colour']"),
        ]
        for spec, message in cases:
            with self.subTest(message=message):
                with open(os.path.join(folder, "bot.json"), "w") as f:
                    json.dump(spec, f)
                with self.assertRaises(install.InstallError) as e:
                    install.load_bot(folder, AUTOMATIONS)
                self.assertIn(message, str(e.exception))
        os.makedirs(os.path.join(folder, "skills", "automation-healthcheck"))
        with open(os.path.join(folder, "skills", "automation-healthcheck", "SKILL.md"), "w") as f:
            f.write("x\n")
        with open(os.path.join(folder, "bot.json"), "w") as f:
            json.dump({**base, "skills": ["hello", "automation-healthcheck"], "automations": ["routine-healthcheck"]}, f)
        with self.assertRaises(install.InstallError) as e:
            install.load_bot(folder, AUTOMATIONS)
        self.assertIn("['automation-healthcheck'] come from more than one place", str(e.exception))


if __name__ == "__main__":
    unittest.main()
