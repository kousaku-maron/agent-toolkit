"""Tests for orca/lib/install.py through each automation's install.sh, against tests/fake_orca.py, never the real orca."""
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest

TESTS = os.path.dirname(os.path.abspath(__file__))
LIB = os.path.dirname(TESTS)
AUTOMATIONS = os.path.join(os.path.dirname(LIB), "automations")
sys.path.insert(0, LIB)
import install  # noqa: E402

PARTS = sorted(d for d in os.listdir(AUTOMATIONS) if os.path.isfile(os.path.join(AUTOMATIONS, d, "automation.json")))
BOT = "Example Bot"


class Sandbox(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="orca-install.")
        self.addCleanup(shutil.rmtree, self.dir)
        self.home = os.path.join(self.dir, "bot home")
        os.makedirs(self.home)
        bin_dir = os.path.join(self.dir, "bin")
        os.makedirs(bin_dir)
        os.symlink(os.path.join(TESTS, "fake_orca.py"), os.path.join(bin_dir, "orca"))
        self.state = os.path.join(self.dir, "orca-state.json")
        self.log = os.path.join(self.dir, "orca-log.jsonl")
        self.write_state({"bots": [{"id": "bot-1", "name": BOT}, {"id": "bot-2", "name": "Other Bot"}],
                          "automations": []})
        self.env = dict(os.environ, PATH=bin_dir + os.pathsep + os.environ["PATH"],
                        FAKE_ORCA_STATE=self.state, FAKE_ORCA_LOG=self.log)

    def write_state(self, state):
        with open(self.state, "w") as f:
            json.dump(state, f)

    def read_state(self):
        with open(self.state) as f:
            return json.load(f)

    def calls(self):
        """The orca calls since the last look, without the read-only lists."""
        if not os.path.exists(self.log):
            return []
        with open(self.log) as f:
            calls = [json.loads(line) for line in f]
        os.remove(self.log)
        return [c for c in calls if c[1] != "list"]

    def install(self, part, *args, stdin=subprocess.DEVNULL):
        return subprocess.run([os.path.join(AUTOMATIONS, part, "install.sh"), self.home, "--bot", BOT, *args],
                              capture_output=True, text=True, env=self.env, stdin=stdin)

    def assert_skill_stub(self, source):
        """Orca offers a bot a skill only when its folder and SKILL.md are real, not links."""
        folder = os.path.join(self.home, "skills", os.path.basename(source))
        stub = os.path.join(folder, "SKILL.md")
        self.assertFalse(os.path.islink(folder), folder)
        self.assertTrue(os.path.isdir(folder), folder)
        self.assertFalse(os.path.islink(stub), stub)
        self.assertTrue(os.path.isfile(stub), stub)
        with open(os.path.join(source, "SKILL.md")) as f:
            original = f.read()
        with open(stub) as f:
            text = f.read()
        frontmatter = original[:original.index("\n---\n") + 5]
        self.assertTrue(text.startswith(frontmatter), text)
        self.assertIn(f"Read `{os.path.join(source, 'SKILL.md')}` and follow it.", text)

    def snapshot(self):
        out = {}
        for root, dirs, files in os.walk(self.home):
            for name in dirs + files:
                path = os.path.join(root, name)
                if os.path.islink(path):
                    out[path] = "-> " + os.readlink(path)
                elif os.path.isfile(path):
                    with open(path) as f:
                        out[path] = f.read()
        return out


class FirstInstall(Sandbox):
    def test_links_copies_and_registers_each_automation_disabled(self):
        for part in PARTS:
            r = self.install(part, "--set", "timezone=Asia/Tokyo")
            self.assertEqual(r.returncode, 0, r.stderr)
            a = install.load_automation(os.path.join(AUTOMATIONS, part))
            for skill in os.listdir(os.path.join(AUTOMATIONS, part, "skills")):
                self.assert_skill_stub(os.path.join(AUTOMATIONS, part, "skills", skill))
            self.assertEqual(os.path.realpath(os.path.join(self.home, "scripts", part)),
                             os.path.realpath(os.path.join(AUTOMATIONS, part, "scripts")))
            self.assertTrue(os.path.isfile(os.path.join(self.home, "config", "automations", f"{part}.yaml")))
            self.assertFalse(os.path.exists(os.path.join(self.home, "config", f"{part}.yaml")))
            [call] = self.calls()
            self.assertEqual(call[:2], ["automations", "create"])
            self.assertIn("--disabled", call)
            self.assertNotIn("--enabled", call)
            [saved] = [s for s in self.read_state()["automations"] if s["name"] == a.display_name]
            self.assertFalse(saved["enabled"])
            self.assertEqual(saved["bot"], {"botId": "bot-1", "runsIn": "new", "resultsTo": "none"})
            self.assertEqual(saved["prompt"], f"/{part}")
            self.assertEqual(saved["timezone"], "Asia/Tokyo")
            self.assertEqual(saved["rrule"], a.inputs["schedule"].default)
            self.assertEqual(saved["precheck"], {
                "command": f"{shlex.quote(self.home)}/scripts/{part}/automation-precheck.sh {shlex.quote(self.home)}",
                "timeoutSeconds": a.precheck_timeout})
            self.assertIn(f"orca automations edit {saved['id']} --enabled", r.stdout)

    def test_keeps_bot_worker_models_config_when_creating_automations_dir(self):
        os.makedirs(os.path.join(self.home, "config"))
        worker_models = os.path.join(self.home, "config", "worker-models.yaml")
        with open(worker_models, "w") as f:
            f.write("claude:\n  model: claude-opus-5-5\n")
        r = self.install("harvest", "--set", "timezone=UTC")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(os.path.isfile(os.path.join(self.home, "config", "automations", "harvest.yaml")))
        self.assertFalse(os.path.exists(os.path.join(self.home, "config", "harvest.yaml")))
        with open(worker_models) as f:
            self.assertEqual(f.read(), "claude:\n  model: claude-opus-5-5\n")

    def test_a_missing_input_fails_before_anything_changes(self):
        r = self.install("harvest")
        self.assertEqual(r.returncode, 1)
        self.assertIn("needs the input `timezone`", r.stderr)
        self.assertIn("--set timezone=<value>", r.stderr)
        self.assertEqual(self.snapshot(), {})
        self.assertEqual(self.calls(), [])

    def test_an_input_overrides_its_default(self):
        r = self.install("harvest", "--set", "timezone=UTC", "--set", "schedule=0 9 * * 1-5")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.read_state()["automations"][0]["rrule"], "0 9 * * 1-5")

    def test_a_preset_schedule_is_refused_and_an_rrule_settles(self):
        r = self.install("harvest", "--set", "timezone=UTC", "--set", "schedule=hourly")
        self.assertEqual(r.returncode, 1)
        self.assertIn("neither a 5-field cron expression nor an RRULE", r.stderr)
        self.assertEqual(self.snapshot(), {})
        rrule = "freq=daily;byhour=9;byminute=0"
        self.assertEqual(self.install("harvest", "--set", "timezone=UTC", "--set", f"schedule={rrule}").returncode, 0)
        self.calls()
        r = self.install("harvest", "--set", f"schedule={rrule}", "--update")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.calls(), [], r.stdout)

    def test_an_unknown_input_or_bot_fails(self):
        r = self.install("harvest", "--set", "timezone=UTC", "--set", "colour=red")
        self.assertEqual(r.returncode, 1)
        self.assertIn("no inputs ['colour']", r.stderr)
        r = subprocess.run([os.path.join(AUTOMATIONS, "harvest", "install.sh"), self.home, "--bot", "Nobody",
                            "--set", "timezone=UTC"], capture_output=True, text=True, env=self.env)
        self.assertEqual(r.returncode, 1)
        self.assertIn("no bot named 'Nobody'", r.stderr)
        self.assertEqual(self.snapshot(), {})

    def test_dry_run_changes_nothing(self):
        r = self.install("crazy-diamond", "--set", "timezone=UTC", "--dry-run")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("would create  orca automations create --bot 'Example Bot'", r.stdout)
        self.assertEqual(self.snapshot(), {})
        self.assertEqual(self.calls(), [])

    def test_refuses_to_replace_a_path_it_did_not_create(self):
        os.makedirs(os.path.join(self.home, "skills", "aerosmith"))
        r = self.install("aerosmith", "--set", "timezone=UTC")
        self.assertEqual(r.returncode, 1)
        self.assertIn("is not a skill stub this installer wrote", r.stderr)

    def test_refuses_to_replace_a_linked_skill(self):
        os.makedirs(os.path.join(self.home, "skills"))
        os.symlink(os.path.join(AUTOMATIONS, "aerosmith", "skills", "aerosmith"),
                   os.path.join(self.home, "skills", "aerosmith"))
        r = self.install("aerosmith", "--set", "timezone=UTC")
        self.assertEqual(r.returncode, 1)
        self.assertIn("is not a skill stub this installer wrote", r.stderr)


class Reinstall(Sandbox):
    def test_a_second_install_changes_nothing(self):
        for part in PARTS:
            self.assertEqual(self.install(part, "--set", "timezone=UTC").returncode, 0)
        config = os.path.join(self.home, "config", "automations", "harvest.yaml")
        with open(config, "a") as f:
            f.write("# edited\n")
        before, state = self.snapshot(), self.read_state()
        self.calls()
        for part in PARTS:
            r = self.install(part)
            self.assertEqual(r.returncode, 0, r.stderr)
            for line in r.stdout.splitlines():
                self.assertRegex(line, r"^(ok|kept) ", line)
        self.assertEqual(self.calls(), [])
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.read_state(), state)

    def test_a_changed_frontmatter_is_rewritten_and_the_rest_kept(self):
        self.assertEqual(self.install("hierophant-green", "--set", "timezone=UTC").returncode, 0)
        stub = os.path.join(self.home, "skills", "emerald-splash", "SKILL.md")
        with open(stub) as f:
            current = f.read()
        with open(stub, "w") as f:
            f.write(current.replace("description:", "description: old", 1))
        r = self.install("hierophant-green")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(f"updated       {stub}", r.stdout)
        with open(stub) as f:
            self.assertEqual(f.read(), current)
        self.assertIn(f"ok            {os.path.join(self.home, 'skills', 'hierophant-green', 'SKILL.md')}", r.stdout)

    def hand_made(self, **fields):
        record = {"id": "hand-1", "name": "Notion tickets, by hand", "prompt": "/aerosmith\nAlso read the notes.",
                  "precheck": {"command": f"{shlex.quote(self.home)}/scripts/aerosmith/automation-precheck.sh "
                                          f"{shlex.quote(self.home)}",
                               "timeoutSeconds": 120},
                  "bot": {"botId": "bot-1", "runsIn": "new", "resultsTo": "none"},
                  "rrule": "5 10-20 * * 1-5", "timezone": "Asia/Tokyo", "enabled": True}
        record.update(fields)
        state = self.read_state()
        state["automations"].append(record)
        self.write_state(state)
        return record

    def test_reuses_a_hand_made_automation_by_name_and_leaves_it(self):
        record = self.hand_made()
        r = self.install("aerosmith", "--name", record["name"])
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("differs from automation.json in prompt (--update applies it)", r.stdout)
        self.assertEqual(self.calls(), [])
        self.assertEqual(self.read_state()["automations"], [record])

    def test_update_edits_what_differs_and_keeps_it_enabled(self):
        record = self.hand_made(bot={"botId": "bot-1", "runsIn": "chat", "resultsTo": "chat"})
        r = self.install("aerosmith", "--name", record["name"], "--update", "--set", "schedule=*/20 * * * *")
        self.assertEqual(r.returncode, 0, r.stderr)
        [call] = self.calls()
        self.assertEqual(call[:3], ["automations", "edit", "hand-1"])
        self.assertNotIn("--enabled", call)
        self.assertNotIn("--disabled", call)
        [saved] = self.read_state()["automations"]
        self.assertTrue(saved["enabled"])
        self.assertEqual(saved["prompt"], "/aerosmith")
        self.assertEqual(saved["rrule"], "*/20 * * * *")
        self.assertEqual(saved["timezone"], "Asia/Tokyo", "an input not passed keeps the saved value")
        self.assertEqual(saved["bot"]["runsIn"], "new")
        self.assertEqual(saved["bot"]["resultsTo"], "none")

    def test_an_automation_of_that_name_on_another_bot_is_not_reused(self):
        self.hand_made(name="Work Notion tickets", bot={"botId": "bot-2", "runsIn": "new", "resultsTo": "none"})
        r = self.install("aerosmith", "--set", "timezone=UTC")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(len(self.read_state()["automations"]), 2)

    def test_two_automations_of_one_name_stop_it(self):
        self.hand_made(name="Work Notion tickets")
        self.hand_made(id="hand-2", name="Work Notion tickets")
        r = self.install("aerosmith", "--set", "timezone=UTC")
        self.assertEqual(r.returncode, 1)
        self.assertIn("has 2 Automations named 'Work Notion tickets' (hand-1 hand-2)", r.stderr)
        self.assertEqual(self.calls(), [])


class Schema(unittest.TestCase):
    def test_every_automation_json_in_the_repository_loads(self):
        self.assertGreaterEqual(len(PARTS), 3)
        for part in PARTS:
            a = install.load_automation(os.path.join(AUTOMATIONS, part))
            self.assertEqual(a.name, part)

    def write(self, spec, prompt="/probe\n"):
        folder = os.path.join(tempfile.mkdtemp(prefix="orca-schema."), "probe")
        self.addCleanup(shutil.rmtree, os.path.dirname(folder))
        os.makedirs(folder)
        with open(os.path.join(folder, "automation.json"), "w") as f:
            json.dump(spec, f)
        if prompt is not None:
            with open(os.path.join(folder, "prompt.md"), "w") as f:
                f.write(prompt)
        return folder

    def test_an_event_trigger_loads(self):
        a = install.load_automation(self.write({
            "name": "probe", "displayName": "Probe", "resultsTo": "thread",
            "trigger": {"on": ["github.pr_opened in={repository} from=me"]},
            "inputs": {"repository": {"description": "OWNER/REPO"}}}))
        self.assertEqual(a.on, ("github.pr_opened in={repository} from=me",))
        self.assertIsNone(a.schedule)

    def test_rejects_what_the_installer_cannot_use(self):
        base = {"name": "probe", "displayName": "Probe", "trigger": {"schedule": "0 * * * *"}}
        cases = [
            ({**base, "name": "other"}, "not the folder's name"),
            ({**base, "colour": "red"}, "unknown keys ['colour']"),
            ({**base, "trigger": {"schedule": "0 * * * *", "on": ["x.y"]}}, "exactly one of"),
            ({**base, "trigger": {}}, "exactly one of"),
            ({**base, "trigger": {"on": []}}, "non-empty list"),
            ({**base, "displayName": "Probe {team}"}, "uses {team}"),
            ({**base, "inputs": {"team": {"description": "a team"}}}, "not used by any field"),
            ({**base, "inputs": {"home": {"description": "x"}}}, "not home or bot"),
            ({**base, "precheck": {"command": "true", "timeoutSeconds": "60"}}, "positive integer"),
            ({**base, "resultsTo": "email"}, "`resultsTo` must be"),
            ({**base, "resultsTo": "linear:ENG-1"}, "`resultsTo` must be"),
            ({**base, "precheck": {"command": "true", "timeoutSeconds": 900}}, "at most 600"),
            ({**base, "trigger": {"schedule": "weekdays"}}, "neither a 5-field cron expression nor an RRULE"),
            ({**base, "runsIn": "later"}, "`runsIn` must be"),
        ]
        for spec, message in cases:
            with self.subTest(message=message):
                with self.assertRaises(install.InstallError) as e:
                    install.load_automation(self.write(spec))
                self.assertIn(message, str(e.exception))
        with self.assertRaises(install.InstallError) as e:
            install.load_automation(self.write(base, prompt=None))
        self.assertIn("prompt.md: missing", str(e.exception))


if __name__ == "__main__":
    unittest.main()
