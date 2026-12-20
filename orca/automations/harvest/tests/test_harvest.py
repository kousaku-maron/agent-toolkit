"""Behavior of harvest against a fake gh (tests/fake_gh.py) and a fake tracker adapter (tests/fake_tracker.py).

Every test runs the real scripts as subprocesses in a temporary bot home with the fakes, and asserts exit
codes, state files, and output. Run: python3 -m unittest discover -s tests (tests/test-harvest.sh).
"""
import datetime
import fcntl
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
AUTOMATION = os.path.dirname(HERE)
SCRIPTS = os.path.join(AUTOMATION, "scripts")
REPO = "example-org/example-app"
T1, T2, T3 = "1" * 32, "2" * 32, "3" * 32


def tracker_url(tid):
    return f"https://tracker.example/t/{tid}"


def gh_url(number, kind="pull"):
    return f"https://github.com/{REPO}/{kind}/{number}"


def issue(number, state="OPEN", reason=None, body="", closers=()):
    return {"__typename": "Issue", "number": number, "url": gh_url(number, "issues"), "title": f"Issue {number}",
            "state": state, "stateReason": reason, "closedAt": "2026-12-10T00:00:00Z" if state == "CLOSED" else None,
            "body": body, "author": {"login": "alice"}, "repository": {"nameWithOwner": REPO},
            "closedByPullRequestsReferences": {"nodes": [
                {"number": n, "state": s, "repository": {"nameWithOwner": REPO}} for n, s in closers]}}


def pr(number, state="OPEN", draft=False, base="main", head=None, merged_at=None, body="", closes=()):
    closed = merged_at or ("2026-12-10T00:00:00Z" if state == "CLOSED" else None)
    return {"__typename": "PullRequest", "number": number, "url": gh_url(number), "title": f"PR {number}",
            "state": state, "isDraft": draft, "baseRefName": base, "headRefName": head or f"feature/{number}",
            "headRefOid": f"sha{number}", "mergedAt": merged_at, "closedAt": closed, "body": body,
            "author": {"login": "alice"}, "repository": {"nameWithOwner": REPO},
            "closingIssuesReferences": {"nodes": [{"number": n, "repository": {"nameWithOwner": REPO}}
                                                   for n in closes]}}


def ticket(tid, status="Not started", urls=(), body_urls=(), **extra):
    return dict({"id": tid, "title": f"Ticket {tid[0]}", "status": status, "urls": list(urls),
                 "body_urls": list(body_urls)}, **extra)


STATUSES = ["Not started", "In progress", "In review", "Done", "Archived", "Operating"]
VIEW = "view://12345678-0000-0000-0000-000000000000"


def base_config(adapter):
    return {
        "repositories": {REPO: {"issues": "assignee:@me", "prs": "author:@me", "window_days": "14"}},
        "landed_bases": ["^main$", "^release/.+$"],
        "tracker": {"adapter": adapter, "codex": {"link_name": "Example", "workspace_name": "Example Inc."},
                    "title_property": "Name", "status_property": "Status",
                    "url_properties": ["PR URL"],
                    "scope": {"view_url": VIEW}},
        "status_map": {"no_pr": {"allowed": ["Not started", "In progress"], "set_to": "Not started"},
                       "draft": {"allowed": ["Not started", "In progress"], "set_to": "In progress"},
                       "open_pr": {"allowed": ["In progress", "In review"], "set_to": "In review"},
                       "landed": {"allowed": ["Done"], "set_to": "Done"}},
        "untracked_statuses": ["Operating"],
        "state_dir": "state/harvest",
    }


def to_yaml(value, indent=0):
    pad = " " * indent
    lines = []
    for key, v in value.items():
        if isinstance(v, dict):
            lines.append(f"{pad}{key}:")
            lines.append(to_yaml(v, indent + 2))
        elif isinstance(v, list):
            lines.append(f"{pad}{key}:")
            lines += [f'{pad}  - "{item}"' for item in v]
        else:
            lines.append(f'{pad}{key}: "{v}"')
    return "\n".join(lines)


class BotHome(unittest.TestCase):
    """A bot home with the fakes wired in and no state yet."""

    def setUp(self):
        self.home = tempfile.mkdtemp(prefix="harvest-home.")
        self.addCleanup(shutil.rmtree, self.home)
        self.state = os.path.join(self.home, "state", "harvest")
        self.bin = os.path.join(self.home, "bin")
        os.makedirs(self.bin)
        os.symlink(os.path.join(HERE, "fake_gh.py"), os.path.join(self.bin, "gh"))
        self.gh_fixture = os.path.join(self.home, "gh.json")
        self.gh_log = os.path.join(self.home, "gh.jsonl")
        self.tr_fixture = os.path.join(self.home, "tracker.json")
        self.tr_log = os.path.join(self.home, "tracker.jsonl")
        self.config = base_config(os.path.join(HERE, "fake_tracker.py"))
        self.write_config()
        self.gh = {"repos": [REPO], "items": [], "cost": 2}
        self.tracker = {"accounts": [{"name": "Example", "workspace": "Example Inc."}],
                        "schema": {"properties": {"Name": "title", "Status": "status", "PR URL": "url",
                                                  "Edited": "last_edited_time"},
                                   "status_options": STATUSES},
                        "tickets": [], "find": {}}

    def write_config(self, text=None):
        path = os.path.join(self.home, "config", "automations", "harvest.yaml")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text if text is not None else to_yaml(self.config) + "\n")

    def env(self):
        env = dict(os.environ, PATH=self.bin + os.pathsep + os.environ["PATH"],
                   FAKE_GH_FIXTURE=self.gh_fixture, FAKE_GH_LOG=self.gh_log,
                   FAKE_TRACKER_FIXTURE=self.tr_fixture, FAKE_TRACKER_LOG=self.tr_log)
        env.update(getattr(self, "extra_env", {}))
        return env

    def script(self, name, *args, stdin=None):
        for path, data in ((self.gh_fixture, self.gh), (self.tr_fixture, self.tracker)):
            with open(path, "w", encoding="utf-8") as f:
                json.dump(data, f)
        cmd = [sys.executable, os.path.join(SCRIPTS, name), "--home", self.home, *args]
        # a hung script fails its test with the command, instead of running into the CI job's time limit
        return subprocess.run(cmd, capture_output=True, text=True, env=self.env(), input=stdin, timeout=120)

    def precheck(self, *args):
        return self.script("precheck.py", *args)

    def precheck_dying_after(self, *names):
        """A live run that dies right after it writes the first of these state files."""
        self.extra_env = {"PYTHONPATH": os.path.join(HERE, "crash_hook"), "HARVEST_DIE_AFTER": ",".join(names)}
        try:
            return self.precheck()
        finally:
            self.extra_env = {}

    def ledger(self, *args):
        return self.script("ledger.py", *args)

    def read(self, name):
        try:
            with open(os.path.join(self.state, f"{name}.json"), encoding="utf-8") as f:
                return json.load(f)
        except FileNotFoundError:
            return None

    def baseline(self):
        r = self.precheck()
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("baseline", r.stdout)
        for path in (self.gh_log, self.tr_log):
            if os.path.exists(path):
                os.remove(path)

    def events(self):
        r = self.precheck()
        if r.returncode == 1:
            return {}
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        pending = self.read("pending")
        os.remove(os.path.join(self.state, "pending.json"))
        return {e["key"]: e for e in pending["events"]}

    def calls(self, path):
        if not os.path.exists(path):
            return []
        with open(path, encoding="utf-8") as f:
            return [json.loads(line) for line in f]


class BaselineTest(BotHome):
    def test_first_run_records_drift_and_wakes_nobody(self):
        self.gh["items"] = [issue(1), pr(2, body=f"Ticket: {tracker_url(T1)}")]
        self.tracker["tickets"] = [ticket(T1, "Not started", urls=[gh_url(2)])]
        r = self.precheck()
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertIn("baseline: recorded 2 drifts", r.stdout)
        self.assertIn("status_mismatch 1", r.stdout)
        self.assertIn("ticket_missing 1", r.stdout)
        self.assertIsNone(self.read("pending"))
        self.assertEqual(self.precheck().returncode, 1)  # the same drift does not wake anyone later

    def test_a_new_drift_after_the_baseline_wakes_the_agent_once(self):
        self.baseline()
        self.gh["items"] = [issue(7)]
        events = self.events()
        ev = events[f"ticket_missing:{REPO}#7"]
        self.assertEqual((ev["field"], ev["action"], ev["reason"]), ("existence", "notify", "new"))
        self.assertTrue(ev["ai_try"])
        self.assertEqual(self.events(), {})

    def test_stats_are_recorded_for_each_run(self):
        self.gh["items"] = [issue(1)]
        self.baseline()
        self.gh["items"] = [issue(1), issue(2)]
        self.events()
        last = self.read("last-run")
        self.assertEqual(last["github_calls"], 1)
        self.assertEqual(last["github_points"], 2)
        self.assertGreaterEqual(last["tracker_calls"], 3)


class StatusTest(BotHome):
    def setUp(self):
        super().setUp()
        self.baseline()

    def test_an_open_pr_on_a_not_started_ticket_is_status_drift(self):
        self.gh["items"] = [pr(2, body=f"for {tracker_url(T1)}")]
        self.tracker["tickets"] = [ticket(T1, "Not started", body_urls=[gh_url(2)])]
        ev = self.events()[f"status_mismatch:{T1}:open_pr:Not started"]
        self.assertEqual(ev["ticket_state"], "open_pr")
        self.assertEqual(ev["allowed"], ["In progress", "In review"])
        self.assertEqual(ev["set_to"], "In review")
        self.assertEqual(ev["items"][0]["pr_state"], "open")
        self.assertEqual(ev["links"][f"{REPO}#2"], {"ticket": T1, "by": "url", "route": "item_body"})

    def test_a_ticket_past_row_100_of_the_view_is_listed_and_its_status_checked(self):
        many = [ticket(f"{i:032x}", "Not started") for i in range(1, 150)]
        self.gh["items"] = [pr(2)]
        self.tracker["tickets"] = many + [ticket(T1, "Not started", urls=[gh_url(2)])]
        ev = self.events()[f"status_mismatch:{T1}:open_pr:Not started"]
        self.assertEqual(ev["links"][f"{REPO}#2"], {"ticket": T1, "by": "url", "route": "ticket"})

    def test_only_tickets_in_the_scope_view_are_read(self):
        self.gh["items"] = [pr(2), pr(3)]
        self.tracker["tickets"] = [ticket(T1, "Not started", urls=[gh_url(2)]),
                                   ticket(T2, "Not started", urls=[gh_url(3)], in_view=False)]
        events = self.events()
        self.assertIn(f"status_mismatch:{T1}:open_pr:Not started", events)
        self.assertIn(f"ticket_missing:{REPO}#3", events)  # its only link is on a ticket outside the view
        self.assertFalse(any(T2 in k for k in events))
        lists = [c["payload"] for c in self.calls(self.tr_log) if c["op"] == "list"]
        self.assertEqual(lists, [{"view_url": VIEW, "seconds": 120}])

    def test_untracked_status_and_allowed_status_are_quiet(self):
        self.gh["items"] = [pr(2, body=tracker_url(T1)), pr(3, body=tracker_url(T2))]
        self.tracker["tickets"] = [ticket(T1, "Operating", body_urls=[gh_url(2)]),
                                   ticket(T2, "In review", body_urls=[gh_url(3)])]
        self.assertEqual(self.events(), {})

    def test_a_pr_merged_into_a_stacked_parent_takes_the_parent_state(self):
        # PR 5 merged into PR 4's branch; PR 4 is still open, so the ticket is still in review.
        self.gh["items"] = [pr(5, state="MERGED", base="feature/4", merged_at="2026-12-12T00:00:00Z",
                               body=tracker_url(T1)),
                            pr(4, head="feature/4")]
        self.gh["hidden"] = [f"{REPO}#4"]
        self.tracker["tickets"] = [ticket(T1, "Done", body_urls=[gh_url(5)])]
        ev = self.events()[f"status_mismatch:{T1}:open_pr:Done"]
        self.assertEqual(ev["items"][0]["pr_state"], "open")
        self.assertEqual(self.calls(self.gh_log)[-1]["parents"], [f"{REPO}:feature/4"])

    def test_all_prs_closed_is_reported(self):
        self.gh["items"] = [pr(2, state="CLOSED", body=tracker_url(T1))]
        self.tracker["tickets"] = [ticket(T1, "In review", body_urls=[gh_url(2)])]
        keys = list(self.events())
        self.assertEqual(len(keys), 1)
        self.assertTrue(keys[0].startswith(f"all_prs_closed:{T1}:"))

    def test_an_issue_left_open_after_its_pr_landed_on_a_release_branch(self):
        self.gh["items"] = [issue(9), pr(10, state="MERGED", base="release/1.0", merged_at="2026-12-12T00:00:00Z",
                                         body="Fixes #9")]
        events = self.events()
        ev = events[f"issue_left_open:{REPO}#9"]
        self.assertEqual([i["key"] for i in ev["items"]], [f"{REPO}#9", f"{REPO}#10"])

    def test_two_landed_prs_closing_one_issue_report_it_once(self):
        self.gh["items"] = [issue(9),
                            pr(10, state="MERGED", base="release/1.0", merged_at="2026-12-12T00:00:00Z", body="Fixes #9"),
                            pr(11, state="MERGED", base="release/2.0", merged_at="2026-12-12T00:00:00Z", body="Fixes #9")]
        r = self.precheck()
        self.assertEqual(r.returncode, 0, r.stdout)
        events = [e for e in self.read("pending")["events"] if e["kind"] == "issue_left_open"]
        self.assertEqual([[i["key"] for i in e["items"]] for e in events], [[f"{REPO}#9", f"{REPO}#10", f"{REPO}#11"]])

    def test_a_ticket_follows_a_pr_it_names_that_is_outside_the_search(self):
        self.gh["items"] = [pr(9, state="MERGED", merged_at="2026-12-12T00:00:00Z")]
        self.gh["hidden"] = [f"{REPO}#9"]
        self.tracker["tickets"] = [ticket(T1, "In progress", urls=[gh_url(9)])]
        self.assertIn(f"status_mismatch:{T1}:landed:In progress", self.events())
        self.assertEqual(self.calls(self.gh_log)[-1]["numbers"], [f"{REPO}#9"])

    def test_an_issue_with_another_open_pr_is_not_left_open(self):
        self.gh["items"] = [issue(9, closers=[(11, "OPEN")]),
                            pr(10, state="MERGED", base="release/1.0", merged_at="2026-12-12T00:00:00Z",
                               body="Fixes #9"), pr(11, closes=[9])]
        self.assertNotIn(f"issue_left_open:{REPO}#9", self.events())


class LinkTest(BotHome):
    def setUp(self):
        super().setUp()
        self.baseline()

    def test_a_pr_url_missing_from_the_ticket_body_is_link_drift(self):
        self.gh["items"] = [pr(2, body=tracker_url(T1))]
        self.tracker["tickets"] = [ticket(T1, "In review")]
        events = self.events()
        self.assertIn(f"pr_link_missing:{T1}:{REPO}#2", events)
        self.assertEqual([c["op"] for c in self.calls(self.tr_log)].count("body"), 1)

    def test_only_the_bodies_of_tickets_whose_last_edit_changed_are_read(self):
        self.gh["items"] = [pr(2, body=tracker_url(T1)), pr(3, body=tracker_url(T2))]
        self.tracker["tickets"] = [ticket(T1, "In review", body_urls=[gh_url(2)], updated_at="2026-12-19T00:00:00.001Z"),
                                   ticket(T2, "In review", body_urls=[gh_url(3)], updated_at="2026-12-19T00:00:00.001Z")]
        self.assertEqual(self.events(), {})
        self.assertEqual(self.body_reads(), [[T1, T2]])
        self.assertEqual(self.events(), {})
        self.assertEqual(self.body_reads(), [[T1, T2]])  # nothing changed: nothing read
        self.tracker["tickets"][1].update(body_urls=[], updated_at="2026-12-19T00:00:00.002Z")  # a millisecond later
        self.assertIn(f"pr_link_missing:{T2}:{REPO}#3", self.events())
        self.assertEqual(self.body_reads(), [[T1, T2], [T2]])

    def body_reads(self):
        return [c["payload"]["ids"] for c in self.calls(self.tr_log) if c["op"] == "body"]

    def test_find_by_url_links_an_item_and_misses_are_asked_once_a_day(self):
        self.gh["items"] = [issue(3), issue(4)]
        self.tracker["tickets"] = [ticket(T1, "Not started")]
        self.tracker["find"] = {gh_url(3, "issues"): [T1]}
        events = self.events()
        self.assertNotIn(f"ticket_missing:{REPO}#3", events)
        self.assertIn(f"ticket_missing:{REPO}#4", events)
        self.assertEqual(self.read("observed")["links"][f"{REPO}#3"], {"ticket": T1, "route": "find"})
        self.events()
        finds = [c["payload"]["urls"] for c in self.calls(self.tr_log) if c["op"] == "find_by_url"]
        self.assertEqual(finds, [[gh_url(3, "issues"), gh_url(4, "issues")]])

    def test_an_issue_takes_the_ticket_of_the_pr_that_closes_it(self):
        self.gh["items"] = [issue(9, closers=[(10, "OPEN")]), pr(10, closes=[9])]
        self.tracker["tickets"] = [ticket(T1, "In review", urls=[gh_url(10)])]
        self.events()
        links = self.read("observed")["links"]
        self.assertEqual(links[f"{REPO}#10"]["route"], "ticket")
        self.assertEqual(links[f"{REPO}#9"], {"ticket": T1, "route": "closing_pr"})

    def test_a_pr_takes_the_ticket_of_the_issue_it_closes(self):
        self.gh["items"] = [issue(9, body=tracker_url(T1)), pr(10, closes=[9])]
        self.tracker["tickets"] = [ticket(T1, "In review")]
        self.events()
        self.assertEqual(self.read("observed")["links"][f"{REPO}#10"], {"ticket": T1, "route": "closed_issue"})

    def test_two_tickets_for_one_item_is_a_conflict_and_the_stronger_route_wins(self):
        self.gh["items"] = [pr(2, body=tracker_url(T1))]
        self.tracker["tickets"] = [ticket(T1, "In review", body_urls=[gh_url(2)]),
                                   ticket(T2, "In review", urls=[gh_url(2)])]
        events = self.events()
        ev = events[f"link_conflict:{REPO}#2:{T1},{T2}"]
        self.assertEqual(ev["candidates"], [T1, T2])
        self.assertEqual(ev["ticket"]["id"], T1)

    def test_a_link_to_a_page_outside_the_data_source_is_not_made(self):
        self.gh["items"] = [issue(3, body=tracker_url(T3))]
        self.tracker["tickets"] = [ticket(T3, "Not started", in_data_source=False)]
        self.assertIn(f"ticket_missing:{REPO}#3", self.events())

    def test_a_deleted_ticket_is_ticket_gone(self):
        self.gh["items"] = [issue(3)]
        self.assertEqual(self.ledger("link", f"{REPO}#3", tracker_url(T3)).returncode, 0)
        events = self.events()
        self.assertEqual(events[f"ticket_gone:{REPO}#3:{T3}"]["reason"], "new")
        self.assertNotIn(f"ticket_missing:{REPO}#3", events)


class DecisionTest(BotHome):
    def setUp(self):
        super().setUp()
        self.baseline()

    def test_owner_link_wins_over_urls_and_reports_the_disagreement(self):
        self.gh["items"] = [pr(2, body=tracker_url(T1))]
        self.tracker["tickets"] = [ticket(T1, "In review", body_urls=[gh_url(2)]), ticket(T2, "In review")]
        self.assertEqual(self.ledger("link", gh_url(2), T2).returncode, 0)
        events = self.events()
        self.assertIn(f"link_conflict:{REPO}#2:{T1},{T2}", events)
        self.assertEqual(events[f"link_conflict:{REPO}#2:{T1},{T2}"]["linked_by"], "owner")

    def test_none_silences_ticket_missing(self):
        self.gh["items"] = [issue(3)]
        self.assertEqual(self.ledger("none", f"{REPO}#3").returncode, 0)
        self.assertEqual(self.events(), {})

    def test_an_ai_link_replaces_ticket_missing_with_link_ai_unconfirmed(self):
        self.gh["items"] = [issue(3)]
        self.tracker["tickets"] = [ticket(T1, "Not started", body_urls=[gh_url(3, "issues")])]
        self.assertIn(f"ticket_missing:{REPO}#3", self.events())
        r = self.ledger("ai-link", f"{REPO}#3", tracker_url(T1), "same login timeout")
        self.assertEqual(r.returncode, 0, r.stderr)
        events = self.events()
        self.assertEqual(list(events), [f"link_ai_unconfirmed:{REPO}#3:{T1}"])
        self.assertEqual(self.events(), {})

    def test_ai_links_count_for_status_but_not_for_the_ticket_body(self):
        self.gh["items"] = [pr(2)]
        self.tracker["tickets"] = [ticket(T1, "Not started")]
        self.events()
        self.ledger("ai-link", f"{REPO}#2", T1, "same change")
        events = self.events()
        self.assertTrue(events[f"status_mismatch:{T1}:open_pr:Not started"]["by_ai"])
        self.assertNotIn(f"pr_link_missing:{T1}:{REPO}#2", events)

    def test_ai_link_refuses_an_owner_link_and_a_rejected_pair(self):
        self.ledger("link", f"{REPO}#3", T1)
        self.assertEqual(self.ledger("ai-link", f"{REPO}#3", T2, "x").returncode, 1)
        self.ledger("unlink", f"{REPO}#3")
        self.ledger("ai-link", f"{REPO}#3", T2, "x")
        self.assertEqual(self.ledger("reject-ai", f"{REPO}#3").returncode, 0)
        r = self.ledger("ai-link", f"{REPO}#3", T2, "x")
        self.assertEqual(r.returncode, 1)
        self.assertIn("rejected", r.stderr)
        shown = json.loads(self.ledger("show").stdout)
        self.assertEqual(shown["rejected"], {f"{REPO}#3": [T2]})
        self.assertEqual(shown["links"], {})

    def test_ledger_rejects_a_bad_item(self):
        self.assertEqual(self.ledger("link", "not-an-item", T1).returncode, 2)


class ScopeTest(BotHome):
    def test_a_search_over_one_page_is_read_to_its_end(self):
        self.baseline()
        self.gh["items"] = [issue(n) for n in range(1, 151)]
        events = self.events()
        self.assertIn(f"ticket_missing:{REPO}#150", events)
        self.assertEqual(len([k for k in events if k.startswith("ticket_missing:")]), 150)
        open_issues = [(q, a) for c in self.calls(self.gh_log) for q, a in zip(c["searches"], c["afters"])
                       if "is:issue" in q and "is:open" in q]
        self.assertEqual([a for _, a in open_issues], [0, 100])

    def test_ignore_records_without_waking(self):
        self.config["actions"] = {"ticket_missing": "ignore"}
        self.write_config()
        self.baseline()
        self.gh["items"] = [issue(3)]
        self.assertEqual(self.events(), {})
        self.assertIn(f"ticket_missing:{REPO}#3", self.read("seen")["drifts"])

    def test_switching_ignore_to_notify_reports_what_was_ignored(self):
        self.config["actions"] = {"ticket_missing": "ignore"}
        self.write_config()
        self.baseline()
        self.gh["items"] = [issue(3)]
        self.assertEqual(self.events(), {})
        self.config["actions"] = {}
        self.write_config()
        self.assertEqual(list(self.events()), [f"ticket_missing:{REPO}#3"])
        self.assertEqual(self.events(), {})

    def test_merged_without_ticket_respects_ask_from(self):
        self.config["ask_from"] = "2026-12-11"
        self.write_config()
        self.baseline()
        self.gh["items"] = [pr(2, state="MERGED", merged_at="2026-12-12T00:00:00Z"),
                            pr(3, state="MERGED", merged_at="2026-12-01T00:00:00Z")]
        events = self.events()
        self.assertIn(f"merged_without_ticket:{REPO}#2", events)
        self.assertNotIn(f"merged_without_ticket:{REPO}#3", events)
        self.assertEqual(events[f"merged_without_ticket:{REPO}#2"]["items"][0]["body"], "")

    def test_excluded_prs_are_never_checked(self):
        self.config["repositories"][REPO]["exclude_prs"] = ["2"]
        self.write_config()
        self.baseline()
        self.gh["items"] = [pr(2)]
        self.assertEqual(self.events(), {})

    def test_tracker_master_reports_tickets_without_items(self):
        self.config["masters"] = {"existence": "tracker"}
        self.config["actions"] = {"issue_missing": "notify"}
        self.write_config()
        self.baseline()
        self.gh["items"] = [issue(3)]
        self.tracker["tickets"] = [ticket(T1, "Not started")]
        self.assertEqual(list(self.events()), [f"issue_missing:{T1}"])

    def test_a_linked_merged_pr_is_read_from_the_cache_not_from_github(self):
        self.baseline()
        self.gh["items"] = [pr(2, state="MERGED", merged_at="2026-12-12T00:00:00Z", body=tracker_url(T1))]
        self.tracker["tickets"] = [ticket(T1, "Done", body_urls=[gh_url(2)])]
        self.events()
        self.gh["hidden"] = [f"{REPO}#2"]  # out of the search window now
        self.assertEqual(self.events(), {})
        self.assertEqual(self.calls(self.gh_log)[-1]["numbers"], [])
        self.assertIn(f"{REPO}#2", self.read("observed")["links"])

    def test_a_ticket_that_leaves_the_view_takes_its_url_links_with_it(self):
        self.baseline()
        self.gh["items"] = [pr(5)]
        self.gh["hidden"] = [f"{REPO}#5"]  # a teammate's open PR, outside the searches
        self.tracker["tickets"] = [ticket(T2, "In review", urls=[gh_url(5)])]
        self.events()
        self.assertEqual(self.read("observed")["links"][f"{REPO}#5"], {"ticket": T2, "route": "ticket"})
        self.tracker["tickets"][0]["in_view"] = False  # the owner narrows the view
        for path in (self.gh_log, self.tr_log):
            os.remove(path)
        self.events()
        self.assertNotIn(f"{REPO}#5", self.read("observed")["links"])
        self.assertEqual([c["payload"] for c in self.calls(self.tr_log) if c["op"] == "get"], [])
        self.events()
        self.assertEqual(self.calls(self.gh_log)[-1]["numbers"], [])

    def test_a_ticket_outside_the_view_that_find_by_url_found_stays_linked(self):
        self.baseline()
        self.gh["items"] = [issue(3)]
        self.tracker["tickets"] = [ticket(T2, "Not started", in_view=False)]
        self.tracker["find"] = {gh_url(3, "issues"): [T2]}
        self.assertNotIn(f"ticket_missing:{REPO}#3", self.events())
        self.assertNotIn(f"ticket_missing:{REPO}#3", self.events())
        self.assertEqual(self.read("observed")["links"][f"{REPO}#3"], {"ticket": T2, "route": "find"})
        finds = [c for c in self.calls(self.tr_log) if c["op"] == "find_by_url"]
        self.assertEqual(len(finds), 1)

    def test_an_open_issue_keeps_the_ticket_outside_the_view_its_merged_pr_names(self):
        self.baseline()
        self.gh["items"] = [issue(9, closers=[(10, "MERGED")]),
                            pr(10, state="MERGED", merged_at="2026-12-12T00:00:00Z", body=tracker_url(T2), closes=[9])]
        self.gh["hidden"] = [f"{REPO}#10"]
        self.tracker["tickets"] = [ticket(T2, "Done", in_view=False)]
        self.assertNotIn(f"ticket_missing:{REPO}#9", self.events())
        self.assertEqual(self.read("observed")["links"][f"{REPO}#9"], {"ticket": T2, "route": "closing_pr"})

    def test_an_item_with_no_ticket_on_purpose_is_not_read_by_number(self):
        self.baseline()
        self.ledger("none", f"{REPO}#8")
        self.gh["items"] = [issue(8)]
        self.gh["hidden"] = [f"{REPO}#8"]
        self.assertEqual(self.events(), {})
        self.assertEqual(self.calls(self.gh_log)[-1]["numbers"], [])

    def test_an_open_linked_pr_outside_the_search_is_read_by_number(self):
        self.baseline()
        self.ledger("link", f"{REPO}#8", T1)
        self.gh["items"] = [pr(8)]
        self.gh["hidden"] = [f"{REPO}#8"]
        self.tracker["tickets"] = [ticket(T1, "Not started", body_urls=[gh_url(8)])]
        self.assertIn(f"status_mismatch:{T1}:open_pr:Not started", self.events())
        self.assertEqual(self.calls(self.gh_log)[-1]["numbers"], [f"{REPO}#8"])


class RunTest(BotHome):
    def test_dry_run_writes_nothing(self):
        self.gh["items"] = [issue(3)]
        r = self.precheck("--dry-run")
        self.assertEqual(r.returncode, 1, r.stderr)  # no seen.json yet: the drift is not an event
        self.assertIn(f"drift new  ticket_missing:{REPO}#3", r.stdout)
        self.assertFalse(os.path.exists(self.state))
        self.baseline()
        before = {n: self.read(n) for n in ("seen", "observed", "last-run")}
        self.gh["items"] = [issue(3), issue(4)]
        r = self.precheck("--dry-run")
        self.assertEqual(r.returncode, 0)
        self.assertIn(f"event notify ticket_missing:{REPO}#4", r.stdout)
        self.assertEqual({n: self.read(n) for n in before}, before)
        self.assertIsNone(self.read("pending"))

    def test_busy_while_processing_and_stale_processing_is_dropped(self):
        self.baseline()
        os.makedirs(self.state, exist_ok=True)
        processing = os.path.join(self.state, "processing.json")
        with open(processing, "w") as f:
            f.write("{}")
        r = self.precheck()
        self.assertEqual(r.returncode, 1)
        self.assertIn("busy", r.stdout)
        old = time.time() - 2 * 60 * 60
        os.utime(processing, (old, old))
        self.assertNotIn("busy", self.precheck().stdout)
        self.assertFalse(os.path.exists(processing))

    def test_events_of_a_stale_processing_run_are_reported_again(self):
        self.baseline()
        self.gh["items"] = [issue(3)]
        self.precheck()
        self.assertEqual(self.script("state.py", "claim").returncode, 0)
        processing = os.path.join(self.state, "processing.json")
        old = time.time() - 2 * 60 * 60
        os.utime(processing, (old, old))
        self.assertEqual(self.precheck().returncode, 0)
        self.assertEqual([e["key"] for e in self.read("pending")["events"]], [f"ticket_missing:{REPO}#3"])

    def test_a_corrupt_state_file_stops_with_16(self):
        self.baseline()
        with open(os.path.join(self.state, "seen.json"), "w") as f:
            f.write("{")
        self.assertStop(16, "internal", "JSONDecodeError")

    def test_unclaimed_events_carry_over(self):
        self.baseline()
        self.gh["items"] = [issue(3)]
        self.assertEqual(self.precheck().returncode, 0)
        pending = os.path.join(self.state, "pending.json")
        old = time.time() - 30 * 60
        os.utime(pending, (old, old))
        self.gh["items"] = [issue(3), issue(4)]
        self.assertEqual(self.precheck().returncode, 0)
        keys = [e["key"] for e in self.read("pending")["events"]]
        self.assertEqual(keys, [f"ticket_missing:{REPO}#3", f"ticket_missing:{REPO}#4"])

    def test_state_claim_release_and_stop_acknowledgement(self):
        self.baseline()
        self.gh["items"] = [issue(3)]
        self.precheck()
        claimed = self.script("state.py", "claim")
        self.assertEqual(claimed.returncode, 0)
        self.assertIn("ticket_missing", claimed.stdout)
        self.assertEqual(self.script("state.py", "claim").returncode, 1)
        self.script("state.py", "release")
        self.assertIsNone(self.read("processing"))

    def assertStop(self, code, kind, text):
        r = self.precheck()
        self.assertEqual(r.returncode, code, r.stdout + r.stderr)
        self.assertIn(f"stopped ({code} {kind})", r.stdout)
        self.assertIn(text, r.stdout)
        stop = self.read("stop")
        self.assertEqual((stop["code"], stop["reported"]), (code, False))

    def test_config_stops_with_10(self):
        self.config["actions"] = {"status_mismatch": "auto"}
        self.write_config()
        self.assertStop(10, "config", "fix_status chooses auto or ask")
        self.config["actions"] = {}
        self.config["fix_status"] = {"github_moved": "notify"}
        self.write_config()
        self.assertStop(10, "config", "fix_status.github_moved: notify is not one of auto, ask")

    def test_a_later_stage_key_stops_with_10(self):
        self.config["holds"] = {"default_days": "14"}
        self.write_config()
        self.assertStop(10, "config", "holds: not available")

    def test_a_hook_whose_skill_is_not_in_the_home_stops_with_10(self):
        self.config["hooks"] = {"create-ticket": {"when": "answer", "kinds": ["ticket_missing"],
                                                  "option": "Create a ticket", "skill": "example-create-ticket"}}
        self.write_config()
        self.assertStop(10, "config", "hooks.create-ticket.skill:")

    def test_a_missing_repository_stops_with_10(self):
        self.gh["repos"] = []
        self.assertStop(10, "config", "repository not found")

    def test_gh_auth_stops_with_11(self):
        self.gh["fail"] = {"exit": 4, "stderr": "gh auth login"}
        self.assertStop(11, "auth", "gh auth login")

    def test_gh_failure_stops_with_12(self):
        self.gh["fail"] = {"exit": 1, "stderr": "HTTP 502"}
        self.assertStop(12, "api", "HTTP 502")

    def test_tracker_account_stops_with_13(self):
        self.tracker["accounts"] = [{"name": "Other", "workspace": "Example Inc."}]
        self.assertStop(13, "account", "no account named 'Example'")

    def test_tracker_account_error_stops_with_13(self):
        self.tracker["fail"] = {"list": {"kind": "account", "message": "link revoked"}}
        self.assertStop(13, "account", "link revoked")

    def test_schema_stops_with_14(self):
        self.tracker["schema"]["properties"]["PR URL"] = "rich_text"
        self.assertStop(14, "schema", "'PR URL' is a rich_text property, not url")

    def test_a_status_the_data_source_lacks_stops_with_14(self):
        self.tracker["schema"]["status_options"] = ["Not started", "Done", "Archived", "Operating"]
        self.assertStop(14, "schema", "'In progress' is not a status")

    def test_a_view_codex_cannot_page_stops_with_15(self):
        self.tracker["tickets"] = [ticket(f"{i:032x}", "In review") for i in range(1, 102)]
        self.tracker["no_next_cursor"] = True
        self.assertStop(15, "adapter", "list: notion.query-data-sources says data source Example DB has more rows "
                                       "after the 100 read, but gives no next_cursor to read them")

    def test_a_search_page_without_an_end_cursor_stops_with_12(self):
        self.gh["items"] = [issue(n) for n in range(1, 151)]
        self.gh["no_end_cursor"] = True
        self.assertStop(12, "api", "has more results but gives no endCursor")

    def test_a_search_over_githubs_result_cap_goes_on_with_a_note(self):
        self.gh["items"] = [issue(1)]
        self.gh["issue_count"] = 1001
        r = self.precheck()
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        note = "has 1001 results; GitHub returns the 1000 most recently updated, so older ones were not read"
        self.assertIn(note, r.stdout)
        self.assertEqual(sum(note in n for n in self.read("last-run")["notes"]), 4)  # every search of the repository
        self.assertIn(f"ticket_missing:{REPO}#1", self.read("seen")["drifts"])

    def test_a_view_read_past_its_time_budget_goes_on_without_existence_findings(self):
        self.baseline()
        self.gh["items"] = [pr(2), pr(3)]
        self.tracker["tickets"] = [ticket(f"{i:032x}", "Done") for i in range(1, 101)] + \
            [ticket(T1, "Not started", urls=[gh_url(3)])]  # past the budget: links #3
        self.tracker["budget_pages"] = 1
        events = self.events()
        self.assertNotIn(f"ticket_missing:{REPO}#2", events)
        self.assertNotIn(f"ticket_missing:{REPO}#3", events)  # its ticket was not read
        last = self.read("last-run")
        self.assertEqual(last["notes"], ["the scope view was read for 120 s: 100 tickets read, the rest were not; "
                                         "ticket_missing and merged_without_ticket are not reported this run"])
        list_payload = [c["payload"] for c in self.calls(self.tr_log) if c["op"] == "list"][-1]
        self.assertEqual(list_payload, {"view_url": VIEW, "seconds": 120})

    def test_a_status_finding_seen_before_survives_a_short_read_and_does_not_wake_again(self):
        self.baseline()
        self.gh["items"] = [pr(2)]
        self.tracker["tickets"] = [ticket(T1, "Not started", urls=[gh_url(2)])]
        self.assertIn(f"status_mismatch:{T1}:open_pr:Not started", self.events())
        self.tracker["tickets"] = [ticket(f"{i:032x}", "Done") for i in range(1, 101)] + self.tracker["tickets"]
        self.tracker["budget_pages"] = 1
        self.assertEqual(self.events(), {})
        self.tracker.pop("budget_pages")
        self.assertEqual(self.events(), {})

    def test_a_first_run_cut_short_records_no_baseline(self):
        self.gh["items"] = [issue(5)]
        self.tracker["tickets"] = [ticket(f"{i:032x}", "Done") for i in range(1, 102)]
        self.tracker["budget_pages"] = 1
        r = self.precheck()
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("baseline not recorded: the scope view was not read in full", r.stdout)
        self.assertIsNone(self.read("seen"))
        self.tracker.pop("budget_pages")
        self.assertIn("baseline: recorded", self.precheck().stdout)
        self.assertEqual(self.events(), {})

    def test_an_existence_finding_seen_before_survives_a_short_read_and_does_not_wake_again(self):
        self.baseline()
        self.gh["items"] = [pr(2)]
        self.assertIn(f"ticket_missing:{REPO}#2", self.events())
        self.tracker["tickets"] = [ticket(f"{i:032x}", "Done") for i in range(1, 102)]
        self.tracker["budget_pages"] = 1
        self.assertEqual(self.events(), {})
        self.assertIn(f"ticket_missing:{REPO}#2", self.read("seen")["drifts"])
        self.tracker.pop("budget_pages")
        self.assertEqual(self.events(), {})  # read in full again: the same finding, not a new one

    def test_adapter_crash_stops_with_15(self):
        self.tracker["fail"] = {"find_by_url": "crash"}
        self.baseline_without_find()
        self.gh["items"] = [issue(3)]
        self.assertStop(15, "adapter", "find_by_url exited 1")

    def baseline_without_find(self):
        r = self.precheck()
        self.assertEqual(r.returncode, 1, r.stdout)

    def test_a_stop_wakes_the_agent_once(self):
        self.gh["fail"] = {"exit": 1, "stderr": "HTTP 502"}
        wrapper = os.path.join(SCRIPTS, "automation-precheck.sh")
        self.script("precheck.py")  # writes the fixtures
        run = lambda: subprocess.run([wrapper, self.home], capture_output=True, text=True, env=self.env())
        self.assertEqual(run().returncode, 0)
        self.assertEqual(self.script("state.py", "ack-stop").returncode, 0)
        self.assertEqual(run().returncode, 1)
        self.gh.pop("fail")
        self.script("state.py", "show")
        self.assertEqual(run().returncode, 1)  # baseline
        self.assertIsNone(self.read("stop"))


class EditedPropertyTest(BotHome):
    """The data source has no last_edited_time property."""

    def setUp(self):
        super().setUp()
        self.gh["items"] = [pr(2, draft=True, body=tracker_url(T1))]
        self.tracker["tickets"] = [ticket(T1, "Not started")]
        self.baseline()
        self.gh["items"] = [pr(2, body=tracker_url(T1)), pr(3)]  # a status drift on T1 and a new ticket_missing
        self.config["fix_status"] = {"github_moved": "auto"}
        self.write_config()
        del self.tracker["schema"]["properties"]["Edited"]
        self.wrapper = os.path.join(SCRIPTS, "automation-precheck.sh")

    def automation(self):
        """One run of the Automation's precheck: 0 wakes the agent."""
        self.script("state.py", "show")  # writes the fixtures
        return subprocess.run([self.wrapper, self.home], capture_output=True, text=True, env=self.env()).returncode

    def test_it_stops_and_asks_the_owner_once_then_runs_when_the_property_is_added(self):
        self.assertEqual(self.automation(), 0)  # wakes the agent to ask the owner
        stop = self.read("stop")
        self.assertEqual((stop["code"], stop["kind"], stop["reported"]), (14, "schema", False))
        self.assertIn("no last edited time property", stop["message"])
        self.assertIn("hidden in the view", stop["message"])
        self.assertEqual(self.script("state.py", "ack-stop").returncode, 0)  # the agent asked
        for _ in range(3):
            self.assertEqual(self.automation(), 1)  # asked once: later runs wake nobody
        self.assertEqual({c["op"] for c in self.calls(self.tr_log)}, {"accounts", "schema"})  # no reads, no writes
        self.assertIsNone(self.read("pending"))

        self.tracker["schema"]["properties"]["Last edited"] = "last_edited_time"
        self.assertEqual(self.automation(), 0)
        self.assertIsNone(self.read("stop"))  # the record of the ask is gone
        self.assertIn(f"ticket_missing:{REPO}#3", {e["key"] for e in self.read("pending")["events"]})
        self.assertEqual([c["payload"]["status"] for c in self.calls(self.tr_log) if c["op"] == "set_status"],
                         ["In review"])


class AppendLinksTest(BotHome):
    """PR 2 is the owner's link to T1, and T1's body lacks its URL."""

    def setUp(self):
        super().setUp()
        self.tracker["tickets"] = [ticket(T1, "In review", updated_at="1"), ticket(T2, "In review", updated_at="1")]
        self.baseline()
        self.config["tracker"]["append_links"] = "true"
        self.write_config()
        self.gh["items"] = [pr(2)]
        self.assertEqual(self.ledger("link", f"{REPO}#2", T1).returncode, 0)

    def appends(self):
        return [c["payload"] for c in self.calls(self.tr_log) if c["op"] == "append"]

    def body_reads(self):
        return [c["payload"]["ids"] for c in self.calls(self.tr_log) if c["op"] == "body"]

    def test_it_writes_the_owner_link_into_the_body_once_and_reads_the_body_again_next_run(self):
        self.assertEqual(self.events(), {})  # the URL is written, so pr_link_missing tells no one
        self.assertEqual(self.appends(), [{"id": T1, "urls": [gh_url(2)]}])
        self.assertEqual(self.read("observed")["appended"][f"{REPO}#2"]["ticket"], T1)
        self.tracker["tickets"][0]["body_urls"] = [gh_url(2)]  # Notion has the section; updated_at kept
        self.assertEqual(self.events(), {})
        self.assertEqual(self.body_reads(), [[T1], [T1]])  # read again though updated_at did not change
        self.assertNotIn(f"pr_link_missing:{T1}:{REPO}#2", self.read("seen")["drifts"])
        self.tracker["tickets"][0].update(body_urls=[], updated_at="2")  # someone removes the section
        self.events()
        self.events()
        self.assertEqual(len(self.appends()), 1)  # never written twice

    def test_a_detect_hook_does_not_run_for_the_drift_an_append_settled(self):
        write_skills(self.home, "example-add-pr-link")
        self.config["hooks"] = {"add-pr-link": {"when": "detect", "kinds": ["pr_link_missing"],
                                                "skill": "example-add-pr-link"}}
        self.write_config()
        self.assertEqual(self.events(), {})
        self.assertEqual(len(self.appends()), 1)

    def test_a_url_still_missing_after_the_append_is_told_once(self):
        self.assertEqual(self.events(), {})  # appended; the body never shows it
        self.assertEqual(list(self.events()), [f"pr_link_missing:{T1}:{REPO}#2"])
        self.assertEqual(self.events(), {})
        self.assertEqual(len(self.appends()), 1)

    def test_it_is_off_unless_the_config_turns_it_on(self):
        del self.config["tracker"]["append_links"]
        self.write_config()
        self.assertIn(f"pr_link_missing:{T1}:{REPO}#2", self.events())
        self.assertEqual(self.appends(), [])

    def test_a_url_already_on_the_ticket_is_not_written(self):
        self.tracker["tickets"][0]["body_urls"] = [gh_url(2)]
        self.assertEqual(self.events(), {})
        self.assertEqual(self.appends(), [])
        self.assertEqual(self.read("observed")["appended"][f"{REPO}#2"]["ticket"], T1)

    def test_an_ai_link_is_not_written(self):
        self.assertEqual(self.ledger("unlink", f"{REPO}#2").returncode, 0)
        self.assertEqual(self.ledger("ai-link", f"{REPO}#2", T1, "same work").returncode, 0)
        self.events()
        self.assertEqual(self.appends(), [])

    def test_a_link_the_owner_moves_is_written_to_the_new_ticket_only(self):
        self.events()
        self.tracker["tickets"][0]["body_urls"] = [gh_url(2)]
        self.assertEqual(self.ledger("link", f"{REPO}#2", T2).returncode, 0)
        self.events()
        self.assertEqual(self.appends(), [{"id": T1, "urls": [gh_url(2)]}, {"id": T2, "urls": [gh_url(2)]}])

    def test_a_dry_run_prints_the_append_and_writes_nothing(self):
        r = self.precheck("--dry-run")
        self.assertIn(f"append {T1} {gh_url(2)}", r.stdout)
        self.assertEqual(self.appends(), [])

    def test_a_failed_append_is_a_note_and_the_next_run_tries_again(self):
        self.tracker["fail"] = {"append": {"kind": "write", "message": "Notion said no"}}
        self.assertIn(f"pr_link_missing:{T1}:{REPO}#2", self.events())
        self.assertIn("Notion said no", " ".join(self.read("last-run")["notes"]))
        self.tracker.pop("fail")
        self.events()
        self.assertEqual(len(self.appends()), 2)


OWNER, OTHER = "a" * 32, "b" * 32


def stamp():
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="microseconds")


class FixStatusHome(BotHome):
    """A baseline with T1 linked to a draft PR, and the steps the status tests take."""

    def setUp(self):
        super().setUp()
        self.config["fix_status"] = {"github_moved": "auto", "owner_changed": "ask", "other_changed": "ask"}
        self.write_config()
        self.tracker["self"] = "AAAAAAAA-" + "a" * 24  # get-self spells it with dashes and capitals
        self.gh["items"] = [pr(2, draft=True)]
        self.tracker["tickets"] = [ticket(T1, "In progress", urls=[gh_url(2)])]
        self.baseline()  # the run records the status it saw: In progress

    def set_fix(self, **modes):
        self.config["fix_status"] = modes
        self.write_config()

    def writes(self):
        return [c["payload"] for c in self.calls(self.tr_log) if c["op"] == "set_status"]

    def written(self):
        return [{k: w[k] for k in ("id", "status")} for w in self.writes()]

    def edit(self, status, by):
        """A person sets the status: the ticket shows it, and the version history has the edit."""
        t = self.tracker["tickets"][0]
        self.tracker.setdefault("edits", []).append({"id": T1, "at": stamp(), "by": by, "from": t["status"],
                                                     "status": status})
        t["status"] = status

    def edit_title(self, by):
        """A person edits another property: the version history has the edit, with no status change."""
        self.tracker.setdefault("edits", []).append({"id": T1, "at": stamp(), "by": by})

    def landed(self, status):
        """harvest's write shows on the ticket; the fake's version history already has it as the owner's edit."""
        self.tracker["tickets"][0]["status"] = status



class FixStatusTest(FixStatusHome):
    """The three causes of a status drift, each set to auto or ask (fix_status)."""

    # GitHub moved on: the status is the one the last run saw

    def test_github_moved_on_auto_writes_set_to_and_tells_nobody(self):
        self.gh["items"] = [pr(2, state="MERGED", merged_at="2026-12-12T00:00:00Z")]
        self.assertEqual(self.events(), {})
        self.assertEqual(self.written(), [{"id": T1, "status": "Done"}])
        record = self.read("observed")["statuses"][T1]
        self.assertEqual(record["status"], "Done")
        self.assertEqual(self.read("last-run")["writes"][f"status_mismatch:{T1}:landed:In progress"]["status"], "Done")

    def test_github_moved_on_ask_writes_nothing(self):
        self.gh["items"] = [pr(2, state="MERGED", merged_at="2026-12-12T00:00:00Z")]
        self.set_fix(github_moved="ask")
        r = self.precheck("--dry-run")
        self.assertIn(f"event ask status_mismatch:{T1}:landed:In progress", r.stdout)
        self.assertNotIn("write ", r.stdout)
        ev = self.events()[f"status_mismatch:{T1}:landed:In progress"]
        self.assertEqual((ev["action"], ev["cause"], ev["set_to"]), ("ask", "github_moved", "Done"))
        self.assertEqual(self.writes(), [])

    # A person changed the status since the last run: the version history says who

    def test_the_owner_changed_it_asks_and_writes_only_after_the_owner_answers_fix(self):
        self.edit("In review", OWNER)
        key = f"status_mismatch:{T1}:draft:In review"
        ev = self.events()[key]
        self.assertEqual((ev["action"], ev["cause"], ev["set_to"]), ("ask", "owner_changed", "In progress"))
        self.assertEqual(self.events(), {})
        self.assertEqual(self.writes(), [])
        self.assertEqual(self.ledger("fix", key).returncode, 0)
        self.assertEqual(self.events(), {})
        self.assertEqual(self.written(), [{"id": T1, "status": "In progress"}])
        self.events()
        self.assertEqual(len(self.writes()), 1)  # Notion still shows In review: the drift is never written again

    def test_an_answer_does_not_carry_over_to_the_same_drift_coming_back(self):
        self.edit("In review", OWNER)
        key = f"status_mismatch:{T1}:draft:In review"
        self.events()
        self.ledger("fix", key)
        self.events()
        self.landed("In progress")  # what harvest wrote: the drift goes away
        self.events()
        self.edit("In review", OWNER)  # the owner sets it again: the same drift, a new question
        ev = self.events()[key]
        self.assertEqual((ev["action"], ev["cause"]), ("ask", "owner_changed"))
        self.assertEqual(len(self.writes()), 1)

    def test_an_answer_given_in_the_second_the_drift_came_back_does_not_carry_over(self):
        self.edit("In review", OWNER)
        key = f"status_mismatch:{T1}:draft:In review"
        self.events()
        self.ledger("fix", key)
        self.edit("In progress", OTHER)  # the drift goes away before the write
        self.events()
        self.edit("In review", OWNER)  # and comes back: a new drift, a new question
        self.events()
        decisions = self.read("decisions")  # as when all of it happens within one second
        decisions["fixes"][key]["at"] = (datetime.datetime.now(datetime.timezone.utc)
                                         .replace(microsecond=0).isoformat())
        with open(os.path.join(self.state, "decisions.json"), "w", encoding="utf-8") as f:
            json.dump(decisions, f)
        self.events()
        self.assertEqual(self.writes(), [])

    def set_action(self, action=None):
        self.config["actions"] = {"status_mismatch": action} if action else {}
        self.write_config()

    def test_a_drift_reported_again_after_ignore_keeps_its_cause_and_asks_anew(self):
        self.edit("In review", OWNER)
        key = f"status_mismatch:{T1}:draft:In review"
        self.events()
        self.assertEqual(self.ledger("fix", key).returncode, 0)
        self.set_action("ignore")
        self.assertEqual(self.events(), {})
        self.assertEqual(self.ledger("fix", key).returncode, 2)  # nobody is asked about an ignored drift
        self.set_action()
        ev = self.events()[key]
        self.assertEqual((ev["action"], ev["cause"]), ("ask", "owner_changed"))
        self.assertEqual(self.events(), {})
        self.assertEqual(self.writes(), [])  # the answer from before the ignore does not answer the new ask
        self.assertEqual(self.ledger("fix", key).returncode, 0)
        self.assertEqual(self.events(), {})
        self.assertEqual(self.written(), [{"id": T1, "status": "In progress"}])

    def test_a_drift_that_appears_while_ignored_is_reported_with_the_cause_it_appeared_with(self):
        self.set_action("ignore")
        self.edit("In review", OWNER)
        self.assertEqual(self.events(), {})
        self.assertEqual(self.events(), {})
        self.set_action()
        ev = self.events()[f"status_mismatch:{T1}:draft:In review"]
        self.assertEqual((ev["action"], ev["cause"]), ("ask", "owner_changed"))
        self.assertEqual(self.writes(), [])

    def test_the_owner_answering_keep_writes_nothing(self):
        self.edit("In review", OWNER)
        key = f"status_mismatch:{T1}:draft:In review"
        self.assertIn(key, self.events())
        self.assertEqual(self.ledger("keep", key).returncode, 0)
        self.assertEqual(self.events(), {})
        self.assertEqual(self.writes(), [])
        self.assertEqual(self.ledger("fix", f"ticket_missing:{REPO}#2").returncode, 2)

    def test_the_owner_changed_it_auto_writes_and_takes_no_answer(self):
        self.edit("In review", OWNER)
        self.set_fix(owner_changed="auto")
        key = f"status_mismatch:{T1}:draft:In review"
        self.assertEqual(self.events(), {})
        self.assertEqual(self.written(), [{"id": T1, "status": "In progress"}])
        self.assertEqual(self.ledger("fix", key).returncode, 2)  # nobody was asked about it
        self.assertNotIn(key, (self.read("decisions") or {}).get("fixes") or {})

    def test_a_cause_fix_status_leaves_out_is_asked(self):
        self.set_fix(github_moved="auto")
        self.edit("In review", OWNER)
        ev = self.events()[f"status_mismatch:{T1}:draft:In review"]
        self.assertEqual((ev["action"], ev["cause"]), ("ask", "owner_changed"))
        self.assertEqual(self.writes(), [])

    def test_someone_else_changed_it(self):
        self.edit("In review", OTHER)
        ev = self.events()[f"status_mismatch:{T1}:draft:In review"]
        self.assertEqual((ev["action"], ev["cause"]), ("ask", "other_changed"))
        self.edit("Done", OTHER)
        self.set_fix(other_changed="auto", owner_changed="ask")
        self.assertEqual(self.events(), {})
        self.assertEqual(self.written(), [{"id": T1, "status": "In progress"}])

    def test_an_edit_of_another_property_alone_is_not_a_person_changing_the_status(self):
        self.edit_title(OTHER)  # the version history has an edit, but not of the status
        self.gh["items"] = [pr(2, state="MERGED", merged_at="2026-12-12T00:00:00Z")]
        self.assertEqual(self.events(), {})
        self.assertEqual(self.written(), [{"id": T1, "status": "Done"}])

    # Undecidable causes take the safe side

    def test_a_ticket_with_no_earlier_status_is_asked(self):
        self.gh["items"] = [pr(2, draft=True), pr(3)]
        self.tracker["tickets"].append(ticket(T2, "Not started", urls=[gh_url(3)]))
        ev = self.events()[f"status_mismatch:{T2}:open_pr:Not started"]
        self.assertEqual((ev["action"], ev["cause"], ev["cause_detail"]),
                         ("ask", "unknown", "no status from an earlier run"))
        self.assertEqual(self.writes(), [])


    def test_without_the_version_history_a_changed_status_is_asked_even_under_auto(self):
        self.set_fix(github_moved="auto", owner_changed="auto", other_changed="auto")
        self.tracker["history_unreadable"] = "You need edit access to read this page's history."
        self.edit("In review", OWNER)
        ev = self.events()[f"status_mismatch:{T1}:draft:In review"]
        self.assertEqual((ev["action"], ev["cause_detail"]), (
            "ask", "the version history cannot be read: You need edit access to read this page's history."))
        self.assertEqual(self.writes(), [])
        self.assertIn("cannot read the version history", " ".join(self.read("last-run")["notes"]))

    def test_a_version_history_that_does_not_reach_back_to_the_last_run_is_asked(self):
        self.edit("In review", OWNER)
        self.tracker["history_from"] = stamp()  # Notion reads no further back than now, after the last run
        ev = self.events()[f"status_mismatch:{T1}:draft:In review"]
        self.assertEqual((ev["action"], ev["cause_detail"]),
                         ("ask", "the version history does not reach back to the last run"))

    def test_a_failing_history_call_is_asked_and_does_not_stop_the_run(self):
        self.tracker["fail"] = {"history": {"kind": "connector", "message": "app-server exited"}}
        self.edit("In review", OTHER)
        ev = self.events()[f"status_mismatch:{T1}:draft:In review"]
        self.assertEqual((ev["action"], ev["cause"]), ("ask", "unknown"))
        self.assertIsNone(self.read("stop"))

    def test_the_owner_and_someone_else_both_editing_is_asked(self):
        self.set_fix(github_moved="auto", owner_changed="auto", other_changed="auto")
        self.edit("In review", OWNER)
        self.edit_title(OTHER)  # someone else edited another property in the same span
        ev = self.events()[f"status_mismatch:{T1}:draft:In review"]
        self.assertEqual((ev["action"], ev["cause_detail"]),
                         ("ask", "the owner and someone else both edited the ticket since the last run"))
        self.assertEqual(self.writes(), [])

    def test_a_status_the_version_history_does_not_show_changing_is_asked(self):
        self.tracker["tickets"][0]["status"] = "In review"  # no edit in the version history says so
        ev = self.events()[f"status_mismatch:{T1}:draft:In review"]
        self.assertEqual((ev["action"], ev["cause_detail"]),
                         ("ask", "the version history shows no change to this status since the last run"))

    def test_the_history_is_read_only_when_a_status_changed(self):
        self.gh["items"] = [pr(2, state="MERGED", merged_at="2026-12-12T00:00:00Z")]
        self.events()  # GitHub moved on: no person to name
        self.assertNotIn("history", [c["op"] for c in self.calls(self.tr_log)])
        self.landed("Done")
        self.edit("In review", OTHER)
        self.events()
        self.assertEqual([c["op"] for c in self.calls(self.tr_log)].count("history"), 1)

    # harvest's own write is the owner's edit in Notion, but never counts as the owner's change

    def test_harvests_own_write_is_not_the_owner_changing_the_status(self):
        self.gh["items"] = [pr(2, state="MERGED", merged_at="2026-12-12T00:00:00Z")]
        self.events()
        self.landed("Done")
        self.gh["items"] = [pr(2, state="MERGED", merged_at="2026-12-12T00:00:00Z"), pr(4)]
        self.tracker["tickets"][0]["urls"].append(gh_url(4))
        self.assertEqual(self.events(), {})  # GitHub moved on again: auto, not the owner's ask
        self.assertEqual(self.written(), [{"id": T1, "status": "Done"}, {"id": T1, "status": "In review"}])

    def test_someone_else_setting_it_back_right_after_harvests_write_is_someone_else(self):
        self.gh["items"] = [pr(2, state="MERGED", merged_at="2026-12-12T00:00:00Z")]
        self.events()
        self.landed("Done")
        self.edit("Archived", OTHER)  # before the next run: harvest's own edit is before what it reads now
        ev = self.events()[f"status_mismatch:{T1}:landed:Archived"]
        self.assertEqual((ev["action"], ev["cause"]), ("ask", "other_changed"))

    # Failure and dry runs

    def test_a_failed_write_is_reported_once_and_never_retried(self):
        self.tracker["fail"] = {"set_status": {"kind": "write", "message": "validation error"}}
        self.gh["items"] = [pr(2, state="MERGED", merged_at="2026-12-12T00:00:00Z")]
        key = f"status_mismatch:{T1}:landed:In progress"
        ev = self.events()[key]
        self.assertEqual(ev["action"], "notify")
        self.assertIn("validation error", ev["not_fixed"])
        self.assertEqual(self.ledger("fix", key).returncode, 2)  # told, not asked: no answer to record
        self.assertEqual(self.read("observed")["statuses"][T1]["status"], "In progress")
        self.assertEqual(self.events(), {})
        self.assertEqual(len(self.writes()), 1)

    def test_a_failed_write_after_the_owner_answered_fix_is_reported(self):
        self.edit("In review", OWNER)
        key = f"status_mismatch:{T1}:draft:In review"
        self.events()
        self.ledger("fix", key)
        self.tracker["fail"] = {"set_status": {"kind": "write", "message": "no access"}}
        ev = self.events()[key]
        self.assertEqual((ev["action"], ev["cause"]), ("notify", "owner_changed"))
        self.assertIn("no access", ev["not_fixed"])

    # Timing: a person edits the ticket between harvest's read and its write, or before the owner answers

    def test_a_status_that_moved_before_the_write_is_not_written_and_is_decided_again(self):
        self.gh["items"] = [pr(2, state="MERGED", merged_at="2026-12-12T00:00:00Z")]
        self.tracker["moved"] = {T1: "In review"}  # someone set In review after the list was read
        self.assertEqual(self.events(), {})
        self.assertEqual(self.writes(), [{"id": T1, "status": "Done", "from": "In progress"}])
        self.assertNotIn(f"status_mismatch:{T1}:landed:In progress", self.read("seen")["drifts"])
        self.assertIn("not written, the next run decides again", " ".join(self.read("last-run")["notes"]))
        del self.tracker["moved"]
        self.edit("In review", OTHER)  # the next run reads it: a person changed it, so it asks
        ev = self.events()[f"status_mismatch:{T1}:landed:In review"]
        self.assertEqual((ev["action"], ev["cause"]), ("ask", "other_changed"))
        self.assertEqual(len(self.writes()), 1)

    # the Gap row of .claude/skills/harvest-status-writes/expected.tsv: Notion has no conditional write
    @unittest.expectedFailure
    def test_a_status_set_between_the_read_again_and_the_write_is_not_lost_silently(self):
        self.gh["items"] = [pr(2, state="MERGED", merged_at="2026-12-12T00:00:00Z")]
        self.tracker["edit_at_write"] = {"by": OTHER, "status": "Archived", "when": "before"}
        self.assertEqual(self.events(), {})
        del self.tracker["edit_at_write"]
        self.landed("Done")  # harvest's write lands last, over Archived
        self.assertTrue(self.events(), "Archived was overwritten with Done, and nobody was told")

    def test_a_status_set_between_the_write_and_its_record_names_no_one(self):
        # HarvestStatus.tla's counterexample when FixCause does not check that the history shows the status:
        # the write's record time misses the owner's edit, and the edit after the record is someone else's
        self.gh["items"] = [pr(2, state="MERGED", merged_at="2026-12-12T00:00:00Z")]
        self.tracker["edit_at_write"] = {"by": OWNER, "status": "Archived", "when": "after"}
        self.assertEqual(self.events(), {})
        del self.tracker["edit_at_write"]
        self.landed("Archived")
        self.edit_title(OTHER)
        ev = self.events()[f"status_mismatch:{T1}:landed:Archived"]
        self.assertEqual((ev["action"], ev["cause"], ev.get("cause_detail")),
                         ("ask", "unknown", "the version history shows no change to this status since the last run"))

    def test_an_answer_given_after_the_status_changed_is_not_acted_on(self):
        self.config["status_map"]["all_closed"] = {"allowed": ["Archived"], "set_to": "Archived"}
        self.edit("In review", OWNER)
        self.gh["items"] = [pr(2, state="CLOSED")]
        self.set_fix(github_moved="ask", owner_changed="ask", other_changed="ask")
        key = next(k for k in self.events() if k.startswith("all_prs_closed:"))
        self.edit("Not started", OTHER)  # changed again before the owner answered
        self.assertEqual(self.ledger("fix", key).returncode, 0)
        self.assertEqual(self.read("decisions")["fixes"][key]["status"], "In review")
        ev = self.events()[key]
        self.assertEqual(ev["action"], "ask")  # asked again, about the status as it is now
        self.assertIn("is now 'Not started' -> 'Archived'", ev["answer_outdated"])
        self.assertEqual(self.writes(), [])
        self.assertNotIn(key, self.events())  # told once
        self.assertEqual(self.ledger("fix", key).returncode, 0)
        self.assertEqual(self.events(), {})
        self.assertEqual(self.writes(), [{"id": T1, "status": "Archived", "from": "Not started"}])

    def test_an_answer_whose_drift_went_away_with_a_status_change_is_asked_again(self):
        self.edit("In review", OWNER)
        key = f"status_mismatch:{T1}:draft:In review"
        self.assertIn(key, self.events())
        self.edit("Done", OTHER)  # changed again before the owner answered: the drift's key changes with it
        self.assertEqual(self.ledger("fix", key).returncode, 0)
        events = self.events()
        self.assertNotIn(key, events)
        ev = events[f"status_mismatch:{T1}:draft:Done"]
        self.assertEqual((ev["action"], ev["cause"]), ("ask", "other_changed"))
        self.assertIn("is now 'Done' -> 'In progress'", ev["answer_outdated"])
        self.assertEqual(self.writes(), [])
        self.edit("Archived", OTHER)
        self.assertNotIn("answer_outdated", self.events()[f"status_mismatch:{T1}:draft:Archived"])  # told once

    def test_a_write_is_kept_through_a_run_that_could_not_read_its_ticket(self):
        self.config["status_map"]["all_closed"] = {"allowed": ["Archived"], "set_to": "Archived"}
        self.edit("In review", OWNER)
        self.gh["items"] = [pr(2, state="CLOSED")]
        self.set_fix(github_moved="ask", owner_changed="ask", other_changed="ask")
        key = next(k for k in self.events() if k.startswith("all_prs_closed:"))
        self.ledger("fix", key)
        self.assertEqual(self.events(), {})
        self.edit("Archived", OWNER)  # what harvest wrote
        self.tracker["tickets"] = [ticket(f"{i:032x}", "Done") for i in range(4, 104)] + self.tracker["tickets"]
        self.tracker["budget_pages"] = 1  # T1 is past the time budget
        self.events()
        del self.tracker["budget_pages"]
        self.assertEqual(self.events(), {})
        self.assertEqual(len(self.writes()), 1)

    def test_a_run_that_dies_after_its_write_neither_writes_nor_asks_again(self):
        self.config["status_map"]["all_closed"] = {"allowed": ["Archived"], "set_to": "Archived"}
        self.write_config()
        self.tracker["kill_after_write"] = True
        self.gh["items"] = [pr(2, state="CLOSED")]
        self.precheck()
        self.assertEqual(self.written(), [{"id": T1, "status": "Archived"}])
        del self.tracker["kill_after_write"]
        self.landed("Archived")
        self.set_fix(github_moved="auto", owner_changed="auto", other_changed="ask")
        self.assertEqual(self.events(), {})
        self.assertEqual(len(self.writes()), 1)

    def test_a_run_that_dies_before_notion_takes_the_write_writes_on_the_next_run(self):
        self.write_config()
        self.tracker.update(kill_after_write=True, write_lost=True)
        self.gh["items"] = [pr(2, state="MERGED", merged_at="2026-12-12T00:00:00Z")]
        self.precheck()
        del self.tracker["kill_after_write"], self.tracker["write_lost"]  # Notion shows In progress: never landed
        self.assertEqual(self.events(), {})
        self.assertEqual(self.written(), [{"id": T1, "status": "Done"}] * 2)
        self.assertEqual(self.read("observed")["statuses"][T1]["status"], "Done")

    # Crashes and overlapping runs

    def test_a_run_that_dies_between_its_state_files_does_not_take_its_own_ask_for_github_moving_on(self):
        self.edit("In review", OWNER)
        key = f"status_mismatch:{T1}:draft:In review"
        r = self.precheck_dying_after("seen.json:2", "observed.json")  # the seen.json of save
        self.assertEqual(r.returncode, -signal.SIGKILL, r.stdout + r.stderr)
        ev = {e["key"]: e for e in self.read("pending")["events"]}[key]  # written before the state files
        self.assertEqual((ev["action"], ev["cause"]), ("ask", "owner_changed"))
        os.remove(os.path.join(self.state, "pending.json"))  # the agent took it
        self.assertEqual(self.events(), {})
        self.assertEqual(self.writes(), [])

    def test_a_drift_that_went_away_while_a_run_died_after_pending_is_told_when_it_comes_back(self):
        self.gh["items"] = [pr(2, state="MERGED", merged_at="2026-12-12T00:00:00Z")]
        self.tracker["fail"] = {"set_status": {"kind": "write", "message": "validation error"}}
        key = f"status_mismatch:{T1}:landed:In progress"
        self.assertIn("validation error", self.events()[key]["not_fixed"])
        del self.tracker["fail"]
        self.edit("In review", OTHER)
        r = self.precheck_dying_after("pending.json")  # it tells the In review drift, then dies
        self.assertEqual(r.returncode, -signal.SIGKILL, r.stdout + r.stderr)
        self.assertIn(f"status_mismatch:{T1}:landed:In review", {e["key"] for e in self.read("pending")["events"]})
        os.remove(os.path.join(self.state, "pending.json"))  # the agent took it
        self.edit("In progress", OTHER)  # back to the drift the owner was told about before
        self.assertIn(key, self.events())

    def test_a_status_changed_after_a_write_whose_run_died_is_not_written_again(self):
        self.write_config()
        self.tracker["kill_after_write"] = True
        self.gh["items"] = [pr(2, state="MERGED", merged_at="2026-12-12T00:00:00Z")]
        self.precheck()
        del self.tracker["kill_after_write"]
        self.landed("Done")
        self.edit("In progress", OTHER)  # after harvest wrote Done, someone set it back
        ev = self.events()[f"status_mismatch:{T1}:landed:In progress"]
        # the same as a write that never landed and an edit of another property, so it names no one
        self.assertEqual((ev["action"], ev["cause"]), ("ask", "unknown"))
        self.assertEqual(len(self.writes()), 1)

    def test_a_run_that_dies_after_a_failed_write_keeps_the_write_that_landed_before_it(self):
        self.set_fix(github_moved="auto", owner_changed="auto", other_changed="ask")
        self.gh["items"] = [pr(2, state="MERGED", merged_at="2026-12-12T00:00:00Z")]
        self.assertEqual(self.events(), {})
        self.landed("Done")
        self.edit("In progress", OWNER)  # the owner sets it back: under auto, harvest writes Done again
        self.tracker["fail"] = {"set_status": {"kind": "write", "message": "validation error"}}
        r = self.precheck_dying_after("last-run.json")  # the write failed; the run dies before it tells anyone
        self.assertEqual(r.returncode, -signal.SIGKILL, r.stdout + r.stderr)
        del self.tracker["fail"]
        self.assertEqual(self.events(), {})
        self.assertEqual(self.written(), [{"id": T1, "status": "Done"}] * 3)  # tried again, not left as it is

    def test_a_run_that_dies_before_notion_takes_a_write_keeps_the_write_that_landed_before_it(self):
        self.set_fix(github_moved="auto", owner_changed="auto", other_changed="ask")
        self.gh["items"] = [pr(2, state="MERGED", merged_at="2026-12-12T00:00:00Z")]
        self.assertEqual(self.events(), {})
        self.landed("Done")
        self.edit("In progress", OWNER)
        self.tracker.update(kill_after_write=True, write_lost=True)
        self.precheck()
        del self.tracker["kill_after_write"], self.tracker["write_lost"]  # Notion still shows In progress
        self.assertEqual(self.events(), {})
        self.assertEqual(self.written(), [{"id": T1, "status": "Done"}] * 3)

    def test_a_write_whose_failure_may_have_landed_stays_pending_through_a_run_that_dies(self):
        self.gh["items"] = [pr(2, state="MERGED", merged_at="2026-12-12T00:00:00Z")]
        self.tracker["fail"] = {"set_status": {"kind": "connector", "message": "timed out"}}  # Notion may have it
        r = self.precheck_dying_after("last-run.json")
        self.assertEqual(r.returncode, -signal.SIGKILL, r.stdout + r.stderr)
        del self.tracker["fail"]
        self.edit("Done", OWNER)  # it had landed: harvest's edit, as the owner
        self.edit("In progress", OTHER)  # a person sets it back
        ev = self.events()[f"status_mismatch:{T1}:landed:In progress"]
        self.assertEqual((ev["action"], ev["cause"]), ("ask", "unknown"))
        self.assertEqual(len(self.writes()), 1)

    def test_a_pending_write_is_dropped_once_its_ticket_leaves_the_view(self):
        self.gh["items"] = [pr(2, state="MERGED", merged_at="2026-12-12T00:00:00Z")]
        self.tracker["kill_after_write"] = True
        self.precheck()
        del self.tracker["kill_after_write"]
        self.landed("Done")
        self.tracker["tickets"][0]["in_view"] = False  # a view that leaves Done out
        self.events()
        self.assertNotIn("pending", self.read("observed"))

    def test_a_status_set_after_a_failed_write_whose_run_died_is_not_taken_for_harvests(self):
        self.edit("In review", OTHER)
        key = f"status_mismatch:{T1}:draft:In review"
        self.events()
        self.ledger("fix", key)
        self.tracker["fail"] = {"set_status": {"kind": "write", "message": "no access"}}
        r = self.precheck_dying_after("last-run.json")  # the write of In progress failed; the run dies
        self.assertEqual(r.returncode, -signal.SIGKILL, r.stdout + r.stderr)
        del self.tracker["fail"]
        self.edit("In progress", OTHER)  # what harvest tried to write, set by a person
        self.gh["items"] = [pr(2, state="MERGED", merged_at="2026-12-12T00:00:00Z")]
        ev = self.events()[f"status_mismatch:{T1}:landed:In progress"]
        self.assertEqual((ev["action"], ev["cause"]), ("ask", "other_changed"))
        self.assertEqual(len(self.writes()), 1)

    def test_an_edit_after_a_write_whose_run_died_before_sending_it_names_no_one(self):
        self.gh["items"] = [pr(2, state="MERGED", merged_at="2026-12-12T00:00:00Z")]
        r = self.precheck_dying_after("observed.json")  # the pending record, before set_status
        self.assertEqual(r.returncode, -signal.SIGKILL, r.stdout + r.stderr)
        self.assertEqual(self.writes(), [])
        self.edit_title(OTHER)  # the status is still the one before the write
        ev = self.events()[f"status_mismatch:{T1}:landed:In progress"]
        self.assertEqual((ev["action"], ev["cause"], ev["cause_detail"]),
                         ("ask", "unknown", "the write may not have landed, or someone set it back"))
        self.assertEqual(self.writes(), [])
        self.assertNotIn("uncertain", self.read("observed")["statuses"][T1])

    def test_an_owners_edit_whose_write_never_landed_keeps_its_cause(self):
        self.set_fix(github_moved="ask", owner_changed="auto", other_changed="ask")
        self.edit("In review", OWNER)
        r = self.precheck_dying_after("observed.json")  # the pending record, before set_status
        self.assertEqual(r.returncode, -signal.SIGKILL, r.stdout + r.stderr)
        self.assertEqual(self.writes(), [])
        self.assertEqual(self.events(), {})  # the owner's edit, under auto: written, not asked as GitHub moving on
        self.assertEqual(self.written(), [{"id": T1, "status": "In progress"}])

    def test_a_run_waits_for_no_other_run_and_writes_nothing_while_one_holds_the_state(self):
        self.gh["items"] = [pr(2, state="MERGED", merged_at="2026-12-12T00:00:00Z")]
        with open(os.path.join(self.state, "precheck.lock"), "a") as held:
            fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
            r = self.precheck()
            self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
            self.assertIn("busy", r.stdout)
            self.assertEqual(self.calls(self.tr_log) if os.path.exists(self.tr_log) else [], [])
        self.assertEqual(self.events(), {})
        self.assertEqual(self.written(), [{"id": T1, "status": "Done"}])

    def test_a_write_changed_back_before_the_next_run_is_a_new_drift(self):
        self.gh["items"] = [pr(2, state="MERGED", merged_at="2026-12-12T00:00:00Z")]
        self.assertEqual(self.events(), {})
        self.landed("Done")
        self.edit("In progress", OTHER)  # someone set it back before harvest ran again
        ev = self.events()[f"status_mismatch:{T1}:landed:In progress"]
        self.assertEqual((ev["action"], ev["cause"]), ("ask", "other_changed"))
        self.assertEqual(len(self.writes()), 1)

    def test_dry_run_prints_the_write_and_writes_nothing(self):
        self.gh["items"] = [pr(2, state="MERGED", merged_at="2026-12-12T00:00:00Z")]
        r = self.precheck("--dry-run")
        self.assertIn(f"write status_mismatch:{T1}:landed:In progress -> 'Done' (github_moved)", r.stdout)
        self.assertEqual(self.writes(), [])

    def test_all_prs_closed_writes_the_set_to_of_all_closed(self):
        self.config["status_map"]["all_closed"] = {"allowed": ["Archived"], "set_to": "Archived"}
        self.write_config()
        self.gh["items"] = [pr(2, state="CLOSED")]
        self.assertEqual(self.events(), {})
        self.assertEqual(self.written(), [{"id": T1, "status": "Archived"}])  # one write for both drifts
        observed = self.read("observed")["writes"]
        self.assertEqual(sorted(k.split(":")[0] for k in observed), ["all_prs_closed", "status_mismatch"])

    def test_a_drift_with_no_set_to_is_notify(self):
        self.gh["items"] = [pr(2, state="CLOSED")]
        ev = next(e for k, e in self.events().items() if k.startswith("all_prs_closed:"))
        self.assertEqual(ev["action"], "notify")
        self.assertNotIn("cause", ev)
        self.assertEqual(self.writes(), [])



class OtherTicketsTest(FixStatusHome):
    """FixStatusTest with a second ticket in the view, whose status record is from another time than T1's: each
    ticket's version history starts at its own record's time."""

    def setUp(self):
        BotHome.setUp(self)
        self.config["fix_status"] = {"github_moved": "auto", "owner_changed": "ask", "other_changed": "ask"}
        self.write_config()
        self.tracker["self"] = "AAAAAAAA-" + "a" * 24
        self.gh["items"] = [pr(2, draft=True)]
        self.tracker["tickets"] = [ticket(T1, "In progress", urls=[gh_url(2)]), ticket(T2, "Not started")]
        self.baseline()

    def test_someone_else_setting_it_back_after_harvests_write_is_someone_else(self):
        self.gh["items"] = [pr(2, state="MERGED", merged_at="2026-12-12T00:00:00Z")]
        self.events()
        self.landed("Done")
        self.edit("Archived", OTHER)
        ev = self.events()[f"status_mismatch:{T1}:landed:Archived"]
        self.assertEqual((ev["action"], ev["cause"]), ("ask", "other_changed"))

    def test_a_lost_write_after_an_edit_before_its_run_is_written_again(self):
        self.edit_title(OTHER)  # before the run that dies
        self.write_config()
        self.tracker.update(kill_after_write=True, write_lost=True)
        self.gh["items"] = [pr(2, state="MERGED", merged_at="2026-12-12T00:00:00Z")]
        self.precheck()
        del self.tracker["kill_after_write"], self.tracker["write_lost"]
        self.assertEqual(self.events(), {})
        self.assertEqual(self.written(), [{"id": T1, "status": "Done"}] * 2)


def write_skills(home, *names):
    for name in names:
        os.makedirs(os.path.join(home, "skills", name))
        with open(os.path.join(home, "skills", name, "SKILL.md"), "w", encoding="utf-8") as f:
            f.write(f"# {name}\n")


def skill_home(*skills):
    """A bot home holding these skill folders, removed after the test."""
    home = tempfile.mkdtemp(prefix="harvest-skills.")
    write_skills(home, *skills)
    return home


EXAMPLE_SKILLS = ("example-create-ticket", "example-announce", "example-draft-status-fix", "example-add-pr-link",
                  "example-keep-one-link")


class ExampleConfigTest(unittest.TestCase):
    def setUp(self):
        self.home = skill_home(*EXAMPLE_SKILLS)
        self.addCleanup(shutil.rmtree, self.home)

    def test_the_example_config_parses(self):
        sys.path.insert(0, SCRIPTS)
        import harvest
        with open(os.path.join(AUTOMATION, "config.example.yaml"), encoding="utf-8") as f:
            cfg = harvest.parse_config(harvest.parse_yaml(f.read()), self.home)
        self.assertEqual(cfg.repositories[0].name, "example-org/example-app")
        self.assertTrue(set(cfg.actions.values()) <= {"notify", "ignore"})
        self.assertEqual(cfg.fix_status, {"github_moved": "auto", "owner_changed": "ask", "other_changed": "ask"})
        self.assertEqual({h.name: (h.when, h.skill, h.then) for h in cfg.hooks.values()},
                         {"create-ticket": ("answer", "example-create-ticket", "announce-ticket"),
                          "announce-ticket": ("after_hook", "example-announce", ""),
                          "draft-status-fix": ("after_write", "example-draft-status-fix", "announce-status-fix"),
                          "announce-status-fix": ("after_hook", "example-announce", ""),
                          "keep-one-link": ("answer", "example-keep-one-link", ""),
                          "add-pr-link": ("detect", "example-add-pr-link", "")})
        self.assertEqual({h.name: h.ask_hint for h in cfg.hooks.values() if h.ask_hint},
                         {"keep-one-link": "Recommend the candidate ticket whose title and status fit the PR, "
                                           "and say why"})
        self.assertEqual([(i.label, i.user, i.kinds) for i in cfg.ignored_setters],
                         [("teammate", "0" * 32, ("status_mismatch",))])

    def test_append_links_is_off_by_default_and_takes_only_true_or_false(self):
        sys.path.insert(0, SCRIPTS)
        import harvest
        config = base_config("./tracker")
        self.assertFalse(harvest.parse_config(config, "/bot").append_links)
        config["tracker"]["append_links"] = "true"
        self.assertTrue(harvest.parse_config(config, "/bot").append_links)
        config["tracker"]["append_links"] = "yes"
        with self.assertRaises(harvest.ConfigError) as e:
            harvest.parse_config(config, "/bot")
        self.assertIn("tracker.append_links: must be true or false", str(e.exception))

    def test_the_notion_adapter_needs_a_view_url_and_another_adapter_takes_any(self):
        sys.path.insert(0, SCRIPTS)
        import harvest
        config = base_config("./tracker")
        config["tracker"]["scope"]["view_url"] = "board-7"
        self.assertEqual(harvest.parse_config(config, "/bot").view_url, "board-7")
        config["tracker"]["adapter"] = "notion-codex"
        with self.assertRaises(harvest.ConfigError) as e:
            harvest.parse_config(config, "/bot")
        self.assertIn("tracker.scope.view_url: not a Notion view URL", str(e.exception))
        for url in (VIEW, "https://www.notion.so/" + "a" * 32 + "?v=" + "b" * 32,
                    "https://app.notion.com/p/" + "a" * 32 + "?v=" + "b" * 32 + "&pvs=4"):
            config["tracker"]["scope"]["view_url"] = url
            self.assertEqual(harvest.parse_config(config, "/bot").view_url, url)
        del config["tracker"]["scope"]
        with self.assertRaises(harvest.ConfigError) as e:
            harvest.parse_config(config, "/bot")
        self.assertIn("tracker.scope.view_url: missing", str(e.exception))

    def test_flow_style_lists_parse_like_block_lists(self):
        sys.path.insert(0, SCRIPTS)
        import harvest
        with open(os.path.join(AUTOMATION, "config.example.yaml"), encoding="utf-8") as f:
            text = f.read()
        block = harvest.parse_config(harvest.parse_yaml(text), self.home)
        flow = text.replace('landed_bases:                       # A PR merged into a branch that matches one of these regexes has landed\n'
                            '  - "^main$"\n  - "^release/.+$"\n', 'landed_bases: ["^main$", \'^release/.+$\']\n')
        flow = flow.replace('    # exclude_prs:', '    exclude_prs: []\n    #')
        self.assertNotEqual(flow, text)
        self.assertEqual(harvest.parse_config(harvest.parse_yaml(flow), self.home), block)


class HookConfigTest(unittest.TestCase):
    """What parse_config refuses in hooks, ignored_setters, actions, and the reserved keys (exit 10)."""

    def setUp(self):
        sys.path.insert(0, SCRIPTS)
        import harvest
        self.harvest = harvest
        self.home = skill_home("example-create-ticket", "example-announce")
        self.addCleanup(shutil.rmtree, self.home)

    def problems(self, **extra):
        config = dict(base_config("./tracker"), **extra)
        with self.assertRaises(self.harvest.ConfigError) as e:
            self.harvest.parse_config(config, self.home)
        return str(e.exception)

    def hook(self, **fields):
        return dict({"when": "answer", "kinds": ["ticket_missing"], "option": "Create a ticket",
                     "skill": "example-create-ticket"}, **fields)

    def test_a_good_hook_chain_parses(self):
        config = dict(base_config("./tracker"), hooks={
            "create-ticket": self.hook(then="announce", args={"milestone": "2027-Q1", "labels": ["a", "b"]}),
            "announce": {"when": "after_hook", "option": "Post it", "skill": "example-announce"}})
        hooks = self.harvest.parse_config(config, self.home).hooks
        self.assertEqual(hooks["create-ticket"].args, {"milestone": "2027-Q1", "labels": ["a", "b"]})
        self.assertEqual(hooks["announce"].kinds, ())

    def test_ask_hint_is_for_the_hooks_that_offer_an_option(self):
        after = {"when": "after_hook", "option": "Post it", "skill": "example-announce", "ask_hint": "Post it when done"}
        config = dict(base_config("./tracker"), hooks={
            "create-ticket": self.hook(ask_hint="Recommend this when no ticket exists", then="announce"),
            "announce": after, "plain": self.hook()})
        hooks = self.harvest.parse_config(config, self.home).hooks
        self.assertEqual((hooks["create-ticket"].ask_hint, hooks["announce"].ask_hint, hooks["plain"].ask_hint),
                         ("Recommend this when no ticket exists", "Post it when done", ""))
        for when, extra in (("after_write", {}), ("detect", {"kinds": ["pr_link_missing"]})):
            self.assertIn(f"hooks.w.ask_hint: an {when} hook runs on its own; it offers no option",
                          self.problems(hooks={"w": dict({"when": when, "skill": "example-announce",
                                                          "ask_hint": "x"}, **extra)}))
        self.assertIn("hooks.h.ask_hint: must be a string", self.problems(hooks={"h": self.hook(ask_hint=["x"])}))

    def test_a_missing_skill_folder(self):
        self.assertIn("hooks.h.skill: " + os.path.join(self.home, "skills", "nowhere", "SKILL.md") + " does not exist",
                      self.problems(hooks={"h": self.hook(skill="nowhere")}))

    def test_a_detect_hook_takes_kinds_that_are_not_status_or_ai_links_and_no_option(self):
        config = dict(base_config("./tracker"), hooks={
            "add-link": {"when": "detect", "kinds": ["pr_link_missing"], "skill": "example-create-ticket",
                         "then": "announce"},
            "announce": {"when": "after_hook", "option": "Post it", "skill": "example-announce"}})
        hook = self.harvest.parse_config(config, self.home).hooks["add-link"]
        self.assertEqual((hook.when, hook.kinds, hook.option), ("detect", ("pr_link_missing",), ""))
        for kind in ("status_mismatch", "all_prs_closed", "link_ai_unconfirmed"):
            self.assertIn(f"hooks.d.kinds: {kind} is not one of ticket_missing,",
                          self.problems(hooks={"d": {"when": "detect", "kinds": [kind], "skill": "example-announce"}}))
        self.assertIn("hooks.d.kinds: list at least one drift kind",
                      self.problems(hooks={"d": {"when": "detect", "skill": "example-announce"}}))
        self.assertIn("hooks.d.option: an detect hook runs on its own; it has no option",
                      self.problems(hooks={"d": self.hook(when="detect", kinds=["pr_link_missing"])}))

    def test_an_after_write_hook_takes_fixable_kinds_and_no_option(self):
        after = {"when": "after_hook", "option": "Post it", "skill": "example-announce"}
        config = dict(base_config("./tracker"), hooks={
            "tell": {"when": "after_write", "skill": "example-create-ticket", "then": "announce"},
            "closed": {"when": "after_write", "kinds": ["all_prs_closed"], "skill": "example-create-ticket"},
            "announce": after})
        hooks = self.harvest.parse_config(config, self.home).hooks
        self.assertEqual((hooks["tell"].kinds, hooks["tell"].option), (("status_mismatch", "all_prs_closed"), ""))
        self.assertEqual(hooks["closed"].kinds, ("all_prs_closed",))
        self.assertIn("hooks.w.option: an after_write hook runs on its own; it has no option",
                      self.problems(hooks={"w": {"when": "after_write", "option": "Tell", "skill": "example-announce"}}))
        self.assertIn("hooks.w.kinds: ticket_missing is not one of status_mismatch, all_prs_closed",
                      self.problems(hooks={"w": {"when": "after_write", "kinds": ["ticket_missing"],
                                                 "skill": "example-announce"}}))
        self.assertIn("hooks.h.then: w is not an after_hook hook", self.problems(hooks={
            "h": self.hook(then="w"), "w": {"when": "after_write", "skill": "example-announce"}}))

    def test_missing_fields_unknown_keys_and_kinds(self):
        text = self.problems(hooks={"h": {"when": "answer", "kinds": ["no_such_kind"], "extra": "x"}})
        for want in ("hooks.h.option: missing", "hooks.h.skill: missing", "hooks.h.extra: unknown key",
                     "hooks.h.kinds: no_such_kind is not one of"):
            self.assertIn(want, text)
        self.assertIn("hooks.h.kinds: list at least one drift kind", self.problems(hooks={"h": self.hook(kinds=[])}))
        self.assertIn("hooks.a.kinds: an after_hook hook runs after another hook",
                      self.problems(hooks={"a": self.hook(when="after_hook")}))

    def test_a_bad_then(self):
        self.assertIn("hooks.h.then: nowhere is not an after_hook hook", self.problems(hooks={"h": self.hook(then="nowhere")}))
        self.assertIn("hooks.h.then: g is not an after_hook hook",
                      self.problems(hooks={"h": self.hook(then="g"), "g": self.hook()}))
        after = {"when": "after_hook", "option": "Post it", "skill": "example-announce"}
        self.assertIn("the chain comes back to",
                      self.problems(hooks={"h": self.hook(then="a"), "a": dict(after, then="b"), "b": dict(after, then="a")}))

    def test_actions_take_no_skill(self):
        self.assertIn("actions.ticket_missing: skill:example is not one of notify, ignore",
                      self.problems(actions={"ticket_missing": "skill:example"}))

    def test_reserved_keys(self):
        for key in ("create", "holds", "digest"):
            self.assertIn(f"{key}: not available in this version", self.problems(**{key: {"x": "y"}}))

    def test_ignored_setters(self):
        config = dict(base_config("./tracker"), ignored_setters={"teammate": {"user": "user://CCCCCCCC-" + "c" * 24}})
        setter = self.harvest.parse_config(config, self.home).ignored_setters[0]
        self.assertEqual((setter.user, setter.kinds, setter.ticket_states, setter.statuses),
                         ("c" * 32, ("status_mismatch", "all_prs_closed"), (), ()))
        text = self.problems(ignored_setters={"t": {"kinds": ["ticket_missing"], "ticket_states": ["merged"],
                                                    "sources": ["mcp"]}})
        for want in ("ignored_setters.t.user: missing", "ignored_setters.t.kinds: ticket_missing is not one of",
                     "ignored_setters.t.ticket_states: merged is not one of", "ignored_setters.t.sources: unknown key"):
            self.assertIn(want, text)


class HookSteps:
    """What the agent does with hook runs, through ledger.py and state.py, in a BotHome."""

    def answer(self, target, hook, *note):
        r = self.ledger("answer", target, hook, *note)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)["run"]

    def done(self, run, **result):
        r = self.ledger("hook-done", run, json.dumps(result))
        self.assertEqual(r.returncode, 0, r.stderr)

    def run_hook(self, run, **result):
        self.assertEqual(self.ledger("hook-start", run).returncode, 0)
        self.done(run, **result)

    def claim(self):
        """The agent claims pending.json: {key: event}."""
        r = self.script("state.py", "claim")
        self.assertEqual(r.returncode, 0, r.stderr)
        return {e["key"]: e for e in json.loads(r.stdout)["events"]}

    def age_processing(self):
        """processing.json looks like an agent that died two hours ago."""
        old = time.time() - 2 * 60 * 60
        os.utime(os.path.join(self.state, "processing.json"), (old, old))


class HookHome(HookSteps, BotHome):
    """A baseline with an answer hook that creates a ticket, its after_hook announcement, and an answer hook with no
    then, each skill folder in the home."""

    def setUp(self):
        super().setUp()
        write_skills(self.home, "example-create-ticket", "example-announce", "example-note")
        self.config["hooks"] = {
            "create-ticket": {"when": "answer", "kinds": ["ticket_missing", "merged_without_ticket"],
                              "option": "Create a ticket", "skill": "example-create-ticket",
                              "args": {"milestone": "2027-Q1"}, "then": "announce"},
            "announce": {"when": "after_hook", "option": "Post the announcement", "skill": "example-announce"},
            "note": {"when": "answer", "kinds": ["ticket_missing"], "option": "Leave a note", "skill": "example-note"},
        }
        self.write_config()
        self.baseline()
        self.gh["items"] = [issue(3)]
        self.key = f"ticket_missing:{REPO}#3"


class HookTest(HookHome):
    def test_a_drift_event_carries_its_hooks_and_the_state_a_new_ticket_would_have(self):
        ev = self.events()[self.key]
        self.assertEqual(ev["hooks"], [{"name": "create-ticket", "option": "Create a ticket"},
                                       {"name": "note", "option": "Leave a note"}])
        self.assertEqual((ev["ticket_state"], ev["set_to"]), ("no_pr", "Not started"))
        self.gh["items"] = [issue(3), pr(4, state="MERGED", merged_at="2026-12-12T00:00:00Z")]
        ev = self.events()[f"merged_without_ticket:{REPO}#4"]
        self.assertEqual((ev["ticket_state"], ev["set_to"]), ("landed", "Done"))
        self.assertEqual([h["name"] for h in ev["hooks"]], ["create-ticket"])
        self.gh["items"] = [issue(3), pr(4, state="MERGED", merged_at="2026-12-12T00:00:00Z"), pr(5, state="CLOSED")]
        self.tracker["tickets"] = [ticket(T1, "In review", urls=[gh_url(5)])]
        self.assertNotIn("hooks", next(e for k, e in self.events().items() if k.startswith("all_prs_closed:")))

    def test_a_hooks_entry_carries_ask_hint_only_when_the_hook_has_one(self):
        self.config["hooks"]["note"]["ask_hint"] = "Recommend it when the issue is small"
        self.write_config()
        ev = self.events()[self.key]
        self.assertEqual(ev["hooks"], [{"name": "create-ticket", "option": "Create a ticket"},
                                       {"name": "note", "option": "Leave a note",
                                        "ask_hint": "Recommend it when the issue is small"}])

    def test_an_answer_runs_its_hook_once_and_the_link_it_returns_closes_the_drift(self):
        self.events()
        run = self.answer(self.key, "create-ticket", "use the Q1 milestone")
        decisions = self.read("decisions")
        self.assertEqual(self.answer(self.key, "create-ticket"), run)  # the same answer: the same run, unchanged
        self.assertEqual(self.read("decisions"), decisions)
        events = self.events()
        self.assertEqual(list(events), [f"hook_due:{run}"])
        ev = events[f"hook_due:{run}"]
        self.assertEqual((ev["action"], ev["run"]), ("run", run))
        self.assertEqual(ev["hook"], {"name": "create-ticket", "when": "answer", "skill": "example-create-ticket",
                                      "args": {"milestone": "2027-Q1"}, "then": "announce"})
        self.assertEqual((ev["drift"]["key"], ev["drift"]["ticket_state"], ev["drift"]["items"][0]["key"]),
                         (self.key, "no_pr", f"{REPO}#3"))
        self.assertEqual(ev["answer"]["note"], "use the Q1 milestone")
        self.assertNotIn("ai_try", ev["drift"])
        self.assertEqual(self.events(), {})  # told once
        self.assertEqual(json.loads(self.ledger("hook-start", run).stdout), {"run": run, "resume": False})
        self.done(run, ok=True, summary="created", link={"item": gh_url(3, "issues"), "ticket": tracker_url(T1)})
        self.assertEqual(self.read("decisions")["links"][f"{REPO}#3"]["by"], "owner")
        self.tracker["tickets"] = [ticket(T1, "Not started")]  # the ticket the skill made
        self.assertEqual(self.events(), {})
        self.assertNotIn(self.key, self.read("seen")["drifts"])

    def test_an_answer_whose_drift_went_away_is_outdated_once(self):
        self.events()
        run = self.answer(self.key, "create-ticket")
        self.ledger("none", f"{REPO}#3")  # the drift goes away before the precheck runs
        ev = self.events()[f"hook_outdated:{run}"]
        self.assertEqual((ev["action"], ev["drift_key"], ev["hook"]), ("notify", self.key, {"name": "create-ticket"}))
        self.assertEqual(self.events(), {})

    def test_a_failed_hook_is_never_due_again(self):
        self.events()
        run = self.answer(self.key, "create-ticket")
        self.events()
        self.run_hook(run, ok=False, error="the tracker refused the new ticket")
        self.assertEqual(self.events(), {})
        self.assertEqual(self.answer(self.key, "create-ticket"), run)
        self.assertEqual(self.events(), {})

    def test_a_drift_that_comes_back_is_a_new_run(self):
        self.events()
        first = self.answer(self.key, "create-ticket")
        self.events()
        self.run_hook(first, ok=False, error="x")
        self.ledger("none", f"{REPO}#3")
        self.events()
        self.ledger("unlink", f"{REPO}#3")  # the same drift comes back
        self.assertIn(self.key, self.events())
        second = self.answer(self.key, "create-ticket")
        self.assertNotEqual(second, first)
        self.assertEqual(list(self.events()), [f"hook_due:{second}"])

    def test_an_agent_that_dies_in_the_skill_gets_the_event_again_and_resumes(self):
        self.events()
        run = self.answer(self.key, "create-ticket")
        self.assertEqual(self.precheck().returncode, 0)
        self.assertEqual(self.script("state.py", "claim").returncode, 0)
        self.assertEqual(json.loads(self.ledger("hook-start", run).stdout)["resume"], False)
        processing = os.path.join(self.state, "processing.json")  # the agent dies here
        old = time.time() - 2 * 60 * 60
        os.utime(processing, (old, old))
        self.assertEqual(self.precheck().returncode, 0)
        self.assertEqual([e["key"] for e in self.read("pending")["events"]], [f"hook_due:{run}"])
        self.assertEqual(json.loads(self.ledger("hook-start", run).stdout), {"run": run, "resume": True})

    def test_a_precheck_that_dies_after_pending_tells_the_hook_once(self):
        self.events()
        run = self.answer(self.key, "create-ticket")
        self.precheck_dying_after("pending.json")
        pending = os.path.join(self.state, "pending.json")
        old = time.time() - 30 * 60
        os.utime(pending, (old, old))
        self.assertEqual([e["key"] for e in self.events().values()], [f"hook_due:{run}"])
        self.assertEqual(self.events(), {})

    def test_a_run_started_after_a_precheck_died_is_not_told_again(self):
        self.events()
        run = self.answer(self.key, "create-ticket")
        self.precheck_dying_after("pending.json")  # observed.json does not yet say the run was told
        self.assertEqual(self.script("state.py", "claim").returncode, 0)
        self.ledger("hook-start", run)
        self.script("state.py", "release")
        self.assertEqual(self.events(), {})

    def test_an_answer_counts_only_for_the_drift_it_was_given_to(self):
        self.events()
        run = self.answer(self.key, "create-ticket")
        self.ledger("none", f"{REPO}#3")
        self.precheck_dying_after("seen.json:2")  # seen.json drops the drift; observed.json does not say it was told
        os.utime(os.path.join(self.state, "pending.json"), (time.time() - 30 * 60,) * 2)
        self.ledger("unlink", f"{REPO}#3")  # the same drift comes back, a new occurrence
        events = self.events()
        self.assertIn(f"hook_outdated:{run}", events)
        self.assertNotIn(f"hook_due:{run}", events)

    def test_a_dry_run_prints_the_hook_and_records_nothing(self):
        self.events()
        run = self.answer(self.key, "create-ticket")
        r = self.precheck("--dry-run")
        self.assertEqual(r.returncode, 0)
        self.assertIn(f"hook due {run}", r.stdout)
        self.assertEqual(list(self.events()), [f"hook_due:{run}"])

    def test_then_asks_for_the_next_hook_with_the_draft(self):
        self.events()
        run = self.answer(self.key, "create-ticket")
        self.assertEqual(self.precheck().returncode, 0)
        due = self.claim()[f"hook_due:{run}"]
        self.run_hook(run, ok=True, draft="New ticket: Issue 3",
                      link={"item": f"{REPO}#3", "ticket": T1})
        self.script("state.py", "release")
        self.tracker["tickets"] = [ticket(T1, "Not started")]
        self.assertEqual(self.events(), {})
        then = self.answer(run, "announce")
        self.assertEqual(self.answer(run, "announce"), then)
        ev = self.events()[f"hook_due:{then}"]
        self.assertEqual(ev["hook"]["skill"], "example-announce")
        self.assertEqual(ev["drift"], due["drift"])  # the drift the first hook ran for, though it is gone now
        self.assertEqual((ev["parent"]["run"], ev["parent"]["hook"], ev["parent"]["result"]["draft"]),
                         (run, "create-ticket", "New ticket: Issue 3"))
        self.run_hook(then, ok=True, summary="posted")
        self.assertEqual(self.events(), {})

    def test_an_agent_that_dies_after_hook_done_gets_the_result_back(self):
        self.events()
        run = self.answer(self.key, "create-ticket")
        self.assertEqual(self.precheck().returncode, 0)
        self.claim()
        self.ledger("hook-start", run)
        self.age_processing()  # the skill runs long
        self.assertEqual(json.loads(self.ledger("hook-start", run).stdout), {"run": run, "resume": True})
        self.assertIn("busy", self.precheck().stdout)  # hook-start marked processing.json as still worked on
        self.done(run, ok=True, draft="D", link={"item": f"{REPO}#3", "ticket": T1})
        self.age_processing()  # the agent dies before it updates the Orca item
        self.tracker["tickets"] = [ticket(T1, "Not started")]
        self.assertEqual(self.precheck().returncode, 0)
        self.assertEqual(list(self.claim()), [f"hook_due:{run}"])
        r = self.ledger("hook-start", run)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout), {"run": run, "done": True, "result": {
            "ok": True, "draft": "D", "link": {"item": f"{REPO}#3", "ticket": T1}}})

    def test_an_after_hook_run_gets_the_parents_drift_after_a_precheck_died(self):
        self.events()
        run = self.answer(self.key, "create-ticket")
        self.precheck_dying_after("pending.json")  # observed.json never records what the run was told
        due = self.claim()[f"hook_due:{run}"]
        self.run_hook(run, ok=True, draft="D", link={"item": f"{REPO}#3", "ticket": T1})
        self.script("state.py", "release")
        self.tracker["tickets"] = [ticket(T1, "Not started")]
        self.assertEqual(self.events(), {})
        then = self.answer(run, "announce")
        self.assertEqual(self.events()[f"hook_due:{then}"]["drift"], due["drift"])
        self.assertEqual(self.read("observed")["hooks"][then], {"told": "due"})  # the view lives in decisions.json

    def test_every_hook_event_carries_the_subject_its_orca_item_links(self):
        self.events()
        subject = gh_url(3, "issues")
        self.assertEqual(self.read("seen")["drifts"][self.key]["subject"], subject)
        run = self.answer(self.key, "create-ticket")
        self.assertEqual(self.events()[f"hook_due:{run}"]["subject"], subject)
        self.run_hook(run, ok=True, link={"item": f"{REPO}#3", "ticket": T1})
        then = self.answer(run, "announce")
        self.assertEqual(self.events()[f"hook_due:{then}"]["subject"], subject)
        self.tracker["tickets"] = [ticket(T1, "Not started")]
        self.ledger("unlink", f"{REPO}#3")  # a new case, answered, then gone before the precheck runs
        self.events()
        note = self.answer(self.key, "note")
        self.ledger("none", f"{REPO}#3")
        self.assertEqual(self.events()[f"hook_outdated:{note}"]["subject"], subject)

    def test_refusals(self):
        self.events()
        self.assertEqual(self.ledger("answer", self.key, "nothing").returncode, 2)  # not a hook
        self.assertEqual(self.ledger("answer", f"ticket_missing:{REPO}#9", "create-ticket").returncode, 2)  # no drift
        self.assertEqual(self.ledger("answer", f"status_mismatch:{T1}:draft:Done", "note").returncode, 2)  # wrong kind
        run = self.answer(self.key, "create-ticket")
        self.assertEqual(self.ledger("answer", run, "announce").returncode, 2)  # the parent is not done
        self.assertEqual(self.ledger("hook-done", run, '{"ok": true}').returncode, 1)  # not started
        self.ledger("hook-start", run)
        for bad in ("{", '{"ok": "yes"}', '{"ok": true, "extra": 1}', '{"ok": true, "link": {"item": "x", "ticket": "y"}}'):
            self.assertEqual(self.ledger("hook-done", run, bad).returncode, 2, bad)
        self.done(run, ok=False, error="x")
        self.assertEqual(self.ledger("answer", run, "announce").returncode, 2)  # the parent did not succeed
        self.assertEqual(self.ledger("hook-done", run, '{"ok": true}').returncode, 1)  # done
        note = self.answer(self.key, "note")
        self.run_hook(note, ok=True)
        self.assertEqual(self.ledger("answer", note, "announce").returncode, 2)  # note has no then


class DetectTest(HookSteps, BotHome):
    """A baseline with a detect hook that adds a missing PR link to the ticket body, with an after_hook announcement
    as its then. PR 2 names T1 in its body, so a url link ties them, and T1's body lacks PR 2: pr_link_missing."""

    def setUp(self):
        super().setUp()
        write_skills(self.home, "example-add-pr-link", "example-announce")
        self.config["hooks"] = {
            "add-pr-link": {"when": "detect", "kinds": ["pr_link_missing"], "skill": "example-add-pr-link",
                            "then": "announce"},
            "announce": {"when": "after_hook", "option": "Post the announcement", "skill": "example-announce"},
        }
        self.write_config()
        self.baseline()
        self.gh["items"] = [pr(2, body=tracker_url(T1))]
        self.tracker["tickets"] = [ticket(T1, "In review")]
        self.key = f"pr_link_missing:{T1}:{REPO}#2"

    def due(self):
        """The one event of the next run, a detect hook_due: (run, event)."""
        events = self.events()
        self.assertEqual([e["kind"] for e in events.values()], ["hook_due"], events)
        ev = next(iter(events.values()))
        return ev["run"], ev

    def add_link(self):
        """The skill adds PR 2 to T1's body. Notion folds the edit into the last_edited_time the cache holds, as it
        can for edits close together, so updated_at stays."""
        self.tracker["tickets"][0]["body_urls"] = [gh_url(2)]

    def bodies(self):
        return [c["op"] for c in self.calls(self.tr_log)].count("body")

    def test_a_new_drift_runs_its_detect_hook_once_in_place_of_the_drift(self):
        run, ev = self.due()
        self.assertEqual((ev["action"], ev["subject"]), ("run", tracker_url(T1)))
        self.assertEqual(ev["hook"], {"name": "add-pr-link", "when": "detect", "skill": "example-add-pr-link",
                                      "args": {}, "then": "announce"})
        self.assertEqual((ev["drift"]["key"], ev["drift"]["ticket"]["id"], ev["drift"]["items"][0]["key"]),
                         (self.key, T1, f"{REPO}#2"))
        self.assertEqual(ev["drift"]["links"][f"{REPO}#2"]["by"], "url")
        self.assertEqual(ev["occurrence"], self.read("seen")["drifts"][self.key]["occurrence"])
        self.assertNotIn("answer", ev)
        self.assertEqual(self.events(), {})  # told once
        self.assertIsNone(self.read("decisions"))  # recorded only when the agent starts it

        self.write_pending([ev])  # the agent claims the event it was told
        self.claim()
        self.assertEqual(json.loads(self.ledger("hook-start", run).stdout), {"run": run, "resume": False})
        recorded = self.read("decisions")["hooks"][run]
        self.assertEqual((recorded["hook"], recorded["drift"], recorded["occurrence"], recorded["view"]["key"]),
                         ("add-pr-link", self.key, ev["occurrence"], self.key))
        self.add_link()
        self.done(run, ok=True, summary="added PR 2 to the ticket")
        self.script("state.py", "release")
        before = self.bodies()
        self.assertEqual(self.events(), {})
        self.assertEqual(self.bodies(), before + 1)  # the body is read again though updated_at did not change
        self.assertNotIn(self.key, self.read("seen")["drifts"])
        self.assertEqual(self.events(), {})
        self.assertEqual(self.bodies(), before + 1)

    def write_pending(self, events):
        harvest_write(os.path.join(self.state, "pending.json"), {"generated_at": "x", "events": events})

    def started(self):
        """The agent claims the detect hook_due and starts it: run."""
        self.assertEqual(self.precheck().returncode, 0)
        [ev] = self.claim().values()
        self.assertEqual(self.ledger("hook-start", ev["run"]).returncode, 0)
        return ev["run"]

    def test_a_hook_that_ends_ok_while_the_drift_stays_tells_the_drift_once(self):
        run = self.started()
        self.done(run, ok=True, summary="the link is there")
        self.script("state.py", "release")
        events = self.events()
        self.assertEqual(list(events), [self.key])
        ev = events[self.key]
        self.assertEqual((ev["action"], ev["reason"]), ("notify", "the detect hook ended ok, and the drift is still there"))
        self.assertEqual(ev["hook_run"], {"run": run, "hook": "add-pr-link",
                                          "result": {"ok": True, "summary": "the link is there"}})
        self.assertEqual(self.events(), {})

    def test_a_failed_hook_never_runs_again_and_the_drift_is_not_told(self):
        run = self.started()
        self.done(run, ok=False, error="the ticket is locked")  # the agent tells the owner on the Orca item
        self.script("state.py", "release")
        self.assertEqual(self.events(), {})
        self.assertEqual(self.events(), {})
        self.assertEqual(self.read("observed")["detect"], {run: "due"})

    def test_a_drift_that_comes_back_is_a_new_run(self):
        first = self.started()
        self.add_link()
        self.done(first, ok=True)
        self.script("state.py", "release")
        self.assertEqual(self.events(), {})
        self.assertEqual(self.read("observed")["detect"], {})
        self.tracker["tickets"][0].update(body_urls=[], updated_at="2")  # someone removes the link again
        second, ev = self.due()
        self.assertNotEqual(second, first)
        self.assertEqual(ev["drift"]["key"], self.key)

    def test_ignore_tells_the_drift_to_nobody_but_the_hook_still_runs(self):
        self.config["actions"] = {"pr_link_missing": "ignore"}
        self.write_config()
        self.due()

    def test_an_ai_link_never_runs_a_detect_hook(self):
        self.gh["items"] = [pr(2)]  # no URL ties PR 2 to T1
        r = self.ledger("ai-link", f"{REPO}#2", T1, "same login timeout")
        self.assertEqual(r.returncode, 0, r.stderr)
        events = self.events()  # pr_link_missing leaves out a PR linked by AI
        self.assertEqual(list(events), [f"link_ai_unconfirmed:{REPO}#2:{T1}"])
        self.ledger("link", f"{REPO}#2", T1)  # the owner confirms it
        run, ev = self.due()
        self.assertEqual(ev["drift"]["links"][f"{REPO}#2"]["by"], "owner")

    def test_a_drift_whose_item_has_an_ai_link_is_told_to_the_owner(self):
        self.config["hooks"]["close-issue"] = {"when": "detect", "kinds": ["issue_left_open"],
                                               "skill": "example-add-pr-link"}
        self.write_config()
        self.gh["items"] = [issue(9), pr(4, state="MERGED", merged_at="2026-12-12T00:00:00Z", closes=(9,),
                                         body=tracker_url(T1))]
        self.tracker["tickets"] = [ticket(T1, "Done", body_urls=[gh_url(4)])]
        self.ledger("ai-link", f"{REPO}#9", T1, "the same work")
        events = self.events()
        self.assertIn(f"issue_left_open:{REPO}#9", events)
        self.assertEqual([e for e in events.values() if e["kind"] == "hook_due"], [])

    def test_a_precheck_that_dies_after_pending_tells_the_detect_hook_once(self):
        r = self.precheck_dying_after("pending.json")
        self.assertEqual(r.returncode, -signal.SIGKILL, r.stdout + r.stderr)
        [told] = self.read("pending")["events"]
        os.utime(os.path.join(self.state, "pending.json"), (time.time() - 30 * 60,) * 2)
        self.assertEqual(list(self.events()), [told["key"]])
        self.assertEqual(self.read("seen")["drifts"][self.key]["occurrence"], told["occurrence"])
        self.assertEqual(self.events(), {})

    def test_a_hook_the_agent_ran_after_its_precheck_died_is_not_told_again(self):
        self.precheck_dying_after("pending.json")  # seen.json never records the drift
        [ev] = self.claim().values()
        self.run_hook(ev["run"], ok=False, error="the ticket is locked")
        self.script("state.py", "release")
        self.assertEqual(self.events(), {})
        self.assertEqual(self.read("seen")["drifts"][self.key]["occurrence"], ev["occurrence"])
        self.assertEqual(self.events(), {})

    def test_a_drift_that_comes_back_after_a_run_saw_it_gone_runs_again_though_its_run_is_recorded(self):
        run = self.started()
        self.add_link()
        self.done(run, ok=True)
        self.script("state.py", "release")
        self.assertEqual(self.events(), {})  # seen.json drops the drift
        self.tracker["tickets"][0].update(body_urls=[], updated_at="2")
        again, _ = self.due()
        self.assertNotEqual(again, run)

    def test_a_drift_that_comes_back_after_two_dead_runs_runs_again(self):
        run = self.started_by_a_dead_run()
        self.add_link()
        self.done(run, ok=True)
        self.script("state.py", "release")
        # the next run sees the drift gone, tells a new drift of T2, and dies after pending.json too
        self.gh["items"] = [pr(2, body=tracker_url(T1)), pr(3, body=tracker_url(T2))]
        self.tracker["tickets"].append(ticket(T2, "In review"))
        other = self.started_by_a_dead_run()
        self.done(other, ok=False, error="the ticket is locked")
        self.script("state.py", "release")
        self.tracker["tickets"][0].update(body_urls=[], updated_at="2")  # someone removes the link again
        events = self.events()
        self.assertEqual([e["drift"]["key"] for e in events.values() if e["kind"] == "hook_due"], [self.key])
        self.assertNotIn(f"hook_due:{run}", events)

    def started_by_a_dead_run(self):
        """A run tells its one new detect hook_due and dies after pending.json; the agent starts it: run."""
        r = self.precheck_dying_after("pending.json")
        self.assertEqual(r.returncode, -signal.SIGKILL, r.stdout + r.stderr)
        [ev] = self.claim().values()
        self.assertEqual(self.ledger("hook-start", ev["run"]).returncode, 0)
        return ev["run"]

    def test_an_agent_that_dies_in_the_skill_gets_the_event_again_and_resumes(self):
        run = self.started()
        self.age_processing()  # the agent dies in the skill
        self.assertEqual(self.precheck().returncode, 0)
        self.assertEqual([e["key"] for e in self.read("pending")["events"]], [f"hook_due:{run}"])
        self.assertEqual(json.loads(self.ledger("hook-start", run).stdout), {"run": run, "resume": True})

    def test_then_asks_for_the_next_hook_with_the_draft(self):
        run = self.started()
        self.add_link()
        self.done(run, ok=True, draft="PR 2 is on the ticket now")
        self.script("state.py", "release")
        self.assertEqual(self.events(), {})
        then = self.answer(run, "announce")
        ev = self.events()[f"hook_due:{then}"]
        self.assertEqual((ev["drift"]["key"], ev["parent"]["result"]["draft"]), (self.key, "PR 2 is on the ticket now"))

    def test_a_detect_hook_is_never_answered_and_a_dry_run_prints_it(self):
        self.assertEqual(self.ledger("answer", self.key, "add-pr-link").returncode, 2)
        r = self.precheck("--dry-run")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("hook due h", r.stdout)
        self.assertEqual(self.read("observed")["detect"], {})  # the baseline's; the dry run wrote nothing
        self.due()

    def test_a_dry_run_reads_another_config_with_config(self):
        other = os.path.join(self.home, "config", "automations", "production.yaml")
        with open(other, "w", encoding="utf-8") as f:
            f.write(to_yaml(dict(self.config, hooks={})) + "\n")
        r = self.precheck("--dry-run", "--config", other)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn(f"event notify {self.key}", r.stdout)  # no detect hook in that config
        self.assertNotIn("hook due", r.stdout)
        r = self.precheck("--dry-run", "--config", os.path.join(self.home, "config", "automations", "none.yaml"))
        self.assertEqual(r.returncode, 10)
        self.assertIn("none.yaml is missing", r.stdout)
        self.assertEqual(self.precheck("--config", other).returncode, 2)  # live runs read config/automations/harvest.yaml only
        self.assertEqual(self.precheck("--shadow", "--config", other).returncode, 2)
        self.due()


class HookRereadTest(HookSteps, BotHome):
    """PR 2 is in the body of both T1 and T2. The PR names T1, and T2's body, which an earlier run cached, lists it,
    so it is a link_conflict. An answer hook removes the URL from T2's body. Notion folds the edit into the
    last_edited_time the cache holds, as it can for edits close together, so updated_at does not change."""

    def setUp(self):
        super().setUp()
        write_skills(self.home, "example-keep-one-link")
        self.config["hooks"] = {"keep-one-link": {"when": "answer", "kinds": ["link_conflict"],
                                                  "option": "Keep the link on one ticket",
                                                  "skill": "example-keep-one-link"}}
        self.write_config()
        self.baseline()
        self.gh["items"] = [pr(2, body=tracker_url(T2))]
        self.tracker["tickets"] = [ticket(T1, "In review", updated_at="5"),
                                   ticket(T2, "In review", body_urls=[gh_url(2)], updated_at="5")]
        self.assertEqual(self.events(), {})  # T2's body is read and cached
        self.gh["items"] = [pr(2, body=tracker_url(T1))]  # the PR now names T1
        self.tracker["tickets"][0]["body_urls"] = [gh_url(2)]
        self.key = f"link_conflict:{REPO}#2:{T1},{T2}"

    def bodies(self):
        """The ticket ids the body ops asked for so far, in order."""
        return [i for c in self.calls(self.tr_log) if c["op"] == "body" for i in c["payload"]["ids"]]

    def run_hook_for_the_drift(self, **result):
        """The owner answers, the agent claims the hook_due and runs the skill, which removes PR 2 from T2's body
        with updated_at unchanged, and the agent releases. Returns the run."""
        self.assertIn(self.key, self.events())
        run = self.answer(self.key, "keep-one-link")
        [due] = self.events().values()
        self.assertEqual((due["run"], due["drift"]["candidates"]), (run, [T1, T2]))
        harvest_write(os.path.join(self.state, "pending.json"), {"generated_at": "x", "events": [due]})
        self.claim()
        self.assertEqual(self.ledger("hook-start", run).returncode, 0)
        self.tracker["tickets"][1]["body_urls"] = []
        self.done(run, **result)
        self.script("state.py", "release")
        return run

    def test_the_run_after_a_done_hook_reads_the_bodies_of_the_drifts_tickets_once(self):
        run = self.run_hook_for_the_drift(ok=True, summary="kept the link on T1")
        before = self.bodies()
        self.assertEqual(self.events(), {})
        self.assertNotIn(self.key, self.read("seen")["drifts"])  # T2's cached URL no longer ties PR 2 to it
        self.assertEqual(sorted(self.bodies()[len(before):]), [T1, T2])
        self.assertEqual(self.read("observed")["reread"], [run])
        before = self.bodies()
        self.assertEqual(self.events(), {})
        self.assertEqual(self.bodies(), before)  # the cache is trusted again

    def test_a_failed_hook_is_read_again_too(self):
        run = self.run_hook_for_the_drift(ok=False, error="the tracker refused")
        before = self.bodies()
        self.assertEqual(self.events(), {})
        self.assertEqual(sorted(self.bodies()[len(before):]), [T1, T2])
        self.assertEqual(self.read("observed")["reread"], [run])


def harvest_write(path, data):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f)


class HookOnStatusTest(FixStatusHome):
    def test_a_short_read_keeps_a_status_hook_waiting(self):
        write_skills(self.home, "example-note")
        self.config["hooks"] = {"note": {"when": "answer", "kinds": ["status_mismatch"], "option": "Leave a note",
                                         "skill": "example-note"}}
        self.write_config()
        self.edit("In review", OWNER)
        key = f"status_mismatch:{T1}:draft:In review"
        self.assertIn(key, self.events())
        run = json.loads(self.ledger("answer", key, "note").stdout)["run"]
        self.tracker["tickets"] = [ticket(f"{i:032x}", "Done") for i in range(4, 104)] + self.tracker["tickets"]
        self.tracker["budget_pages"] = 1  # T1 is past the time budget: its drift is not found this run
        self.assertEqual(self.events(), {})
        self.tracker.pop("budget_pages")
        ev = self.events()[f"hook_due:{run}"]
        self.assertEqual(ev["subject"], tracker_url(T1))


MERGED = "2026-12-12T00:00:00Z"


class AfterWriteTest(HookSteps, FixStatusHome):
    """FixStatusHome with T2 on a second draft PR, an after_write hook told every write with an after_hook
    announcement as its then, and an after_write hook told only all_prs_closed writes."""

    def setUp(self):
        BotHome.setUp(self)
        write_skills(self.home, "example-tell-fix", "example-announce")
        self.config["fix_status"] = {"github_moved": "auto", "owner_changed": "ask", "other_changed": "ask"}
        self.config["status_map"]["all_closed"] = {"allowed": ["Archived"], "set_to": "Archived"}
        self.config["hooks"] = {
            "tell-fix": {"when": "after_write", "skill": "example-tell-fix", "args": {"channel": "kanban"},
                         "then": "announce"},
            "tell-closed": {"when": "after_write", "kinds": ["all_prs_closed"], "skill": "example-tell-fix"},
            "announce": {"when": "after_hook", "option": "Post the announcement", "skill": "example-announce"},
        }
        self.write_config()
        self.tracker["self"] = "AAAAAAAA-" + "a" * 24
        self.gh["items"] = [pr(2, draft=True), pr(3, draft=True)]
        self.tracker["tickets"] = [ticket(T1, "In progress", urls=[gh_url(2)]),
                                   ticket(T2, "In progress", urls=[gh_url(3)])]
        self.baseline()

    def told(self, events):
        """{hook name: hook_due event} of the after_write hooks among {key: event}."""
        return {e["hook"]["name"]: e for e in events.values()
                if e["kind"] == "hook_due" and e["hook"]["when"] == "after_write"}

    def tell_and_run(self):
        """PR 2 merges, harvest writes Done to T1, and the agent runs tell-fix with a draft; returns its event."""
        self.gh["items"] = [pr(2, state="MERGED", merged_at=MERGED), pr(3, draft=True)]
        self.assertEqual(self.precheck().returncode, 0)
        due = self.told(self.claim())["tell-fix"]
        self.run_hook(due["run"], ok=True, draft="T1 is Done now")
        self.script("state.py", "release")
        self.landed("Done")
        return due

    def test_a_write_tells_the_after_write_hooks_of_its_kind_once(self):
        self.gh["items"] = [pr(2, state="MERGED", merged_at=MERGED), pr(3, draft=True)]
        self.assertNotIn("hook due", self.precheck("--dry-run").stdout)
        events = self.events()
        told = self.told(events)
        self.assertEqual(list(told), ["tell-fix"])  # tell-closed names no status_mismatch
        ev = told["tell-fix"]
        self.assertEqual(list(events), [ev["key"]])
        self.assertEqual((ev["action"], ev["subject"]), ("run", tracker_url(T1)))
        self.assertEqual(ev["hook"], {"name": "tell-fix", "when": "after_write", "skill": "example-tell-fix",
                                      "args": {"channel": "kanban"}, "then": "announce"})
        key = f"status_mismatch:{T1}:landed:In progress"
        [w] = ev["writes"]
        self.assertEqual((w["key"], w["kind"], w["from"], w["to"], w["cause"]),
                         (key, "status_mismatch", "In progress", "Done", "github_moved"))
        self.assertEqual((w["ticket"]["id"], w["ticket"]["title"], w["ticket"]["url"]), (T1, "Ticket 1", tracker_url(T1)))
        self.assertEqual([i["key"] for i in w["items"]], [f"{REPO}#2"])
        self.assertEqual(ev["written_at"], self.read("last-run")["writes"][key]["at"])
        self.assertNotIn("drift", ev)
        self.assertNotIn("answer", ev)
        self.assertIsNone(self.read("decisions"))  # recorded only when the agent starts it
        self.landed("Done")
        self.assertEqual(self.events(), {})

    def test_one_run_tells_all_its_writes_in_one_event(self):
        self.gh["items"] = [pr(2, state="MERGED", merged_at=MERGED), pr(3, state="MERGED", merged_at=MERGED)]
        ev = self.told(self.events())["tell-fix"]
        self.assertEqual([(w["ticket"]["id"], w["to"]) for w in ev["writes"]], [(T1, "Done"), (T2, "Done")])
        self.assertEqual(ev["subject"], tracker_url(T1))

    def test_a_hook_is_told_only_the_writes_of_the_kinds_it_names(self):
        self.gh["items"] = [pr(2, state="CLOSED"), pr(3, draft=True)]
        told = self.told(self.events())
        self.assertEqual([w["kind"] for w in told["tell-fix"]["writes"]], ["all_prs_closed", "status_mismatch"])
        self.assertEqual([(w["kind"], w["to"]) for w in told["tell-closed"]["writes"]], [("all_prs_closed", "Archived")])
        self.assertEqual(self.written(), [{"id": T1, "status": "Archived"}])  # one write for both drifts

    def test_a_failed_or_deferred_write_tells_nothing(self):
        self.tracker["fail"] = {"set_status": {"kind": "write", "message": "validation error"}}
        self.gh["items"] = [pr(2, state="MERGED", merged_at=MERGED), pr(3, draft=True)]
        events = self.events()
        self.assertIn("validation error", events[f"status_mismatch:{T1}:landed:In progress"]["not_fixed"])
        self.assertEqual(self.told(events), {})
        del self.tracker["fail"]
        self.tracker["moved"] = {T2: "In review"}  # someone set In review after the list was read
        self.gh["items"] = [pr(2, state="MERGED", merged_at=MERGED), pr(3, state="MERGED", merged_at=MERGED)]
        self.assertEqual(self.events(), {})
        self.assertEqual(self.writes()[-1], {"id": T2, "status": "Done", "from": "In progress"})

    def test_a_write_whose_run_died_before_its_state_files_is_never_told(self):
        self.tracker["kill_after_write"] = True
        self.gh["items"] = [pr(2, state="MERGED", merged_at=MERGED), pr(3, draft=True)]
        r = self.precheck()
        self.assertEqual(r.returncode, -signal.SIGKILL, r.stdout + r.stderr)
        self.assertEqual(self.written(), [{"id": T1, "status": "Done"}])
        del self.tracker["kill_after_write"]
        self.landed("Done")  # the write landed, but the next run cannot tell it from a person's same edit
        self.assertEqual(self.events(), {})

    def test_a_precheck_that_dies_after_pending_tells_the_after_write_hook_once(self):
        self.gh["items"] = [pr(2, state="MERGED", merged_at=MERGED), pr(3, draft=True)]
        r = self.precheck_dying_after("pending.json")
        self.assertEqual(r.returncode, -signal.SIGKILL, r.stdout + r.stderr)
        os.utime(os.path.join(self.state, "pending.json"), (time.time() - 30 * 60,) * 2)
        self.landed("Done")
        events = self.events()
        self.assertEqual(list(events), [self.told(events)["tell-fix"]["key"]])
        self.assertEqual(self.events(), {})

    def test_the_agent_starts_the_run_and_its_then_hook_is_due_with_the_writes(self):
        self.gh["items"] = [pr(2, state="MERGED", merged_at=MERGED), pr(3, draft=True)]
        self.assertEqual(self.precheck().returncode, 0)
        due = self.told(self.claim())["tell-fix"]
        run = due["run"]
        self.assertEqual(self.ledger("hook-start", "h" + "0" * 12).returncode, 2)  # in no event
        self.assertEqual(json.loads(self.ledger("hook-start", run).stdout), {"run": run, "resume": False})
        record = self.read("decisions")["hooks"][run]
        self.assertEqual((record["hook"], record["subject"], record["writes"], record["at"]),
                         ("tell-fix", tracker_url(T1), due["writes"], due["written_at"]))
        self.assertEqual(json.loads(self.ledger("hook-start", run).stdout), {"run": run, "resume": True})
        self.done(run, ok=True, draft="T1 is Done now")
        self.script("state.py", "release")
        self.landed("Done")
        self.assertEqual(self.events(), {})
        self.assertEqual(self.ledger("answer", run, "tell-fix").returncode, 2)  # never answered
        then = self.answer(run, "announce")
        ev = self.events()[f"hook_due:{then}"]
        self.assertEqual(ev["writes"], due["writes"])
        self.assertNotIn("drift", ev)
        self.assertEqual((ev["parent"]["run"], ev["parent"]["hook"], ev["parent"]["result"]["draft"]),
                         (run, "tell-fix", "T1 is Done now"))
        self.run_hook(then, ok=True, summary="posted")
        self.assertEqual(self.events(), {})

    def test_each_run_that_writes_is_a_new_hook_run(self):
        first = self.tell_and_run()
        self.gh["items"] = [pr(2, state="MERGED", merged_at=MERGED), pr(3, state="MERGED", merged_at=MERGED)]
        self.assertEqual(self.precheck().returncode, 0)
        second = self.told(self.claim())["tell-fix"]
        self.assertNotEqual(second["run"], first["run"])
        self.assertEqual([w["ticket"]["id"] for w in second["writes"]], [T2])
        self.assertEqual(json.loads(self.ledger("hook-start", second["run"]).stdout),
                         {"run": second["run"], "resume": False})

    def test_a_status_set_back_before_the_then_hook_is_due_makes_it_outdated(self):
        due = self.tell_and_run()
        then = self.answer(due["run"], "announce")
        self.edit("Operating", OTHER)  # someone moves T1 off what harvest wrote before the precheck runs
        events = self.events()
        self.assertNotIn(f"hook_due:{then}", events)
        ev = events[f"hook_outdated:{then}"]
        self.assertEqual(ev["reason"], "a status harvest wrote changed before this hook ran; nothing was run")
        self.assertEqual(ev["writes"], due["writes"])
        self.assertEqual(self.events(), {})

    def test_a_written_ticket_the_view_left_out_is_read_to_judge_the_then_hook(self):
        due = self.tell_and_run()
        then = self.answer(due["run"], "announce")
        self.tracker["tickets"] = [ticket(f"{i:032x}", "Done") for i in range(4, 104)] + self.tracker["tickets"]
        self.tracker["budget_pages"] = 1  # T1 is past the time budget
        self.assertIn(f"hook_due:{then}", self.events())

    def test_a_written_ticket_that_left_the_view_and_moved_makes_the_then_hook_outdated(self):
        due = self.tell_and_run()
        then = self.answer(due["run"], "announce")
        self.tracker["tickets"][-2].update(in_view=False, status="Archived")
        self.assertIn(f"hook_outdated:{then}", self.events())

    def test_a_deleted_written_ticket_makes_the_then_hook_outdated(self):
        due = self.tell_and_run()
        then = self.answer(due["run"], "announce")
        del self.tracker["tickets"][-2]
        self.assertIn(f"hook_outdated:{then}", self.events())


TEAMMATE = "c" * 32


class IgnoredSetterTest(FixStatusHome):
    """FixStatusHome with a teammate whose status edits harvest stays silent about."""

    def setUp(self):
        super().setUp()
        self.ignore()

    def ignore(self, **filters):
        self.config["ignored_setters"] = {"teammate": dict({"user": "user://CCCCCCCC-" + "c" * 24}, **filters)}
        self.write_config()

    def test_an_ignored_setter_is_silent_writes_nothing_and_stays_silent(self):
        self.edit("In review", TEAMMATE)
        key = f"status_mismatch:{T1}:draft:In review"
        self.assertEqual(self.events(), {})
        seen = self.read("seen")["drifts"][key]
        self.assertEqual((seen["action"], seen["fix"]["cause"]), ("notify", "ignored_setter"))
        self.assertEqual(self.events(), {})
        self.assertEqual(self.writes(), [])

    def test_an_ignored_setter_and_the_owner_both_editing_is_asked(self):
        self.edit("In review", TEAMMATE)
        self.edit_title(OWNER)
        ev = self.events()[f"status_mismatch:{T1}:draft:In review"]
        self.assertEqual((ev["action"], ev["cause"]), ("ask", "unknown"))
        self.assertIn("an ignored setter and someone else", ev["cause_detail"])
        self.assertEqual(self.writes(), [])

    def test_an_ignored_setter_and_someone_else_both_editing_is_unknown(self):
        self.edit("In review", TEAMMATE)
        self.edit_title(OTHER)
        ev = self.events()[f"status_mismatch:{T1}:draft:In review"]
        self.assertEqual(ev["cause"], "unknown")

    def test_filters_that_do_not_match_leave_the_edit_to_someone_else(self):
        for filters in ({"statuses": ["Done"]}, {"ticket_states": ["open_pr"]}, {"kinds": ["all_prs_closed"]}):
            self.ignore(**filters)
            self.edit("In review", TEAMMATE)
            r = self.precheck("--dry-run")
            self.assertIn(f"event ask status_mismatch:{T1}:draft:In review", r.stdout, filters)
            self.tracker["tickets"][0]["status"] = "In progress"
            self.tracker["edits"] = []
        self.ignore(statuses=["In review"], ticket_states=["draft"], kinds=["status_mismatch"])
        self.edit("In review", TEAMMATE)
        self.assertEqual(self.events(), {})

    def test_a_drift_with_no_set_to_is_silent_for_an_ignored_setter(self):
        self.gh["items"] = [pr(2, state="CLOSED")]
        self.edit("In review", TEAMMATE)
        self.assertEqual(self.events(), {})
        self.assertEqual(self.writes(), [])

    def test_a_drift_with_no_set_to_set_by_someone_else_is_notify_without_a_cause(self):
        self.gh["items"] = [pr(2, state="CLOSED")]
        self.edit("In review", OTHER)
        ev = next(e for k, e in self.events().items() if k.startswith("all_prs_closed:"))
        self.assertEqual(ev["action"], "notify")
        self.assertNotIn("cause", ev)


if __name__ == "__main__":
    unittest.main()
