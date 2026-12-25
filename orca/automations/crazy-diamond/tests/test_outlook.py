"""Who writes outlook.json, the one thing moody-blues reads of crazy-diamond, and when it is gone.

Runs the real scripts against tests/fake_gh.py and tests/fake_orca.py, as test_crazy_diamond.py does.
"""
import json
import os
import shutil
import subprocess
import sys
import unittest

from die_before import KILLED
from test_crazy_diamond import HERE, REPO, check, minutes_ago, pr_node, running
from test_stack_order import CONFLICT, StackCase, key, stack
from test_verifier_questions import CRASH, RENAME, SHA1, SHA2, QuestionHome, fp, question, record

LINT_FAILED = {"checks": [check("lint")]}


class OutlookCase(StackCase):
    def path(self):
        return os.path.join(self.state, "outlook.json")

    def work(self, number=1):
        return self.outlook()["prs"][key(number)]["work"]

    def state_py(self, *args, code=0):
        r = self.run_script("state.py", *args)
        self.assertEqual(r.returncode, code, r.stdout + r.stderr)
        return r

    def make_old(self):
        """Gives outlook.json a time no writer would, so that a new one shows."""
        self.edit_state("outlook.json", lambda o: o.update(written_at=minutes_ago(30)))
        return self.outlook()

    def silence(self, minutes):
        """No precheck has run for that long."""
        for name in ("heads.json", "pending.json", "processing.json"):
            path = os.path.join(self.state, name)
            if os.path.exists(path):
                os.utime(path, (os.path.getmtime(path) - minutes * 60,) * 2)

    def queue(self, *numbers):
        """Queues these PRs, and starts none."""
        self.set_prs(*(pr_node(n, **CONFLICT) if n in numbers else pr_node(n) for n in (1, 2)))
        self.assertEqual(self.precheck().returncode, 0)
        self.route_all()


class EveryCommandWritesItsAnswer(OutlookCase):
    def setUp(self):
        super().setUp()
        self.baseline(pr_node(1), pr_node(2))

    def test_route_next_and_done(self):
        self.set_prs(pr_node(1, **CONFLICT), pr_node(2))
        self.precheck()
        self.assertEqual(self.work(), "it has a change no agent has taken up yet")
        self.state_py("claim")
        [event] = self.state_file("processing.json")["events"]
        self.state_py("route", event["key"])
        self.assertEqual(self.work(), "it is queued for a worker")
        run = json.loads(self.state_py("next").stdout)["run"]
        self.assertEqual(self.work(), "a worker runs on it")
        self.state_py("done", key(1), "--run", run, "--head-sha", "sha1")
        self.assertIsNone(self.work())

    def test_finish_drops_what_was_not_routed(self):
        self.set_prs(pr_node(1, **CONFLICT), pr_node(2))
        self.precheck()
        self.state_py("claim")
        self.state_py("finish")
        self.assertIsNone(self.work())

    def test_hold_and_release(self):
        self.queue(1)
        self.state_py("hold", REPO, "1", "--for", "1h")
        self.assertIsNone(self.work())
        self.state_py("release", REPO, "1")
        self.assertEqual(self.work(), "it is queued for a worker")

    def test_reset_rounds(self):
        self.queue(1)
        self.config(round_limits={"total": 1})
        self.edit_state("rounds.json", lambda r: r["prs"][key(1)]["rounds"].update(total=1))
        self.command()
        self.assertIsNone(self.work())
        self.state_py("reset-rounds", key(1))
        self.assertEqual(self.work(), "it is queued for a worker")

    def test_a_command_that_fails_puts_the_file_back(self):
        before = self.make_old()
        self.state_py("route", "no such event", code=1)
        self.assertNotEqual(self.outlook()["written_at"], before["written_at"])
        self.assertEqual(self.outlook()["prs"], before["prs"])

    def test_a_config_that_breaks_leaves_no_file_until_the_precheck_can_read_it(self):
        self.config(actions={"conflict": "merge_base"})
        self.state_py("release", REPO, "1")
        self.assertIsNone(self.outlook())
        self.config()
        self.precheck()
        self.assertIsNone(self.work())

    def test_show_prints_it(self):
        self.assertEqual(self.show()["outlook"], self.outlook())

    def test_a_hold_that_ends_within_two_minutes_counts_as_over_only_in_the_file(self):
        self.queue(1)
        self.state_py("hold", REPO, "1", "--for", "1h")
        for minutes, work in ((3, None), (1, "it is queued for a worker")):
            self.edit_state("holds.json", lambda h: h["holds"][f"{REPO} 1"].update(until=minutes_ago(-minutes)))
            self.command()
            self.assertEqual(self.work(), work)
        self.state_py("next", code=1)


class TriageCommandsWriteWhatIsDecided(QuestionHome):
    def setUp(self):
        super().setUp()
        self.verify(SHA1, (CRASH, "blocking"), (RENAME, "suggestion"))
        self.assertEqual(self.precheck().returncode, 0)

    def decided(self):
        return self.state_file("outlook.json")["decided"].get(key(1), {})

    def test_record_round_and_answer_question(self):
        self.assertEqual(self.decided(), {})
        self.round([question(CRASH)], [record(RENAME, "wontfix")])
        self.assertEqual(self.decided(), {fp(CRASH): "blocking", fp(RENAME): "suggestion"})
        self.answer("Q1", "--option", "B")  # the owner wants it changed, so only a verification can settle it
        self.assertEqual(self.decided(), {fp(RENAME): "suggestion"})

    def test_record_triage(self):
        self.record_as_owner(CRASH, "wontfix")
        self.assertEqual(self.decided(), {fp(CRASH): "blocking"})

    def test_a_dry_run_leaves_the_file_alone(self):
        path = os.path.join(self.state, "outlook.json")
        before = os.stat(path)
        self.round([question(CRASH)], [record(RENAME, "wontfix")], extra=("--dry-run",))
        self.assertEqual(os.stat(path).st_ino, before.st_ino)

    def test_the_precheck_writes_it_before_the_slow_report_to_github(self):
        for command in ("claim", "finish"):
            self.state_py(command)
        self.round(records=[record(RENAME, "wontfix")], not_landed=[fp(CRASH)])
        self.verify(SHA2, created_at="2026-12-22T10:00:00Z", past_findings=[
            {"fingerprint": fp(RENAME), "status": "remains", "title": RENAME, "checked_by": "verifier"}])
        gh, seen_by_gh = os.path.join(self.bin, "gh"), os.path.join(self.home, "seen_by_gh")
        os.remove(gh)
        with open(gh, "w", encoding="utf-8") as f:
            f.write(f'#!/bin/sh\ncase "$*" in */artifacts*) cp "{self.state}/outlook.json" "{seen_by_gh}";; esac\n'
                    f'exec "{sys.executable}" "{os.path.join(HERE, "fake_gh.py")}" "$@"\n')
        os.chmod(gh, 0o755)
        self.precheck()
        with open(seen_by_gh, encoding="utf-8") as f:
            self.assertEqual(json.load(f)["prs"][key(1)]["head_sha"], SHA2)


class WhoCreatesIt(OutlookCase):
    def setUp(self):
        super().setUp()
        self.baseline(pr_node(1), pr_node(2))

    def test_the_baseline_does(self):
        self.assertEqual(self.outlook()["prs"][key(1)], {"head_sha": "sha1", "work": None, "ci": False})

    def test_a_command_does_not_and_the_next_precheck_does(self):
        os.remove(self.path())
        self.state_py("hold", REPO, "1", "--for", "1h")
        self.state_py("release", REPO, "1")
        self.assertIsNone(self.outlook())
        self.assert_quiet()
        self.assertIsNone(self.work())

    def test_a_precheck_that_is_busy_or_that_github_fails_only_renews_it(self):
        def busy():
            self.set_prs(pr_node(1, **CONFLICT), pr_node(2))
            self.precheck()

        def github_fails():
            self.set_prs(fail={"exit": 1, "stderr": "HTTP 502"})

        for name, prepare, code in (("busy", busy, 1), ("github", github_fails, 12)):
            with self.subTest(name):
                self.setUp()
                prepare()
                before = self.make_old()
                self.assertEqual(self.precheck().returncode, code)
                self.assertGreater(self.outlook()["written_at"], before["written_at"])
                os.remove(self.path())
                self.assertEqual(self.precheck().returncode, code)
                self.assertIsNone(self.outlook())

    def test_a_precheck_whose_config_is_broken_lets_it_get_old(self):
        before = self.make_old()
        self.config(actions={"conflict": "merge_base"})
        self.assertEqual(self.precheck().returncode, 10)
        self.assertEqual(self.outlook(), before)

    def test_a_command_removes_it_when_no_precheck_has_run_for_ninety_minutes(self):
        self.silence(89)
        self.command()
        self.assertIsNotNone(self.outlook())
        self.silence(2)
        self.command()
        self.assertIsNone(self.outlook())


class KilledAtAnyPoint(OutlookCase):
    """PR 1 has no work, and then has. Whatever write the process dies before, outlook.json does not go on to say that PR
    1 has none once a record says otherwise."""

    def records(self):
        """The state files but the answer made from them."""
        found = {}
        for name in sorted(os.listdir(self.state)):
            if name not in ("outlook.json", "state.lock"):
                with open(os.path.join(self.state, name), encoding="utf-8") as f:
                    found[name] = f.read()
        return found

    def die_before(self, n, script, *args):
        env = {**os.environ, "PATH": self.bin + os.pathsep + os.environ["PATH"], "FAKE_GH_FIXTURE": self.fixture,
               "FAKE_GH_LOG": self.log, "FAKE_ORCA": os.path.join(self.home, "orca.json"),
               "FAKE_ORCA_LOCK": os.path.join(self.state, "state.lock")}
        return subprocess.run([sys.executable, os.path.join(HERE, "die_before.py"), str(n), script, "--home", self.home,
                               *args], capture_output=True, text=True, env=env, timeout=60)

    def assert_no_kill_hides_the_work(self, script, *args, code):
        saved = os.path.join(self.home, "saved")
        shutil.copytree(self.state, saved)
        before, gone, n = self.records(), 0, 0
        while True:
            n += 1
            shutil.rmtree(self.state)
            shutil.copytree(saved, self.state)
            r = self.die_before(n, script, *args)
            entry = (self.outlook() or {"prs": {}})["prs"].get(key(1))
            if r.returncode != KILLED:
                break
            gone += entry is None
            if self.records() != before:
                self.assertTrue(entry is None or entry["work"] or entry["ci"], f"killed before write {n}: {entry}")
        self.assertEqual(r.returncode, code, r.stdout + r.stderr)
        self.assertTrue(entry["work"] or entry["ci"], entry)
        self.assertGreater(gone, 0)

    def test_release_of_a_queued_pr(self):
        self.baseline(pr_node(1), pr_node(2))
        self.queue(1)
        self.state_py("hold", REPO, "1", "--for", "1h")
        self.assertIsNone(self.work())
        self.assert_no_kill_hides_the_work("state.py", "release", REPO, "1", code=0)

    def test_reset_rounds_of_a_queued_pr_at_its_limit(self):
        self.baseline(pr_node(1), pr_node(2))
        self.queue(1)
        self.config(round_limits={"total": 1})
        self.edit_state("rounds.json", lambda r: r["prs"][key(1)]["rounds"].update(total=1))
        self.command()
        self.assertIsNone(self.work())
        self.assert_no_kill_hides_the_work("state.py", "reset-rounds", key(1), code=0)

    def test_a_precheck_that_finds_a_conflict_on_the_same_head(self):
        self.baseline(*stack(1, 2))
        self.set_prs(*stack(1, 2, pr1=CONFLICT))
        self.assertIsNone(self.work())
        self.assert_no_kill_hides_the_work("precheck.py", code=0)

    def test_a_precheck_that_finds_a_failure_where_checks_ran(self):
        self.baseline(*stack(1, 2))
        self.set_prs(*stack(1, 2, pr1={"checks": [running("lint")]}))
        self.assert_quiet()
        self.assertEqual(self.outlook()["prs"][key(1)], {"head_sha": "sha1", "work": None, "ci": True})
        self.set_prs(*stack(1, 2, pr1=LINT_FAILED))
        self.assert_no_kill_hides_the_work("precheck.py", code=0)


if __name__ == "__main__":
    unittest.main()
