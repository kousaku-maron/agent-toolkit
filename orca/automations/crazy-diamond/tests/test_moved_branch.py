"""What becomes of the work of a worker that stopped because someone else pushed to its PR (`state.py done --moved`).

Runs the real scripts against tests/fake_gh.py and tests/fake_orca.py, as test_crazy_diamond.py does.
"""
import os
import unittest

import test_stack_order as stacks
from test_crazy_diamond import REPO, base_config, check, comment, minutes_ago, pr_node
from test_stack_order import CONFLICT, key, stack

REMARK = {"comments": [comment("C1")]}


class MovedCase(stacks.StackCase):
    def setUp(self):
        super().setUp()
        self.baseline(*stack(1, 2))

    def start(self, **fields):
        self.assertEqual(self.tick(*stack(1, 2, pr1=fields))[0], [key(1)])

    def head(self, sha, **fields):
        self.set_prs(*stack(1, 2, pr1=dict(sha=sha, **fields)))

    def moved(self, sha="sha1"):
        return self.done(1, sha, "--moved")

    def record(self):
        return self.workers().get(key(1))

    def queued_kinds(self):
        self.precheck()
        self.assertIn(self.state_of(1), ("queued", None))
        return sorted(e["kind"] for e in self.record()["events"]) if self.record() else None


class DoingItAgain(MovedCase):
    def test_a_comment_and_a_conflict_start_again_on_the_new_head(self):
        self.start(**CONFLICT, **REMARK)
        dispatch = self.record()["dispatch"]
        self.assertEqual(self.moved(), {"key": key(1), "item": None, "retry": True})
        self.assertEqual(self.start_all(), [])
        self.head("sha2", **CONFLICT, **REMARK)
        self.assertEqual(self.precheck().returncode, 0)
        [record] = self.start_all()
        self.assertEqual((record["key"], record["head_sha"], record["start_head_sha"]), (key(1), "sha2", "sha2"))
        self.assertEqual({e["kind"]: e["pr"]["head_sha"] for e in record["events"]}, {"conflict": "sha2", "comment": "sha2"})
        [stop] = record["moved"]
        self.assertEqual((stop["dispatch"], stop["head_sha"]), (dispatch, "sha1"))

    def test_a_precheck_that_began_before_the_worker_stopped_leaves_the_record_alone(self):
        self.start(**REMARK)
        self.moved()
        stopped_at = self.record()["moved"][0]["at"]
        self.edit_state("workers.json", lambda w: w[key(1)]["moved"][0].update(at=minutes_ago(-1)))
        self.head("sha2", **REMARK)
        self.assertEqual(self.tick()[0], [])
        self.assertEqual(self.state_of(1), "moved")
        self.edit_state("workers.json", lambda w: w[key(1)]["moved"][0].update(at=stopped_at))
        self.assertEqual(self.tick()[0], [key(1)])

    def test_a_precheck_that_dies_after_it_queued_the_pr_again_has_written_the_new_head(self):
        self.start(**REMARK)
        self.moved()
        self.head("sha2", **REMARK)
        pending = os.path.join(self.state, "pending.json")
        with open(pending, "w") as f:
            f.write("{")  # the precheck reads it after it has written workers.json
        os.utime(pending, (os.path.getmtime(pending) - 16 * 60,) * 2)
        self.assertIn("JSONDecodeError", self.precheck().stderr)
        self.assertEqual(self.state_of(1), "queued")
        os.remove(pending)
        [record] = self.start_all()
        self.assertEqual(record["head_sha"], "sha2")

    def test_the_conflict_is_dropped_only_when_github_says_that_it_is_gone(self):
        for mergeable, kinds in (("MERGEABLE", ["comment"]), ("UNKNOWN", ["comment", "conflict"])):
            with self.subTest(mergeable):
                self.start(**CONFLICT, **REMARK)
                self.moved()
                self.head("sha2", mergeable=mergeable, **REMARK)
                self.assertEqual(self.queued_kinds(), kinds)
                self.setUp()

    def test_a_conflict_that_was_dropped_fires_when_it_comes_back(self):
        self.start(**CONFLICT)
        self.moved()
        self.head("sha2")
        self.assertIsNone(self.queued_kinds())
        self.head("sha3", **CONFLICT)
        self.assertEqual(self.tick()[0], [key(1)])

    def test_findings_and_failures_of_the_old_commit_are_dropped(self):
        self.config(verifier_artifacts_dir="state/verifications")
        self.verifier_finds_a_defect()
        self.start(checks=[check("lint")], **REMARK)
        self.assertEqual(sorted(e["kind"] for e in self.record()["events"]), ["ci_failed", "comment", "verifier"])
        self.moved()
        self.head("sha2", **REMARK)
        self.assertEqual(self.queued_kinds(), ["comment"])

    def test_a_failure_and_a_finding_of_the_new_head_that_came_before_the_worker_stopped_are_not_lost(self):
        self.config(verifier_artifacts_dir="state/verifications")
        self.start(checks=[check("lint")])
        self.verifier_finds_a_defect(sha="sha2")
        self.head("sha2", checks=[check("test")])
        self.assertEqual(self.tick()[0], [])
        self.assertEqual([e["kind"] for e in self.record()["events"]], ["ci_failed", "verifier"])  # no new failure
        self.moved()
        self.assertEqual(self.tick()[0], [key(1)])
        self.assertEqual({(e["kind"], e["detail"]["sha"]) for e in self.record()["events"]},
                         {("ci_failed", "sha2"), ("verifier", "sha2")})

    def test_an_excluded_pr_leaves_the_queue(self):
        self.config(exclude={"labels": ["skip"]})
        self.start(**REMARK)
        self.moved()
        self.head("sha2", labels=["skip"], **REMARK)
        self.assertEqual(self.tick()[0], [])
        self.assertEqual(self.workers(), {})

    def test_nothing_left_means_no_record_and_no_worker(self):
        self.start(checks=[check("lint")])
        self.moved()
        self.head("sha2")
        self.assertEqual(self.tick(), ([], []))
        self.assertEqual(self.workers(), {})

    def test_the_worker_after_a_lost_one_starts_although_no_change_is_left(self):
        self.start(checks=[check("lint")])
        self.edit_state("workers.json", lambda w: w[key(1)].update(lost=[{"dispatch": "a", "at": minutes_ago(9), "why": "x"}]))
        self.moved()
        self.head("sha2")
        self.assertEqual(self.precheck().returncode, 0)
        [record] = self.start_all()
        self.assertEqual((record["head_sha"], len(record["lost"]), [e["kind"] for e in record["events"]]),
                         ("sha2", 1, ["ci_failed"]))

    def test_a_change_that_comes_before_the_next_precheck_joins_the_record(self):
        self.start(**REMARK)
        self.head("sha2", comments=[comment("C1"), comment("C2")])
        self.assertEqual(self.precheck().returncode, 0)
        self.moved()
        self.assertEqual([r["to"] for r in self.route_all()], ["queue"])
        self.assertEqual(self.state_of(1), "moved")
        self.assertEqual(self.tick()[0], [key(1)])
        self.assertEqual(len(self.record()["events"]), 2)

    def test_the_push_of_the_worker_before_the_move_counts_as_a_round(self):
        self.start(**REMARK)
        self.moved(sha="sha2")
        self.assertEqual(self.state_file("rounds.json")["prs"][key(1)]["rounds"]["comment_human"], 1)


class TheBrake(MovedCase):
    def move(self, n):
        self.head(f"sha{n + 1}", comments=[comment(f"C{i}") for i in range(1, n + 2)])
        self.assertEqual(self.tick()[0], [])
        return self.moved(sha=f"worker{n}")

    def test_the_third_stop_in_a_row_goes_to_the_owner_also_with_new_changes_and_reset_rounds(self):
        self.start(**REMARK)
        for n in (1, 2):
            self.assertTrue(self.move(n)["retry"])
            self.assertEqual(self.tick()[0], [key(1)])
            self.assertEqual(self.state_file("rounds.json")["prs"][key(1)]["rounds"]["total"], 0)
        last = self.move(3)
        self.assertEqual((last["key"], last["retry"], last["kinds"]), (key(1), False, ["comment"]))
        self.assertEqual([stop["head_sha"] for stop in last["moved"]], ["worker1", "worker2", "worker3"])
        self.assertEqual(self.workers(), {})
        self.assertEqual(self.tick(), ([], []))

    def test_a_change_routed_to_the_record_between_two_workers_does_not_start_the_count_again(self):
        self.start(**REMARK)
        for n in (2, 3):
            self.head(f"sha{n}", comments=[comment(f"C{i}") for i in range(1, n + 1)])
            self.assertEqual(self.precheck().returncode, 0)
            self.assertTrue(self.moved()["retry"])
            self.route_all()
            self.assertEqual(self.tick()[0], [key(1)])
        self.assertFalse(self.moved()["retry"])

    def test_a_worker_that_finishes_in_between_starts_the_count_again(self):
        self.start(**REMARK)
        for n in (1, 2):
            self.move(n)
            self.assertEqual(self.tick()[0], [key(1)])
        self.done(1, sha="sha3")
        self.head("sha3", comments=[comment(f"C{i}") for i in range(1, 6)])
        self.assertEqual(self.tick()[0], [key(1)])
        self.assertNotIn("moved", self.record())
        self.assertTrue(self.moved(sha="sha3")["retry"])


class WhileItWaits(MovedCase):
    def test_a_held_pr_does_not_start_until_the_hold_is_released(self):
        self.start(**REMARK)
        self.moved()
        self.assertEqual(self.run_script("state.py", "hold", REPO, "1", "--for", "1h").returncode, 0)
        self.head("sha2", **REMARK)
        self.assertEqual(self.tick()[0], [])
        self.assertIn("held:", self.show()["waiting"][key(1)])
        self.run_script("state.py", "release", REPO, "1")
        self.assertEqual(self.tick()[0], [key(1)])

    def test_it_takes_no_slot(self):
        self.write_config(dict(base_config(), max_parallel_workers="1"))
        both = [pr_node(1, **REMARK), pr_node(7, **CONFLICT)]
        self.assertEqual(self.tick(*both)[0], [key(1)])
        self.moved()
        self.assertEqual([r["key"] for r in self.start_all()], [key(7)])

    def test_the_pr_above_waits_for_it(self):
        self.start(**REMARK)
        self.assertEqual(self.tick(*stack(1, 2, pr1=REMARK, pr2=CONFLICT))[0], [])
        self.moved()
        self.assertEqual(self.start_all(), [])
        self.assertIn(f"waits for {key(1)} below it: it is queued for a worker", self.show()["waiting"][key(2)])
        self.assertEqual(self.outlook()["prs"][key(1)]["work"], "it is queued for a worker")
        self.assertEqual(self.tick(*stack(1, 2, pr1=dict(sha="sha2", **REMARK), pr2=CONFLICT))[0], [key(1)])

    def test_the_old_run_changes_nothing_any_more(self):
        self.start(**REMARK)
        old = self.record()
        self.moved()
        before = self.record()
        self.started(key(1), old["run"], old["dispatch"], code=1)
        for flags in ((), ("--moved",)):
            r = self.run_script("state.py", "done", key(1), "--run", old["run"], "--head-sha", "sha1", *flags)
            self.assertEqual(r.returncode, 1, r.stdout)
        self.assertEqual(self.record(), before)

    def test_moved_needs_the_run_and_the_head(self):
        self.start(**REMARK)
        before, run = self.record(), self.record()["run"]
        for flags in ((), ("--run", run), ("--head-sha", "sha1")):
            r = self.run_script("state.py", "done", key(1), *flags, "--moved")
            self.assertEqual(r.returncode, 2, (flags, r.stdout))
        self.assertEqual(self.record(), before)


if __name__ == "__main__":
    unittest.main()
