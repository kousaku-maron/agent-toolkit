"""Behavior of crazy-diamond against a fake gh (tests/fake_gh.py), never the real GitHub.

Every test runs the real scripts as subprocesses in a temporary bot home with the fake first on PATH,
and asserts exit codes, state files, and output. Run: python3 -m unittest discover -s tests
(tests/test-crazy-diamond.sh).
"""
import datetime
import fcntl
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
AUTOMATION = os.path.dirname(HERE)
SCRIPTS = os.path.join(AUTOMATION, "scripts")
REPO = "example-org/example-app"
OTHER_REPO = "example-org/example-lib"
NOT_WRONG = {
    "step": "not_wrong",
    "seen": "注文を 3 件入れて、直す前と後で合計とメールが同じだった。",
    "users": "注文の画面に出る合計も文言も変わらない。",
    "operators": "管理画面の一覧と書き出しの行が変わらない。",
    "other_code": "呼び出し元は 2 つで、どちらも合計しか読まない。",
    "team_rules": ["AGENTS.md", "docs/naming.md"],
    "fix_places": {"now": 2, "later": 2, "why": "この名前を使うのはこの 2 ファイルだけ。"},
}


def base_config():
    return {"repositories": [REPO], "max_parallel_workers": "2", "state_dir": "state/crazy-diamond"}


def minutes_ago(n):
    return (datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0)
            - datetime.timedelta(minutes=n)).isoformat()


def to_yaml(value, indent=0):
    pad = " " * indent
    lines = []
    for key, v in value.items():
        if isinstance(v, dict):
            lines.append(f"{pad}{key}:")
            lines.append(to_yaml(v, indent + 2))
        elif isinstance(v, list):
            lines.append(f"{pad}{key}:")
            lines += [f"{pad}  - {json.dumps(item)}" for item in v]
        else:
            lines.append(f'{pad}{key}: "{v}"')
    return "\n".join(lines)


def comment(cid, author="bob", at="2026-12-14T01:00:00Z", body="", bot=False, review=None):
    c = {"id": cid, "author": {"__typename": "Bot" if bot else "User", "login": author}, "body": body, "updatedAt": at,
         "url": f"https://example.com/comment/{cid}"}
    if review:
        c["pullRequestReview"] = {"id": review}
    return c


def check(name, conclusion="FAILURE"):
    return {"__typename": "CheckRun", "name": name, "conclusion": conclusion, "status": "COMPLETED",
            "detailsUrl": f"https://example.com/runs/{name}"}


def running(name):
    return dict(check(name, None), status="IN_PROGRESS")


def pr_node(number, repo=REPO, sha="sha1", mergeable="MERGEABLE", checks=(), comments=(), reviews=(), threads=(),
            labels=(), draft=False, head=None, base="main", base_sha="base1", fork=False):
    return {
        "number": number, "url": f"https://github.com/{repo}/pull/{number}", "title": f"PR {number}",
        "isDraft": draft, "isCrossRepository": fork, "mergeable": mergeable, "headRefName": head or f"feature/{number}", "headRefOid": sha,
        "baseRefName": base, "baseRef": {"target": {"oid": base_sha}}, "repository": {"nameWithOwner": repo},
        "labels": {"nodes": [{"name": n} for n in labels]},
        "commits": {"nodes": [{"commit": {"oid": sha, "statusCheckRollup": {
            "state": "FAILURE" if checks else "SUCCESS", "contexts": {"nodes": list(checks)}}}}]},
        "comments": {"nodes": list(comments)},
        "reviews": {"nodes": list(reviews)},
        "reviewThreads": {"nodes": list(threads)},
    }


class BotHome(unittest.TestCase):
    """A bot home with a recorded baseline of PR 1 and PR 2, both clean."""

    def setUp(self):
        self.home = tempfile.mkdtemp(prefix="crazy-diamond-home.")
        self.addCleanup(shutil.rmtree, self.home)
        self.state = os.path.join(self.home, "state", "crazy-diamond")
        self.fixture = os.path.join(self.home, "fixture.json")
        self.log = os.path.join(self.home, "calls.jsonl")
        self.bin = os.path.join(self.home, "bin")
        os.makedirs(self.bin)
        os.symlink(os.path.join(HERE, "fake_gh.py"), os.path.join(self.bin, "gh"))
        os.symlink(os.path.join(HERE, "fake_orca.py"), os.path.join(self.bin, "orca"))
        self.write_config(base_config())
        self.write_fixture({"viewer": "alice", "repos": [REPO, OTHER_REPO], "prs": [pr_node(1), pr_node(2)]})
        r = self.precheck()
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("baseline: recorded 2 PRs", r.stdout)

    def write_config(self, cfg):
        os.makedirs(os.path.join(self.home, "config", "automations"), exist_ok=True)
        with open(os.path.join(self.home, "config", "automations", "crazy-diamond.yaml"), "w") as f:
            f.write(to_yaml(cfg) + "\n")

    def write_fixture(self, fx):
        self.fx = fx
        with open(self.fixture, "w") as f:
            json.dump(fx, f)

    def set_prs(self, *nodes, **extra):
        self.write_fixture(dict(self.fx, prs=list(nodes), **extra))

    def run_script(self, name, *args, cwd=None, **env):
        env = {**os.environ, "PATH": self.bin + os.pathsep + os.environ["PATH"], "FAKE_GH_FIXTURE": self.fixture,
               "FAKE_GH_LOG": self.log, "FAKE_ORCA": os.path.join(self.home, "orca.json"),
               "FAKE_ORCA_LOCK": os.path.join(self.state, "state.lock"), **env}
        cmd = ([os.path.join(SCRIPTS, name)] if name.endswith(".sh")
               else [sys.executable, os.path.join(SCRIPTS, name), "--home", self.home])
        return subprocess.run(cmd + list(args), capture_output=True, text=True, env=env, timeout=60, cwd=cwd)

    def precheck(self):
        return self.run_script("precheck.py")

    def write_json(self, name, data):
        path = os.path.join(self.home, name)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f)
        return path

    def state_file(self, name):
        path = os.path.join(self.state, name)
        if not os.path.exists(path):
            return None
        with open(path) as f:
            return json.load(f)

    def calls(self):
        if not os.path.exists(self.log):
            return []
        with open(self.log) as f:
            return [json.loads(line) for line in f]

    def events(self):
        """Runs the precheck, asserts it wrote pending.json, claims it, and returns its events."""
        r = self.precheck()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        claimed = self.run_script("state.py", "claim")
        self.assertEqual(claimed.returncode, 0, claimed.stderr)
        self.run_script("state.py", "finish")
        return json.loads(claimed.stdout)["events"]

    def assert_quiet(self):
        r = self.precheck()
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIsNone(self.state_file("pending.json"))
        return r

    def edit_state(self, name, change):
        data = self.state_file(name)
        change(data)
        with open(os.path.join(self.state, name), "w") as f:
            json.dump(data, f)

    def route_all(self):
        claimed = self.run_script("state.py", "claim")
        self.assertEqual(claimed.returncode, 0, claimed.stderr)
        routes = []
        for ev in json.loads(claimed.stdout)["events"]:
            r = self.run_script("state.py", "route", ev["key"])
            self.assertEqual(r.returncode, 0, r.stderr)
            routes.append(json.loads(r.stdout))
        self.run_script("state.py", "finish")
        return routes

    def start_all(self):
        started = []
        while True:
            r = self.run_script("state.py", "next")
            if r.returncode == 1:
                return started
            self.assertEqual(r.returncode, 0, r.stderr)
            rec = json.loads(r.stdout)
            n = len(started) + 1
            ok = self.run_script("state.py", "started", rec["key"], "--run", rec["run"], "--item", str(n),
                                 "--dispatch", f"ctx_{n}")
            self.assertEqual(ok.returncode, 0, ok.stderr)
            started.append(rec)


class Events(BotHome):
    def test_no_change_wakes_nobody(self):
        self.assertIn("nothing to do", self.assert_quiet().stdout)

    def test_a_new_conflict_is_one_event_with_the_configured_action(self):
        self.set_prs(pr_node(1, mergeable="CONFLICTING"), pr_node(2))
        [ev] = self.events()
        self.assertEqual((ev["kind"], ev["action"], ev["pr"]["key"]), ("conflict", "fix", f"{REPO}#1"))
        self.assertEqual(ev["pr"]["head_ref"], "feature/1")
        self.assert_quiet()

    def test_a_new_pr_that_conflicts_fires(self):
        self.set_prs(pr_node(1), pr_node(2), pr_node(3, mergeable="CONFLICTING"))
        self.assertEqual([e["kind"] for e in self.events()], ["conflict"])

    def test_unknown_mergeable_carries_the_last_value_forward(self):
        self.set_prs(pr_node(1, mergeable="CONFLICTING"), pr_node(2))
        self.events()
        self.set_prs(pr_node(1, mergeable="UNKNOWN"), pr_node(2))
        self.assert_quiet()
        self.assertEqual(self.state_file("seen.json")["prs"][f"{REPO}#1"]["mergeable"], "CONFLICTING")
        self.set_prs(pr_node(1, mergeable="CONFLICTING"), pr_node(2))
        self.assert_quiet()

    def test_a_ci_failure_fires_once_per_head_commit(self):
        self.set_prs(pr_node(1, checks=[check("lint"), check("old", "CANCELLED")]), pr_node(2))
        [ev] = self.events()
        self.assertEqual((ev["kind"], ev["action"]), ("ci_failed", "fix"))
        self.assertEqual(ev["detail"], {"sha": "sha1", "failed": [{"name": "lint",
                                                                   "url": "https://example.com/runs/lint"}],
                                        "new": ["lint"]})
        self.assert_quiet()
        self.set_prs(pr_node(1, checks=[check("lint"), check("test", "TIMED_OUT")]), pr_node(2))
        [ev] = self.events()
        self.assertEqual(ev["detail"]["new"], ["test"])
        self.assertEqual([f["name"] for f in ev["detail"]["failed"]], ["lint", "test"])
        self.set_prs(pr_node(1, sha="sha2", checks=[check("lint")]), pr_node(2))
        [ev] = self.events()
        self.assertEqual((ev["detail"]["sha"], ev["detail"]["new"]), ("sha2", ["lint"]))

    def test_a_failing_status_context_counts(self):
        status = {"__typename": "StatusContext", "context": "ci/build", "state": "ERROR",
                  "targetUrl": "https://ci.example.com/1"}
        self.set_prs(pr_node(1, checks=[status]), pr_node(2))
        [ev] = self.events()
        self.assertEqual(ev["detail"]["failed"], [{"name": "ci/build", "url": "https://ci.example.com/1"}])

    def test_new_comments_reviews_and_thread_comments_are_one_event_per_pr(self):
        review = dict(comment("R1"), state="CHANGES_REQUESTED", body="Please rename this.")
        empty_review = dict(comment("R2"), state="APPROVED", body="")
        thread = {"id": "T1", "isResolved": False, "path": "src/app.py", "comments": {"nodes": [comment("TC1")]}}
        self.set_prs(pr_node(1, comments=[comment("C1")], reviews=[review, empty_review], threads=[thread]),
                     pr_node(2))
        [ev] = self.events()
        self.assertEqual((ev["kind"], ev["action"]), ("comment", "triage_fix"))
        got = {c["id"]: c for c in ev["detail"]["comments"]}
        self.assertEqual(sorted(got), ["C1", "R1", "TC1"])
        self.assertEqual((got["C1"]["type"], got["R1"]["type"], got["TC1"]["type"]),
                         ("issue_comment", "review", "review_comment"))
        self.assertEqual((got["TC1"]["thread_id"], got["TC1"]["path"]), ("T1", "src/app.py"))
        self.assertFalse(got["C1"]["edited"])
        self.assert_quiet()

    def test_a_review_that_quotes_an_auth_error_is_a_comment_not_a_stop(self):
        review = dict(comment("R1"), state="COMMENTED", body="CI says Bad credentials (HTTP 401); run gh auth login?")
        self.set_prs(pr_node(1, reviews=[review]), pr_node(2))
        [ev] = self.events()
        self.assertEqual(ev["kind"], "comment")

    def test_an_edited_comment_fires_again(self):
        self.set_prs(pr_node(1, comments=[comment("C1")]), pr_node(2))
        self.events()
        self.set_prs(pr_node(1, comments=[comment("C1", at="2026-12-14T02:00:00Z")]), pr_node(2))
        [ev] = self.events()
        self.assertTrue(ev["detail"]["comments"][0]["edited"])

    def test_your_own_comment_wakes_nobody(self):
        self.set_prs(pr_node(1, comments=[comment("C1", author="alice"), comment("C2", author="Alice")]), pr_node(2))
        self.assert_quiet()

    def test_comment_authors_picks_targets_and_marks_the_rest_seen(self):
        self.write_config(dict(base_config(), comment_authors=["review-bot", "carol"]))
        self.set_prs(pr_node(1, comments=[comment("C1", author="bob"), comment("C2", author="review-bot[bot]"),
                                         comment("C3", author="Carol")]), pr_node(2))
        [ev] = self.events()
        self.assertEqual([c["id"] for c in ev["detail"]["comments"]], ["C2", "C3"])
        self.assertIn("C1", self.state_file("seen.json")["prs"][f"{REPO}#1"]["comments"])
        self.write_config(base_config())
        self.assert_quiet()

    def test_the_baseline_wakes_nobody_for_what_was_already_there(self):
        shutil.rmtree(self.state)
        self.set_prs(pr_node(1, mergeable="CONFLICTING", checks=[check("lint")], comments=[comment("C1")]))
        r = self.precheck()
        self.assertEqual(r.returncode, 1)
        self.assertIn("baseline: recorded 1 PRs", r.stdout)
        self.assertIsNone(self.state_file("pending.json"))
        self.assert_quiet()
        self.set_prs(pr_node(1, mergeable="CONFLICTING", checks=[check("lint")],
                             comments=[comment("C1"), comment("C2")]))
        [ev] = self.events()
        self.assertEqual([c["id"] for c in ev["detail"]["comments"]], ["C2"])

    def test_configured_actions_reach_pending(self):
        self.write_config(dict(base_config(), actions={"conflict": "notify", "comment": "skill:review-replies"}))
        self.set_prs(pr_node(1, mergeable="CONFLICTING", comments=[comment("C1")]), pr_node(2))
        self.assertEqual({e["kind"]: e["action"] for e in self.events()},
                         {"conflict": "notify", "comment": "skill:review-replies"})

    def test_each_kind_takes_only_its_own_actions(self):
        sys.path.insert(0, SCRIPTS)
        import crazy_diamond
        standard = {"conflict": "fix", "ci_failed": "fix", "comment": "triage_fix", "verifier": "triage_fix"}
        for kind, own in standard.items():
            for action in (own, "notify", "ignore", "skill:review-replies", "skill:pstack:babysit"):
                with self.subTest(kind=kind, action=action):
                    cfg = crazy_diamond.parse_config({"repositories": [REPO], "actions": {kind: action}}, self.home)
                    self.assertEqual(cfg.actions, dict(standard, **{kind: action}))
            other = "triage_fix" if own == "fix" else "fix"
            for action in (other, "merge_base", "fix_ci", "triage_comments", "fix_verifier",
                           "skill:", "skill:two words", "skill:../x"):
                with self.subTest(kind=kind, action=action), self.assertRaises(crazy_diamond.ConfigError) as caught:
                    crazy_diamond.parse_config({"repositories": [REPO], "actions": {kind: action}}, self.home)
                self.assertEqual(str(caught.exception),
                                 f"actions.{kind}: {action} is not one of {own}, notify, ignore, or skill:<name>")

    def test_an_action_of_another_kind_stops_the_precheck(self):
        self.write_config(dict(base_config(), actions={"ci_failed": "merge_base"}))
        r = self.precheck()
        self.assertEqual(r.returncode, 10, r.stdout + r.stderr)
        message = "actions.ci_failed: merge_base is not one of fix, notify, ignore, or skill:<name>"
        self.assertIn(message, r.stdout)
        self.assertIn(message, self.state_file("stop.json")["message"])

    def test_ignore_and_exclusions_drop_events_but_update_state(self):
        self.write_config(dict(base_config(), actions={"ci_failed": "ignore"},
                               exclude={"labels": ["no-crazy-diamond"], "branches": ["release/*"], "drafts": "true"}))
        self.set_prs(pr_node(1, checks=[check("lint")]),
                     pr_node(2, labels=["no-crazy-diamond"], comments=[comment("C1")]),
                     pr_node(3, head="release/1.0", mergeable="CONFLICTING"),
                     pr_node(4, draft=True, comments=[comment("C2")]))
        self.assert_quiet()
        prs = self.state_file("seen.json")["prs"]
        self.assertEqual(prs[f"{REPO}#1"]["ci"], {"sha": "sha1", "reported": ["lint"]})
        self.assertIn("C1", prs[f"{REPO}#2"]["comments"])
        self.assertEqual(prs[f"{REPO}#3"]["mergeable"], "CONFLICTING")
        self.write_config(base_config())
        self.assert_quiet()


AI_MARK = "<!-- example-ai-review -->"
FULL_DRAFT = {"fixed": "draft", "wont_fix": "draft", "wont_fix_allowed": "draft", "needs_owner": "draft"}


def replies_config(**extra):
    return dict(base_config(), replies=dict({
        "machine": {"include": [AI_MARK], "fixed": "post", "wont_fix": "post",
                    "needs_owner": "draft", "agree": "none"},
        "human": {"exclude": ["[skip-bot]"], "fixed": "post", "agree": "react"},
    }, **extra))


class Replies(BotHome):
    def comment_entries(self):
        [ev] = self.events()
        return {c["id"]: c for c in ev["detail"]["comments"]}

    def test_without_replies_every_kind_drafts_but_agreeing(self):
        self.set_prs(pr_node(1, comments=[comment("C1"), comment("C2", author="review-bot", bot=True)]), pr_node(2))
        got = self.comment_entries()
        self.assertEqual((got["C1"]["class"], got["C2"]["class"]), ("human", "machine"))
        self.assertEqual(got["C1"]["replies"], dict(FULL_DRAFT, agree="react"))
        self.assertEqual(got["C2"]["replies"], dict(FULL_DRAFT, agree="none"))

    def test_include_and_exclude_pick_the_comments_that_wake_a_worker(self):
        self.write_config(replies_config())
        self.set_prs(pr_node(1, comments=[comment("C1", author="review-bot", bot=True, body=f"Looks off.\n{AI_MARK}"),
                                         comment("C2", author="other-bot", bot=True, body="Coverage: 80%"),
                                         comment("C3", body="Please rename this."),
                                         comment("C4", body="Note to self [skip-bot]")]), pr_node(2))
        got = self.comment_entries()
        self.assertEqual(sorted(got), ["C1", "C3"])
        self.assertEqual(got["C1"]["replies"], {"fixed": "post", "wont_fix": "post", "wont_fix_allowed": "post",
                                                "needs_owner": "draft", "agree": "none"})
        self.assertEqual(got["C3"]["replies"], dict(FULL_DRAFT, fixed="post", agree="react"))
        self.assertIn("C2", self.state_file("seen.json")["prs"][f"{REPO}#1"]["comments"])
        self.assert_quiet()

    def test_only_out_of_scope_comments_wake_nobody(self):
        self.write_config(replies_config())
        self.set_prs(pr_node(1, comments=[comment("C1", author="other-bot", bot=True, body="Coverage: 80%")]),
                     pr_node(2))
        self.assert_quiet()

    def test_a_line_comment_matches_through_its_reviews_body(self):
        self.write_config(replies_config())
        review = dict(comment("R1", author="review-bot", bot=True, body=f"Two findings.\n{AI_MARK}"),
                      state="COMMENTED")
        marked = {"id": "T1", "isResolved": False, "path": "src/app.py",
                  "comments": {"nodes": [comment("TC1", author="review-bot", bot=True, body="Off by one.", review="R1")]}}
        other = {"id": "T2", "isResolved": False, "path": "src/app.py",
                 "comments": {"nodes": [comment("TC2", author="other-bot", bot=True, body="Style.", review="R9")]}}
        self.set_prs(pr_node(1, reviews=[review], threads=[marked, other]), pr_node(2))
        self.assertEqual(sorted(self.comment_entries()), ["R1", "TC1"])

    def test_the_first_matching_override_wins_and_teams_cost_one_call(self):
        self.write_config(replies_config(overrides={"carol": {"wont_fix": "none"},
                                                    "example-org/reviewers": {"wont_fix": "post", "agree": "none"},
                                                    "dave": {"wont_fix": "react"},
                                                    "review-bot[bot]": {"needs_owner": "post"}}))
        self.write_fixture(dict(self.fx, teams={"example-org/reviewers": ["carol", "dave"]}))
        self.set_prs(pr_node(1, comments=[comment("C1", author="carol"), comment("C2", author="dave"),
                                         comment("C3", author="erin"),
                                         comment("C4", author="review-bot", bot=True, body=AI_MARK)]), pr_node(2))
        got = self.comment_entries()
        self.assertEqual(got["C1"]["replies"]["wont_fix"], "none")
        self.assertEqual((got["C2"]["replies"]["wont_fix"], got["C2"]["replies"]["agree"]), ("post", "none"))
        self.assertEqual((got["C3"]["replies"]["wont_fix"], got["C3"]["replies"]["agree"]), ("draft", "react"))
        self.assertEqual(got["C4"]["replies"]["needs_owner"], "post")
        self.assertEqual(sum(1 for c in self.calls() if c["teams"]), 1)

    def test_an_unset_wont_fix_allowed_takes_the_wont_fix_beside_it(self):
        self.write_config(dict(base_config(), replies={
            "human": {"wont_fix": "react", "wont_fix_allowed": "post"},
            "machine": {"wont_fix": "none"},
            "overrides": {"carol": {"fixed": "post"}, "dave": {"wont_fix": "draft"}, "erin": {"wont_fix_allowed": "draft"}}}))
        self.set_prs(pr_node(1, comments=[comment("C1"), comment("C2", author="review-bot", bot=True),
                                         comment("C3", author="carol"), comment("C4", author="dave"),
                                         comment("C5", author="erin")]), pr_node(2))
        got = self.comment_entries()
        self.assertEqual({cid: (c["replies"]["wont_fix"], c["replies"]["wont_fix_allowed"]) for cid, c in got.items()},
                         {"C1": ("react", "post"), "C2": ("none", "none"), "C3": ("react", "post"),
                          "C4": ("draft", "draft"), "C5": ("react", "draft")})

    def test_wont_fix_allowed_takes_only_post_or_draft(self):
        for value in ("react", "none"):
            for where in ({"human": {"wont_fix_allowed": value}}, {"machine": {"wont_fix_allowed": value}},
                          {"overrides": {"carol": {"wont_fix_allowed": value}}}):
                with self.subTest(where=where):
                    self.write_config(dict(base_config(), replies=where))
                    r = self.precheck()
                    self.assertEqual(r.returncode, 10)
                    self.assertIn(f"wont_fix_allowed: {value} is not one of post, draft", r.stdout)

    def test_no_team_call_without_a_new_human_comment(self):
        self.write_config(replies_config(overrides={"example-org/reviewers": {"fixed": "draft"}}))
        self.set_prs(pr_node(1, mergeable="CONFLICTING",
                             comments=[comment("C1", author="review-bot", bot=True, body=AI_MARK)]), pr_node(2))
        self.events()
        self.assertFalse(any(c["teams"] for c in self.calls()))

    def test_a_missing_team_stops_with_10_and_keeps_the_comment_for_later(self):
        self.write_config(replies_config(overrides={"example-org/nobody": {"fixed": "draft"}}))
        self.set_prs(pr_node(1, comments=[comment("C1")]), pr_node(2))
        r = self.precheck()
        self.assertEqual(r.returncode, 10, r.stdout)
        self.assertIn("example-org/nobody", r.stdout)
        self.write_fixture(dict(self.fx, teams={"example-org/nobody": []}))
        self.assertEqual(sorted(self.comment_entries()), ["C1"])


class ClosedPRs(BotHome):
    def test_a_merged_pr_is_dropped_and_wakes_nobody(self):
        self.set_prs(pr_node(2), states={f"{REPO}#1": "MERGED"})
        r = self.assert_quiet()
        self.assertIn(f"closed: {REPO}#1", r.stdout)
        self.assertNotIn(f"{REPO}#1", self.state_file("seen.json")["prs"])
        self.assertEqual(sum(c["search"] for c in self.calls()), 2)
        self.assertEqual(len(self.calls()), 3, "one confirmation call")

    def test_a_pr_the_search_missed_but_still_open_keeps_its_state(self):
        self.set_prs(pr_node(1, comments=[comment("C1")]), pr_node(2))
        self.events()
        self.set_prs(pr_node(1, comments=[comment("C1")]), pr_node(2), omit=[f"{REPO}#1"],
                     states={f"{REPO}#1": "OPEN"})
        self.assert_quiet()
        self.assertIn("C1", self.state_file("seen.json")["prs"][f"{REPO}#1"]["comments"])
        self.set_prs(pr_node(1, comments=[comment("C1")]), pr_node(2))
        self.assert_quiet()

    def test_a_pr_of_a_repository_no_longer_configured_is_dropped_without_asking(self):
        self.write_config(dict(base_config(), repositories=[OTHER_REPO]))
        self.set_prs()
        calls = len(self.calls())
        r = self.assert_quiet()
        self.assertIn(f"dropped: {REPO}#1", r.stdout)
        self.assertEqual(self.state_file("seen.json")["prs"], {})
        self.assertEqual(len(self.calls()), calls + 1)

    def test_the_search_asks_for_your_open_prs_in_every_repository(self):
        self.write_config(dict(base_config(), repositories=[REPO, OTHER_REPO]))
        self.assert_quiet()
        q = self.calls()[-1]["q"]
        for part in ("is:pr", "is:open", "author:@me", f"repo:{REPO}", f"repo:{OTHER_REPO}"):
            self.assertIn(part, q.split())


class Stops(BotHome):
    def test_auth_failure_stops_with_11_and_wakes_the_agent_once(self):
        self.write_fixture(dict(self.fx, fail={"exit": 4, "stderr": "To get started with GitHub CLI, run: gh auth login"}))
        r = self.precheck()
        self.assertEqual(r.returncode, 11, r.stdout)
        self.assertIn("stopped (11 auth)", r.stdout)
        self.assertEqual(self.state_file("stop.json")["code"], 11)
        self.assertEqual(self.run_script("automation-precheck.sh", self.home).returncode, 0, "tells the owner once")
        self.assertEqual(self.run_script("state.py", "ack-stop").returncode, 0)
        self.assertEqual(self.run_script("automation-precheck.sh", self.home).returncode, 1)
        self.write_fixture(dict(self.fx, fail=None))
        self.assert_quiet()
        self.assertIsNone(self.state_file("stop.json"))

    def test_bad_credentials_is_an_auth_stop(self):
        self.write_fixture(dict(self.fx, fail={"exit": 1, "stderr": "gh: Bad credentials (HTTP 401)"}))
        self.assertEqual(self.precheck().returncode, 11)

    def test_other_gh_failures_stop_with_12(self):
        self.write_fixture(dict(self.fx, fail={"exit": 1, "stderr": "gh: HTTP 502"}))
        self.assertEqual(self.precheck().returncode, 12)
        self.write_fixture(dict(self.fx, fail={"exit": 0, "stdout": "not json"}))
        self.assertEqual(self.precheck().returncode, 12)
        quoted = {"data": {"search": {"nodes": [{"body": "Bad credentials? run gh auth login"}]}},
                  "errors": [{"type": "INTERNAL", "message": "Something went wrong"}]}
        self.write_fixture(dict(self.fx, fail={"exit": 1, "stdout": json.dumps(quoted), "stderr": "gh: Something went wrong"}))
        self.assertEqual(self.precheck().returncode, 12, "a body that quotes an auth error is not an auth stop")

    def test_a_missing_repository_stops_with_10_naming_it(self):
        self.write_config(dict(base_config(), repositories=[REPO, "example-org/typo"]))
        r = self.precheck()
        self.assertEqual(r.returncode, 10, r.stdout)
        self.assertIn("example-org/typo", r.stdout)

    def test_config_errors_stop_with_10(self):
        for cfg in (dict(base_config(), surprise="x"),
                    dict(base_config(), repositories=["not a repo"]),
                    dict(base_config(), repositories=[]),
                    dict(base_config(), actions={"conflict": "rebase"}),
                    dict(base_config(), actions={"deploy": "notify"}),
                    dict(base_config(), max_parallel_workers="0"),
                    dict(base_config(), exclude={"drafts": "maybe"}),
                    dict(base_config(), replies={"machine": {"praise": "post"}}),
                    dict(base_config(), replies={"machine": {"summary": "post"}}),
                    dict(base_config(), replies={"human": {"fixed": "submit"}}),
                    dict(base_config(), replies={"robots": {"fixed": "post"}}),
                    dict(base_config(), replies={"machine": {"include": "<!-- x -->"}}),
                    dict(base_config(), replies={"overrides": {"not a login": {"fixed": "post"}}}),
                    dict(base_config(), replies={"overrides": {"carol": {"fixed": "approve"}}}),
                    dict(base_config(), replies={"overrides": {"carol": {}}})):
            self.write_config(cfg)
            r = self.precheck()
            self.assertEqual(r.returncode, 10, (cfg, r.stdout))
            self.assertIn("stopped (10 config)", r.stdout)
        os.remove(os.path.join(self.home, "config", "automations", "crazy-diamond.yaml"))
        self.assertEqual(self.precheck().returncode, 10)
        self.assertEqual(self.run_script("state.py", "next").returncode, 10)
        self.assertEqual(self.run_script("state.py", "hold", REPO, "1", "--for", "1h").returncode, 10)


class Busy(BotHome):
    def test_busy_calls_no_gh(self):
        os.makedirs(self.state, exist_ok=True)
        for name in ("processing.json", "pending.json"):
            with open(os.path.join(self.state, name), "w") as f:
                f.write('{"events": []}')
            calls = len(self.calls())
            r = self.precheck()
            self.assertEqual(r.returncode, 1)
            self.assertIn("busy", r.stdout)
            self.assertEqual(len(self.calls()), calls)
            os.remove(os.path.join(self.state, name))

    def test_a_stale_processing_file_is_dropped(self):
        os.makedirs(self.state, exist_ok=True)
        path = os.path.join(self.state, "processing.json")
        with open(path, "w") as f:
            f.write("{}")
        old = time.time() - 2 * 60 * 60
        os.utime(path, (old, old))
        self.assert_quiet()
        self.assertFalse(os.path.exists(path))

    def test_a_stale_pending_file_is_merged(self):
        self.set_prs(pr_node(1, mergeable="CONFLICTING"), pr_node(2))
        self.assertEqual(self.precheck().returncode, 0)
        path = os.path.join(self.state, "pending.json")
        old = time.time() - 20 * 60
        os.utime(path, (old, old))
        self.set_prs(pr_node(1, mergeable="CONFLICTING"), pr_node(2, comments=[comment("C1")]))
        self.assertEqual(sorted(e["kind"] for e in self.events()), ["comment", "conflict"])


class Workers(BotHome):
    """max_parallel_workers is 2."""

    def test_two_of_three_start_and_the_third_waits_until_one_is_done(self):
        self.set_prs(*(pr_node(n, mergeable="CONFLICTING") for n in (1, 2, 3)))
        self.assertEqual(self.precheck().returncode, 0)
        self.assertEqual([r["to"] for r in self.route_all()], ["queue"] * 3)
        started = self.start_all()
        self.assertEqual([r["key"] for r in started], [f"{REPO}#1", f"{REPO}#2"])
        self.assertEqual(started[0]["events"][0]["kind"], "conflict")
        self.assertEqual(self.start_all(), [])
        done = self.run_script("state.py", "done", f"{REPO}#1")
        self.assertEqual(json.loads(done.stdout), {"key": f"{REPO}#1", "item": 1})
        r = self.precheck()
        self.assertEqual(r.returncode, 0, "a free slot wakes the agent")
        self.assertEqual(self.state_file("pending.json")["workers"],
                         {"running": 1, "queued": 1, "max": 2, "startable": 1})
        self.assertEqual([r["key"] for r in self.start_all()], [f"{REPO}#3"])

    def test_a_second_event_for_a_running_pr_goes_to_its_worker(self):
        self.set_prs(pr_node(1, mergeable="CONFLICTING"), pr_node(2))
        self.precheck()
        self.route_all()
        self.start_all()
        self.set_prs(pr_node(1, mergeable="CONFLICTING", comments=[comment("C1")]), pr_node(2))
        self.assertEqual(self.precheck().returncode, 0)
        [route] = self.route_all()
        self.assertEqual((route["to"], route["dispatch"], route["item"]), ("worker", "ctx_1", 1))
        self.assertEqual(route["event"]["kind"], "comment")
        self.assertEqual(len(self.state_file("workers.json")[f"{REPO}#1"]["events"]), 2)

    def test_notify_goes_to_the_owner_and_starts_no_worker(self):
        self.write_config(dict(base_config(), actions={"conflict": "notify"}))
        self.set_prs(pr_node(1, mergeable="CONFLICTING"), pr_node(2))
        self.precheck()
        self.assertEqual([r["to"] for r in self.route_all()], ["owner"])
        self.assertEqual(self.start_all(), [])

    def test_a_closed_prs_worker_frees_its_slot(self):
        self.set_prs(*(pr_node(n, mergeable="CONFLICTING") for n in (1, 2, 3)))
        self.precheck()
        self.route_all()
        self.start_all()
        self.set_prs(pr_node(2, mergeable="CONFLICTING"), pr_node(3, mergeable="CONFLICTING"),
                     states={f"{REPO}#1": "CLOSED"})
        self.assertEqual(self.precheck().returncode, 0)
        self.assertEqual([r["key"] for r in self.start_all()], [f"{REPO}#3"])
        self.assertNotIn(f"{REPO}#1", self.state_file("workers.json"))

    def test_route_and_done_of_unknown_keys_fail(self):
        self.assertEqual(self.run_script("state.py", "route", "nope").returncode, 1)
        self.assertEqual(self.run_script("state.py", "done", f"{REPO}#9").returncode, 1)
        self.assertEqual(self.run_script("state.py", "started", f"{REPO}#9").returncode, 2)


class MovingBranches(BotHome):
    def start(self):
        self.assertEqual(self.precheck().returncode, 0)
        self.route_all()
        return {rec["key"]: rec for rec in self.start_all()}

    def test_a_change_on_a_head_that_just_moved_starts_a_worker_on_that_precheck(self):
        self.set_prs(pr_node(1, sha="sha2", mergeable="CONFLICTING", comments=[comment("C1")], checks=[check("lint")]),
                     pr_node(2))
        rec = self.start()[f"{REPO}#1"]
        self.assertEqual((rec["head_sha"], sorted(e["kind"] for e in rec["events"])),
                         ("sha2", ["ci_failed", "comment", "conflict"]))
        self.assertEqual({e["pr"]["head_sha"] for e in rec["events"]}, {"sha2"})

    def test_a_change_after_the_base_just_moved_starts_a_worker_on_that_precheck(self):
        self.set_prs(pr_node(1, base_sha="base2", mergeable="CONFLICTING"), pr_node(2))
        rec = self.start()[f"{REPO}#1"]
        self.assertEqual((rec["base_sha"], [e["kind"] for e in rec["events"]]), ("base2", ["conflict"]))

    def test_a_queued_pr_that_moves_starts_on_the_head_the_precheck_read_last(self):
        self.set_prs(pr_node(1, mergeable="CONFLICTING"), pr_node(2))
        self.assertEqual(self.precheck().returncode, 0)
        self.route_all()
        self.set_prs(pr_node(1, sha="sha2", base_sha="base2", mergeable="CONFLICTING"), pr_node(2))
        self.assertEqual(self.precheck().returncode, 0)
        [rec] = self.start_all()
        self.assertEqual((rec["key"], rec["head_sha"], rec["base_ref"], rec["base_sha"]),
                         (f"{REPO}#1", "sha2", "main", "base2"))


class OneEventForAllFailures(BotHome):
    def checks(self, *checks, sha="sha1"):
        self.set_prs(pr_node(1, sha=sha, checks=checks), pr_node(2))

    def reported(self):
        return self.state_file("seen.json")["prs"][f"{REPO}#1"]["ci"]["reported"]

    def ran_since(self, minutes):
        self.edit_state("heads.json", lambda h: h["prs"][f"{REPO}#1"].update(checks_since=minutes_ago(minutes)))

    def failure(self):
        [ev] = self.events()
        self.assertEqual((ev["kind"], ev["pr"]["key"]), ("ci_failed", f"{REPO}#1"))
        return [f["name"] for f in ev["detail"]["failed"]], ev["detail"]["new"]

    def test_the_failures_wait_until_no_check_runs_and_come_as_one_event(self):
        self.checks(check("lint"), running("test"), running("build"))
        self.assert_quiet()
        self.assertEqual(self.reported(), [])
        self.checks(check("lint"), check("test"), running("build"))
        self.assert_quiet()
        self.assertEqual(self.reported(), [])
        self.checks(check("lint"), check("test"), check("build", "SUCCESS"))
        self.assertEqual(self.failure(), (["lint", "test"], ["lint", "test"]))
        self.assertEqual(self.reported(), ["lint", "test"])
        self.assert_quiet()

    def test_a_failure_after_the_event_waits_for_the_others_too_and_is_one_more_event(self):
        self.checks(check("lint"))
        self.assertEqual(self.failure(), (["lint"], ["lint"]))
        self.checks(check("lint"), check("test"), running("build"))
        self.assert_quiet()
        self.assertEqual(self.reported(), ["lint"])
        self.checks(check("lint"), check("test"), check("build"))
        self.assertEqual(self.failure(), (["build", "lint", "test"], ["build", "test"]))
        self.assert_quiet()

    def test_the_owner_hears_of_all_failures_at_once(self):
        self.write_config(dict(base_config(), actions={"ci_failed": "notify"}))
        self.checks(check("lint"), running("test"))
        self.assert_quiet()
        self.checks(check("lint"), check("test"))
        [ev] = self.events()
        self.assertEqual((ev["action"], ev["detail"]["new"]), ("notify", ["lint", "test"]))
        self.assert_quiet()

    def test_the_owner_hears_of_a_failure_while_a_worker_runs(self):
        self.write_config(dict(base_config(), actions={"ci_failed": "notify"}))
        self.set_prs(pr_node(1, comments=[comment("C1")]), pr_node(2))
        self.assertEqual(self.precheck().returncode, 0)
        self.route_all()
        self.assertEqual(self.run_script("state.py", "next").returncode, 0)
        self.set_prs(pr_node(1, sha="sha2", comments=[comment("C1")], checks=[check("lint")]), pr_node(2))
        self.assertEqual([(e["kind"], e["action"]) for e in self.events()], [("ci_failed", "notify")])

    def test_other_changes_do_not_wait_for_the_checks(self):
        self.set_prs(pr_node(1, mergeable="CONFLICTING", checks=[check("lint"), running("test")]), pr_node(2))
        self.assertEqual([e["kind"] for e in self.events()], ["conflict"])
        self.checks(check("lint"), check("test"))
        self.assertEqual(self.failure(), (["lint", "test"], ["lint", "test"]))

    def test_a_check_that_never_ends_holds_the_failure_for_six_hours(self):
        stuck = running("stuck")
        self.checks(stuck)
        self.assert_quiet()
        self.ran_since(6 * 60 - 1)
        self.checks(check("lint"), stuck)
        self.assert_quiet()
        self.ran_since(6 * 60)
        self.assertEqual(self.failure(), (["lint"], ["lint"]))
        self.assert_quiet()
        self.checks(check("lint"), check("test"), stuck)
        self.assertEqual(self.failure(), (["lint", "test"], ["test"]))

    def test_the_six_hours_start_again_on_a_new_head_and_when_checks_run_again(self):
        self.checks(running("stuck"))
        self.assert_quiet()
        self.ran_since(6 * 60)
        self.checks(check("lint"), running("test"), sha="sha2")
        self.assert_quiet()
        self.ran_since(6 * 60)
        self.checks(sha="sha2")
        self.assert_quiet()
        self.checks(check("lint"), running("test"), sha="sha2")
        self.assert_quiet()

    def test_a_failure_on_the_push_of_a_worker_that_still_runs_waits_for_its_end(self):
        self.set_prs(pr_node(1, comments=[comment("C1")]), pr_node(2))
        self.assertEqual(self.precheck().returncode, 0)
        self.route_all()
        run = json.loads(self.run_script("state.py", "next").stdout)["run"]
        fixed = dict(sha="sha2", comments=[comment("C1")], checks=[check("test")])
        self.set_prs(pr_node(1, **fixed), pr_node(2))
        self.assert_quiet()
        self.assertEqual(self.reported(), [])
        r = self.run_script("state.py", "done", f"{REPO}#1", "--run", run, "--head-sha", "sha2")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.failure(), (["test"], ["test"]))

    def test_a_failure_nobody_wants_is_recorded_while_checks_run(self):
        for cfg in ({"exclude": {"labels": ["skip"]}}, {"actions": {"ci_failed": "ignore"}}):
            with self.subTest(cfg):
                self.write_config(dict(base_config(), **cfg))
                self.set_prs(pr_node(1, labels=["skip"], checks=[check("lint"), running("test")]), pr_node(2))
                self.assert_quiet()
                self.write_config(base_config())
                self.checks(check("lint"), check("test", "SUCCESS"))
                self.assert_quiet()
                self.checks()
                self.setUp()

    def test_the_baseline_records_a_failure_while_checks_run(self):
        shutil.rmtree(self.state)
        self.checks(check("lint"), running("test"))
        self.assertIn("baseline", self.precheck().stdout)
        self.checks(check("lint"), check("test", "SUCCESS"))
        self.assert_quiet()


class Holds(BotHome):
    def hold(self, *args):
        return self.run_script("state.py", "hold", *args)

    def release(self, *args):
        r = self.run_script("state.py", "release", *args)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def test_a_hold_by_number_defers_events_until_released(self):
        r = self.hold(REPO, "#1", "--for", "2h")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout)["held"], f"{REPO} 1")
        self.set_prs(pr_node(1, mergeable="CONFLICTING"), pr_node(2, mergeable="CONFLICTING"))
        self.assertEqual([e["pr"]["key"] for e in self.events()], [f"{REPO}#2"])
        self.assert_quiet()
        self.assertEqual(self.release(REPO, "1"), {"released": f"{REPO} 1", "existed": True})
        [ev] = self.events()
        self.assertEqual((ev["kind"], ev["pr"]["key"]), ("conflict", f"{REPO}#1"))
        self.assertEqual(self.release(REPO, "1"), {"released": f"{REPO} 1", "existed": False})

    def test_a_conflict_that_clears_under_a_hold_is_recorded_clear_and_does_not_fire(self):
        self.set_prs(pr_node(1, mergeable="CONFLICTING"), pr_node(2))
        self.events()
        self.assertEqual(self.hold(REPO, "1", "--for", "2h").returncode, 0)
        self.set_prs(pr_node(1, sha="sha2"), pr_node(2))
        self.assert_quiet()
        self.assertEqual(self.state_file("seen.json")["prs"][f"{REPO}#1"]["mergeable"], "MERGEABLE")
        self.set_prs(pr_node(1, sha="sha3", mergeable="CONFLICTING"), pr_node(2))
        self.assert_quiet()
        self.set_prs(pr_node(1, sha="sha4"), pr_node(2))
        self.release(REPO, "1")
        self.assert_quiet()
        self.set_prs(pr_node(1, sha="sha4", mergeable="CONFLICTING"), pr_node(2))
        self.assertEqual([e["kind"] for e in self.events()], ["conflict"])

    def test_a_hold_by_branch_glob_defers_only_matching_prs(self):
        self.assertEqual(self.hold(REPO, "stack/*", "--for", "30m").returncode, 0)
        self.set_prs(pr_node(1, head="stack/a", mergeable="CONFLICTING"), pr_node(2, mergeable="CONFLICTING"))
        self.assertEqual([e["pr"]["key"] for e in self.events()], [f"{REPO}#2"])

    def test_a_hold_blocks_next_until_released(self):
        self.set_prs(pr_node(1, mergeable="CONFLICTING"), pr_node(2, mergeable="CONFLICTING"))
        self.assertEqual(self.precheck().returncode, 0)
        self.route_all()
        self.assertEqual(self.hold(REPO, "1", "--for", "1d").returncode, 0)
        self.assertEqual([r["key"] for r in self.start_all()], [f"{REPO}#2"])
        r = self.run_script("state.py", "next")
        self.assertIn(f"{REPO}#1: held: {REPO} 1 until", r.stderr)
        self.release(REPO, "1")
        self.assertEqual([r["key"] for r in self.start_all()], [f"{REPO}#1"])

    def test_bad_hold_arguments_exit_2(self):
        for args in ((REPO, "1"), (REPO, "1", "--for", "0m"), (REPO, "1", "--for", "5w"), (REPO, "1", "--for", "h"),
                     (REPO, "#x", "--for", "1h"), ("not-a-repo", "1", "--for", "1h"),
                     (OTHER_REPO, "1", "--for", "1h")):
            r = self.hold(*args)
            self.assertEqual(r.returncode, 2, (args, r.stdout, r.stderr))
        self.assertIsNone(self.state_file("holds.json"))

    def test_a_hold_on_a_pr_with_a_running_worker_exits_3_and_stays_recorded(self):
        self.set_prs(pr_node(1, mergeable="CONFLICTING"), pr_node(2))
        self.assertEqual(self.precheck().returncode, 0)
        self.route_all()
        self.start_all()
        r = self.hold(REPO, "feature/*", "--for", "1h")
        self.assertEqual(r.returncode, 3, r.stderr)
        self.assertEqual(json.loads(r.stdout)["running"], [{"key": f"{REPO}#1", "item": 1}])
        self.assertIn(f"{REPO} feature/*", self.state_file("holds.json")["holds"])
        self.set_prs(pr_node(1, mergeable="CONFLICTING", comments=[comment("C1")]), pr_node(2))
        self.assert_quiet()


class HoldExpiry(BotHome):
    def expire(self):
        def backdate(holds):
            for hold in holds["holds"].values():
                hold["until"] = minutes_ago(1)
        self.edit_state("holds.json", backdate)

    def route(self, key):
        r = self.run_script("state.py", "route", key)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)["to"]

    def test_an_expired_hold_tells_the_owner_once_and_lets_the_conflict_fire(self):
        self.assertEqual(self.run_script("state.py", "hold", REPO, "1", "--for", "1h").returncode, 0)
        self.set_prs(pr_node(1, mergeable="CONFLICTING"), pr_node(2))
        self.assert_quiet()
        self.expire()
        self.assertEqual(self.precheck().returncode, 0)
        claimed = json.loads(self.run_script("state.py", "claim").stdout)["events"]
        [expired] = [e for e in claimed if e["kind"] == "hold_expired"]
        self.assertEqual((expired["action"], expired["hold"]["repo"], expired["hold"]["target"]), ("notify", REPO, "1"))
        self.assertNotIn("pr", expired)
        self.assertEqual([e["kind"] for e in claimed if e is not expired], ["conflict"])
        self.assertEqual(self.route(expired["key"]), "owner")
        self.assertEqual(self.state_file("holds.json")["holds"], {})
        self.assertEqual(self.route(expired["key"]), "none")
        self.run_script("state.py", "finish")
        self.assert_quiet()

    def test_a_hold_released_or_renewed_before_routing_routes_to_none(self):
        for target in ("1", "2"):
            self.assertEqual(self.run_script("state.py", "hold", REPO, target, "--for", "1h").returncode, 0)
        self.expire()
        self.assertEqual(self.precheck().returncode, 0)
        claimed = json.loads(self.run_script("state.py", "claim").stdout)["events"]
        self.assertEqual(sorted(e["hold"]["target"] for e in claimed), ["1", "2"])
        self.run_script("state.py", "release", REPO, "1")
        self.assertEqual(self.run_script("state.py", "hold", REPO, "2", "--for", "1h").returncode, 0)
        self.assertEqual([self.route(e["key"]) for e in claimed], ["none", "none"])
        self.assertEqual(list(self.state_file("holds.json")["holds"]), [f"{REPO} 2"])
        self.run_script("state.py", "finish")
        self.set_prs(pr_node(1), pr_node(2, mergeable="CONFLICTING"))
        self.assert_quiet()


class Lock(BotHome):
    def test_state_py_waits_for_the_state_lock(self):
        with open(os.path.join(self.state, "state.lock"), "a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            p = subprocess.Popen([sys.executable, os.path.join(SCRIPTS, "state.py"), "--home", self.home, "next"],
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            self.addCleanup(p.kill)
            time.sleep(0.5)
            self.assertIsNone(p.poll(), "state.py next ran while another process held the lock")
            fcntl.flock(lock, fcntl.LOCK_UN)
            _, err = p.communicate(timeout=30)
        self.assertEqual(p.returncode, 1)
        self.assertIn("no PR is queued", err)


class ExampleConfig(unittest.TestCase):
    def test_the_example_config_parses_through_the_scripts(self):
        bot = tempfile.mkdtemp(prefix="crazy-diamond-bot.")
        self.addCleanup(shutil.rmtree, bot)
        os.makedirs(os.path.join(bot, "config", "automations"))
        shutil.copyfile(os.path.join(AUTOMATION, "config.example.yaml"), os.path.join(bot, "config", "automations", "crazy-diamond.yaml"))
        r = subprocess.run([sys.executable, os.path.join(SCRIPTS, "state.py"), "--home", bot, "next"],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertIn("no PR is queued", r.stderr)

    def test_the_replies_examples_in_the_docs_parse(self):
        with open(os.path.join(AUTOMATION, "config.example.yaml")) as f:
            example = f.read()
        commented = example.split("\n# replies:", 1)[1].split("\n\n", 1)[0]
        uncommented = "replies:" + "\n".join(line[2:] for line in commented.splitlines())
        blocks = [uncommented]
        for readme in ("README.md", "README.ja.md"):
            with open(os.path.join(AUTOMATION, readme)) as f:
                text = f.read()
            blocks.append(text.split("```yaml\nreplies:", 1)[1].split("```", 1)[0].join(["replies:", ""]))
        for block in blocks:
            bot = tempfile.mkdtemp(prefix="crazy-diamond-bot.")
            self.addCleanup(shutil.rmtree, bot)
            os.makedirs(os.path.join(bot, "config", "automations"))
            with open(os.path.join(bot, "config", "automations", "crazy-diamond.yaml"), "w") as f:
                f.write(f"repositories:\n  - {REPO}\n{block}\n")
            self.assertIn("overrides:", block)
            r = subprocess.run([sys.executable, os.path.join(SCRIPTS, "state.py"), "--home", bot, "next"],
                               capture_output=True, text=True)
            self.assertEqual(r.returncode, 1, block + r.stderr)

    def test_the_worker_models_examples_in_the_docs_parse(self):
        with open(os.path.join(AUTOMATION, "config.example.yaml")) as f:
            example = f.read()
        commented = example.split("\n# worker_models:", 1)[1].split("\n\n", 1)[0]
        uncommented = "worker_models:" + "\n".join(line[2:] for line in commented.splitlines())
        blocks = [uncommented]
        for readme in ("README.md", "README.ja.md"):
            with open(os.path.join(AUTOMATION, readme)) as f:
                text = f.read()
            blocks.append(text.split("```yaml\nworker_models:", 1)[1].split("```", 1)[0].join(["worker_models:", ""]))
        for block in blocks:
            bot = tempfile.mkdtemp(prefix="crazy-diamond-bot.")
            self.addCleanup(shutil.rmtree, bot)
            os.makedirs(os.path.join(bot, "config", "automations"))
            with open(os.path.join(bot, "config", "automations", "crazy-diamond.yaml"), "w") as f:
                f.write(f"repositories:\n  - {REPO}\n{block}\n")
            self.assertIn("default:", block)
            self.assertIn("by_event:", block)
            r = subprocess.run([sys.executable, os.path.join(SCRIPTS, "state.py"), "--home", bot, "next"],
                               capture_output=True, text=True)
            self.assertEqual(r.returncode, 1, block + r.stderr)

    def test_the_round_limits_examples_in_the_docs_parse(self):
        with open(os.path.join(AUTOMATION, "config.example.yaml")) as f:
            example = f.read()
        commented = example.split("\n# round_limits:", 1)[1].split("\n\n", 1)[0]
        uncommented = "round_limits:" + "\n".join(line[2:] for line in commented.splitlines())
        blocks = [uncommented]
        for readme in ("README.md", "README.ja.md"):
            with open(os.path.join(AUTOMATION, readme)) as f:
                text = f.read()
            blocks.append(text.split("```yaml\nround_limits:", 1)[1].split("```", 1)[0].join(["round_limits:", ""]))
        for block in blocks:
            bot = tempfile.mkdtemp(prefix="crazy-diamond-bot.")
            self.addCleanup(shutil.rmtree, bot)
            os.makedirs(os.path.join(bot, "config", "automations"))
            with open(os.path.join(bot, "config", "automations", "crazy-diamond.yaml"), "w") as f:
                f.write(f"repositories:\n  - {REPO}\n{block}\n")
            self.assertIn("overrides:", block)
            self.assertIn("total:", block)
            r = subprocess.run([sys.executable, os.path.join(SCRIPTS, "state.py"), "--home", bot, "next"],
                               capture_output=True, text=True)
            self.assertEqual(r.returncode, 1, block + r.stderr)


class WorkerModelsTests(unittest.TestCase):

    def setUp(self):
        self.bots_root = tempfile.mkdtemp(prefix="crazy-diamond-bots.")
        self.addCleanup(shutil.rmtree, self.bots_root)
        self.home = os.path.join(self.bots_root, "bot")
        os.makedirs(self.home)
        self.state = os.path.join(self.home, "state", "crazy-diamond")
        self.fixture = os.path.join(self.home, "fixture.json")
        self.log = os.path.join(self.home, "calls.jsonl")
        self.bin = os.path.join(self.home, "bin")
        os.makedirs(self.bin)
        os.symlink(os.path.join(HERE, "fake_gh.py"), os.path.join(self.bin, "gh"))
        self.write_bot_json({"agent": "claude"})
        self.write_config(base_config())
        self.write_fixture({"viewer": "alice", "repos": [REPO, OTHER_REPO], "prs": [pr_node(1), pr_node(2)]})
        r = self.precheck()
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("baseline: recorded 2 PRs", r.stdout)

    def write_file(self, path, text):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)

    def write_bot_json(self, data):
        self.write_file(os.path.join(self.home, "bot.json"), json.dumps(data))

    def remove_file(self, path):
        if os.path.lexists(path):
            os.unlink(path)

    def write_config(self, cfg):
        self.write_file(os.path.join(self.home, "config", "automations", "crazy-diamond.yaml"), to_yaml(cfg) + "\n")

    def write_raw_config(self, text):
        self.write_file(os.path.join(self.home, "config", "automations", "crazy-diamond.yaml"), text)

    def write_bot_models(self, text):
        self.write_file(os.path.join(self.home, "config", "worker-models.yaml"), text)

    def write_global_models(self, text, bots_root=None):
        root = bots_root or self.bots_root
        self.write_file(os.path.join(root, "_orca", "worker-models.yaml"), text)

    def write_fixture(self, fx):
        self.fx = fx
        self.write_file(self.fixture, json.dumps(fx))

    def set_prs(self, *nodes, **extra):
        self.write_fixture(dict(self.fx, prs=list(nodes), **extra))

    def run_script(self, name, *args, env_extra=None):
        env = dict(os.environ, PATH=self.bin + os.pathsep + os.environ["PATH"], FAKE_GH_FIXTURE=self.fixture,
                   FAKE_GH_LOG=self.log)
        env.pop("ORCA_BOTS_ROOT", None)
        if env_extra:
            env.update(env_extra)
        cmd = [sys.executable, os.path.join(SCRIPTS, name), "--home", self.home]
        return subprocess.run(cmd + list(args), capture_output=True, text=True, env=env, timeout=60)

    def precheck(self, *args, env_extra=None):
        return self.run_script("precheck.py", *args, env_extra=env_extra)

    def state_file(self, name):
        path = os.path.join(self.state, name)
        if not os.path.exists(path):
            return None
        with open(path) as f:
            return json.load(f)

    def calls(self):
        if not os.path.exists(self.log):
            return []
        with open(self.log) as f:
            return [json.loads(line) for line in f]

    def route_all(self):
        claimed = self.run_script("state.py", "claim")
        self.assertEqual(claimed.returncode, 0, claimed.stderr)
        events = json.loads(claimed.stdout)["events"]
        for ev in events:
            r = self.run_script("state.py", "route", ev["key"])
            self.assertEqual(r.returncode, 0, r.stderr)
        self.run_script("state.py", "finish")
        return events

    def next_worker(self, *args, env_extra=None):
        r = self.run_script("state.py", "next", *args, env_extra=env_extra)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def use_antigravity(self):
        """Gemini is at 2% of its weekly quota. The fake agy logs each call, and whether state.lock was free."""
        self.write_bot_json({"agent": "antigravity"})
        self.write_config(dict(base_config(), worker_models={"by_event": {
            "ci_failed": {"antigravity": {"model": "gemini-neon-high", "fallbacks": ["claude-sonnet-5-5-high"]}},
        }}))
        self.write_bot_models("antigravity:\n  model: gemini-helium-high\n  fallbacks: [claude-opus-5-5-high]\n")
        agy, log = os.path.join(self.bin, "agy"), os.path.join(self.home, "agy-calls")
        groups = [{"name": "Gemini Models", "buckets": [{"remaining_fraction": 0.02}, {"remaining_fraction": 0.9}]},
                  {"name": "Claude and GPT models", "buckets": [{"remaining_fraction": 0.8}]}]
        answer = json.dumps({"status": "SUCCESS", "command": {"name": "usage", "data": {"groups": groups}}})
        self.write_file(agy, f"""#!{sys.executable}
import fcntl
with open({os.path.join(self.state, "state.lock")!r}, "a") as lock, open({log!r}, "a") as log:
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        log.write("free\\n")
    except BlockingIOError:
        log.write("held\\n")
print({answer!r})
""")
        os.chmod(agy, 0o755)

        def calls():
            if not os.path.exists(log):
                return []
            with open(log) as f:
                out = f.read().split()
            os.unlink(log)
            return out
        return calls

    def test_one_run_reads_the_antigravity_quota_once_and_never_under_the_lock(self):
        agy_calls = self.use_antigravity()
        self.assertEqual(self.precheck().returncode, 1)
        self.assertEqual(agy_calls(), [], "an idle precheck runs every minute and starts no worker")

        self.set_prs(pr_node(1, checks=[check("lint")]), pr_node(2, comments=[comment("C1")]),
                     pr_node(3, mergeable="CONFLICTING"))
        r = self.precheck()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(agy_calls(), ["free"])
        models = {ev["kind"]: ev["worker_model"]["model"] for ev in self.route_all()}
        self.assertEqual(models, {"ci_failed": "claude-sonnet-5-5-high", "comment": "claude-opus-5-5-high",
                                  "conflict": "claude-opus-5-5-high"})

        self.assertEqual(self.next_worker()["worker_model"]["primary_model"], "gemini-neon-high")
        self.assertEqual(agy_calls(), ["free"])

    def test_single_event_same_override_unlisted_and_mixed_events(self):
        cfg = dict(base_config(), worker_models={
            "by_event": {
                "ci_failed": {"claude": {"model": "claude-sonnet-5-6", "effort": "high"}},
                "conflict": {"claude": {"model": "claude-sonnet-5-6", "effort": "high"}},
            }
        })
        self.write_config(cfg)
        sonnet = {"agent": "claude", "model": "claude-sonnet-5-6", "effort": "high", "source": "override"}
        sonnet_args = ["--agent", "claude", "--model", "claude-sonnet-5-6", "--effort", "high"]
        default_m = {"agent": "claude", "model": None, "effort": None, "source": "default"}
        default_args = ["--agent", "claude"]

        cases = [
            ("ci_failed", pr_node(1, checks=[check("lint")]), sonnet, sonnet_args),
            ("conflict", pr_node(1, mergeable="CONFLICTING"), sonnet, sonnet_args),
            ("both_same", pr_node(1, mergeable="CONFLICTING", checks=[check("lint")]), sonnet, sonnet_args),
            ("comment", pr_node(1, comments=[comment("C1")]), default_m, default_args),
            ("mixed", pr_node(1, checks=[check("lint")], comments=[comment("C1")]), default_m, default_args),
        ]
        for label, node, expected_model, expected_args in cases:
            with self.subTest(label):
                shutil.rmtree(self.state)
                self.set_prs(pr_node(1), pr_node(2))
                self.assertEqual(self.precheck().returncode, 1)
                self.set_prs(node, pr_node(2))
                r = self.precheck()
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                events = self.route_all()
                for ev in events:
                    self.assertEqual(ev["worker_model"], expected_model)
                    self.assertEqual(ev["worker_start_args"], expected_args)
                rec = self.next_worker()
                self.assertEqual(rec["worker_model"], expected_model)
                self.assertEqual(rec["worker_start_args"], expected_args)
                stored = self.state_file("workers.json")[f"{REPO}#1"]
                self.assertNotIn("worker_model", stored)
                self.assertNotIn("worker_start_args", stored)

    def test_conflicting_by_event_overrides_fall_back_to_default_or_lower_layer(self):
        self.write_bot_models("claude:\n  model: claude-haiku-4-5\n  effort: low\n")
        self.write_config(dict(base_config(), worker_models={
            "by_event": {
                "ci_failed": {"claude": {"model": "m1", "effort": "low"}},
                "conflict": {"claude": {"model": "m2", "effort": "high"}},
            }
        }))
        self.set_prs(pr_node(1, mergeable="CONFLICTING", checks=[check("lint")]), pr_node(2))
        self.assertEqual(self.precheck().returncode, 0)
        events = self.route_all()
        bot_model = {"agent": "claude", "model": "claude-haiku-4-5", "effort": "low", "source": "bot"}
        for ev in events:
            self.assertEqual(ev["worker_model"], bot_model)
            self.assertEqual(ev["worker_start_args"], ["--agent", "claude", "--model", "claude-haiku-4-5", "--effort", "low"])
        rec = self.next_worker()
        self.assertEqual(rec["worker_model"], bot_model)

        shutil.rmtree(self.state)
        self.write_config(dict(base_config(), worker_models={
            "default": {"claude": {"model": "claude-opus-4-6", "effort": "max"}},
            "by_event": {
                "ci_failed": {"claude": {"model": "m1", "effort": "low"}},
                "conflict": {"claude": {"model": "m2", "effort": "high"}},
            }
        }))
        self.set_prs(pr_node(1), pr_node(2))
        self.assertEqual(self.precheck().returncode, 1)
        self.set_prs(pr_node(1, mergeable="CONFLICTING", checks=[check("lint")]), pr_node(2))
        self.assertEqual(self.precheck().returncode, 0)
        events = self.route_all()
        opus = {"agent": "claude", "model": "claude-opus-4-6", "effort": "max", "source": "override"}
        for ev in events:
            self.assertEqual(ev["worker_model"], opus)
        self.assertEqual(self.next_worker()["worker_model"], opus)

    def test_default_only_and_default_plus_by_event(self):
        opus = {"agent": "claude", "model": "claude-opus-4-6", "effort": "max", "source": "override"}
        sonnet = {"agent": "claude", "model": "claude-sonnet-5-6", "effort": "high", "source": "override"}

        self.write_config(dict(base_config(), worker_models={
            "default": {"claude": {"model": "claude-opus-4-6", "effort": "max"}}
        }))
        self.set_prs(pr_node(1, comments=[comment("C1")]), pr_node(2, checks=[check("lint")]))
        self.assertEqual(self.precheck().returncode, 0)
        for ev in self.route_all():
            self.assertEqual(ev["worker_model"], opus)

        shutil.rmtree(self.state)
        self.write_config(dict(base_config(), worker_models={
            "default": {"claude": {"model": "claude-opus-4-6", "effort": "max"}},
            "by_event": {"ci_failed": {"claude": {"model": "claude-sonnet-5-6", "effort": "high"}}},
        }))
        for label, node, expected in (
            ("ci_only", pr_node(1, checks=[check("lint")]), sonnet),
            ("comment_only", pr_node(1, comments=[comment("C1")]), opus),
            ("mixed", pr_node(1, checks=[check("lint")], comments=[comment("C1")]), opus),
        ):
            with self.subTest(label):
                shutil.rmtree(self.state, ignore_errors=True)
                self.set_prs(pr_node(1), pr_node(2))
                self.assertEqual(self.precheck().returncode, 1)
                self.set_prs(node, pr_node(2))
                self.assertEqual(self.precheck().returncode, 0)
                for ev in self.route_all():
                    self.assertEqual(ev["worker_model"], expected)
                self.assertEqual(self.next_worker()["worker_model"], expected)

    def test_antigravity_and_claude_switching_omits_effort_for_antigravity(self):
        self.write_config(dict(base_config(), worker_models={
            "default": {
                "claude": {"model": "claude-sonnet-5-6", "effort": "high"},
                "antigravity": {"model": "gemini-helium-xhigh"},
            }
        }))
        self.set_prs(pr_node(1, checks=[check("lint")]), pr_node(2))
        self.assertEqual(self.precheck().returncode, 0)
        [ev] = self.route_all()
        self.assertEqual(ev["worker_start_args"], ["--agent", "claude", "--model", "claude-sonnet-5-6", "--effort", "high"])
        rec = self.next_worker("--agent", "antigravity")
        self.assertEqual(rec["worker_model"], {
            "agent": "antigravity", "model": "gemini-helium-xhigh", "effort": None, "source": "override"
        })
        self.assertEqual(rec["worker_start_args"], ["--agent", "antigravity", "--model", "gemini-helium-xhigh"])

        shutil.rmtree(self.state)
        self.write_bot_json({"agent": "antigravity"})
        self.set_prs(pr_node(1), pr_node(2))
        self.assertEqual(self.precheck().returncode, 1)
        self.set_prs(pr_node(1, checks=[check("lint")]), pr_node(2))
        self.assertEqual(self.precheck().returncode, 0)
        [ev] = self.route_all()
        self.assertEqual(ev["worker_model"]["effort"], None)
        self.assertEqual(ev["worker_start_args"], ["--agent", "antigravity", "--model", "gemini-helium-xhigh"])
        self.assertEqual(self.next_worker()["worker_start_args"],
                         ["--agent", "antigravity", "--model", "gemini-helium-xhigh"])

    def test_inheritance_set_level_replacement_and_orca_bots_root(self):
        self.write_global_models("claude:\n  model: global-m\n  effort: high\n")
        self.set_prs(pr_node(1, checks=[check("lint")]), pr_node(2))
        self.assertEqual(self.precheck().returncode, 0)
        [ev] = self.route_all()
        self.assertEqual(ev["worker_model"],
                         {"agent": "claude", "model": "global-m", "effort": "high", "source": "global"})
        self.assertEqual(ev["worker_start_args"], ["--agent", "claude", "--model", "global-m", "--effort", "high"])
        self.assertEqual(self.next_worker()["worker_model"]["source"], "global")

        other_root = tempfile.mkdtemp(prefix="crazy-diamond-other-root.")
        self.addCleanup(shutil.rmtree, other_root)
        self.write_global_models("claude:\n  model: alt-global\n  effort: medium\n", bots_root=other_root)
        self.set_prs(pr_node(1, checks=[check("lint")], comments=[comment("C1")]), pr_node(2))
        self.assertEqual(self.precheck(env_extra={"ORCA_BOTS_ROOT": other_root}).returncode, 0)
        [ev] = self.route_all()
        self.assertEqual(ev["worker_model"],
                         {"agent": "claude", "model": "alt-global", "effort": "medium", "source": "global"})

        self.write_bot_models("claude:\n  model: bot-m\n")
        self.set_prs(pr_node(1, comments=[comment("C1"), comment("C2")]), pr_node(2))
        self.assertEqual(self.precheck().returncode, 0)
        [ev] = self.route_all()
        self.assertEqual(ev["worker_model"],
                         {"agent": "claude", "model": "bot-m", "effort": None, "source": "bot"})
        self.assertEqual(ev["worker_start_args"], ["--agent", "claude", "--model", "bot-m"])

        self.write_config(dict(base_config(), worker_models={"default": {"claude": {"model": "ov-m"}}}))
        self.set_prs(pr_node(1, comments=[comment("C1"), comment("C2"), comment("C3")]), pr_node(2))
        self.assertEqual(self.precheck().returncode, 0)
        [ev] = self.route_all()
        self.assertEqual(ev["worker_model"],
                         {"agent": "claude", "model": "ov-m", "effort": None, "source": "override"})
        self.assertEqual(ev["worker_start_args"], ["--agent", "claude", "--model", "ov-m"])

    def test_precheck_merges_queued_events_strips_stale_and_excludes_notify_and_hold_expired(self):
        self.write_bot_models("claude:\n  model: bot-opus\n  effort: low\n")
        self.write_config(dict(base_config(), max_parallel_workers="1",
                               actions={"conflict": "notify"},
                               worker_models={"by_event": {"ci_failed": {"claude": {"model": "ci-sonnet", "effort": "high"}}}}))
        self.set_prs(pr_node(1), pr_node(2, checks=[check("lint")]))
        self.assertEqual(self.precheck().returncode, 0)
        self.route_all()
        self.next_worker()

        self.set_prs(pr_node(1, checks=[check("lint")]), pr_node(2, checks=[check("lint")]))
        self.assertEqual(self.precheck().returncode, 0)
        [ev_ci] = self.route_all()
        self.assertEqual(ev_ci["worker_model"]["model"], "ci-sonnet")

        self.assertEqual(self.run_script("state.py", "hold", REPO, "3", "--for", "1h").returncode, 0)
        holds = self.state_file("holds.json")
        holds["holds"][f"{REPO} 3"]["until"] = minutes_ago(1)
        self.write_file(os.path.join(self.state, "holds.json"), json.dumps(holds))

        self.set_prs(
            pr_node(1, checks=[check("lint")], comments=[comment("C1")]),
            pr_node(2, checks=[check("lint")], mergeable="CONFLICTING"),
        )
        self.assertEqual(self.precheck().returncode, 0)
        events = self.state_file("pending.json")["events"]
        by_kind = {e["kind"]: e for e in events}
        self.assertEqual(by_kind["comment"]["worker_model"],
                         {"agent": "claude", "model": "bot-opus", "effort": "low", "source": "bot"})
        self.assertNotIn("worker_model", by_kind["conflict"])
        self.assertNotIn("worker_start_args", by_kind["conflict"])
        self.assertNotIn("worker_model", by_kind["hold_expired"])
        self.assertNotIn("worker_start_args", by_kind["hold_expired"])

        pending_path = os.path.join(self.state, "pending.json")
        old = time.time() - 20 * 60
        os.utime(pending_path, (old, old))
        self.remove_file(os.path.join(self.home, "bot.json"))
        self.assertEqual(self.precheck().returncode, 0)
        for ev in self.state_file("pending.json")["events"]:
            self.assertNotIn("worker_model", ev)
            self.assertNotIn("worker_start_args", ev)

    def test_bot_json_absent_corrupt_dangling_and_agent_flag(self):
        self.write_config(dict(base_config(), worker_models={
            "default": {"claude": {"model": "ov-claude", "effort": "high"}}
        }))
        bot_json = os.path.join(self.home, "bot.json")
        self.remove_file(bot_json)

        self.set_prs(pr_node(1, checks=[check("lint")]), pr_node(2))
        self.assertEqual(self.precheck().returncode, 0)
        [ev] = self.route_all()
        self.assertNotIn("worker_model", ev)
        self.assertNotIn("worker_start_args", ev)
        rec = self.next_worker()
        self.assertNotIn("worker_model", rec)
        self.assertNotIn("worker_start_args", rec)

        shutil.rmtree(self.state)
        self.set_prs(pr_node(1), pr_node(2))
        self.assertEqual(self.precheck("--agent", "claude").returncode, 1)
        self.set_prs(pr_node(1, checks=[check("lint")]), pr_node(2))
        self.assertEqual(self.precheck("--agent", "claude").returncode, 0)
        [ev] = self.route_all()
        self.assertEqual(ev["worker_model"],
                         {"agent": "claude", "model": "ov-claude", "effort": "high", "source": "override"})
        self.assertEqual(self.next_worker("--agent", "claude")["worker_model"]["agent"], "claude")

        self.assertEqual(self.precheck("--agent", "").returncode, 10)
        self.assertEqual(self.run_script("state.py", "next", "--agent", "").returncode, 10)
        self.assertEqual(self.precheck("--agent").returncode, 2)
        self.assertEqual(self.run_script("state.py", "next", "--agent").returncode, 2)

        def queue_pr1():
            shutil.rmtree(self.state)
            self.write_bot_json({"agent": "claude"})
            self.set_prs(pr_node(1), pr_node(2))
            self.assertEqual(self.precheck().returncode, 1)
            self.set_prs(pr_node(1, checks=[check("lint")]), pr_node(2))
            self.assertEqual(self.precheck().returncode, 0)
            self.route_all()

        for label, setup in (
            ("invalid_json", lambda: self.write_file(bot_json, "{bad")),
            ("non_object", lambda: self.write_file(bot_json, "[]")),
            ("missing_agent", lambda: self.write_file(bot_json, "{}")),
            ("whitespace_agent", lambda: self.write_bot_json({"agent": "claude code"})),
            ("directory", lambda: os.mkdir(bot_json)),
            ("dangling_symlink", lambda: os.symlink(os.path.join(self.home, "missing.json"), bot_json)),
        ):
            with self.subTest(label):
                queue_pr1()
                if os.path.isdir(bot_json) and not os.path.islink(bot_json):
                    shutil.rmtree(bot_json)
                else:
                    self.remove_file(bot_json)
                setup()
                calls_before = len(self.calls())
                r = self.precheck()
                self.assertEqual(r.returncode, 10, r.stdout + r.stderr)
                self.assertEqual(len(self.calls()), calls_before)
                r_next = self.run_script("state.py", "next")
                self.assertEqual(r_next.returncode, 10, r_next.stderr)
                self.assertEqual(self.state_file("workers.json")[f"{REPO}#1"]["state"], "queued")
                if os.path.isdir(bot_json) and not os.path.islink(bot_json):
                    shutil.rmtree(bot_json)
                else:
                    self.remove_file(bot_json)

    def test_corrupt_bot_and_global_worker_models_stop_before_gh_and_keep_queued(self):
        self.set_prs(pr_node(1, checks=[check("lint")]), pr_node(2))
        self.assertEqual(self.precheck().returncode, 0)
        self.route_all()

        bot_path = os.path.join(self.home, "config", "worker-models.yaml")
        global_path = os.path.join(self.bots_root, "_orca", "worker-models.yaml")
        for label, path in (("bot", bot_path), ("global", global_path)):
            with self.subTest(label):
                self.write_file(path, "claude:\n  effort: high\n")
                calls_before = len(self.calls())
                r = self.precheck()
                self.assertEqual(r.returncode, 10, r.stdout + r.stderr)
                self.assertEqual(len(self.calls()), calls_before)
                r_next = self.run_script("state.py", "next")
                self.assertEqual(r_next.returncode, 10, r_next.stderr)
                self.assertEqual(self.state_file("workers.json")[f"{REPO}#1"]["state"], "queued")
                self.remove_file(path)

    def test_worker_models_validation_errors_exit_10(self):
        bad_configs = [
            f"repositories:\n  - {REPO}\nworker_models: nope\n",
            f"repositories:\n  - {REPO}\nworker_models:\n  extra: x\n",
            f"repositories:\n  - {REPO}\nworker_models:\n  default: nope\n",
            f"repositories:\n  - {REPO}\nworker_models:\n  by_event: nope\n",
            f"repositories:\n  - {REPO}\nworker_models:\n  by_event:\n    opened:\n      claude:\n        model: m\n",
            f"repositories:\n  - {REPO}\nworker_models:\n  by_event:\n    ci_failed: nope\n",
            f"repositories:\n  - {REPO}\nworker_models:\n  default:\n    claude:\n",
            f"repositories:\n  - {REPO}\nworker_models:\n  default:\n    claude: nope\n",
            f"repositories:\n  - {REPO}\nworker_models:\n  default:\n    claude:\n      - m\n",
            f"repositories:\n  - {REPO}\nworker_models:\n  default:\n    claude:\n      effort: high\n",
            f"repositories:\n  - {REPO}\nworker_models:\n  default:\n    claude:\n      model: \"\"\n",
            f"repositories:\n  - {REPO}\nworker_models:\n  default:\n    claude:\n      model: \"   \"\n",
            f"repositories:\n  - {REPO}\nworker_models:\n  default:\n    claude:\n      model: m\n      effort:\n",
            f"repositories:\n  - {REPO}\nworker_models:\n  default:\n    claude:\n      model: m\n      effort: \"\"\n",
            f"repositories:\n  - {REPO}\nworker_models:\n  default:\n    claude:\n      model: m\n      effort: \"   \"\n",
            f"repositories:\n  - {REPO}\nworker_models:\n  default:\n    claude:\n      model: m\n      extra: x\n",
            f"repositories:\n  - {REPO}\nworker_models:\n  default:\n    \"claude code\":\n      model: m\n",
        ]
        for text in bad_configs:
            with self.subTest(text):
                self.write_raw_config(text)
                r = self.precheck()
                self.assertEqual(r.returncode, 10, (text, r.stdout, r.stderr))
                self.assertIn("stopped (10 config)", r.stdout)

        sys.path.insert(0, SCRIPTS)
        import crazy_diamond
        with self.assertRaises(crazy_diamond.ConfigError):
            crazy_diamond.parse_config(
                {"repositories": [REPO], "worker_models": {"default": {"": {"model": "m"}}}},
                self.home,
            )


class RoundLimitsTests(BotHome):
    def setUp(self):
        super().setUp()
        shutil.rmtree(self.state)
        self.write_fixture({"viewer": "owner", "repos": [REPO, OTHER_REPO], "prs": [pr_node(1), pr_node(2)]})
        r = self.precheck()
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("baseline: recorded 2 PRs", r.stdout)

    def write_raw_config(self, text):
        os.makedirs(os.path.join(self.home, "config", "automations"), exist_ok=True)
        with open(os.path.join(self.home, "config", "automations", "crazy-diamond.yaml"), "w", encoding="utf-8") as f:
            f.write(text)

    def start_one(self):
        r = self.run_script("state.py", "next")
        self.assertEqual(r.returncode, 0, r.stderr)
        rec = json.loads(r.stdout)
        ok = self.run_script("state.py", "started", rec["key"], "--run", rec["run"], "--dispatch", "ctx_1", "--item", "1")
        self.assertEqual(ok.returncode, 0, ok.stderr)
        return rec

    def test_defaults_custom_values_and_bot_normalization(self):
        sys.path.insert(0, SCRIPTS)
        import crazy_diamond
        cfg = crazy_diamond.parse_config({"repositories": [REPO]}, self.home)
        self.assertEqual(
            (cfg.round_limits.conflict, cfg.round_limits.ci_failed, cfg.round_limits.comment_machine,
             cfg.round_limits.comment_human, cfg.round_limits.comment_overrides, cfg.round_limits.verifier,
             cfg.round_limits.total),
            (10, 10, 5, 10, {}, 2, 20),
        )
        custom = crazy_diamond.parse_config({
            "repositories": [REPO],
            "round_limits": {
                "conflict": "3",
                "ci_failed": 4,
                "comment": {
                    "machine": "2",
                    "human": 6,
                    "overrides": {"Alice": "1", "review-bot[bot]": 3},
                },
                "verifier": 5,
                "total": "9",
            },
        }, self.home)
        self.assertEqual(custom.round_limits.conflict, 3)
        self.assertEqual(custom.round_limits.ci_failed, 4)
        self.assertEqual(custom.round_limits.comment_machine, 2)
        self.assertEqual(custom.round_limits.comment_human, 6)
        self.assertEqual(custom.round_limits.comment_overrides, {"alice": 1, "review-bot": 3})
        self.assertEqual(custom.round_limits.verifier, 5)
        self.assertEqual(custom.round_limits.total, 9)

        empty_overrides = crazy_diamond.parse_config({
            "repositories": [REPO],
            "round_limits": {"comment": {"overrides": None}},
        }, self.home)
        self.assertEqual(empty_overrides.round_limits.comment_overrides, {})

    def test_validation_errors_exit_10(self):
        bad_yaml = [
            f"repositories:\n  - {REPO}\nround_limits: nope\n",
            f"repositories:\n  - {REPO}\nround_limits:\n  unknown: 1\n",
            f"repositories:\n  - {REPO}\nround_limits:\n  conflict: 0\n",
            f"repositories:\n  - {REPO}\nround_limits:\n  conflict: -2\n",
            f"repositories:\n  - {REPO}\nround_limits:\n  conflict: 1.5\n",
            f"repositories:\n  - {REPO}\nround_limits:\n  conflict: true\n",
            f"repositories:\n  - {REPO}\nround_limits:\n  conflict: false\n",
            f"repositories:\n  - {REPO}\nround_limits:\n  conflict: abc\n",
            f"repositories:\n  - {REPO}\nround_limits:\n  conflict:\n",
            f"repositories:\n  - {REPO}\nround_limits:\n  conflict: \"\"\n",
            f"repositories:\n  - {REPO}\nround_limits:\n  conflict: \" 2 \"\n",
            f"repositories:\n  - {REPO}\nround_limits:\n  total: 0\n",
            f"repositories:\n  - {REPO}\nround_limits:\n  comment: nope\n",
            f"repositories:\n  - {REPO}\nround_limits:\n  comment:\n    extra: 1\n",
            f"repositories:\n  - {REPO}\nround_limits:\n  comment:\n    machine: 0\n",
            f"repositories:\n  - {REPO}\nround_limits:\n  comment:\n    human:\n",
            f"repositories:\n  - {REPO}\nround_limits:\n  comment:\n    overrides: nope\n",
            f"repositories:\n  - {REPO}\nround_limits:\n  comment:\n    overrides:\n      \"bad user\": 2\n",
            f"repositories:\n  - {REPO}\nround_limits:\n  comment:\n    overrides:\n      alice: 0\n",
            f"repositories:\n  - {REPO}\nround_limits:\n  comment:\n    overrides:\n      foo: 1\n      foo[bot]: 2\n",
            f"repositories:\n  - {REPO}\nround_limits:\n  comment:\n    overrides:\n      Alice: 1\n      alice: 2\n",
        ]
        for text in bad_yaml:
            with self.subTest(text):
                self.write_raw_config(text)
                r = self.precheck()
                self.assertEqual(r.returncode, 10, (text, r.stdout, r.stderr))
                self.assertIn("stopped (10 config)", r.stdout)

        sys.path.insert(0, SCRIPTS)
        import crazy_diamond
        for bad_data in (
            {"repositories": [REPO], "round_limits": {"conflict": True}},
            {"repositories": [REPO], "round_limits": {"conflict": False}},
            {"repositories": [REPO], "round_limits": {"conflict": 1.5}},
            {"repositories": [REPO], "round_limits": {"conflict": 0}},
            {"repositories": [REPO], "round_limits": {"conflict": -1}},
            {"repositories": [REPO], "round_limits": {"conflict": None}},
            {"repositories": [REPO], "round_limits": {"comment": {"overrides": {"": 2}}}},
        ):
            with self.subTest(bad_data), self.assertRaises(crazy_diamond.ConfigError):
                crazy_diamond.parse_config(bad_data, self.home)

    def test_push_vs_no_push_bundled_and_duplicate_bucket_counting(self):
        self.set_prs(pr_node(1, sha="sha1", checks=[check("lint")]), pr_node(2))
        self.assertEqual(self.precheck().returncode, 0)
        self.route_all()
        rec = self.start_one()
        self.assertEqual(rec["start_head_sha"], "sha1")

        # No push: count stays 0, last_worker_head_sha recorded
        done = self.run_script("state.py", "done", f"{REPO}#1", "--head-sha", "sha1")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(done.stdout), {"key": f"{REPO}#1", "item": 1})
        entry = self.state_file("rounds.json")["prs"][f"{REPO}#1"]
        self.assertEqual(entry["rounds"]["ci_failed"], 0)
        self.assertEqual(entry["rounds"]["total"], 0)
        self.assertEqual(entry["last_worker_head_sha"], "sha1")

        # Bundled multi-event + two comments of the same human bucket -> each unique bucket +1 and total +1
        self.set_prs(pr_node(1, sha="sha1", checks=[check("lint"), check("test")],
                             comments=[comment("C1", author="bob"), comment("C2", author="carol")]), pr_node(2))
        self.assertEqual(self.precheck().returncode, 0)
        self.route_all()
        self.start_one()
        done = self.run_script("state.py", "done", f"{REPO}#1", "--head-sha", "sha2")
        self.assertEqual(done.returncode, 0, done.stderr)
        entry = self.state_file("rounds.json")["prs"][f"{REPO}#1"]
        self.assertEqual(entry["rounds"], {
            "conflict": 0, "ci_failed": 1, "comment_machine": 0,
            "comment_human": 1, "comment_authors": {}, "verifier": 0, "total": 1,
        })
        self.assertEqual(entry["last_worker_head_sha"], "sha2")

        # Duplicate ci_failed events in one worker record still increment ci_failed by +1 only
        self.set_prs(pr_node(1, sha="sha2", checks=[check("lint")]), pr_node(2))
        self.assertEqual(self.precheck().returncode, 0)
        self.route_all()
        self.start_one()
        self.set_prs(pr_node(1, sha="sha2", checks=[check("lint"), check("build")]), pr_node(2))
        self.assertEqual(self.precheck().returncode, 0)
        self.route_all()
        self.run_script("state.py", "done", f"{REPO}#1", "--head-sha", "sha3")
        entry = self.state_file("rounds.json")["prs"][f"{REPO}#1"]
        self.assertEqual(entry["rounds"]["ci_failed"], 2)
        self.assertEqual(entry["rounds"]["total"], 2)

        # Bad --head-sha usage exits 2
        self.assertEqual(self.run_script("state.py", "done", f"{REPO}#1", "--head-sha").returncode, 2)
        self.assertEqual(self.run_script("state.py", "done", f"{REPO}#1", "--head-sha", "").returncode, 2)

    def test_done_without_head_sha_resolves_pending_round_on_next_precheck(self):
        # Push case
        self.set_prs(pr_node(1, sha="sha1", checks=[check("lint")]), pr_node(2))
        self.assertEqual(self.precheck().returncode, 0)
        self.route_all()
        self.start_one()
        self.assertEqual(self.run_script("state.py", "done", f"{REPO}#1").returncode, 0)
        entry = self.state_file("rounds.json")["prs"][f"{REPO}#1"]
        self.assertIn("pending_round", entry)
        self.assertEqual(entry["rounds"]["total"], 0)

        self.set_prs(pr_node(1, sha="sha2"), pr_node(2))
        self.assert_quiet()
        entry = self.state_file("rounds.json")["prs"][f"{REPO}#1"]
        self.assertNotIn("pending_round", entry)
        self.assertEqual(entry["rounds"]["ci_failed"], 1)
        self.assertEqual(entry["rounds"]["total"], 1)
        self.assertEqual(entry["last_worker_head_sha"], "sha2")

        # No-push case
        self.set_prs(pr_node(1, sha="sha2", mergeable="CONFLICTING"), pr_node(2))
        self.assertEqual(self.precheck().returncode, 0)
        self.route_all()
        self.start_one()
        self.assertEqual(self.run_script("state.py", "done", f"{REPO}#1").returncode, 0)
        self.set_prs(pr_node(1, sha="sha2", mergeable="CONFLICTING"), pr_node(2))
        self.assert_quiet()
        entry = self.state_file("rounds.json")["prs"][f"{REPO}#1"]
        self.assertNotIn("pending_round", entry)
        self.assertEqual(entry["rounds"]["conflict"], 0)
        self.assertEqual(entry["rounds"]["total"], 1)
        self.assertEqual(entry["last_worker_head_sha"], "sha2")

    def test_independent_override_quotas_and_partial_comment_blocking(self):
        with open(os.path.join(self.home, "bot.json"), "w", encoding="utf-8") as f:
            json.dump({"agent": "claude"}, f)
        self.write_config(dict(base_config(), round_limits={
            "comment": {"machine": "5", "human": "10", "overrides": {"alice": "2", "review-bot": "1"}},
            "total": "20",
        }))

        # Push 1 for alice
        self.set_prs(pr_node(1, sha="sha1", comments=[comment("C1", author="alice")]), pr_node(2))
        self.assertEqual(self.precheck().returncode, 0)
        self.route_all()
        self.start_one()
        self.assertEqual(self.run_script("state.py", "done", f"{REPO}#1", "--head-sha", "sha2").returncode, 0)

        # Push 2 for alice (hits 2/2)
        self.set_prs(pr_node(1, sha="sha2", comments=[comment("C1", author="alice"), comment("C2", author="alice")]),
                     pr_node(2))
        self.assertEqual(self.precheck().returncode, 0)
        self.route_all()
        self.start_one()
        self.assertEqual(self.run_script("state.py", "done", f"{REPO}#1", "--head-sha", "sha3").returncode, 0)

        entry = self.state_file("rounds.json")["prs"][f"{REPO}#1"]
        self.assertEqual(entry["rounds"]["comment_authors"], {"alice": 2})
        self.assertEqual(entry["rounds"]["comment_human"], 0)
        self.assertEqual(entry["rounds"]["comment_machine"], 0)
        self.assertEqual(entry["rounds"]["total"], 2)

        # review-bot[bot] counts only against comment_authors["review-bot"]
        self.set_prs(pr_node(1, sha="sha3", comments=[
            comment("C1", author="alice"),
            comment("C2", author="alice"),
            comment("RB1", author="review-bot[bot]", bot=True),
        ]), pr_node(2))
        self.assertEqual(self.precheck().returncode, 0)
        self.route_all()
        self.start_one()
        self.assertEqual(self.run_script("state.py", "done", f"{REPO}#1", "--head-sha", "sha4").returncode, 0)
        entry = self.state_file("rounds.json")["prs"][f"{REPO}#1"]
        self.assertEqual(entry["rounds"]["comment_authors"], {"alice": 2, "review-bot": 1})
        self.assertEqual(entry["rounds"]["comment_machine"], 0)
        self.assertEqual(entry["rounds"]["total"], 3)

        # Now alice comments + bob comments + ci_failed in one tick:
        # alice is blocked & emitted as limit_reached (without worker_model/worker_start_args),
        # bob & ci_failed still emit as worker events.
        calls_before = len(self.calls())
        self.set_prs(pr_node(1, sha="sha4", checks=[check("lint")], comments=[
            comment("C1", author="alice"),
            comment("C2", author="alice"),
            comment("RB1", author="review-bot[bot]", bot=True),
            comment("C3", author="alice"),
            comment("C4", author="bob"),
        ]), pr_node(2))
        r = self.precheck()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        claimed = json.loads(self.run_script("state.py", "claim").stdout)["events"]
        by_kind = {e["kind"]: e for e in claimed}
        self.assertEqual(sorted(by_kind), ["ci_failed", "comment", "limit_reached"])
        self.assertEqual([c["id"] for c in by_kind["comment"]["detail"]["comments"]], ["C4"])
        lr = by_kind["limit_reached"]
        self.assertEqual(lr["action"], "notify")
        self.assertNotIn("worker_model", lr)
        self.assertNotIn("worker_start_args", lr)
        self.assertEqual(lr["detail"]["bucket"], "comment.override:alice")
        self.assertEqual(lr["detail"]["count"], 2)
        self.assertEqual(lr["detail"]["limit"], 2)
        self.assertEqual(lr["detail"]["blocked_kinds"], ["comment"])
        self.assertEqual([c["id"] for c in lr["detail"]["blocked_comments"]], ["C3"])
        route = json.loads(self.run_script("state.py", "route", lr["key"]).stdout)
        self.assertEqual(route["to"], "owner")
        self.run_script("state.py", "finish")
        # Never calls gh to post comments (only the GraphQL search call happened)
        self.assertEqual(len(self.calls()), calls_before + 1)
        self.assertTrue(self.calls()[-1]["search"])

        # Blocked comment stays unrecorded and is NOT re-notified on the next tick
        self.assertNotIn("C3", self.state_file("seen.json")["prs"][f"{REPO}#1"]["comments"])
        self.assert_quiet()

        # Resetting alice lets C3 fire automatically
        res = self.run_script("state.py", "reset-rounds", f"{REPO}#1", "--bucket", "comment.override:Alice")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(json.loads(res.stdout)["bucket"], "comment.override:alice")
        [ev] = self.events()
        self.assertEqual(ev["kind"], "comment")
        self.assertEqual([c["id"] for c in ev["detail"]["comments"]], ["C3"])

    def test_total_limit_blocks_worker_events_and_queued_next_but_allows_notify(self):
        self.write_config(dict(base_config(), actions={"conflict": "notify"}, round_limits={"total": "1"}))
        self.set_prs(pr_node(1, sha="sha1", checks=[check("lint")]), pr_node(2, sha="sha1", checks=[check("lint")]))
        self.assertEqual(self.precheck().returncode, 0)
        self.route_all()
        self.start_one()
        self.assertEqual(self.run_script("state.py", "done", f"{REPO}#1", "--head-sha", "sha2").returncode, 0)

        # Now PR 1 is at total 1/1: conflict (notify) still emits, ci_failed & comment blocked with one total limit_reached
        self.set_prs(pr_node(1, sha="sha2", mergeable="CONFLICTING", checks=[check("lint")],
                             comments=[comment("C1", author="bob")]),
                     pr_node(2, sha="sha1", checks=[check("lint")]))
        evs = self.events()
        by_kind = {e["kind"]: e for e in evs}
        self.assertEqual(sorted(by_kind), ["conflict", "limit_reached"])
        self.assertEqual(by_kind["conflict"]["action"], "notify")
        self.assertEqual(by_kind["limit_reached"]["detail"]["bucket"], "total")
        self.assertEqual(by_kind["limit_reached"]["detail"]["blocked_kinds"], ["ci_failed", "comment"])

        # Queued PR hitting total limit is skipped by state.py next and excluded from startable
        self.edit_state("rounds.json", lambda d: d["prs"].update({f"{REPO}#2": {
            "rounds": {"conflict": 0, "ci_failed": 1, "comment_machine": 0, "comment_human": 0,
                       "comment_authors": {}, "total": 1},
            "last_worker_head_sha": "sha1",
            "limit_notified": {},
        }}))
        r = self.run_script("state.py", "next")
        self.assertEqual(r.returncode, 1)
        self.assertIn(f"{REPO}#2: limited: total 1/1", r.stderr)
        [ev] = self.events()
        self.assertEqual((ev["kind"], ev["pr"]["number"], ev["detail"]["blocked_kinds"]), ("limit_reached", 2, ["ci_failed"]))
        self.assert_quiet()

    def test_external_push_auto_resets_but_not_while_running(self):
        self.write_config(dict(base_config(), round_limits={"ci_failed": "1", "total": "5"}))
        self.set_prs(pr_node(1, sha="sha1", checks=[check("lint")]), pr_node(2))
        self.assertEqual(self.precheck().returncode, 0)
        self.route_all()
        self.start_one()
        self.assertEqual(self.run_script("state.py", "done", f"{REPO}#1", "--head-sha", "sha2").returncode, 0)

        # Comments alone do not reset
        self.set_prs(pr_node(1, sha="sha2"), pr_node(2))
        self.assert_quiet()
        self.set_prs(pr_node(1, sha="sha2", comments=[comment("C1", author="bob")]), pr_node(2))
        self.assertEqual(self.precheck().returncode, 0)
        self.route_all()
        entry = self.state_file("rounds.json")["prs"][f"{REPO}#1"]
        self.assertEqual(entry["rounds"]["ci_failed"], 1)
        self.assertEqual(entry["last_worker_head_sha"], "sha2")

        # While a worker is running on PR 1, external push does NOT reset
        self.start_one()
        self.set_prs(pr_node(1, sha="sha3"), pr_node(2))
        self.assert_quiet()
        entry = self.state_file("rounds.json")["prs"][f"{REPO}#1"]
        self.assertEqual(entry["rounds"]["ci_failed"], 1)
        self.assertEqual(entry["last_worker_head_sha"], "sha2")

        # Once worker finishes with no push, external push (sha3 != sha2) auto-resets, so its failure starts a worker
        self.assertEqual(self.run_script("state.py", "done", f"{REPO}#1", "--head-sha", "sha2").returncode, 0)
        self.set_prs(pr_node(1, sha="sha3", checks=[check("lint")]), pr_node(2))
        self.assertEqual([(e["kind"], e["action"]) for e in self.events()], [("ci_failed", "fix")])
        entry = self.state_file("rounds.json")["prs"][f"{REPO}#1"]
        self.assertEqual(entry["rounds"]["total"], 0)
        self.assertEqual(entry["rounds"]["ci_failed"], 0)
        self.assertEqual(entry["limit_notified"], {})
        self.assertIsNone(entry["last_worker_head_sha"])

    def test_reset_rounds_full_bucket_idempotent_and_validation(self):
        # Idempotent on PR with no entry yet
        r = self.run_script("state.py", "reset-rounds", f"{REPO}#99")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout)["bucket"], "all")

        # Invalid arguments exit 2
        for args in (
            ("not-a-pr",),
            (f"{REPO}#abc",),
            (f"{REPO}#1", "--bucket"),
            (f"{REPO}#1", "--bucket", "nope"),
            (f"{REPO}#1", "--bucket", "comment.override:"),
            (f"{REPO}#1", "--bucket", "comment.override:bad user"),
            (f"{REPO}#1", "--extra"),
        ):
            self.assertEqual(self.run_script("state.py", "reset-rounds", *args).returncode, 2, args)

        # Single-bucket reset preserves other buckets and last_worker_head_sha
        seed = {
            "rounds": {"conflict": 2, "ci_failed": 3, "comment_machine": 1, "comment_human": 4,
                       "comment_authors": {"review-bot": 2}, "total": 12},
            "last_worker_head_sha": "sha9",
            "limit_notified": {"conflict": "sha9", "comment.override:review-bot": "sha9"},
        }
        self.edit_state("rounds.json", lambda d: d["prs"].update({f"{REPO}#1": seed}))

        r = self.run_script("state.py", "reset-rounds", f"{REPO}#1", "--bucket", "comment.override:review-bot[bot]")
        self.assertEqual(r.returncode, 0, r.stderr)
        entry = self.state_file("rounds.json")["prs"][f"{REPO}#1"]
        self.assertEqual(entry["rounds"]["comment_authors"], {})
        self.assertEqual(entry["rounds"]["conflict"], 2)
        self.assertEqual(entry["rounds"]["total"], 12)
        self.assertEqual(entry["last_worker_head_sha"], "sha9")
        self.assertEqual(entry["limit_notified"], {"conflict": "sha9"})

        # Full reset clears everything including last_worker_head_sha
        r = self.run_script("state.py", "reset-rounds", f"{REPO}#1")
        self.assertEqual(r.returncode, 0, r.stderr)
        entry = self.state_file("rounds.json")["prs"][f"{REPO}#1"]
        self.assertEqual(entry["rounds"]["total"], 0)
        self.assertEqual(entry["limit_notified"], {})
        self.assertIsNone(entry["last_worker_head_sha"])

        # state.py show exposes rounds
        shown = json.loads(self.run_script("state.py", "show").stdout)
        self.assertIn("rounds", shown)
        self.assertIn(f"{REPO}#1", shown["rounds"]["prs"])

    def test_abnormal_exit_without_push_does_not_increment_or_loop(self):
        self.set_prs(pr_node(1, sha="sha1", checks=[check("lint")]), pr_node(2))
        self.assertEqual(self.precheck().returncode, 0)
        self.route_all()
        self.start_one()
        done = self.run_script("state.py", "done", f"{REPO}#1")
        self.assertEqual(done.returncode, 0, done.stderr)
        # Next precheck sees same sha1 and same failing check: no increment, no re-emit
        self.assert_quiet()
        entry = self.state_file("rounds.json")["prs"][f"{REPO}#1"]
        self.assertEqual(entry["rounds"]["ci_failed"], 0)
        self.assertEqual(entry["rounds"]["total"], 0)
        self.assertEqual(entry["last_worker_head_sha"], "sha1")

    def test_stale_limit_reached_event_dropped_after_reset(self):
        self.write_config(dict(base_config(), round_limits={"conflict": "1"}))
        self.set_prs(pr_node(1, sha="sha1", mergeable="CONFLICTING"), pr_node(2))
        self.assertEqual(self.precheck().returncode, 0)
        self.route_all()
        self.start_one()
        self.assertEqual(self.run_script("state.py", "done", f"{REPO}#1", "--head-sha", "sha2").returncode, 0)

        self.set_prs(pr_node(1, sha="sha2", mergeable="MERGEABLE"), pr_node(2))
        self.assert_quiet()
        self.set_prs(pr_node(1, sha="sha2", mergeable="CONFLICTING"), pr_node(2))
        self.assertEqual(self.precheck().returncode, 0)
        self.assertEqual([e["kind"] for e in self.state_file("pending.json")["events"]], ["limit_reached"])

        # Backdate pending.json so it's merged as stale, then reset conflict before next precheck
        old = time.time() - 20 * 60
        os.utime(os.path.join(self.state, "pending.json"), (old, old))
        self.assertEqual(self.run_script("state.py", "reset-rounds", f"{REPO}#1", "--bucket", "conflict").returncode, 0)
        evs = self.events()
        self.assertEqual([e["kind"] for e in evs], ["conflict"])


def verifier_artifact(number=1, repo=REPO, sha="sha1", verdict="fail", findings=None, schema_version=1, **fields):
    if findings is None:
        findings = [{
            "severity": "blocking",
            "file": "src/app.py",
            "line": 42,
            "summary": "Missing null check",
            "failure_path": "request -> handler -> crash",
        }]
    return {
        "schema_version": schema_version,
        "repo": repo,
        "pr_number": number,
        "target_sha": sha,
        "created_at": "2026-12-20T10:00:00Z",
        "verdict": verdict,
        "findings": findings,
        **fields,
    }


class VerifierTests(BotHome):
    def setUp(self):
        super().setUp()
        self.artifacts_rel = os.path.join("state", "verifications")
        self.artifacts_dir = os.path.join(self.home, self.artifacts_rel)

    def enable_verifier(self, **extra):
        cfg = dict(base_config(), verifier_artifacts_dir=self.artifacts_rel, **extra)
        self.write_config(cfg)

    def artifact_path(self, number=1, repo=REPO, sha="sha1"):
        owner, name = repo.split("/", 1)
        return os.path.join(self.artifacts_dir, f"{owner}__{name}__{number}__{sha}.json")

    def write_artifact(self, payload, number=1, repo=REPO, sha="sha1"):
        os.makedirs(self.artifacts_dir, exist_ok=True)
        path = self.artifact_path(number=number, repo=repo, sha=sha)
        with open(path, "w", encoding="utf-8") as f:
            if isinstance(payload, str):
                f.write(payload)
            else:
                json.dump(payload, f)
        return path

    def start_one(self):
        r = self.run_script("state.py", "next")
        self.assertEqual(r.returncode, 0, r.stderr)
        rec = json.loads(r.stdout)
        ok = self.run_script("state.py", "started", rec["key"], "--run", rec["run"], "--dispatch", "ctx_1")
        self.assertEqual(ok.returncode, 0, ok.stderr)
        return rec

    def test_unset_or_missing_dir_keeps_existing_behavior(self):
        self.write_artifact(verifier_artifact(number=1, sha="sha1"))
        self.assert_quiet()
        self.assertNotIn("verifier", self.state_file("seen.json")["prs"][f"{REPO}#1"])

        shutil.rmtree(self.artifacts_dir)
        self.enable_verifier()
        self.assert_quiet()
        self.assertNotIn("verifier", self.state_file("seen.json")["prs"][f"{REPO}#1"])

    def test_config_validation_rejects_bad_artifacts_dir_and_limits(self):
        outside = tempfile.mkdtemp(prefix="crazy-diamond-outside.")
        self.addCleanup(shutil.rmtree, outside)
        link_path = os.path.join(self.home, "state", "escape-link")
        os.makedirs(os.path.dirname(link_path), exist_ok=True)
        os.symlink(outside, link_path)

        bad_configs = [
            dict(base_config(), verifier_artifacts_dir=""),
            dict(base_config(), verifier_artifacts_dir="   "),
            dict(base_config(), verifier_artifacts_dir=outside),
            dict(base_config(), verifier_artifacts_dir="../outside"),
            dict(base_config(), verifier_artifacts_dir="state/escape-link/../sub"),
            dict(base_config(), verifier_artifacts_dir="."),
            dict(base_config(), verifier_artifacts_dir="state/escape-link"),
            dict(base_config(), actions={"verifier": "invalid"}),
            dict(base_config(), round_limits={"verifier": "0"}),
            dict(base_config(), round_limits={"verifier": "-1"}),
            dict(base_config(), round_limits={"verifier": "1.5"}),
        ]
        for cfg in bad_configs:
            with self.subTest(cfg):
                self.write_config(cfg)
                r = self.precheck()
                self.assertEqual(r.returncode, 10, (cfg, r.stdout, r.stderr))

        sys.path.insert(0, SCRIPTS)
        import crazy_diamond
        for bad_val in (True, False, 1.5, 0, -2):
            with self.subTest(bad_val), self.assertRaises(crazy_diamond.ConfigError):
                crazy_diamond.parse_config({"repositories": [REPO], "round_limits": {"verifier": bad_val}}, self.home)
        with self.assertRaises(crazy_diamond.ConfigError):
            crazy_diamond.parse_config({"repositories": [REPO], "verifier_artifacts_dir": "state/bad\x00dir"}, self.home)

    def test_matching_blocking_artifact_fires_and_non_actionable_ones_are_ignored(self):
        self.enable_verifier()
        # Stale SHA file, pass verdict, non-blocking finding, empty failure_path are ignored
        self.write_artifact(verifier_artifact(number=1, sha="oldsha"), sha="oldsha")
        self.write_artifact(verifier_artifact(number=1, sha="sha1", verdict="pass"), sha="sha1")
        self.write_artifact(verifier_artifact(number=2, sha="sha1", findings=[
            {"severity": "warning", "file": "a.py", "line": 1, "summary": "nit", "failure_path": "p"},
            {"severity": "blocking", "file": "b.py", "line": 2, "summary": "empty", "failure_path": "   "},
        ]), number=2, sha="sha1")
        self.assert_quiet()

        # Replace PR 1 with valid blocking fail artifact
        self.write_artifact(verifier_artifact(number=1, sha="sha1", findings=[
            {"severity": "warning", "file": "x.py", "line": 3, "summary": "skip", "failure_path": "p0"},
            {"severity": "blocking", "file": "src/app.py", "line": 42, "summary": "Null deref",
             "failure_path": "GET /item -> handler -> crash"},
        ]), number=1, sha="sha1")
        [ev] = self.events()
        expected_fp = hashlib.sha256(
            json.dumps(
                {"file": "src/app.py", "skill": "", "summary": "null deref"},
                sort_keys=True,
                separators=(",", ":"),
                ensure_ascii=False,
            ).encode("utf-8")
        ).hexdigest()[:24]
        self.assertEqual((ev["kind"], ev["action"], ev["pr"]["key"]), ("verifier", "triage_fix", f"{REPO}#1"))
        self.assertEqual(ev["detail"], {
            "sha": "sha1",
            "artifact": os.path.join(self.artifacts_rel, "example-org__example-app__1__sha1.json"),
            "verdict": "fail",
            "blocking": [{
                "fingerprint": expected_fp,
                "file": "src/app.py",
                "line": 42,
                "summary": "Null deref",
                "failure_path": "GET /item -> handler -> crash",
            }],
            "suggestions": [],
        })

    def test_corrupt_schema_mismatch_and_traversal_symlink_do_not_block_other_prs(self):
        self.enable_verifier()
        outside = tempfile.mkdtemp(prefix="crazy-diamond-escape.")
        self.addCleanup(shutil.rmtree, outside)
        outside_file = os.path.join(outside, "evil.json")
        with open(outside_file, "w", encoding="utf-8") as f:
            json.dump(verifier_artifact(number=1, sha="sha1"), f)

        self.set_prs(pr_node(1), pr_node(2), pr_node(3), pr_node(4), pr_node(5), pr_node(6),
                     pr_node(7), pr_node(8), pr_node(9), pr_node(10), pr_node(11), pr_node(12))
        self.assert_quiet()

        os.makedirs(self.artifacts_dir, exist_ok=True)
        os.symlink(outside_file, self.artifact_path(number=1, sha="sha1"))
        self.write_artifact("{not json", number=2, sha="sha1")
        self.write_artifact(verifier_artifact(number=3, sha="sha1", schema_version=2), number=3, sha="sha1")
        self.write_artifact(verifier_artifact(number=4, repo=OTHER_REPO, sha="sha1"), number=4, sha="sha1")
        self.write_artifact(verifier_artifact(number=5, sha="oldsha"), number=5, sha="sha1")
        self.write_artifact(verifier_artifact(number=6, sha="sha1", schema_version=1.0), number=6, sha="sha1")
        bad_pr_num = verifier_artifact(number=7, sha="sha1")
        bad_pr_num["pr_number"] = 7.0
        self.write_artifact(bad_pr_num, number=7, sha="sha1")
        self.write_artifact(verifier_artifact(number=8, sha="sha1", verdict="unknown"), number=8, sha="sha1")
        bad_findings = verifier_artifact(number=9, sha="sha1")
        bad_findings["findings"] = "not-a-list"
        self.write_artifact(bad_findings, number=9, sha="sha1")
        self.write_artifact("[]", number=10, sha="sha1")
        os.mkdir(self.artifact_path(number=11, sha="sha1"))
        self.write_artifact(verifier_artifact(number=12, sha="sha1", findings=[{
            "severity": "blocking", "file": "src/app.py", "line": True,
            "summary": "bool line", "failure_path": "a -> b",
        }]), number=12, sha="sha1")

        r = self.precheck()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("outside artifacts dir", r.stderr)
        self.assertIn("invalid verifier artifact", r.stderr)
        self.assertIn("unsupported schema_version 2", r.stderr)
        self.assertIn("unsupported schema_version 1.0", r.stderr)
        self.assertIn("repo/pr_number/target_sha mismatch", r.stderr)
        self.assertIn("unknown verdict 'unknown'", r.stderr)
        self.assertIn("findings must be a list", r.stderr)
        self.assertIn("root must be an object", r.stderr)
        self.assertIn("non-file verifier artifact", r.stderr)
        claimed = json.loads(self.run_script("state.py", "claim").stdout)["events"]
        self.run_script("state.py", "finish")
        self.assertEqual([(e["kind"], e["pr"]["key"]) for e in claimed], [("verifier", f"{REPO}#12")])
        self.assertIsNone(claimed[0]["detail"]["blocking"][0]["line"])

    def test_baseline_records_existing_verifier_artifact_without_firing(self):
        shutil.rmtree(self.state)
        self.enable_verifier()
        self.write_artifact(verifier_artifact(number=1, sha="sha1"))
        r = self.precheck()
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertEqual(self.state_file("seen.json")["prs"][f"{REPO}#1"]["verifier"], {"sha": "sha1"})
        self.assert_quiet()

    def test_dedupes_same_sha_and_refires_on_new_sha(self):
        self.enable_verifier()
        self.write_artifact(verifier_artifact(number=1, sha="sha1"))
        [ev] = self.events()
        self.assertEqual(ev["detail"]["sha"], "sha1")
        self.assert_quiet()

        self.set_prs(pr_node(1, sha="sha2"), pr_node(2))
        self.write_artifact(verifier_artifact(number=1, sha="sha2"), sha="sha2")
        [ev] = self.events()
        self.assertEqual((ev["kind"], ev["detail"]["sha"]), ("verifier", "sha2"))
        self.assert_quiet()

    def test_verifier_round_limit_default_2_and_bucket_reset(self):
        with open(os.path.join(self.home, "bot.json"), "w", encoding="utf-8") as f:
            json.dump({"agent": "claude"}, f)
        self.enable_verifier()

        # Round 1: sha1 -> worker pushes sha2
        self.write_artifact(verifier_artifact(number=1, sha="sha1"))
        self.assertEqual(self.precheck().returncode, 0)
        self.route_all()
        self.start_one()
        self.assertEqual(self.run_script("state.py", "done", f"{REPO}#1", "--head-sha", "sha2").returncode, 0)

        # Round 2: sha2 -> worker pushes sha3 (hits default 2/2)
        self.set_prs(pr_node(1, sha="sha2"), pr_node(2))
        self.write_artifact(verifier_artifact(number=1, sha="sha2"), sha="sha2")
        self.assertEqual(self.precheck().returncode, 0)
        self.route_all()
        self.start_one()
        self.assertEqual(self.run_script("state.py", "done", f"{REPO}#1", "--head-sha", "sha3").returncode, 0)

        entry = self.state_file("rounds.json")["prs"][f"{REPO}#1"]
        self.assertEqual(entry["rounds"]["verifier"], 2)
        self.assertEqual(entry["rounds"]["total"], 2)
        self.assertEqual(entry["last_worker_head_sha"], "sha3")

        # Third verifier artifact on sha3 hits limit_reached (no worker_model / worker_start_args)
        self.set_prs(pr_node(1, sha="sha3"), pr_node(2))
        self.write_artifact(verifier_artifact(number=1, sha="sha3"), sha="sha3")
        [lr] = self.events()
        self.assertEqual(lr["kind"], "limit_reached")
        self.assertEqual(lr["action"], "notify")
        self.assertNotIn("worker_model", lr)
        self.assertNotIn("worker_start_args", lr)
        self.assertEqual(lr["detail"], {
            "bucket": "verifier",
            "count": 2,
            "limit": 2,
            "head_sha": "sha3",
            "blocked_kinds": ["verifier"],
        })
        self.assertEqual(self.state_file("seen.json")["prs"][f"{REPO}#1"]["verifier"], {"sha": "sha2"})
        self.assert_quiet()

        # Resetting only verifier bucket keeps total and last_worker_head_sha and lets sha3 fire
        res = self.run_script("state.py", "reset-rounds", f"{REPO}#1", "--bucket", "verifier")
        self.assertEqual(res.returncode, 0, res.stderr)
        entry = self.state_file("rounds.json")["prs"][f"{REPO}#1"]
        self.assertEqual(entry["rounds"]["verifier"], 0)
        self.assertEqual(entry["rounds"]["total"], 2)
        self.assertEqual(entry["last_worker_head_sha"], "sha3")

        [ev] = self.events()
        self.assertEqual((ev["kind"], ev["action"], ev["detail"]["sha"]), ("verifier", "triage_fix", "sha3"))

    def test_total_limit_blocks_verifier(self):
        self.enable_verifier(round_limits={"verifier": "5", "total": "1"})
        self.write_artifact(verifier_artifact(number=1, sha="sha1"))
        self.assertEqual(self.precheck().returncode, 0)
        self.route_all()
        self.start_one()
        self.assertEqual(self.run_script("state.py", "done", f"{REPO}#1", "--head-sha", "sha2").returncode, 0)

        self.set_prs(pr_node(1, sha="sha2"), pr_node(2))
        self.write_artifact(verifier_artifact(number=1, sha="sha2"), sha="sha2")
        [lr] = self.events()
        self.assertEqual(lr["kind"], "limit_reached")
        self.assertEqual(lr["detail"]["bucket"], "total")
        self.assertEqual(lr["detail"]["blocked_kinds"], ["verifier"])

    def test_worker_models_by_event_and_actions_verifier(self):
        with open(os.path.join(self.home, "bot.json"), "w", encoding="utf-8") as f:
            json.dump({"agent": "claude"}, f)
        self.enable_verifier(worker_models={
            "default": {"claude": {"model": "claude-sonnet-5-6", "effort": "medium"}},
            "by_event": {"verifier": {"claude": {"model": "claude-opus-4-6", "effort": "high"}}},
        })
        self.write_artifact(verifier_artifact(number=1, sha="sha1"))
        [ev] = self.events()
        self.assertEqual(ev["worker_model"], {
            "agent": "claude", "model": "claude-opus-4-6", "effort": "high", "source": "override"
        })

        # notify: owner only, no worker_model, not blocked by round_limits
        self.enable_verifier(actions={"verifier": "notify"}, round_limits={"total": "1"})
        self.edit_state("rounds.json", lambda d: d["prs"].update({f"{REPO}#1": {
            "rounds": {"conflict": 0, "ci_failed": 0, "comment_machine": 0, "comment_human": 0,
                       "comment_authors": {}, "verifier": 1, "total": 1},
            "last_worker_head_sha": "sha2",
            "limit_notified": {},
        }}))
        self.set_prs(pr_node(1, sha="sha2"), pr_node(2))
        self.write_artifact(verifier_artifact(number=1, sha="sha2"), sha="sha2")
        self.assertEqual(self.precheck().returncode, 0)
        claimed = json.loads(self.run_script("state.py", "claim").stdout)["events"]
        self.assertEqual(len(claimed), 1)
        self.assertEqual(claimed[0]["action"], "notify")
        self.assertNotIn("worker_model", claimed[0])
        route = json.loads(self.run_script("state.py", "route", claimed[0]["key"]).stdout)
        self.assertEqual(route["to"], "owner")
        self.run_script("state.py", "finish")

        # ignore: recorded, wakes nobody
        self.enable_verifier(actions={"verifier": "ignore"})
        self.set_prs(pr_node(1, sha="sha3"), pr_node(2))
        self.write_artifact(verifier_artifact(number=1, sha="sha3"), sha="sha3")
        self.assert_quiet()
        self.assertEqual(self.state_file("seen.json")["prs"][f"{REPO}#1"]["verifier"], {"sha": "sha3"})

        # skill:<name>: worker event
        self.enable_verifier(actions={"verifier": "skill:custom-verify"})
        self.set_prs(pr_node(1, sha="sha4"), pr_node(2))
        self.write_artifact(verifier_artifact(number=1, sha="sha4"), sha="sha4")
        [ev] = self.events()
        self.assertEqual((ev["kind"], ev["action"]), ("verifier", "skill:custom-verify"))

    def test_blocked_and_excluded_prs_handle_verifier_correctly(self):
        self.enable_verifier(exclude={"labels": ["skip-cd"]})
        self.assertEqual(self.run_script("state.py", "hold", REPO, "1", "--for", "1h").returncode, 0)
        self.set_prs(pr_node(1, sha="sha1"), pr_node(2, sha="sha1", labels=["skip-cd"]))
        self.write_artifact(verifier_artifact(number=1, sha="sha1"), number=1, sha="sha1")
        self.write_artifact(verifier_artifact(number=2, sha="sha1"), number=2, sha="sha1")
        self.assert_quiet()
        # Held PR stays unrecorded; excluded PR is recorded
        self.assertNotIn("verifier", self.state_file("seen.json")["prs"][f"{REPO}#1"])
        self.assertEqual(self.state_file("seen.json")["prs"][f"{REPO}#2"]["verifier"], {"sha": "sha1"})

        self.run_script("state.py", "release", REPO, "1")
        [ev] = self.events()
        self.assertEqual((ev["kind"], ev["pr"]["key"]), ("verifier", f"{REPO}#1"))

    def test_done_without_head_sha_and_stale_limit_reached_drop_for_verifier(self):
        self.enable_verifier(round_limits={"verifier": "1", "total": "5"})
        self.write_artifact(verifier_artifact(number=1, sha="sha1"))
        self.assertEqual(self.precheck().returncode, 0)
        self.route_all()
        self.start_one()
        self.assertEqual(self.run_script("state.py", "done", f"{REPO}#1").returncode, 0)
        self.assertIn("pending_round", self.state_file("rounds.json")["prs"][f"{REPO}#1"])

        self.set_prs(pr_node(1, sha="sha2"), pr_node(2))
        self.assert_quiet()
        entry = self.state_file("rounds.json")["prs"][f"{REPO}#1"]
        self.assertEqual(entry["rounds"]["verifier"], 1)
        self.assertEqual(entry["rounds"]["total"], 1)
        self.assertEqual(entry["last_worker_head_sha"], "sha2")

        # Hit limit_reached on sha2, make pending.json stale, reset verifier bucket -> verifier fires
        self.write_artifact(verifier_artifact(number=1, sha="sha2"), sha="sha2")
        self.assertEqual(self.precheck().returncode, 0)
        self.assertEqual([e["kind"] for e in self.state_file("pending.json")["events"]], ["limit_reached"])
        old = time.time() - 20 * 60
        os.utime(os.path.join(self.state, "pending.json"), (old, old))
        self.assertEqual(self.run_script("state.py", "reset-rounds", f"{REPO}#1", "--bucket", "verifier").returncode, 0)
        [ev] = self.events()
        self.assertEqual((ev["kind"], ev["detail"]["sha"]), ("verifier", "sha2"))


def expected_fingerprint(skill, file_path, summary):
    canonical = json.dumps(
        {"file": file_path, "skill": skill, "summary": summary},
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:24]


class VerifierTriageTests(BotHome):
    def setUp(self):
        super().setUp()
        self.artifacts_rel = os.path.join("state", "verifications")
        self.artifacts_dir = os.path.join(self.home, self.artifacts_rel)
        self.triage_path = os.path.join(self.state, "verifier-triage.jsonl")
        self.write_config(dict(base_config(), verifier_artifacts_dir=self.artifacts_rel))

    def artifact_path(self, number=1, repo=REPO, sha="sha1"):
        owner, name = repo.split("/", 1)
        return os.path.join(self.artifacts_dir, f"{owner}__{name}__{number}__{sha}.json")

    def write_artifact(self, payload, number=1, repo=REPO, sha="sha1"):
        os.makedirs(self.artifacts_dir, exist_ok=True)
        path = self.artifact_path(number=number, repo=repo, sha=sha)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(payload, f)
        return path

    def record(self, *args):
        return self.run_script("state.py", "record-triage", *args)

    def write_needs_human(self, fingerprint, reason, sha="sha1"):
        """A needs_human record with no question, as record-triage wrote them before record-round."""
        with open(self.triage_path, "a", encoding="utf-8") as f:
            f.write(json.dumps({
                "schema_version": 1, "recorded_at": "2026-12-14T01:00:00+00:00", "repo": REPO, "pr_number": 1,
                "target_sha": sha, "artifact": f"example-org__example-app__1__{sha}.json", "fingerprint": fingerprint,
                "severity": None, "disposition": "needs_human", "actor": "worker", "reason": reason,
                "commit_sha": None,
            }) + "\n")

    def test_record_triage_rejects_invalid_inputs_and_worker_suppressions(self):
        fp = expected_fingerprint("interrogate", "src/app.py", "missing null check")
        base = [
            "--repo", REPO,
            "--pr", "1",
            "--target-sha", "sha1",
            "--artifact", "example-org__example-app__1__sha1.json",
            "--fingerprint", fp,
        ]
        bad_cases = [
            base + ["--disposition", "needs_human", "--actor", "worker", "--reason", "ask"],
            base + ["--disposition", "wontfix", "--actor", "worker", "--reason", "skip"],
            base + ["--disposition", "false_positive", "--actor", "worker", "--reason", "fp"],
            base + ["--disposition", "fixed", "--actor", "worker", "--reason", "done"],
            [
                "--repo", REPO, "--pr", "1", "--target-sha", "sha1",
                "--artifact", "dir/example.json", "--fingerprint", fp,
                "--disposition", "wontfix", "--actor", "owner", "--reason", "ask",
            ],
            [
                "--repo", REPO, "--pr", "1", "--target-sha", "sha1",
                "--artifact", r"dir\example.json", "--fingerprint", fp,
                "--disposition", "wontfix", "--actor", "owner", "--reason", "ask",
            ],
            base + ["--disposition", "wontfix", "--actor", "owner", "--reason", "   "],
            base + ["--disposition", "wontfix", "--actor", "owner", "--reason", "line1\nline2"],
            [
                "--repo", REPO, "--pr", "0", "--target-sha", "sha1",
                "--artifact", "a.json", "--fingerprint", fp,
                "--disposition", "wontfix", "--actor", "owner", "--reason", "bad pr",
            ],
            [
                "--repo", REPO, "--pr", "-1", "--target-sha", "sha1",
                "--artifact", "a.json", "--fingerprint", fp,
                "--disposition", "wontfix", "--actor", "owner", "--reason", "bad pr",
            ],
            [
                "--repo", REPO, "--pr", "abc", "--target-sha", "sha1",
                "--artifact", "a.json", "--fingerprint", fp,
                "--disposition", "wontfix", "--actor", "owner", "--reason", "bad pr",
            ],
            [
                "--repo", REPO, "--pr", "true", "--target-sha", "sha1",
                "--artifact", "a.json", "--fingerprint", fp,
                "--disposition", "wontfix", "--actor", "owner", "--reason", "bad pr",
            ],
            base + ["--file", "src/app.py", "--summary", "x", "--disposition", "wontfix", "--actor", "owner", "--reason", "mix"],
            base + ["--skill", "interrogate", "--disposition", "wontfix", "--actor", "owner", "--reason", "mix"],
            [
                "--repo", REPO, "--pr", "1", "--target-sha", "sha1",
                "--artifact", "a.json", "--disposition", "wontfix", "--actor", "owner", "--reason", "no selector",
            ],
        ]
        for args in bad_cases:
            with self.subTest(args):
                r = self.record(*args)
                self.assertEqual(r.returncode, 2, (args, r.stdout, r.stderr))
        self.assertIn("use record-round", self.record(*bad_cases[0]).stderr)
        self.assertFalse(os.path.exists(self.triage_path))

    def test_record_and_list_triage_and_show(self):
        shown_empty = json.loads(self.run_script("state.py", "show").stdout)
        self.assertIsNone(shown_empty["verifier_triage"])

        fp_with_skill = expected_fingerprint("interrogate", "src/app.py", "missing null check")
        fp_no_skill = expected_fingerprint("", "src/other.py", "unhandled error")

        r1 = self.record(
            "--repo", REPO, "--pr", "1", "--target-sha", "sha1",
            "--artifact", "example-org__example-app__1__sha1.json",
            "--skill", "Interrogate", "--file", "./src\\\\app.py", "--summary", "  Missing   Null Check ",
            "--disposition", "wontfix", "--actor", "owner", "--reason", "Deferred",
        )
        self.assertEqual(r1.returncode, 0, r1.stderr)
        e1 = json.loads(r1.stdout)
        self.assertEqual(e1["fingerprint"], fp_with_skill)

        r2 = self.record(
            "--repo", REPO, "--pr", "2", "--target-sha", "sha1",
            "--artifact", "example-org__example-app__2__sha1.json",
            "--file", "src/other.py", "--summary", "Unhandled error",
            "--disposition", "fixed", "--actor", "worker", "--commit-sha", "sha2",
            "--reason", "Added guard",
        )
        self.assertEqual(r2.returncode, 0, r2.stderr)
        e2 = json.loads(r2.stdout)
        self.assertEqual(e2["fingerprint"], fp_no_skill)
        self.assertEqual(e2["commit_sha"], "sha2")

        r3 = self.record(
            "--repo", OTHER_REPO, "--pr", "1", "--target-sha", "sha9",
            "--artifact", "example-org__example-lib__1__sha9.json",
            "--fingerprint", fp_with_skill,
            "--disposition", "false_positive", "--actor", "owner", "--reason", "Not reachable",
        )
        self.assertEqual(r3.returncode, 0, r3.stderr)

        r4 = self.record(
            "--repo", REPO, "--pr", "1", "--target-sha", "sha1",
            "--artifact", "example-org__example-app__1__sha1.json",
            "--fingerprint", fp_no_skill,
            "--disposition", "false_positive", "--actor", "owner", "--reason", "Design choice",
        )
        self.assertEqual(r4.returncode, 0, r4.stderr)

        with open(self.triage_path, encoding="utf-8") as f:
            raw_lines = [line for line in f.read().splitlines() if line]
        self.assertEqual(len(raw_lines), 4)

        all_entries = json.loads(self.run_script("state.py", "list-triage").stdout)
        self.assertEqual(len(all_entries), 4)

        repo_entries = json.loads(self.run_script("state.py", "list-triage", "--repo", REPO).stdout)
        self.assertEqual(len(repo_entries), 3)

        pr_entries = json.loads(self.run_script("state.py", "list-triage", "--repo", REPO, "--pr", "1").stdout)
        self.assertEqual([e["disposition"] for e in pr_entries], ["wontfix", "false_positive"])

        self.assertEqual(self.run_script("state.py", "list-triage", "--pr", "0").returncode, 2)
        self.assertEqual(self.run_script("state.py", "list-triage", "--unknown").returncode, 2)

        shown = json.loads(self.run_script("state.py", "show").stdout)
        self.assertEqual(len(shown["verifier_triage"]), 4)

    def test_a_long_reason_goes_in_the_detail(self):
        self.write_config(dict(base_config(), verifier_artifacts_dir=self.artifacts_rel, publish_pr_artifact="true"))
        args = ["--repo", REPO, "--pr", "1", "--target-sha", "aaaaaa1", "--artifact", "a.json", "--file", "src/a.py",
                "--summary", "s", "--disposition", "wontfix", "--actor", "owner"]
        r = self.record(*args, "--reason", "あ" * 111)
        self.assertEqual((r.returncode, r.stderr.strip()),
                         (2, "--reason: at most 110 characters, got 111; put the rest in --detail"))
        self.assertEqual(self.record(*args, "--reason", "a", "--detail", " ").returncode, 2)
        self.assertFalse(os.path.exists(self.triage_path))

        r = self.record(*args, "--reason", "あ" * 110, "--detail", "長い説明\n</details>")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout)["detail"], "長い説明\n</details>")
        body = json.loads(self.read_call_entries()[-1]["stdin"])["body"]
        self.assertNotIn("長い説明", body.split("<details>")[0])
        self.assertIn("\n\n  > 長い説明\n  > <\u200b/details>\n", body)
        self.assertNotIn("detail", json.loads(self.record(*args, "--reason", "a").stdout))

    def test_a_long_reason_in_the_log_is_read(self):
        self.write_needs_human("1" * 24, "あ" * 400)
        [entry] = json.loads(self.run_script("state.py", "list-triage").stdout)
        self.assertEqual(entry["reason"], "あ" * 400)

    def test_finding_fingerprint_invariants_and_sensitivities(self):
        sys.path.insert(0, SCRIPTS)
        import crazy_diamond

        a = crazy_diamond.finding_fingerprint({
            "id": "F1",
            "skill": "  Interrogate ",
            "file": "./src\\sub//app.py",
            "line": 10,
            "target_sha": "sha1",
            "summary": "  Missing   Null Check\t",
            "failure_path": "a -> b",
        })
        b = crazy_diamond.finding_fingerprint({
            "id": "F999",
            "source": "interrogate",
            "path": "src/sub/app.py",
            "line": 999,
            "target_sha": "sha2",
            "title": "missing null check",
            "failure_path": "different -> path",
        })
        self.assertEqual(a, b)
        self.assertEqual(a, expected_fingerprint("interrogate", "src/sub/app.py", "missing null check"))

        diff_skill = crazy_diamond.finding_fingerprint({
            "skill": "thermos", "file": "src/sub/app.py", "summary": "missing null check"
        })
        diff_file = crazy_diamond.finding_fingerprint({
            "skill": "interrogate", "file": "src/sub/other.py", "summary": "missing null check"
        })
        diff_case_file = crazy_diamond.finding_fingerprint({
            "skill": "interrogate", "file": "src/sub/App.py", "summary": "missing null check"
        })
        diff_summary = crazy_diamond.finding_fingerprint({
            "skill": "interrogate", "file": "src/sub/app.py", "summary": "different summary"
        })
        for other in (diff_skill, diff_file, diff_case_file, diff_summary):
            self.assertNotEqual(a, other)

    def test_owner_suppression_across_sha_and_line_and_non_suppressing_entries(self):
        finding_a = {
            "id": "f1",
            "skill": "interrogate",
            "severity": "blocking",
            "file": "src/app.py",
            "line": 10,
            "summary": "Missing null check",
            "failure_path": "a -> b",
        }
        finding_b = {
            "id": "f2",
            "skill": "thermos",
            "severity": "blocking",
            "file": "src/auth.py",
            "line": 20,
            "summary": "Unchecked token",
            "failure_path": "c -> d",
        }
        fp_a = expected_fingerprint("interrogate", "src/app.py", "missing null check")
        fp_b = expected_fingerprint("thermos", "src/auth.py", "unchecked token")

        artifact_path = self.write_artifact(
            verifier_artifact(number=1, sha="sha2", findings=[
                dict(finding_a, line=99),
                dict(finding_b, line=88),
            ]),
            number=1,
            sha="sha2",
        )
        with open(artifact_path, "rb") as f:
            original_bytes = f.read()

        # Non-suppressing records: fixed, needs_human, different repo, different PR, and forged worker wontfix/false_positive
        self.assertEqual(self.record(
            "--repo", REPO, "--pr", "1", "--target-sha", "sha1",
            "--artifact", "example-org__example-app__1__sha1.json",
            "--fingerprint", fp_a,
            "--disposition", "fixed", "--actor", "worker", "--commit-sha", "sha1b", "--reason", "fixed earlier",
        ).returncode, 0)
        self.write_needs_human(fp_b, "check this")
        self.assertEqual(self.record(
            "--repo", OTHER_REPO, "--pr", "1", "--target-sha", "sha1",
            "--artifact", "example-org__example-lib__1__sha1.json",
            "--fingerprint", fp_a,
            "--disposition", "wontfix", "--actor", "owner", "--reason", "other repo",
        ).returncode, 0)
        self.assertEqual(self.record(
            "--repo", REPO, "--pr", "2", "--target-sha", "sha1",
            "--artifact", "example-org__example-app__2__sha1.json",
            "--fingerprint", fp_b,
            "--disposition", "false_positive", "--actor", "owner", "--reason", "other pr",
        ).returncode, 0)
        forged_lines = [
            json.dumps({
                "schema_version": 1, "recorded_at": "2026-12-14T01:00:00+00:00",
                "repo": REPO, "pr_number": 1, "target_sha": "sha1",
                "artifact": "a.json", "fingerprint": fp_a,
                "disposition": "wontfix", "actor": "worker", "reason": "forged", "commit_sha": None,
            }),
            json.dumps({
                "schema_version": 1, "recorded_at": "2026-12-14T01:00:00+00:00",
                "repo": REPO, "pr_number": 1, "target_sha": "sha1",
                "artifact": "a.json", "fingerprint": fp_b,
                "disposition": "false_positive", "actor": "worker", "reason": "forged", "commit_sha": None,
            }),
        ]
        with open(self.triage_path, "a", encoding="utf-8") as f:
            for line in forged_lines:
                f.write(line + "\n")

        self.set_prs(pr_node(1, sha="sha2"), pr_node(2))
        r = self.precheck()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("skipping invalid verifier triage entry", r.stderr)
        claimed = json.loads(self.run_script("state.py", "claim").stdout)["events"]
        self.run_script("state.py", "finish")
        self.assertEqual(len(claimed), 1)
        self.assertEqual([b["fingerprint"] for b in claimed[0]["detail"]["blocking"]], [fp_a, fp_b])

        # Reset seen verifier state and suppress 1 finding as owner wontfix across sha1 -> sha2 and line 10 -> 99
        self.edit_state("seen.json", lambda d: d["prs"][f"{REPO}#1"].pop("verifier", None))
        with open(self.triage_path, "ab") as f:
            f.write(b"{corrupt json\n")
            f.write(b"\xff\xfe\n")
        self.assertEqual(self.record(
            "--repo", REPO, "--pr", "1", "--target-sha", "sha1",
            "--artifact", "example-org__example-app__1__sha1.json",
            "--fingerprint", fp_a,
            "--disposition", "wontfix", "--actor", "owner", "--reason", "accepted risk",
        ).returncode, 0)

        r = self.precheck()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("skipping invalid verifier triage entry", r.stderr)
        claimed = json.loads(self.run_script("state.py", "claim").stdout)["events"]
        self.run_script("state.py", "finish")
        self.assertEqual(len(claimed), 1)
        self.assertEqual(claimed[0]["detail"]["blocking"], [{
            "fingerprint": fp_b,
            "file": "src/auth.py",
            "line": 88,
            "summary": "Unchecked token",
            "failure_path": "c -> d",
        }])

        # Reset seen verifier state and suppress the second finding as owner false_positive -> no event, no seen, no rounds
        self.edit_state("seen.json", lambda d: d["prs"][f"{REPO}#1"].pop("verifier", None))
        rounds_before = self.state_file("rounds.json")
        self.assertEqual(self.record(
            "--repo", REPO, "--pr", "1", "--target-sha", "sha1",
            "--artifact", "example-org__example-app__1__sha1.json",
            "--fingerprint", fp_b,
            "--disposition", "false_positive", "--actor", "owner", "--reason", "unreachable",
        ).returncode, 0)

        r = self.assert_quiet()
        self.assertIn("skipping invalid verifier triage entry", r.stderr)
        self.assertNotIn("verifier", self.state_file("seen.json")["prs"][f"{REPO}#1"])
        self.assertEqual(self.state_file("rounds.json"), rounds_before)

        # Artifact file contents remain byte-for-byte unchanged
        with open(artifact_path, "rb") as f:
            self.assertEqual(f.read(), original_bytes)

    def read_call_entries(self):
        if not os.path.exists(self.log):
            return []
        with open(self.log, encoding="utf-8") as f:
            return [json.loads(line) for line in f]

    def test_publish_pr_artifact_config_validation(self):
        sys.path.insert(0, SCRIPTS)
        import crazy_diamond

        self.assertFalse(crazy_diamond.parse_config({"repositories": [REPO]}, self.home).publish_pr_artifact)
        self.assertTrue(crazy_diamond.parse_config({"repositories": [REPO], "publish_pr_artifact": True}, self.home).publish_pr_artifact)
        self.assertTrue(crazy_diamond.parse_config({"repositories": [REPO], "publish_pr_artifact": "true"}, self.home).publish_pr_artifact)
        self.assertFalse(crazy_diamond.parse_config({"repositories": [REPO], "publish_pr_artifact": "false"}, self.home).publish_pr_artifact)
        for bad in ("yes", "", None, 1, 0, []):
            with self.subTest(publish_pr_artifact=bad):
                with self.assertRaises(crazy_diamond.ConfigError):
                    crazy_diamond.parse_config({"repositories": [REPO], "publish_pr_artifact": bad}, self.home)

    def test_the_earlier_records_are_newest_first_whatever_the_order_of_the_log(self):
        self.write_config(dict(base_config(), verifier_artifacts_dir=self.artifacts_rel, publish_pr_artifact="true"))
        self.write_artifact(verifier_artifact(sha="aaaaaa1", findings=[
            {"file": "src/a|b.py", "line": 42, "summary": "Bad | check\nline"},
            {"file": "src/c.py", "line": None, "summary": "Fallback summary"},
        ]), sha="aaaaaa1")
        bad, fallback = (expected_fingerprint("", "src/a|b.py", "bad | check line"),
                         expected_fingerprint("", "src/c.py", "fallback summary"))
        with open(self.triage_path, "w", encoding="utf-8") as f:
            for at, repo, sha, fp, reason in (
                ("2026-12-21T02:00:00+00:00", REPO, "aaaaaa1", bad, "newer | pipe"),
                ("2026-12-21T03:00:00+00:00", OTHER_REPO, "aaaaaa9", "1" * 24, "other repo"),
                ("2026-12-21T10:00:00+09:00", REPO, "aaaaaa0", fallback, "older"),
                ("2026-12-21T01:30:00+00:00", REPO, "aaaaaa0", fallback, "same"),
                ("2026-12-21T01:40:00+00:00", REPO, "aaaaaa0", fallback, "same"),
            ):
                f.write(json.dumps({
                    "schema_version": 1, "recorded_at": at, "repo": repo, "pr_number": 1, "target_sha": sha,
                    "artifact": "a.json", "fingerprint": fp, "severity": "blocking", "disposition": "wontfix",
                    "actor": "owner", "reason": reason, "commit_sha": None,
                }) + "\n")
        self.assertEqual(self.record(
            "--repo", REPO, "--pr", "1", "--target-sha", "aaaaaa1", "--artifact", "a.json", "--fingerprint", bad,
            "--disposition", "fixed", "--actor", "worker", "--reason", "newest", "--commit-sha", "aaaaaa2",
        ).returncode, 0)
        body = json.loads(self.read_call_entries()[-1]["stdin"])["body"]
        self.assertNotIn("other repo", body)
        self.assertIn("\n## 指摘1. Bad | check line\n\n- **対応**: **直した**（AI の判断、`aaaaaa2`）。newest\n", body)
        self.assertIn("\n## 指摘2. Fallback summary\n\n- **対応**: **見送り**（オーナーの判断）。same\n", body)
        self.assertIn("\n- 指摘1: `src/a|b.py:42`\n- 指摘2: `src/c.py`\n", body)
        # A record that says the same as the latest of its finding is not repeated.
        self.assertEqual(body.split("<summary>前の記録</summary>")[1].split("</details>")[0].strip().splitlines(), [
            "- 2026-12-21 02:00 UTC、指摘1: 見送り（オーナーの判断）。newer | pipe",
            "- 2026-12-21T10:00:00+09:00、指摘2: 見送り（オーナーの判断）。older",
        ])

    def test_record_triage_publish_pr_artifact_disabled_never_calls_gh(self):
        calls_before = len(self.read_call_entries())
        r = self.record(
            "--repo", REPO, "--pr", "1", "--target-sha", "sha1",
            "--artifact", "example-org__example-app__1__sha1.json",
            "--file", "src/app.py", "--summary", "check",
            "--disposition", "wontfix", "--actor", "owner", "--reason", "ask",
        )
        self.assertEqual(r.returncode, 0, r.stderr)
        out = json.loads(r.stdout)
        self.assertNotIn("pr_artifact_published", out)
        self.assertEqual(len(self.read_call_entries()), calls_before)

    def test_record_triage_warns_on_invalid_config(self):
        calls_before = len(self.read_call_entries())
        self.write_config(dict(base_config(), verifier_artifacts_dir=self.artifacts_rel, publish_pr_artifact="yes"))
        r = self.record(
            "--repo", REPO, "--pr", "1", "--target-sha", "sha1",
            "--artifact", "a.json", "--file", "src/app.py", "--summary", "check",
            "--disposition", "wontfix", "--actor", "owner", "--reason", "ask",
        )
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("warning: disabling PR artifact publish due to config error:", r.stderr)
        self.assertNotIn("pr_artifact_published", json.loads(r.stdout))
        self.assertEqual(len(self.read_call_entries()), calls_before)

    def test_record_triage_publish_pr_artifact_commit_oid(self):
        self.write_config(dict(base_config(), verifier_artifacts_dir=self.artifacts_rel, publish_pr_artifact="true"))
        sha40_target = "a" * 40
        sha40_commit = "B" * 40

        # 1. Non-40-char target_sha without commit_sha -> commit_oid omitted
        calls_before = len(self.read_call_entries())
        r1 = self.record(
            "--repo", REPO, "--pr", "1", "--target-sha", "short1",
            "--artifact", "a1.json", "--file", "src/a.py", "--summary", "s1",
            "--disposition", "wontfix", "--actor", "owner", "--reason", "Reason | with pipe",
        )
        self.assertEqual(r1.returncode, 0, r1.stderr)
        out1 = json.loads(r1.stdout)
        self.assertTrue(out1["pr_artifact_published"])
        call1 = self.read_call_entries()[calls_before]
        self.assertEqual(
            call1["full_argv"],
            ["api", "--method", "PUT", f"/repos/{REPO}/pulls/1/artifacts/verification-triage", "--input", "-"],
        )
        payload1 = json.loads(call1["stdin"])
        self.assertEqual(payload1["type"], "generic")
        self.assertNotIn("commit_oid", payload1)
        self.assertIn("）。Reason | with pipe\n", payload1["body"])

        # 2. 40-char target_sha without commit_sha -> commit_oid = target_sha
        r2 = self.record(
            "--repo", REPO, "--pr", "1", "--target-sha", sha40_target,
            "--artifact", "a2.json", "--file", "src/b.py", "--summary", "s2",
            "--disposition", "wontfix", "--actor", "owner", "--reason", "Skip",
        )
        self.assertEqual(r2.returncode, 0, r2.stderr)
        payload2 = json.loads(self.read_call_entries()[calls_before + 1]["stdin"])
        self.assertEqual(payload2["commit_oid"], sha40_target)

        # 3. 40-char commit_sha overrides target_sha; unrelated PR entry is excluded
        self.assertEqual(self.record(
            "--repo", OTHER_REPO, "--pr", "1", "--target-sha", sha40_target,
            "--artifact", "other.json", "--file", "src/other.py", "--summary", "other",
            "--disposition", "wontfix", "--actor", "owner", "--reason", "Other repo row",
        ).returncode, 0)
        r3 = self.record(
            "--repo", REPO, "--pr", "1", "--target-sha", sha40_target,
            "--artifact", "a3.json", "--file", "src/c.py", "--summary", "s3",
            "--disposition", "fixed", "--actor", "worker", "--commit-sha", sha40_commit,
            "--reason", "Fixed it",
        )
        self.assertEqual(r3.returncode, 0, r3.stderr)
        payload3 = json.loads(self.read_call_entries()[calls_before + 3]["stdin"])
        self.assertEqual(payload3["commit_oid"], sha40_commit.lower())
        body3 = payload3["body"]
        self.assertIn("指摘 3 件のうち、直した 1 件、見送り 2 件", body3)
        self.assertIn("Fixed it", body3)
        self.assertIn("Skip", body3)
        self.assertIn("Reason | with pipe", body3)
        self.assertNotIn("Other repo row", body3)

    def test_record_triage_publish_pr_artifact_failure_keeps_jsonl(self):
        self.write_config(dict(base_config(), verifier_artifacts_dir=self.artifacts_rel, publish_pr_artifact="true"))
        self.write_fixture(dict(self.fx, fail={"exit": 1, "stderr": "HTTP 503"}))
        r = self.record(
            "--repo", REPO, "--pr", "1", "--target-sha", "sha1",
            "--artifact", "a1.json", "--file", "src/a.py", "--summary", "s1",
            "--disposition", "wontfix", "--actor", "owner", "--reason", "Keep local",
        )
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("warning: failed to publish PR artifact:", r.stderr)
        self.assertIn("HTTP 503", r.stderr)
        out = json.loads(r.stdout)
        self.assertFalse(out["pr_artifact_published"])
        self.assertIn("HTTP 503", out["pr_artifact_error"])

        entries = json.loads(self.run_script("state.py", "list-triage", "--repo", REPO, "--pr", "1").stdout)
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["reason"], "Keep local")

    def test_record_triage_publish_resolves_finding_labels_from_verifier_artifacts(self):
        self.write_config(dict(base_config(), verifier_artifacts_dir=self.artifacts_rel, publish_pr_artifact="true"))
        f1 = {
            "id": "F1",
            "skill": "interrogate",
            "severity": "blocking",
            "file": "src/app.py",
            "line": 42,
            "summary": "Missing | guard",
            "failure_path": "POST /x crashes",
        }
        f1_sha2 = {
            "id": "F1",
            "skill": "interrogate",
            "severity": "blocking",
            "file": "src/app.py",
            "line": 99,
            "summary": "Missing | guard",
            "failure_path": "POST /x crashes",
        }
        f2 = {
            "id": "F2",
            "skill": "thermos",
            "severity": "suggestion",
            "file": "src/lib.py",
            "line": None,
            "summary": "No line finding",
            "failure_path": "",
        }
        self.write_artifact(
            {
                "schema_version": 1,
                "repo": REPO,
                "pr_number": 1,
                "target_sha": "aaaaaa1",
                "created_at": "2026-12-20T10:00:00Z",
                "verdict": "fail",
                "findings": [f1],
            },
            number=1,
            sha="aaaaaa1",
        )
        self.write_artifact(
            {
                "schema_version": 1,
                "repo": REPO,
                "pr_number": 1,
                "target_sha": "aaaaaa2",
                "created_at": "2026-12-21T10:00:00Z",
                "verdict": "fail",
                "findings": [f1_sha2, f2],
            },
            number=1,
            sha="aaaaaa2",
        )

        # 1. Exact (aaaaaa1, fp1) resolves line 42 rather than aaaaaa2's line 99
        r1 = self.record(
            "--repo", REPO, "--pr", "1", "--target-sha", "aaaaaa1",
            "--artifact", "example-org__example-app__1__sha1.json",
            "--skill", "interrogate", "--file", "src/app.py", "--summary", "Missing | guard",
            "--disposition", "fixed", "--actor", "worker", "--commit-sha", "aaaaaa2",
            "--reason", "Fixed aaaaaa1",
        )
        self.assertEqual(r1.returncode, 0, r1.stderr)

        # 2. Non-blocking finding without line resolves to its file alone
        r2 = self.record(
            "--repo", REPO, "--pr", "1", "--target-sha", "aaaaaa2",
            "--artifact", "example-org__example-app__1__sha2.json",
            "--skill", "thermos", "--file", "src/lib.py", "--summary", "No line finding",
            "--disposition", "wontfix", "--actor", "owner", "--reason", "Check nit",
        )
        self.assertEqual(r2.returncode, 0, r2.stderr)

        # 3. Unknown SHA falls back to newest artifact label for matching fingerprint (line 99)
        r3 = self.record(
            "--repo", REPO, "--pr", "1", "--target-sha", "aaaaaa3",
            "--artifact", "example-org__example-app__1__sha3.json",
            "--skill", "interrogate", "--file", "src/app.py", "--summary", "Missing | guard",
            "--disposition", "wontfix", "--actor", "owner", "--reason", "Still seen",
        )
        self.assertEqual(r3.returncode, 0, r3.stderr)

        # 4. Unknown fingerprint falls back to `fingerprint`
        unknown_fp = expected_fingerprint("interrogate", "src/gone.py", "deleted artifact")
        r4 = self.record(
            "--repo", REPO, "--pr", "1", "--target-sha", "aaaaaa4",
            "--artifact", "example-org__example-app__1__sha4.json",
            "--fingerprint", unknown_fp,
            "--disposition", "wontfix", "--actor", "owner", "--reason", "No source artifact",
        )
        self.assertEqual(r4.returncode, 0, r4.stderr)

        body = json.loads(self.read_call_entries()[-1]["stdin"])["body"]
        self.assertLess(body.index("## 指摘1. Missing | guard"), body.index("## 指摘2. No line finding"))
        self.assertLess(body.index("## 指摘2. "), body.index(f"\n## `{unknown_fp}`\n\n- **対応**: **見送り**（オーナーの判断）。No source"))
        self.assertIn("見送り 3 件（指摘1、指摘2、`" + unknown_fp + "`）", body)
        # The latest record of 指摘1 is about a commit without an artifact, so the newest artifact gives its place.
        self.assertIn("\n- 指摘1: `src/app.py:99`\n- 指摘2: `src/lib.py`\n", body)
        self.assertIn("、指摘1: 直した（AI の判断、`aaaaaa2`）。Fixed aaaaaa1\n", body)

        # A record about a commit with an artifact takes the place from that one.
        self.assertEqual(self.record(
            "--repo", REPO, "--pr", "1", "--target-sha", "aaaaaa1", "--artifact", "a.json",
            "--skill", "interrogate", "--file", "src/app.py", "--summary", "Missing | guard",
            "--disposition", "wontfix", "--actor", "owner", "--reason", "Not now",
        ).returncode, 0)
        self.assertIn("\n- 指摘1: `src/app.py:42`\n", json.loads(self.read_call_entries()[-1]["stdin"])["body"])

    def test_record_triage_finding_labels_ignores_bad_artifacts_and_falls_back(self):
        self.write_config(dict(base_config(), verifier_artifacts_dir=self.artifacts_rel, publish_pr_artifact="true"))
        os.makedirs(self.artifacts_dir, exist_ok=True)
        fp = expected_fingerprint("interrogate", "src/secret.py", "must not leak")

        # Corrupt JSON
        with open(os.path.join(self.artifacts_dir, "corrupt.json"), "w", encoding="utf-8") as f:
            f.write("{broken")
        # Wrong schema_version
        self.write_artifact(
            {
                "schema_version": 2,
                "repo": REPO,
                "pr_number": 1,
                "target_sha": "aaaaaa1",
                "created_at": "2026-12-20T10:00:00Z",
                "findings": [{"skill": "interrogate", "file": "src/secret.py", "line": 1, "summary": "must not leak"}],
            },
            number=1,
            sha="aaaaaa1",
        )
        # Other repo and other PR
        self.write_artifact(
            {
                "schema_version": 1,
                "repo": OTHER_REPO,
                "pr_number": 1,
                "target_sha": "aaaaaa1",
                "created_at": "2026-12-20T10:00:00Z",
                "findings": [{"skill": "interrogate", "file": "src/secret.py", "line": 2, "summary": "must not leak"}],
            },
            number=1,
            repo=OTHER_REPO,
            sha="aaaaaa1",
        )
        self.write_artifact(
            {
                "schema_version": 1,
                "repo": REPO,
                "pr_number": 99,
                "target_sha": "aaaaaa1",
                "created_at": "2026-12-20T10:00:00Z",
                "findings": [{"skill": "interrogate", "file": "src/secret.py", "line": 3, "summary": "must not leak"}],
            },
            number=99,
            sha="aaaaaa1",
        )
        # Symlink escaping artifacts_dir
        outside = os.path.join(self.home, "outside.json")
        with open(outside, "w", encoding="utf-8") as f:
            json.dump(
                {
                    "schema_version": 1,
                    "repo": REPO,
                    "pr_number": 1,
                    "target_sha": "aaaaaa1",
                    "created_at": "2026-12-20T10:00:00Z",
                    "findings": [{"skill": "interrogate", "file": "src/secret.py", "line": 4, "summary": "must not leak"}],
                },
                f,
            )
        os.symlink(outside, os.path.join(self.artifacts_dir, "escape.json"))

        r1 = self.record(
            "--repo", REPO, "--pr", "1", "--target-sha", "aaaaaa1",
            "--artifact", "a1.json", "--fingerprint", fp,
            "--disposition", "wontfix", "--actor", "owner", "--reason", "Fallback check",
        )
        self.assertEqual(r1.returncode, 0, r1.stderr)
        self.assertTrue(json.loads(r1.stdout)["pr_artifact_published"])
        body1 = json.loads(self.read_call_entries()[-1]["stdin"])["body"]
        self.assertIn(f"\n## `{fp}`\n\n- **対応**: **見送り**（オーナーの判断）。Fallback check\n", body1)
        self.assertNotIn("must not leak", body1)

        # Unset verifier_artifacts_dir also falls back cleanly
        self.write_config(dict(base_config(), publish_pr_artifact="true"))
        r2 = self.record(
            "--repo", REPO, "--pr", "2", "--target-sha", "aaaaaa1",
            "--artifact", "a2.json", "--fingerprint", fp,
            "--disposition", "wontfix", "--actor", "owner", "--reason", "No dir",
        )
        self.assertEqual(r2.returncode, 0, r2.stderr)
        self.assertTrue(json.loads(r2.stdout)["pr_artifact_published"])
        body2 = json.loads(self.read_call_entries()[-1]["stdin"])["body"]
        self.assertIn(f"\n## `{fp}`\n\n- **対応**: **見送り**（オーナーの判断）。No dir\n", body2)
        self.assertNotIn("番号は", body2)


class SuggestionTests(BotHome):
    """The suggestion findings of a verifier artifact: who gets them, who may decline them, and when they stop."""

    ARTIFACTS = os.path.join("state", "verifications")

    def setUp(self):
        super().setUp()
        self.configure()

    def configure(self, **extra):
        self.write_config(dict(base_config(), verifier_artifacts_dir=self.ARTIFACTS, **extra))

    def verify(self, sha, *findings, **pr):
        """PR 1 is at sha, and its verifier artifact for sha holds findings of finding()."""
        os.makedirs(os.path.join(self.home, self.ARTIFACTS), exist_ok=True)
        verdict = "fail" if any(f["severity"] == "blocking" for f in findings) else "pass"
        with open(os.path.join(self.home, self.ARTIFACTS, f"example-org__example-app__1__{sha}.json"), "w") as f:
            json.dump(verifier_artifact(sha=sha, verdict=verdict, findings=list(findings)), f)
        self.set_prs(pr_node(1, sha=sha, **pr), pr_node(2))

    def finding(self, summary, severity="suggestion", line=1):
        return {"id": "F", "skill": "thermos", "severity": severity, "file": "src/app.py", "line": line,
                "summary": summary, "failure_path": "a -> b" if severity == "blocking" else ""}

    def fingerprint(self, summary):
        return expected_fingerprint("thermos", "src/app.py", summary)

    def record(self, disposition, summary, sha="sha1", actor="worker"):
        more = ["--commit-sha", "pushed"] if disposition == "fixed" else []
        if (disposition, actor) == ("wontfix", "worker"):
            more = ["--grounds-file", self.write_json("grounds.json", NOT_WRONG)]
        return self.run_script("state.py", "record-triage", "--repo", REPO, "--pr", "1", "--target-sha", sha,
                               "--artifact", "a.json", "--fingerprint", self.fingerprint(summary),
                               "--disposition", disposition, "--actor", actor, "--reason", "why", *more)

    def recorded(self, disposition, summary, **kw):
        r = self.record(disposition, summary, **kw)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def triage_log(self):
        entries = json.loads(self.run_script("state.py", "list-triage", "--repo", REPO, "--pr", "1").stdout)
        return [(e["fingerprint"], e["disposition"], e["actor"], e["severity"]) for e in entries]

    def not_triaged(self, *summaries):
        return [(self.fingerprint(s), "not_triaged", "precheck", "suggestion") for s in summaries]

    def found(self, ev):
        """(blocking summaries, suggestion summaries) of a verifier event."""
        self.assertEqual(ev["kind"], "verifier")
        return tuple([f["summary"] for f in ev["detail"][key]] for key in ("blocking", "suggestions"))

    def worker_pushes(self, sha):
        """The precheck wakes the agent, and the one worker it starts pushes sha."""
        r = self.precheck()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.route_all()
        [rec] = self.start_all()
        self.assertEqual(self.run_script("state.py", "done", rec["key"], "--head-sha", sha).returncode, 0)

    def reports(self):
        return [json.loads(c["stdin"]) for c in self.calls() if "stdin" in c]

    def test_a_suggestion_of_a_passing_artifact_wakes_a_worker_once(self):
        self.verify("sha1")
        self.assert_quiet()

        self.verify("sha1", self.finding("rename it", line=7))
        [ev] = self.events()
        self.assertEqual((ev["kind"], ev["action"], ev["pr"]["key"]), ("verifier", "triage_fix", f"{REPO}#1"))
        self.assertEqual(ev["detail"], {
            "sha": "sha1",
            "artifact": os.path.join(self.ARTIFACTS, "example-org__example-app__1__sha1.json"),
            "verdict": "pass",
            "blocking": [],
            "suggestions": [{"fingerprint": self.fingerprint("rename it"), "file": "src/app.py", "line": 7,
                             "summary": "rename it", "failure_path": ""}],
        })
        self.assert_quiet()

    def test_blocking_and_suggestions_of_one_artifact_go_to_one_worker(self):
        self.verify("sha1", self.finding("rename it"), self.finding("crash", "blocking"),
                    self.finding("both"), self.finding("both", "blocking"))
        self.assertEqual(self.precheck().returncode, 0)
        self.assertEqual([r["to"] for r in self.route_all()], ["queue"])
        [rec] = self.start_all()
        [ev] = rec["events"]
        self.assertEqual(self.found(ev), (["crash", "both"], ["rename it"]))
        self.assertEqual(ev["detail"]["verdict"], "fail")

    def test_a_triaged_suggestion_never_wakes_a_worker_again(self):
        triaged = ["was fixed", "is out of scope", "is wrong"]
        self.verify("sha1", *map(self.finding, triaged))
        self.events()
        for disposition, summary in zip(("fixed", "wontfix", "false_positive"), triaged):
            self.assertEqual(self.recorded(disposition, summary)["severity"], "suggestion")

        again = [self.finding(s, line=99) for s in triaged]
        self.verify("sha2", *again)
        self.assert_quiet()
        self.verify("sha3", *again, self.finding("new one"))
        [ev] = self.events()
        self.assertEqual(self.found(ev), ([], ["new one"]))
        self.verify("sha4", *again, self.finding("crash", "blocking"))
        [ev] = self.events()
        self.assertEqual(self.found(ev), (["crash"], []))

    def test_suggestions_stop_at_the_verifier_limit_without_asking_the_owner(self):
        self.configure(publish_pr_artifact="true")
        self.verify("1" * 40, self.finding("first"))
        self.worker_pushes("2" * 40)
        self.verify("2" * 40, self.finding("second"))
        self.worker_pushes("3" * 40)

        self.verify("3" * 40, self.finding("third"), self.finding("third", line=9))
        self.assert_quiet()
        self.assert_quiet()
        self.assertEqual(self.triage_log(), self.not_triaged("third"))
        [report] = self.reports()
        self.assertIn("指摘 1 件のうち、未確認 1 件（指摘3）。番号は", report["body"])
        self.assertIn("\n## 指摘3. third\n\n- **対応**: **未確認**。AI が指摘に対応できる回数の上限に先に達したので、", report["body"])
        place = report["body"].split("<summary>場所</summary>")[1]
        self.assertIn("\n- 指摘3: `src/app.py:9`\n  - 記録: round limit reached before a worker looked at it: verifier 2/2\n",
                      place)

        # A suggestion already logged is not logged again for a later head; a new one is.
        self.verify("3" * 40, self.finding("third"), checks=[check("lint")])
        self.worker_pushes("4" * 40)
        self.verify("4" * 40, self.finding("third", line=50), self.finding("fourth"))
        self.assert_quiet()
        self.assertEqual(self.triage_log(), self.not_triaged("third", "fourth"))
        self.assertEqual(len(self.reports()), 2)

        # The quiet runs above must not use up the one notice a blocking finding gets.
        self.verify("4" * 40, self.finding("third"), checks=[check("lint")])
        self.worker_pushes("5" * 40)
        self.verify("5" * 40, self.finding("third"), self.finding("crash", "blocking"))
        [ev] = self.events()
        self.assertEqual((ev["kind"], ev["detail"]["bucket"], ev["detail"]["blocked_kinds"]),
                         ("limit_reached", "verifier", ["verifier"]))
        self.assert_quiet()

        self.run_script("state.py", "reset-rounds", f"{REPO}#1", "--bucket", "verifier")
        [ev] = self.events()
        self.assertEqual(self.found(ev), (["crash"], ["third"]))

    def test_a_suggestion_left_at_the_limit_fires_after_a_reset(self):
        self.configure(round_limits={"verifier": "1"})
        self.verify("sha1", self.finding("first"))
        self.worker_pushes("sha2")
        self.verify("sha2", self.finding("second"))
        self.assert_quiet()
        self.run_script("state.py", "reset-rounds", f"{REPO}#1")
        [ev] = self.events()
        self.assertEqual(self.found(ev), ([], ["second"]))

    def test_suggestions_stop_at_the_total_limit_without_asking_the_owner(self):
        self.configure(round_limits={"total": "1"})
        self.verify("sha1", self.finding("first"))
        self.worker_pushes("sha2")
        self.verify("sha2", self.finding("second"))
        self.assert_quiet()
        self.assertEqual(self.triage_log(), self.not_triaged("second"))

        self.verify("sha2", self.finding("second"), mergeable="CONFLICTING")
        [ev] = self.events()
        self.assertEqual((ev["kind"], ev["detail"]["bucket"], ev["detail"]["blocked_kinds"]),
                         ("limit_reached", "total", ["conflict", "verifier"]))
        self.assertEqual(self.triage_log(), self.not_triaged("second"))

        self.run_script("state.py", "reset-rounds", f"{REPO}#1")
        self.assertEqual([e["kind"] for e in self.events()], ["conflict", "verifier"])

    def test_a_report_that_cannot_be_published_does_not_stop_the_precheck(self):
        self.configure(publish_pr_artifact="true", round_limits={"verifier": "1"})
        self.verify("1" * 40, self.finding("first"))
        self.worker_pushes("2" * 40)
        self.verify("2" * 40, self.finding("second"))
        self.write_fixture(dict(self.fx, fail_put={"exit": 1, "stderr": "HTTP 503"}))
        self.assertIn("failed to publish PR artifact", self.assert_quiet().stderr)
        self.assertEqual(self.triage_log(), self.not_triaged("second"))
        self.write_fixture(dict(self.fx, fail_put=None))
        self.assertEqual(self.assert_quiet().stderr, "")
        self.assertEqual(self.reports()[-1]["commit_oid"], "2" * 40)

    def test_a_held_pr_at_the_limit_logs_nothing_until_released(self):
        self.configure(round_limits={"verifier": "1"})
        self.verify("sha1", self.finding("first"))
        self.worker_pushes("sha2")
        self.run_script("state.py", "hold", REPO, "1", "--for", "1h")
        self.verify("sha2", self.finding("second"))
        self.assert_quiet()
        self.assertEqual(self.triage_log(), [])
        self.run_script("state.py", "release", REPO, "1")
        self.assert_quiet()
        self.assertEqual(self.triage_log(), self.not_triaged("second"))

    def test_only_the_owner_declines_what_the_artifact_does_not_call_a_suggestion(self):
        self.verify("sha1", self.finding("crash", "blocking"), self.finding("both", "blocking"), self.finding("both"))
        for disposition in ("wontfix", "false_positive"):
            for summary, sha in (("crash", "sha1"), ("both", "sha1"), ("not in it", "sha1"), ("crash", "no-artifact")):
                with self.subTest(disposition=disposition, summary=summary, sha=sha):
                    r = self.record(disposition, summary, sha=sha)
                    self.assertEqual(r.returncode, 2, r.stdout)
                    self.assertIn("requires actor 'owner'", r.stderr)
        self.assertEqual(self.triage_log(), [])
        self.assertEqual(self.recorded("wontfix", "crash", actor="owner")["severity"], "blocking")
        self.assertIsNone(self.recorded("wontfix", "not in it", actor="owner")["severity"])

    def test_declining_a_suggestion_does_not_hide_the_same_finding_once_it_is_blocking(self):
        summaries = ["worker declined", "owner declined", "owner declined as blocking"]
        self.verify("sha1", self.finding(summaries[0]), self.finding(summaries[1]),
                    self.finding(summaries[2], "blocking"))
        self.events()
        self.recorded("wontfix", summaries[0])
        self.recorded("false_positive", summaries[1], actor="owner")
        self.recorded("wontfix", summaries[2], actor="owner")

        self.verify("sha2", *(self.finding(s, "blocking") for s in summaries), self.finding("new one"))
        [ev] = self.events()
        self.assertEqual(self.found(ev), (summaries[:2], ["new one"]))
        self.verify("sha3", self.finding(summaries[2], "blocking"), self.finding("another new one"))
        [ev] = self.events()
        self.assertEqual(self.found(ev), ([], ["another new one"]))

    def test_notify_calls_the_owner_only_for_a_blocking_finding(self):
        self.configure(actions={"verifier": "notify"})
        self.verify("sha1", self.finding("rename it"))
        self.assert_quiet()
        self.verify("sha2", self.finding("rename it"), self.finding("crash", "blocking"))
        self.assertEqual(self.precheck().returncode, 0)
        self.assertEqual([r["to"] for r in self.route_all()], ["owner"])

    def test_a_line_the_scripts_cannot_have_written_is_skipped(self):
        entry = {"schema_version": 1, "recorded_at": "2026-12-14T01:00:00+00:00", "repo": REPO, "pr_number": 1,
                 "target_sha": "sha1", "artifact": "a.json", "fingerprint": self.fingerprint("x"),
                 "disposition": "needs_human", "actor": "worker", "reason": "why", "commit_sha": None}
        with open(os.path.join(self.state, "verifier-triage.jsonl"), "w") as f:
            for change in ({"severity": "warning"}, {"disposition": "not_triaged"}, {"actor": "precheck"},
                           {"disposition": "wontfix", "severity": "blocking"}, {}):
                f.write(json.dumps(dict(entry, **change)) + "\n")
        self.assertEqual(self.triage_log(), [(self.fingerprint("x"), "needs_human", "worker", None)])


if __name__ == "__main__":
    unittest.main()
