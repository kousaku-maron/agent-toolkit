"""Tests that moody-blues waits for the real crazy-diamond, and that the two never wait for each other.

Each bot runs its own scripts, its own fake gh, and its own fake orca, in a home of its own. Only the files that connect
them go across: crazy-diamond's outlook.json and moody-blues' artifacts."""
import datetime
import importlib.util
import json
import os
import shutil
import sys
import time
import unittest

AUTOMATIONS = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))


def stack_order_tests(bot):
    """The bot's tests/test_stack_order.py. Both bots have one, so each gets a module name of its own."""
    tests = os.path.join(AUTOMATIONS, bot, "tests")
    sys.path.insert(0, tests)
    spec = importlib.util.spec_from_file_location(bot.replace("-", "_") + "_stack_order",
                                                  os.path.join(tests, "test_stack_order.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


crazy, moody = stack_order_tests("crazy-diamond"), stack_order_tests("moody-blues")
key, sha = moody.key, moody.sha
NUMBERS = (1, 2, 3)


class BothBots(unittest.TestCase):
    """A stack of three. crazy-diamond has seen all of it clean, and moody-blues has verified nothing."""

    def setUp(self):
        self.crazy, self.moody = crazy.StackCase(), moody.TurnCase()
        for bot in (self.crazy, self.moody):
            self.addCleanup(bot.doCleanups)
            bot.setUp()
        self.shas = {n: sha(n) for n in NUMBERS}
        self.crazy.baseline(*self.crazy_prs())
        self.moody.write_outlook(None)
        os.symlink(os.path.join(self.crazy.state, "outlook.json"), os.path.join(self.moody.home, moody.OUTLOOK))

    def crazy_prs(self, **nodes):
        return crazy.stack(*NUMBERS, **{f"pr{n}": {"sha": self.shas[n], **nodes.get(f"pr{n}", {})} for n in NUMBERS})

    def crazy_tick(self, **nodes):
        shutil.copytree(os.path.join(self.moody.home, "state", "verifications"),
                        os.path.join(self.crazy.home, "state", "verifications"), dirs_exist_ok=True)
        return [int(k.split("#")[1]) for k in self.crazy.tick(*self.crazy_prs(**nodes))[0]]

    def moody_tick(self, **nodes):
        started = self.moody.tick(*moody.stack(*NUMBERS, **{f"pr{n}": {"sha": self.shas[n], **nodes.get(f"pr{n}", {})}
                                                            for n in NUMBERS}))
        self.assertNotIn("cannot be read", self.moody.stderr)
        return started

    def verify(self, number):
        self.moody.verify(number, int(self.shas[number][3:7]))

    def test_a_fix_of_the_bottom_pr_goes_up_before_the_next_pr_is_verified(self):
        self.assertEqual(self.moody_tick(), [1])
        self.verify(1)
        self.assertEqual(self.crazy_tick(pr1=crazy.CONFLICT), [1])
        self.assertEqual(self.moody_tick(), [])
        self.assertIn("crazy-diamond is on it: a worker runs on it", self.moody.waiting(2))

        self.shas = {n: sha(n, 2) for n in NUMBERS}
        self.assertEqual(self.moody_tick(), [1])
        self.verify(1)
        self.crazy.done(1, self.shas[1])
        self.assertEqual(self.moody_tick(), [])
        self.assertIn("crazy-diamond has not looked at its new head yet", self.moody.waiting(2))
        self.assertEqual(self.crazy_tick(), [])
        for number in (2, 3):
            self.assertEqual(self.moody_tick(), [number])
            self.verify(number)

    def test_findings_hold_the_pr_above_also_before_crazy_diamond_has_run_again(self):
        self.crazy.config(verifier_artifacts_dir="state/verifications")
        self.assertEqual(self.moody_tick(), [1])
        self.moody.verify(1, findings=[moody.make_finding()])
        self.assertEqual(self.moody_tick(), [])
        self.assertIn("crazy-diamond has not looked at its verification yet", self.moody.waiting(2))
        time.sleep(2)  # written_at has whole seconds, and moody-blues leaves one more
        self.assertEqual(self.crazy_tick(), [1])
        self.assertEqual(self.moody_tick(), [])
        self.assertIn("crazy-diamond is on it: a worker runs on it", self.moody.waiting(2))
        self.crazy.done(1, self.shas[1])  # it left the finding to the owner
        self.assertEqual(self.moody_tick(), [2])

    def test_a_held_pr_below_stops_neither_bot(self):
        os.makedirs(os.path.join(self.moody.home, "state", "verifications"), exist_ok=True)
        self.crazy_tick()
        r = self.crazy.run_script("state.py", "hold", moody.REPO, "1", "--for", "1h")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.crazy_tick(pr1=crazy.CONFLICT, pr2=crazy.CONFLICT), [2])
        self.assertEqual(self.moody_tick(), [1])
        self.verify(1)
        self.assertEqual(self.moody_tick(), [2])

    def test_a_hold_that_ends_without_another_crazy_diamond_precheck_stops_the_pr_above(self):
        for change_came in ("before the hold", "during the hold"):
            with self.subTest(change_came):
                self.setUp()
                self.assertEqual(self.moody_tick(), [1])
                self.verify(1)
                if change_came == "before the hold":
                    self.crazy.set_prs(*self.crazy_prs(pr1=crazy.CONFLICT))
                    self.assertEqual(self.crazy.precheck().returncode, 0)
                    self.crazy.route_all()
                r = self.crazy.run_script("state.py", "hold", moody.REPO, "1", "--for", "1h")
                self.assertEqual(r.returncode, 0, r.stderr)
                if change_came == "during the hold":
                    self.assertEqual(self.crazy_tick(pr1=crazy.CONFLICT), [])
                until = (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(seconds=3)).replace(microsecond=0)
                self.crazy.edit_state(
                    "holds.json", lambda h: h["holds"][f"{moody.REPO} 1"].update(until=until.isoformat()))
                self.crazy.command()
                before = self.crazy.outlook()
                self.assertIsNone(before["prs"][key(1)]["work"])
                time.sleep(3)
                self.assertEqual(self.moody_tick(), [])
                self.assertIn("crazy-diamond takes it up from", self.moody.waiting(2))
                self.assertEqual(self.crazy.outlook(), before)
                self.assertEqual(self.crazy_tick(pr1=crazy.CONFLICT), [1])

    def test_a_fix_that_failed_is_verified_again_after_a_merge_of_the_base_branch(self):
        self.crazy.config(verifier_artifacts_dir="state/verifications", round_limits={"verifier": 1})
        finding = moody.make_finding()
        self.assertEqual(self.moody_tick(), [1])
        self.moody.verify(1, findings=[finding])
        self.assertEqual(self.crazy_tick(), [1])
        entry = {"schema_version": 1, "recorded_at": "2026-12-21T11:00:00+00:00", "repo": moody.REPO, "pr_number": 1,
                 "target_sha": sha(1), "artifact": "a.json", "severity": "blocking", "disposition": "fixed",
                 "fingerprint": moody.moody_blues.finding_fingerprint(finding), "actor": "worker", "reason": "fixed",
                 "commit_sha": sha(1, 2)}
        with open(os.path.join(self.crazy.state, "verifier-triage.jsonl"), "w", encoding="utf-8") as f:
            f.write(json.dumps(entry) + "\n")
        self.shas[1] = sha(1, 2)
        self.crazy.done(1, self.shas[1])
        self.assertEqual(self.moody_tick(), [1])
        self.moody.verify(1, 2, findings=[finding])
        self.crazy_tick()

        self.shas[1] = sha(1, 3)
        base, same = "base1111111", moody.diff("src/file1.py")
        self.moody.gh.update(ancestors={sha(1, 3): [sha(1, 2)]},
                             diffs={f"{base}...{sha(1, 2)}": same, f"{base}...{sha(1, 3)}": same})
        self.crazy_tick()
        self.assertIn(1, self.moody_tick())
        self.assertIsNone(self.moody.artifact(1, 3))


if __name__ == "__main__":
    unittest.main()
