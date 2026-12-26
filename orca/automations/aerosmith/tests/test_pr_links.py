"""`state.py done` after a report: the record, the links between the PR and the issues it fixes, and the comments on
the fixes. Real scripts against the fake gh (tests/fake_gh.py), in the bot home of test_aerosmith.BotHome."""
import json
import os
import subprocess
import unittest

import test_aerosmith
from test_aerosmith import A, REPO, base_config, base_fixture, body, issue, key, pr, row

SHA = "0123456789abcdef0123456789abcdef01234567"
ONE, TWO, BODY = key(1), key(2), body(A)
JOINED = "pr#100-b1"
OWN = f"{A}-b1"


class Reports(test_aerosmith.BotHome):
    """Ticket A has a body task and issues 1 and 2, not yet in a bundle."""

    def setUp(self):
        super().setUp()
        self.write_config(dict(base_config(), max_parallel_workers=9))
        self.write_fixture(dict(base_fixture(), rows=[row(A, text=f"{issue(1)} {issue(2)}")]))
        self.assertEqual(self.precheck().returncode, 0)

    def start_own(self):
        """A bundle with no PR yet runs, with all three tasks."""
        self.agent_run()
        self.assertEqual(self.start()["bundle"], OWN)

    def start_joined(self, text="", **entry):
        """A bundle of issues 1 and 2 that adds to the open PR #100 runs; returns what `next` printed."""
        self.edit_pr(pr(100), **dict({"state": "OPEN", "isDraft": True, "headRefName": "feature/x", "body": text},
                                     **entry))
        self.agent_run(targets={ONE: 100, TWO: 100})
        while (b := self.start())["bundle"] != JOINED:
            pass
        return b

    def result(self, code, bundle, **report):
        """`done` with the report, which must exit with `code`; returns its JSON, and stderr in self.said."""
        r = self.done(bundle, **report)
        self.said = r.stderr
        self.assertEqual(r.returncode, code, r.stdout + r.stderr)
        return json.loads(r.stdout)

    def state_bytes(self):
        with open(os.path.join(self.state, "state.json"), "rb") as f:
            return f.read()

    def gh_calls(self):
        if not os.path.exists(self.gh_log):
            return []
        with open(self.gh_log) as f:
            return [json.loads(line) for line in f]


class Links(Reports):
    def test_a_new_pr_that_closes_its_issues_is_done(self):
        self.start_own()
        self.edit_pr(pr(11), body="Closes #1\nCloses #2\n")
        out = self.result(0, OWN, pr=pr(11), handled=[BODY, ONE, TWO])
        self.assertEqual(out["links"], {"status": "ok", "missing": {}, "extra": [], "closes_on_merge": True})
        self.assertEqual((out["state"], self.tasks()), ("pr_open", {BODY: "in_pr", ONE: "in_pr", TWO: "in_pr"}))
        self.assertEqual(self.said, "")

    def test_a_forgotten_closes_is_recorded_and_named_and_the_same_report_passes_once_it_is_there(self):
        self.start_own()
        self.edit_pr(pr(11), state="OPEN", isDraft=True, body="What changed.\n\nCloses #1\n")
        report = {"pr": pr(11), "handled": [BODY, ONE, TWO]}
        out = self.result(3, OWN, **report)
        self.assertEqual((out["links"]["status"], out["links"]["missing"]), ("mismatch", {TWO: "Closes #2"}))
        self.assertIn("is recorded", self.said.splitlines()[0])
        self.assertEqual((self.ledger()["bundles"][OWN]["state"], set(self.tasks().values())), ("pr_open", {"in_pr"}))
        self.assertEqual(self.precheck().returncode, 1, "no slot is held, and nothing starts again")
        self.assertIsNone(self.start())
        [command] = [line for line in self.said.splitlines() if "gh pr edit" in line]
        subprocess.run(["sh", "-c", command], check=True, env=self.env(), capture_output=True)
        self.assertEqual(self.gh["prs"][pr(11)]["body"], "Closes #2\n\nWhat changed.\n\nCloses #1\n\n")
        self.assertEqual(self.result(0, OWN, **report)["links"]["status"], "ok")

    def test_adding_to_the_goal_pr_needs_the_lines_beside_those_it_has(self):
        self.start_joined("Closes #50\n")
        report = {"handled": [ONE, TWO]}
        self.assertEqual(self.result(3, JOINED, **report)["links"]["missing"], {ONE: "Closes #1", TWO: "Closes #2"})
        self.close_in(pr(100), ONE, TWO)
        out = self.result(0, JOINED, **report)["links"]
        self.assertEqual((out["status"], out["extra"]), ("ok", []), "issue 50 is no task of this bundle")

    def test_a_later_run_also_checks_the_issues_of_the_earlier_ones(self):
        self.start_own()
        self.edit_pr(pr(11), state="OPEN", isDraft=True)
        self.report(OWN, pr=pr(11), handled=[BODY, ONE])
        self.precheck()
        _, [route] = self.agent_run()
        self.assertEqual((route["to"], self.start()["run"]), ("reopen", 2))
        self.edit_pr(pr(11), body="Closes #2\n")
        out = self.result(3, OWN, pr=pr(11), handled=[TWO])
        self.assertEqual(out["links"]["missing"], {ONE: "Closes #1"})

    def test_on_another_base_the_line_counts_and_merging_there_closes_nothing(self):
        self.start_joined("Closes #1\nCloses #2\n", baseRefName="release/x")
        out = self.result(0, JOINED, handled=[ONE, TWO])
        self.assertEqual(out["links"], {"status": "ok", "missing": {}, "extra": [], "closes_on_merge": False})

    def test_on_another_base_a_link_without_the_line_does_not_count(self):
        self.start_joined("Closes #1\n", baseRefName="release/x", links=[issue(1), issue(2)])
        self.assertEqual(self.result(3, JOINED, handled=[ONE, TWO])["links"]["missing"], {TWO: "Closes #2"})

    def test_a_native_stack_on_the_default_branch_closes_on_merge(self):
        self.start_joined("Closes #1\nCloses #2\n", baseRefName="feature/below", stack="main")
        self.assertIs(self.result(0, JOINED, handled=[ONE, TWO])["links"]["closes_on_merge"], True)

    def test_a_pr_of_another_repository_names_the_repository_of_the_issue(self):
        self.start_own()
        url = pr(7).replace(REPO, "example-org/other")
        self.edit_pr(url, body=f"Closes #1\nCloses {REPO}#2\n")
        report = {"pr": url, "handled": [BODY, ONE, TWO]}
        self.assertEqual(self.result(3, OWN, **report)["links"]["missing"], {ONE: f"Closes {REPO}#1"},
                         "#1 there is the other repository's issue")
        self.close_in(url, ONE)
        self.result(0, OWN, **report)

    def test_a_closes_for_an_issue_that_is_not_handled_is_extra(self):
        self.start_own()
        self.edit_pr(pr(11), body="Closes #1\nCloses #2\n")
        out = self.result(3, OWN, pr=pr(11), handled=[BODY, ONE], left=[TWO])
        self.assertEqual((out["links"]["missing"], out["links"]["extra"]), ({}, [TWO]))
        self.assertIn(TWO, self.said)
        self.assertEqual(self.tasks()[TWO], "open")

    def test_when_github_cannot_be_read_the_report_is_recorded_and_the_check_runs_later(self):
        self.start_own()
        self.close_in(pr(11), ONE, TWO)
        self.write_gh(dict(self.gh, fail=["/pulls/11"]))
        report = {"pr": pr(11), "handled": [BODY, ONE, TWO]}
        out = self.result(4, OWN, **report)
        self.assertEqual((out["links"]["status"], out["links"]["missing"], out["state"]), ("unread", {}, "pr_open"))
        self.assertIn("HTTP 502", out["links"]["error"])
        self.assertEqual((self.ledger()["bundles"][OWN]["state"], set(self.tasks().values())), ("pr_open", {"in_pr"}))
        self.assertIn("is recorded", self.said)
        self.write_gh(dict(self.gh, fail=[]))
        self.assertEqual(self.result(0, OWN, **report)["links"]["status"], "ok")

    def test_a_keyword_in_code_or_a_comment_does_not_count(self):
        self.start_joined("```\nCloses #1\n```\n<!-- Closes #2 -->\n", baseRefName="release/x")
        self.assertEqual(list(self.result(3, JOINED, handled=[ONE, TWO])["links"]["missing"]), [ONE, TWO])

    def test_a_line_github_has_not_linked_yet_is_not_to_be_added_again(self):
        self.start_own()
        self.edit_pr(pr(11), body="Fixes #1 and\nCloses #2\n")  # the fake links only `Closes` lines
        self.assertEqual(self.result(3, OWN, pr=pr(11), handled=[BODY, ONE, TWO])["links"]["missing"],
                         {ONE: "Closes #1"})
        self.assertIn("has not linked it", self.said)
        self.assertNotIn("gh pr edit", self.said)

    def test_a_merged_pr_leaves_the_issue_to_the_owner(self):
        self.start_own()
        self.edit_pr(pr(11), state="MERGED", body="Closes #1\n")
        self.result(3, OWN, pr=pr(11), handled=[BODY, ONE, TWO])
        self.assertIn("by hand", self.said)
        self.assertNotIn("gh pr edit", self.said)
        self.assertNotIn("run the same done again", self.said)

    def test_the_command_works_when_the_description_ends_in_an_open_code_block(self):
        self.start_own()
        self.edit_pr(pr(11), baseRefName="release/x", body="log:\n```\nboom\n")
        report = {"pr": pr(11), "handled": [BODY, ONE, TWO]}
        self.result(3, OWN, **report)
        [command] = [line for line in self.said.splitlines() if "gh pr edit" in line]
        subprocess.run(["sh", "-c", command], check=True, env=self.env(), capture_output=True)
        self.assertEqual(self.result(0, OWN, **report)["links"]["status"], "ok")

    def test_a_report_that_names_no_pr_url_or_no_task_ids_is_refused_before_it_is_recorded(self):
        self.start_own()
        before = self.state_bytes()
        for wrong in ({"pr": issue(11)}, {"pr": 11}, {"pr": pr(11), "handled": ONE}, {"pr": pr(11), "left": [7]}):
            with self.subTest(wrong):
                r = self.done(OWN, **wrong)
                self.assertEqual((r.returncode, r.stdout, "Traceback" in r.stderr), (1, "", False), r.stderr)
                self.assertEqual(self.state_bytes(), before)
        self.edit_pr(pr(11), body="Closes #1\nCloses #2\n")
        self.result(0, OWN, pr=pr(11), handled=[BODY, ONE, TWO])

    def test_a_body_task_needs_no_line_and_nothing_to_check_reads_nothing(self):
        self.agent_run(targets={ONE: "ask", TWO: "ask"})
        self.assertEqual([t["id"] for t in self.start()["tasks"]], [BODY])
        before = self.gh_calls()
        out = self.result(0, OWN, pr=pr(11), handled=[BODY])
        self.assertEqual(out["links"], {"status": "none", "missing": {}, "extra": [], "closes_on_merge": None})
        self.assertEqual(self.gh_calls(), before)

    def test_with_no_pr_nothing_is_read(self):
        self.start_own()
        before = self.gh_calls()
        self.assertEqual(self.result(0, OWN, pr=None, handled=[], left=[ONE])["links"]["status"], "none")
        self.assertEqual(self.gh_calls(), before)

    def test_a_pr_that_handled_nothing_must_close_nothing(self):
        self.start_joined("Closes #2\n")
        out = self.result(3, JOINED, handled=[], left=[ONE, TWO])
        self.assertEqual((out["links"]["missing"], out["links"]["extra"]), ({}, [TWO]))

    def test_a_broken_config_does_not_hold_the_record_back(self):
        self.start_joined("Closes #1\nCloses #2\n")
        self.write_config(dict(base_config(), post_fix_comments="yes"))
        out = self.result(4, JOINED, handled=[ONE, TWO])
        self.assertEqual((out["state"], out["links"]["status"]), ("pr_open", "ok"))
        self.assertEqual({c["status"] for c in out["comments"].values()}, {"failed"})
        self.assertEqual(self.tasks()[ONE], "in_pr")
        self.write_config(base_config())
        self.assertEqual(self.result(0, JOINED, handled=[ONE, TWO])["comments"], {})


class SameReportAgain(Reports):
    def assert_unchanged(self, code, bundle, **report):
        before = self.state_bytes()
        self.result(code, bundle, **report)
        self.assertEqual(self.state_bytes(), before)

    def test_with_a_pr(self):
        self.start_own()
        report = {"pr": pr(11), "handled": [BODY, ONE]}
        self.report(OWN, **report)
        self.assert_unchanged(0, OWN, **report)

    def test_without_a_pr(self):
        self.start_own()
        report = {"pr": None, "left": [ONE], "reason": "did not reproduce"}
        self.report(OWN, **report)
        self.assert_unchanged(0, OWN, **report)

    def test_after_a_task_it_left_out_went_to_another_bundle(self):
        self.start_own()
        report = {"pr": pr(11), "handled": [BODY, ONE]}
        self.report(OWN, **report)
        self.set_pr(pr(11), draft=False)
        self.precheck()
        self.agent_run()
        self.ok("answer", A, "new")
        self.precheck()
        self.agent_run()
        self.assertEqual(self.ledger()["tasks"][TWO]["bundle"], f"{A}-b2")
        self.assert_unchanged(0, OWN, **report)

    def test_after_the_owner_answered_a_retarget(self):
        self.start_joined()
        report = {"handled": [TWO], "retarget": {ONE: "blame shows #99"}}
        self.close_in(pr(100), TWO)
        self.result(0, JOINED, **report)
        self.edit_pr(pr(99), state="MERGED", baseRefName="main")
        self.ok("target", ONE, "99", "--source", "owner", "--evidence", "the owner said so")
        self.assert_unchanged(0, JOINED, **report)
        self.assertEqual(self.ledger()["tasks"][ONE]["goal"]["key"], "pr#99")


class CorrectedReport(Reports):
    def test_a_partly_fixed_issue_is_taken_out_of_handled_and_put_back(self):
        self.start_own()
        self.edit_pr(pr(11), body="Closes #1\nPart of #2\n")
        self.result(3, OWN, pr=pr(11), handled=[BODY, ONE, TWO])
        out = self.result(0, OWN, pr=pr(11), handled=[BODY, ONE])
        self.assertEqual(out["tasks"], {BODY: "in_pr", ONE: "in_pr", TWO: "open"})
        self.assertNotIn(TWO, self.ledger()["bundles"][OWN]["tasks"])
        self.close_in(pr(11), TWO)
        out = self.result(0, OWN, pr=pr(11), handled=[BODY, ONE, TWO])
        self.assertEqual(out["tasks"], {BODY: "in_pr", ONE: "in_pr", TWO: "in_pr"})
        self.assertIn(TWO, self.ledger()["bundles"][OWN]["tasks"])

    def test_an_issue_two_workers_fix_only_in_part_stops(self):
        self.start_own()
        self.edit_pr(pr(11), isDraft=True, body="Closes #1\nPart of #2\n")
        self.assertEqual(self.result(0, OWN, pr=pr(11), handled=[BODY, ONE])["tasks"][TWO], "open")
        self.precheck()
        self.agent_run()
        self.assertEqual([t["id"] for t in self.start()["tasks"]], [TWO])
        self.assertEqual(self.result(0, OWN, handled=[])["tasks"][TWO], "stopped")

    def refused(self, needle, **report):
        before = self.state_bytes()
        r = self.done(OWN, **report)
        self.assertEqual((r.returncode, r.stdout), (1, ""))
        self.assertIn(needle, r.stderr)
        self.assertEqual(self.state_bytes(), before)

    def test_a_task_that_moved_on_is_not_changed(self):
        self.start_own()
        self.report(OWN, pr=pr(11), handled=[BODY, ONE], left=[TWO])
        self.ok("stop-task", TWO, "someone else fixes it")
        self.refused(TWO, pr=pr(11), handled=[BODY, TWO])

    def test_another_pr_than_the_recorded_one_is_refused(self):
        self.start_own()
        self.report(OWN, pr=pr(11), handled=[BODY, ONE, TWO])
        self.refused(pr(11), pr=pr(12), handled=[BODY, ONE, TWO])


class FixComments(Reports):
    FIX = {"commit": SHA, "path": "src/a b.py", "lines": "12-20", "reason": "The button now waits for the save."}
    FIXES = {ONE: FIX, TWO: dict(FIX, lines="7", reason="The list is sorted.")}

    def setUp(self):
        super().setUp()
        self.write_config(dict(base_config(), max_parallel_workers=9, post_fix_comments="true"))
        self.write_gh({"files": [f"{SHA}/src/a%20b.py"]})

    def comments(self):
        return self.gh.get("comments", {}).get(pr(100), [])

    def statuses(self, out):
        return {t: c["status"] for t, c in out["comments"].items()}

    def test_one_comment_per_issue_added_to_an_open_pr_and_none_twice(self):
        self.start_joined("Closes #1\nCloses #2\n")
        out = self.result(0, JOINED, handled=[ONE, TWO], fixes=self.FIXES)
        self.assertEqual(out["comments"][ONE], {"status": "posted", "url": f"{pr(100)}#issuecomment-1"})
        self.assertEqual(self.comments(), [
            f"https://github.com/{REPO}/blob/{SHA}/src/a%20b.py#L12-L20\n\n"
            f"issue #1: The button now waits for the save.\n\n<!-- aerosmith fix:{ONE} -->",
            f"https://github.com/{REPO}/blob/{SHA}/src/a%20b.py#L7\n\n"
            f"issue #2: The list is sorted.\n\n<!-- aerosmith fix:{TWO} -->"])
        out = self.result(0, JOINED, handled=[ONE, TWO], fixes=self.FIXES)
        self.assertEqual(self.statuses(out), {ONE: "exists", TWO: "exists"})
        self.assertEqual(len(self.comments()), 2)

    def test_off_by_default(self):
        self.write_config(dict(base_config(), max_parallel_workers=9))
        self.assertIs(self.start_joined("Closes #1\nCloses #2\n")["fix_comments"], False)
        self.assertEqual(self.result(0, JOINED, handled=[ONE, TWO], fixes=self.FIXES)["comments"], {})
        self.assertEqual(self.gh.get("comments", {}), {})

    def test_a_pr_the_bundle_opened_itself_gets_none_until_a_later_run_adds_to_it(self):
        self.agent_run()
        self.assertIs(self.start()["fix_comments"], False)
        self.close_in(pr(100), ONE)
        for _ in range(2):
            out = self.result(0, OWN, pr=pr(100), handled=[BODY, ONE], fixes=self.FIXES)
            self.assertEqual((out["comments"], self.comments()), ({}, []))
        self.edit_pr(pr(100), state="OPEN", isDraft=True)
        self.precheck()
        self.agent_run()
        self.assertIs(self.start()["fix_comments"], True)
        self.close_in(pr(100), TWO)
        self.assertEqual(self.statuses(self.result(0, OWN, handled=[TWO], fixes=self.FIXES)), {TWO: "posted"})

    def test_an_invalid_entry_is_named_and_posted_once_corrected(self):
        self.start_joined("Closes #1\nCloses #2\n")
        for bad in (None, dict(self.FIX, commit="0123456"), dict(self.FIX, path="../x"), dict(self.FIX, path="gone.py"),
                    dict(self.FIX, lines="20-12"), dict(self.FIX, reason=" ")):
            with self.subTest(bad):
                out = self.result(3, JOINED, handled=[ONE, TWO], fixes={ONE: bad, TWO: self.FIXES[TWO]})
                self.assertEqual(out["comments"][ONE]["status"], "invalid")
                self.assertIn(ONE, self.said)
                self.assertEqual(len(self.comments()), 1, "issue 2 has its comment")
        self.result(0, JOINED, handled=[ONE, TWO], fixes=self.FIXES)
        self.assertEqual(len(self.comments()), 2)

    def test_one_that_fails_does_not_stop_the_other_and_a_retry_posts_only_that_one(self):
        self.start_joined("Closes #1\nCloses #2\n")
        self.write_gh(dict(self.gh, fail=["issue #1: "]))
        out = self.result(4, JOINED, handled=[ONE, TWO], fixes=self.FIXES)
        self.assertEqual(self.statuses(out), {ONE: "failed", TWO: "posted"})
        self.write_gh(dict(self.gh, fail=[]))
        out = self.result(0, JOINED, handled=[ONE, TWO], fixes=self.FIXES)
        self.assertEqual(self.statuses(out), {ONE: "posted", TWO: "exists"})
        self.assertEqual(len(self.comments()), 2)

    def test_when_the_comments_cannot_be_read_none_is_posted(self):
        self.start_joined("Closes #1\nCloses #2\n")
        self.write_gh(dict(self.gh, fail=["/comments?"]))
        out = self.result(4, JOINED, handled=[ONE, TWO], fixes=self.FIXES)
        self.assertEqual((self.statuses(out), self.comments()), ({ONE: "failed", TWO: "failed"}, []))

    def test_an_issue_the_pr_does_not_close_gets_its_comment_once_it_does(self):
        self.start_joined("Closes #1\n")
        out = self.result(3, JOINED, handled=[ONE, TWO], fixes=self.FIXES)
        self.assertEqual((self.statuses(out), len(self.comments())), ({ONE: "posted"}, 1))
        self.close_in(pr(100), TWO)
        out = self.result(0, JOINED, handled=[ONE, TWO], fixes=self.FIXES)
        self.assertEqual(self.statuses(out), {ONE: "exists", TWO: "posted"})


if __name__ == "__main__":
    unittest.main()
