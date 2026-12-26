"""Behavior of aerosmith against a fake Codex app-server (tests/fake_codex.py) and a fake gh (tests/fake_gh.py).

Every test runs the real scripts as subprocesses in a temporary bot home and asserts exit codes,
state files, and output. Run: python3 -m unittest discover -s tests (tests/test-aerosmith.sh).
"""
import http.server
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
AUTOMATION = os.path.dirname(HERE)
SCRIPTS = os.path.join(AUTOMATION, "scripts")
FAKE = os.path.join(HERE, "fake_codex.py")
FAKE_GH = os.path.join(HERE, "fake_gh.py")

DS = "00000000-0000-0000-0000-000000000000"
OWNER = "00000000-0000-0000-0000-000000000001"
OTHER = "00000000-0000-0000-0000-000000000002"
A, B, C, D, E = ("a" * 32, "b" * 32, "c" * 32, "d" * 32, "e" * 32)
F, G, H = ("f" * 32, "1" * 32, "2" * 32)
REPO = "example-org/example-app"
T0 = "2026-12-01T00:00:00.000Z"


def issue(n, repo=REPO):
    return f"https://github.com/{repo}/issues/{n}"


def key(n):
    return f"{REPO}#{n}"


def body(ticket):
    return f"{ticket}#body"


def base_config():
    return {
        "codex": {"home": "", "link_name": "Example", "workspace_name": "Example Inc."},
        "notion": {"data_source_id": DS, "title_property": "Name", "status_property": "Status",
                   "assignee_property": "Assignee", "assignee_user_id": OWNER,
                   "exclude_statuses": ["Done", "Canceled"], "url_properties": ["Links"]},
        "repository": REPO,
        "state_dir": "state/aerosmith",
        "adapter": "",
    }


def to_yaml(value, indent=0):
    pad = " " * indent
    lines = []
    for k, v in value.items():
        if isinstance(v, dict):
            lines.append(f"{pad}{k}:  # a comment")
            lines.append(to_yaml(v, indent + 2))
        elif isinstance(v, list):
            lines.append(f"{pad}{k}:")
            lines += [f"{pad}  - {item}" for item in v]
        else:
            lines.append(f'{pad}{k}: "{v}"')
    return "\n".join(lines)


def row(rid, status="Todo", assignees=(OWNER,), title=None, inside=True, props=None, text=None, edited=T0):
    r = {"id": rid, "title": title or f"ticket {rid[0]}", "status": status, "assignees": list(assignees),
         "in_data_source": inside, "props": props or {}, "edited": edited}
    if text is not None:
        r["body"] = text
    return r


def base_fixture():
    return {
        "links": [{"link_id": "link-1", "link_name": "Example", "profile_workspace_name": "Example Inc."}],
        "data_source_id": DS,
        "schema": {"Name": "title", "Status": "status", "Assignee": "person", "Due": "date",
                   "Priority": "select", "Tags": "multi_select", "Links": "url", "Edited": "last_edited_time"},
        "rows": [row(A), row(B, status="Done"), row(C, assignees=(OTHER,)), row(D, status="In progress"), row(E)],
        "history": "Status: Todo -> In progress",
    }


class BotHome(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp(prefix="aerosmith-home.")
        self.addCleanup(shutil.rmtree, self.home)
        self.state = os.path.join(self.home, "state", "aerosmith")
        self.fixture = os.path.join(self.home, "fixture.json")
        self.gh_fixture = os.path.join(self.home, "gh.json")
        self.log = os.path.join(self.home, "calls.jsonl")
        self.gh_log = os.path.join(self.home, "gh-calls.jsonl")
        self.bin = os.path.join(self.home, "bin")
        os.makedirs(self.bin)
        with open(os.path.join(self.bin, "gh"), "w") as f:
            f.write(f'#!/bin/sh\nexec "{sys.executable}" "{FAKE_GH}" "$@"\n')
        os.chmod(os.path.join(self.bin, "gh"), 0o755)
        self.write_gh({})
        self.write_config(base_config())
        self.write_fixture(dict(base_fixture(), rows=[]))
        self.baseline()
        self.write_fixture(base_fixture())

    def baseline(self):
        r = self.run_script("precheck.py", "--baseline")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return r

    def write_config(self, cfg):
        os.makedirs(os.path.join(self.home, "config", "automations"), exist_ok=True)
        with open(os.path.join(self.home, "config", "automations", "aerosmith.yaml"), "w") as f:
            f.write(to_yaml(cfg) + "\n")

    def write_fixture(self, fx):
        self.fx = fx
        with open(self.fixture, "w") as f:
            json.dump(fx, f)

    def write_gh(self, fx):
        with open(self.gh_fixture, "w") as f:
            json.dump(fx, f)

    @property
    def gh(self):
        """The fixture as it is on disk: the fake writes comments and edited descriptions to it."""
        with open(self.gh_fixture) as f:
            return json.load(f)

    def edit_pr(self, url, **changes):
        """Changes the PR's entry in the fake gh, or adds one."""
        prs = self.gh.get("prs", {})
        prs[url] = dict(prs.get(url, {}), **changes)
        self.write_gh(dict(self.gh, prs=prs))

    def set_pr(self, url, state="OPEN", draft=True, review=""):
        self.edit_pr(url, state=state, isDraft=draft, reviewDecision=review)

    def edit_rows(self, **changes):
        """Edits rows as a person would in Notion; the fixture on disk wins, since the fake writes appends to it."""
        with open(self.fixture) as f:
            fx = json.load(f)
        for r in fx["rows"]:
            r.update(changes.get(r["id"], {}))
        self.write_fixture(fx)

    def fixture_row(self, rid):
        with open(self.fixture) as f:
            return next(r for r in json.load(f)["rows"] if r["id"] == rid)

    def env(self):
        return dict(os.environ, CODEX_BIN=FAKE, FAKE_CODEX_FIXTURE=self.fixture, FAKE_CODEX_LOG=self.log,
                    FAKE_GH_FIXTURE=self.gh_fixture, FAKE_GH_LOG=self.gh_log,
                    PATH=self.bin + os.pathsep + os.environ.get("PATH", ""))

    def run_script(self, name, *args, stdin=""):
        cmd = ([os.path.join(SCRIPTS, name)] if name.endswith(".sh")
               else [sys.executable, os.path.join(SCRIPTS, name), "--home", self.home])
        return subprocess.run(cmd + list(args), input=stdin, capture_output=True, text=True, env=self.env(),
                              timeout=120)

    def precheck(self):
        return self.run_script("precheck.py")

    def state_file(self, name):
        path = os.path.join(self.state, name)
        if not os.path.exists(path):
            return None
        with open(path) as f:
            return json.load(f)

    def ledger(self):
        return self.state_file("state.json")

    def tasks(self, ticket=None):
        return {t: v["state"] for t, v in self.ledger()["tasks"].items() if ticket is None or v["ticket"] == ticket}

    def ok(self, *args, stdin=""):
        r = self.run_script("state.py", *args, stdin=stdin)
        self.assertEqual(r.returncode, 0, f"state.py {' '.join(args)}: {r.stdout}{r.stderr}")
        return json.loads(r.stdout) if r.stdout.strip().startswith("{") else r.stdout

    def agent_run(self, labels=None, default="bug", targets=None):
        """What the agent does with a batch: claim, label every unlabeled task, name the goal of every issue task
        that needs one (`targets`: {task: PR number, "none", or "ask"}; default none, the ticket), route, release.
        Returns the batch and the routes."""
        claimed = self.run_script("state.py", "claim")
        self.assertEqual(claimed.returncode, 0, claimed.stderr)
        batch = json.loads(claimed.stdout)
        for entry in batch["triage"]:
            for t in entry["tasks"]:
                if "label" in t["needs"]:
                    self.ok("label", t["id"], (labels or {}).get(t["id"], default))
                if "target" in t["needs"]:
                    goal = str((targets or {}).get(t["id"], "none"))
                    if goal == "ask":
                        self.ok("ask-target", t["id"], *[str(n) for n in t["candidates"]])
                    else:
                        self.ok("target", t["id"], goal, "--source", "inferred", "--evidence", "a test")
        routes = self.ok("route")["routes"]
        self.ok("release")
        return batch, routes

    def start(self, item=1):
        """`next` and `started`; returns the bundle `next` printed, or None."""
        r = self.run_script("state.py", "next")
        if r.returncode != 0:
            return None
        b = json.loads(r.stdout)
        self.ok("started", b["bundle"], "--item", str(item), "--dispatch", f"dispatch-{b['bundle']}")
        return b

    def done(self, bundle, **report):
        """`done` with the report, whatever the PR's description says."""
        path = os.path.join(self.home, f"report-{bundle}.json")
        with open(path, "w") as f:
            json.dump(report, f)
        return self.run_script("state.py", "done", bundle, "--report", path)

    def close_in(self, url, *tids):
        """Adds a `Closes` line per issue task to the PR's description, as a worker does."""
        old = self.gh.get("prs", {}).get(url, {}).get("body", "")
        self.edit_pr(url, body=old + "".join(f"\nCloses {tid}\n" for tid in tids if not tid.endswith("#body")))

    def report(self, bundle, **report):
        """`done` for a worker that closed every issue it handled in the PR's description."""
        if report.get("pr"):
            self.close_in(report["pr"], *report.get("handled", []))
        r = self.done(bundle, **report)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return json.loads(r.stdout)

    def calls(self, tool):
        if not os.path.exists(self.log):
            return []
        with open(self.log) as f:
            return [c for c in (json.loads(line) for line in f) if c["tool"] == tool]

    def appends(self):
        return self.calls("notion.notion-update-page")

    def append(self, page, files=(), heading="Bot: reproduced and fixed", text="PR: https://example.com/pr/1"):
        payload = {"id": page, "heading": heading, "text": text, "files": list(files)}
        return self.run_script("notion_codex_adapter.py", "append", stdin=json.dumps(payload))


class Detection(BotHome):
    def baseline_only(self, *rows):
        """A fresh home whose baseline holds `rows`."""
        shutil.rmtree(self.state)
        self.write_fixture(dict(base_fixture(), rows=list(rows)))
        self.baseline()

    def fetched(self, page):
        return [c for c in self.calls("notion.fetch") if c["arguments"]["id"] == page]

    def test_a_new_ticket_gets_a_body_task_and_a_task_per_issue_of_the_repository(self):
        self.edit_rows(**{A: {"body": f"see {issue(1)}, {issue(9, 'other-org/other')}, and "
                                      f"https://github.com/{REPO}/pull/5"}})
        r = self.precheck()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        pending = self.state_file("pending.json")
        self.assertEqual([t["ticket"]["id"] for t in pending["triage"]], [A, D, E])
        self.assertEqual(self.tasks(A), {body(A): "unlabeled", key(1): "unlabeled"})
        self.assertEqual(self.ledger()["tasks"][key(1)]["ref"], issue(1))
        self.assertEqual((pending["route"], pending["changed"], pending["events"]), ([], [], []))
        self.assertIsNone(self.state_file("stop.json"))

    def test_a_baseline_ticket_that_gains_two_issues_gets_two_tasks_and_one_bundle(self):
        self.baseline_only(row(A, status="In review", text=f"fixed in a PR; see {issue(1)}"))
        self.assertEqual(self.tasks(A), {body(A): "baseline", key(1): "baseline"})
        self.assertEqual(self.precheck().returncode, 1)
        self.edit_rows(**{A: {"status": "Testing", "edited": "2026-12-02T00:00:00.000Z",
                              "body": f"fixed in a PR; see {issue(1)}\n## Links\n{issue(2)}\n{issue(3)}"}})
        r = self.precheck()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        [entry] = self.state_file("pending.json")["triage"]
        self.assertEqual([t["id"] for t in entry["tasks"]], [key(2), key(3)])
        _, routes = self.agent_run()
        self.assertEqual(routes, [{"to": "new", "goal": A, "bundle": f"{A}-b1", "tasks": [key(2), key(3)],
                                   "ticket": A, "tickets": [A], "item": None, "mode": "new_pr", "base": None}])
        self.assertEqual(self.tasks(A), {body(A): "baseline", key(1): "baseline", key(2): "bundled",
                                         key(3): "bundled"})
        self.assertEqual(self.start()["tasks"][0]["ref"], issue(2))

    def test_a_status_or_assignee_edit_alone_starts_nothing(self):
        self.baseline_only(row(A, text=f"see {issue(1)}"))
        self.assertEqual(self.precheck().returncode, 1)
        self.assertEqual(len(self.fetched(A)), 1, "only the baseline read the body")
        self.edit_rows(**{A: {"status": "In review", "assignees": [OWNER, OTHER],
                              "edited": "2026-12-02T00:00:00.000Z"}})
        self.assertEqual(self.precheck().returncode, 1)
        self.assertEqual(len(self.fetched(A)), 2, "an edit time that moved reads the body once")
        self.assertEqual(self.precheck().returncode, 1)
        self.assertEqual(len(self.fetched(A)), 2, "an unchanged edit time reads nothing")

    def test_an_issue_in_a_url_property_is_a_task(self):
        self.baseline_only(row(A))
        self.edit_rows(**{A: {"props": {"Links": issue(4)}, "edited": "2026-12-02T00:00:00.000Z"}})
        self.assertEqual(self.precheck().returncode, 0)
        self.assertEqual(self.tasks(A), {body(A): "baseline", key(4): "unlabeled"})

    def test_a_closed_issue_is_closed_and_not_worked(self):
        self.write_gh({"issues": {issue(1): "CLOSED"}})
        self.edit_rows(**{A: {"body": f"see {issue(1)} and {issue(2)}"}})
        self.assertEqual(self.precheck().returncode, 0)
        self.assertEqual(self.tasks(A), {body(A): "unlabeled", key(1): "closed", key(2): "unlabeled"})
        [entry] = [e for e in self.state_file("pending.json")["triage"] if e["ticket"]["id"] == A]
        self.assertEqual([t["id"] for t in entry["tasks"]], [body(A), key(2)])

    def test_an_issue_already_a_task_of_another_ticket_is_not_a_second_task(self):
        self.edit_rows(**{A: {"body": issue(1)}, D: {"body": issue(1)}})
        self.precheck()
        self.assertEqual(self.ledger()["tasks"][key(1)]["ticket"], A)
        self.assertNotIn(key(1), self.tasks(D))

    def test_a_ticket_in_an_excluded_status_is_neither_triaged_nor_routed(self):
        self.precheck()
        self.agent_run()
        self.edit_rows(**{A: {"status": "Done", "body": issue(3), "edited": "2026-12-02T00:00:00.000Z"}})
        self.edit_rows(**{D: {"body": issue(4), "edited": "2026-12-02T00:00:00.000Z"}})
        self.assertEqual(self.precheck().returncode, 0)
        self.assertEqual([e["ticket"]["id"] for e in self.state_file("pending.json")["triage"]], [D])


class OwnEdits(BotHome):
    """A's bundle runs; D's and E's are queued."""

    def setUp(self):
        super().setUp()
        self.precheck()
        self.agent_run()
        self.assertEqual(self.start()["bundle"], f"{A}-b1")
        r = self.append(A)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.own = self.ledger()["tickets"][A]["own_writes"][-1]

    def body_reads(self):
        return [c for c in self.calls("notion.fetch") if c["arguments"]["id"] == A]

    def test_the_append_records_the_edit_time_it_left(self):
        self.assertEqual(self.own["at"], self.fixture_row(A)["edited"])
        self.assertNotEqual(self.own["at"], T0)
        self.assertEqual(self.own["heading"], "Bot: reproduced and fixed")

    def test_its_own_append_starts_no_triage(self):
        reads = len(self.body_reads())
        self.precheck()
        self.assertEqual(len(self.body_reads()), reads, "the edit time is its own: the body is not read")
        self.assertEqual(self.tasks(A), {body(A): "bundled"})

    def test_a_person_edit_in_the_same_minute_is_read(self):
        same_minute = self.own["at"][:-4] + "500Z"
        self.edit_rows(**{A: {"body": self.fixture_row(A)["body"] + f"\n{issue(7)}", "edited": same_minute}})
        self.assertEqual(self.precheck().returncode, 0)
        self.assertEqual(self.tasks(A)[key(7)], "unlabeled")

    def test_an_edit_time_that_moved_with_only_its_own_section_starts_nothing(self):
        self.edit_rows(**{A: {"edited": "2026-12-03T00:00:00.000Z"}})
        reads = len(self.body_reads())
        self.precheck()
        self.assertEqual(len(self.body_reads()), reads + 1)
        self.assertEqual(self.tasks(A), {body(A): "bundled"})
        self.assertEqual(self.state_file("pending.json")["triage"], [])


class Bundles(BotHome):
    """A has a body task and two issue tasks, all in A-b1; D and E have one bundle each."""

    PR = f"https://github.com/{REPO}/pull/11"

    def setUp(self):
        super().setUp()
        self.edit_rows(**{A: {"body": f"{issue(1)} {issue(2)}"}})
        self.precheck()
        _, routes = self.agent_run()
        self.assertEqual([r["bundle"] for r in routes], [f"{A}-b1", f"{D}-b1", f"{E}-b1"])
        self.assertEqual(self.start()["bundle"], f"{A}-b1")

    def bundle(self, bid):
        return self.ledger()["bundles"][bid]

    def test_a_bundle_takes_every_open_task_of_its_ticket(self):
        self.assertEqual(self.bundle(f"{A}-b1")["tasks"], [body(A), key(1), key(2)])
        self.assertEqual(set(self.tasks(A).values()), {"bundled"})

    def test_tasks_the_report_leaves_out_open_again_for_the_draft_pr(self):
        self.report(f"{A}-b1", pr=self.PR, handled=[body(A), key(1)])
        self.assertEqual(self.tasks(A), {body(A): "in_pr", key(1): "in_pr", key(2): "open"})
        self.assertEqual(self.bundle(f"{A}-b1")["state"], "pr_open")
        self.set_pr(self.PR)
        self.precheck()
        self.assertIn(A, self.state_file("pending.json")["route"])
        self.assertEqual(self.bundle(f"{A}-b1")["pr"]["state"], "draft")

    def test_a_merged_pr_merges_its_tasks_and_a_later_task_gets_a_new_bundle(self):
        self.report(f"{A}-b1", pr=self.PR, handled=[body(A), key(1), key(2)])
        self.set_pr(self.PR, state="MERGED", draft=False)
        self.edit_rows(**{A: {"body": f"{issue(1)} {issue(2)} {issue(3)}", "edited": "2026-12-02T00:00:00.000Z"}})
        self.assertEqual(self.precheck().returncode, 0)
        self.assertEqual(self.bundle(f"{A}-b1")["state"], "merged")
        self.assertEqual(self.tasks(A), {body(A): "merged", key(1): "merged", key(2): "merged", key(3): "unlabeled"})
        _, routes = self.agent_run()
        self.assertEqual([(r["ticket"], r["to"], r.get("bundle"), r["tasks"]) for r in routes if r["ticket"] == A],
                         [(A, "new", f"{A}-b2", [key(3)])])

    def test_a_closed_pr_stops_its_tasks_and_tells_the_owner(self):
        self.report(f"{A}-b1", pr=self.PR, handled=[body(A), key(1), key(2)])
        self.set_pr(self.PR, state="CLOSED", draft=False)
        self.assertEqual(self.precheck().returncode, 0)
        self.assertEqual(set(self.tasks(A).values()), {"stopped"})
        [event] = self.state_file("pending.json")["events"]
        self.assertEqual((event["kind"], event["bundle"], event["pr"], event["item"]),
                         ("pr_closed", f"{A}-b1", self.PR, 1))

    def test_without_a_pr_its_tasks_stop_but_those_left(self):
        out = self.report(f"{A}-b1", pr=None, handled=[body(A)], left=[key(2)], reason="did not reproduce")
        self.assertEqual(out["state"], "stopped")
        self.assertEqual(self.tasks(A), {body(A): "stopped", key(1): "stopped", key(2): "open"})
        self.assertEqual(self.ledger()["tasks"][key(1)]["reason"], "did not reproduce")
        self.assertEqual(self.ok("reopen-task", key(1))["state"], "open")
        self.precheck()
        _, routes = self.agent_run()
        self.assertEqual([r["tasks"] for r in routes if r["ticket"] == A], [[key(1), key(2)]])

    def test_a_stop_condition_stops_one_task(self):
        self.report(f"{A}-b1", pr=None, left=[body(A), key(1), key(2)])
        self.assertEqual(self.ok("stop-task", key(2), "an existing PR fixes it")["state"], "stopped")
        self.assertEqual(self.run_script("state.py", "stop-task", key(2), "again").returncode, 1)
        self.precheck()
        _, routes = self.agent_run()
        self.assertEqual([r["tasks"] for r in routes if r["ticket"] == A], [[body(A), key(1)]])

    def test_stopping_a_bundle_stops_its_tasks(self):
        self.ok("stop", f"{D}-b1", "the owner took it")
        self.assertEqual(self.tasks(D), {body(D): "stopped"})
        self.assertEqual(self.start()["bundle"], f"{E}-b1")


class Merging(BotHome):
    """A-b1 (A's body and issue 1) runs; D's and E's bundles are queued. Issue 2 is added to A later."""

    PR = f"https://github.com/{REPO}/pull/21"

    def setUp(self):
        super().setUp()
        self.edit_rows(**{A: {"body": issue(1)}})
        self.precheck()
        self.agent_run()
        self.assertEqual(self.start()["bundle"], f"{A}-b1")

    def merge_config(self, **merge):
        cfg = base_config()
        cfg["merge"] = merge
        self.write_config(cfg)

    def add_issue(self, n, edited="2026-12-02T00:00:00.000Z"):
        self.edit_rows(**{A: {"body": self.fixture_row(A)["body"] + f" {issue(n)}", "edited": edited}})

    def open_pr(self, **state):
        self.report(f"{A}-b1", pr=self.PR, handled=[body(A), key(1)])
        self.set_pr(self.PR, **state)

    def routes_for_a(self):
        self.assertEqual(self.precheck().returncode, 0)
        _, routes = self.agent_run()
        return [r for r in routes if r["ticket"] == A]

    def test_a_task_for_a_running_bundle_goes_to_its_worker(self):
        self.add_issue(2)
        [r] = self.routes_for_a()
        self.assertEqual((r["to"], r["bundle"], r["dispatch"], r["tasks"]),
                         ("worker", f"{A}-b1", f"dispatch-{A}-b1", [key(2)]))
        self.assertEqual(self.tasks(A), {body(A): "bundled", key(1): "bundled", key(2): "bundled"})
        self.report(f"{A}-b1", pr=self.PR, handled=[body(A), key(1), key(2)])
        self.assertEqual(set(self.tasks(A).values()), {"in_pr"})

    def test_a_task_for_a_draft_pr_reopens_the_bundle_on_the_same_pr(self):
        self.open_pr()
        self.add_issue(2)
        [r] = self.routes_for_a()
        self.assertEqual((r["to"], r["bundle"], r["pr_state"]), ("reopen", f"{A}-b1", "draft"))
        b = self.start(item=1)
        self.assertEqual((b["bundle"], b["run"], b["pr"]["url"], [t["id"] for t in b["tasks"]]),
                         (f"{A}-b1", 2, self.PR, [key(2)]))
        self.assertEqual(self.append(A).returncode, 0, "a new run of the bundle appends once again")
        self.assertEqual(self.append(A).returncode, 3)
        self.report(f"{A}-b1", pr=self.PR, handled=[key(2)])
        self.assertEqual(set(self.tasks(A).values()), {"in_pr"})

    def test_a_task_for_a_pr_in_review_asks_once_and_the_answer_routes_the_next_run(self):
        self.open_pr(draft=False)
        self.add_issue(2)
        [r] = self.routes_for_a()
        self.assertEqual((r["to"], r["pr_state"], r["item"]), ("ask", "review", 1))
        q = self.ledger()["questions"][A]
        self.assertEqual((q["bundle"], q["pr"], q["answer"]), (f"{A}-b1", self.PR, None))
        self.precheck()
        self.assertNotIn(A, self.state_file("pending.json")["route"], "asked: nothing to wake for")
        self.ok("claim")
        self.ok("release")
        self.assertEqual(self.ok("answer", A, "merge")["answer"], "merge")
        [r] = self.routes_for_a()
        self.assertEqual((r["to"], r["bundle"]), ("reopen", f"{A}-b1"))
        self.assertNotIn(A, self.ledger()["questions"])

    def test_the_answer_new_makes_a_new_bundle_beside_the_open_pr(self):
        self.open_pr(draft=False)
        self.add_issue(2)
        self.routes_for_a()
        self.ok("answer", A, "new")
        [r] = self.routes_for_a()
        self.assertEqual((r["to"], r["bundle"], r["tasks"]), ("new", f"{A}-b2", [key(2)]))
        self.assertEqual(self.ledger()["bundles"][f"{A}-b1"]["state"], "pr_open")

    def test_an_approved_pr_asks_and_the_config_can_make_it_auto(self):
        self.open_pr(draft=False, review="APPROVED")
        self.add_issue(2)
        self.assertEqual(self.routes_for_a()[0]["to"], "ask")
        self.merge_config(approved="auto")
        self.add_issue(3, edited="2026-12-03T00:00:00.000Z")
        [r] = self.routes_for_a()
        self.assertEqual((r["to"], r["tasks"]), ("reopen", [key(2), key(3)]))

    def test_draft_can_be_set_to_ask(self):
        self.merge_config(draft="ask")
        self.add_issue(2)
        self.assertEqual(self.routes_for_a()[0]["to"], "ask")

    def test_a_question_whose_pr_merged_first_goes_to_a_new_bundle(self):
        self.open_pr(draft=False)
        self.add_issue(2)
        self.routes_for_a()
        self.set_pr(self.PR, state="MERGED", draft=False)
        [r] = self.routes_for_a()
        self.assertEqual((r["to"], r["bundle"]), ("new", f"{A}-b2"))
        self.assertEqual(self.run_script("state.py", "answer", A, "merge").returncode, 1, "nothing left to answer")

    def test_a_task_the_worker_leaves_out_twice_stops(self):
        self.add_issue(2)
        self.routes_for_a()
        self.report(f"{A}-b1", pr=self.PR, handled=[body(A), key(1)])
        self.set_pr(self.PR)
        self.assertEqual(self.tasks(A)[key(2)], "open")
        self.routes_for_a()
        self.start()
        self.report(f"{A}-b1", pr=None, reason="ran out of time")
        self.assertEqual(self.tasks(A), {body(A): "in_pr", key(1): "in_pr", key(2): "stopped"})
        self.assertEqual(self.ledger()["bundles"][f"{A}-b1"]["state"], "pr_open", "the PR of the first run stays")

    def test_a_bad_merge_config_stops(self):
        self.merge_config(draft="sometimes", closed="auto")
        r = self.precheck()
        self.assertEqual(r.returncode, 10, r.stdout)
        self.assertIn("merge.draft: must be auto or ask, not sometimes", r.stdout)
        self.assertIn("merge.closed: unknown key", r.stdout)


def pr(n):
    return f"https://github.com/{REPO}/pull/{n}"


class Goals(BotHome):
    """Tickets A and E. Issues are added to them later; each names, or is given, the PR that caused it."""

    def setUp(self):
        super().setUp()
        self.write_config(dict(base_config(), max_parallel_workers=9))
        self.write_fixture(dict(base_fixture(), rows=[row(A), row(E)]))
        self.precheck()
        self.agent_run()

    def target_pr(self, n, state="OPEN", draft=True, review="", author="owner", base="main", head=None):
        self.edit_pr(pr(n), state=state, isDraft=draft, reviewDecision=review, author=author, baseRefName=base,
                     headRefName=head or f"feature/{n}")

    def add_issues(self, ticket, *ns, edited="2026-12-02T00:00:00.000Z"):
        self.edit_rows(**{ticket: {"body": " ".join(issue(n) for n in ns), "edited": edited}})

    def triage(self):
        self.assertEqual(self.precheck().returncode, 0)
        return {t["id"]: t for entry in self.state_file("pending.json")["triage"] for t in entry["tasks"]}

    def goal_routes(self, **targets):
        self.assertEqual(self.precheck().returncode, 0)
        _, routes = self.agent_run(targets=targets)
        return [r for r in routes if r.get("goal", "").startswith("pr#") or r["to"] == "awaiting_target"]

    def test_candidates_are_the_prs_the_issue_names_or_that_mention_it_but_not_those_that_close_it(self):
        self.target_pr(100)
        self.target_pr(101)
        self.target_pr(102)
        self.target_pr(103)
        self.target_pr(105)
        self.ok("stop", f"{E}-b1", "make room")
        b = self.start()
        self.report(b["bundle"], pr=pr(105), handled=[body(A)])
        self.write_gh(dict(self.gh, issues={issue(1): {
            "body": f"Follows #100. See {pr(101)} and issue #7.",
            "comments": ["Also related: example-org/example-app#102"],
            "closing": [101]}}, timeline={"1": [f"{REPO}#103", f"{REPO}#105", "other-org/other-app#104"]}))
        self.add_issues(A, 1)
        t = self.triage()[key(1)]
        self.assertEqual((t["needs"], t["candidates"]), (["label", "target"], [100, 102, 103]))

    def test_issues_of_one_goal_on_two_tickets_join_the_open_goal_pr(self):
        self.target_pr(100)
        self.add_issues(A, 1)
        self.add_issues(E, 2)
        [r] = self.goal_routes(**{key(1): 100, key(2): 100})
        self.assertEqual((r["to"], r["goal"], r["bundle"], r["mode"], r["tasks"], r["tickets"]),
                         ("new", "pr#100", "pr#100-b1", "join_target", [key(1), key(2)], [A, E]))
        while True:
            b = self.start()
            if b["bundle"] == "pr#100-b1":
                break
        self.assertEqual((b["pr"]["url"], b["target"]["head"], sorted(b["tickets"])),
                         (pr(100), "feature/100", [A, E]))
        for ticket, code in ((A, 0), (E, 0), (E, 3)):
            payload = {"id": ticket, "bundle": "pr#100-b1", "heading": "Bot: fixed", "text": "PR: " + pr(100)}
            r = self.run_script("notion_codex_adapter.py", "append", stdin=json.dumps(payload))
            self.assertEqual(r.returncode, code, "each ticket of the bundle gets its section once")

    def test_an_open_goal_pr_of_someone_else_always_asks(self):
        self.target_pr(100, author="someone-else")
        self.add_issues(A, 1)
        [r] = self.goal_routes(**{key(1): 100})
        self.assertEqual((r["to"], r["pr"], r["pr_state"], r["own"]), ("ask", pr(100), "draft", False))
        self.assertEqual(self.ok("answer", "pr#100", "merge")["answer"], "merge")
        self.precheck()
        _, routes = self.agent_run()
        [r] = [r for r in routes if r.get("goal") == "pr#100"]
        self.assertEqual((r["to"], r["mode"]), ("new", "join_target"))

    def test_an_open_goal_pr_in_review_asks_and_new_opens_a_pr_on_its_head(self):
        self.target_pr(100, draft=False, head="feature/x")
        self.add_issues(A, 1)
        self.assertEqual(self.goal_routes(**{key(1): 100})[0]["to"], "ask")
        self.ok("answer", "pr#100", "new")
        self.precheck()
        _, routes = self.agent_run()
        [r] = [r for r in routes if r.get("goal") == "pr#100"]
        self.assertEqual((r["to"], r["mode"], r["base"]), ("new", "new_pr", "feature/x"))

    def test_a_merged_goal_pr_gets_a_new_pr_on_the_branch_it_landed_on_not_a_pr_stacked_on_it(self):
        self.target_pr(100, state="MERGED", draft=False, base="stack/1", head="stack/2")
        self.target_pr(101, base="stack/2", head="stack/3")
        self.write_gh(dict(self.gh, branches=["main", "release/x"], merged_heads={"stack/1": "release/x"}))
        self.add_issues(A, 1, 2)
        [r] = self.goal_routes(**{key(1): 100, key(2): 100})
        self.assertEqual((r["to"], r["bundle"], r["mode"], r["base"], r["tasks"]),
                         ("new", "pr#100-b1", "new_pr", "release/x", [key(1), key(2)]))
        self.assertIsNone(self.ledger()["bundles"]["pr#100-b1"]["pr"])

    def test_a_merged_goal_pr_whose_branches_are_gone_lands_on_the_default_branch(self):
        self.target_pr(100, state="MERGED", draft=False, base="stack/1")
        self.write_gh(dict(self.gh, branches=["trunk"], default_branch="trunk"))
        self.add_issues(A, 1)
        self.assertEqual(self.goal_routes(**{key(1): 100})[0]["base"], "trunk")

    def test_a_task_with_no_goal_waits_and_the_others_go_on(self):
        self.target_pr(100, state="MERGED", draft=False)
        self.add_issues(A, 1, 2)
        routes = self.goal_routes(**{key(1): "ask"})
        self.assertEqual([(r["to"], r["tasks"]) for r in routes], [("awaiting_target", [key(1)])])
        self.assertEqual(self.tasks(A)[key(2)], "bundled", "issue 2's goal is the ticket; it goes on")
        self.assertEqual(self.ledger()["tasks"][key(2)]["bundle"], f"{A}-b1", "it joins A's queued bundle")
        self.precheck()
        pending = self.state_file("pending.json")
        self.assertEqual((pending["triage"], pending["route"]), ([], []),
                         "a task the owner is asked about wakes nothing")
        self.ok("claim")
        self.ok("release")
        self.ok("target", key(1), "100", "--source", "owner", "--evidence", "the owner said so")
        self.assertEqual(self.precheck().returncode, 0)
        _, routes = self.agent_run()
        self.assertEqual([(r["to"], r["goal"], r["tasks"]) for r in routes], [("new", "pr#100", [key(1)])])

    def test_retarget_clears_the_goal_and_the_owner_names_the_next(self):
        self.target_pr(100, state="MERGED", draft=False)
        self.add_issues(A, 1)
        self.goal_routes(**{key(1): 100})
        while (b := self.start())["bundle"] != "pr#100-b1":
            pass
        out = self.report("pr#100-b1", pr=None, retarget={key(1): "blame shows #99 added the line"})
        self.assertEqual(out["tasks"], {key(1): "open"})
        task = self.ledger()["tasks"][key(1)]
        self.assertEqual((task["goal"], task["retarget"]), (None, "blame shows #99 added the line"))
        t = self.triage()[key(1)]
        self.assertEqual((t["needs"], t["retarget"]), (["target"], "blame shows #99 added the line"))
        r = self.run_script("state.py", "target", key(1), "99", "--source", "inferred", "--evidence", "x")
        self.assertEqual(r.returncode, 1)
        self.assertIn("ask the owner", r.stderr)
        self.target_pr(99, state="MERGED", draft=False)
        self.assertEqual(self.ok("target", key(1), "99", "--source", "owner", "--evidence", "x")["goal"]["key"],
                         "pr#99")

    def test_a_before_pr_that_merges_first_is_told_once(self):
        self.target_pr(100, state="MERGED", draft=False)
        self.target_pr(107, base="main")
        self.add_issues(A, 1)
        self.precheck()
        claimed = self.ok("claim")
        self.ok("label", key(1), "bug")
        self.ok("target", key(1), "100", "--source", "candidates", "--evidence", "the issue names it",
                "--before", "107")
        self.ok("route")
        self.ok("release")
        self.assertTrue(claimed)
        self.assertEqual(self.ledger()["bundles"]["pr#100-b1"]["before"], [107])
        while (b := self.start())["bundle"] != "pr#100-b1":
            pass
        self.assertEqual(b["before"], [107])
        self.report("pr#100-b1", pr=pr(120), handled=[key(1)])
        self.target_pr(120)
        self.precheck()
        self.assertEqual([e["kind"] for e in (self.state_file("pending.json") or {}).get("events", [])], [])
        self.target_pr(107, state="MERGED", draft=False)
        self.assertEqual(self.precheck().returncode, 0)
        [e] = self.state_file("pending.json")["events"]
        self.assertEqual((e["kind"], e["bundle"], e["pr"], e["before"]),
                         ("order_broken", "pr#100-b1", pr(120), pr(107)))
        self.ok("claim")
        self.ok("release")
        self.precheck()
        self.assertEqual((self.state_file("pending.json") or {}).get("events", []), [])

    def test_a_goal_pr_closed_without_merging_holds_its_tasks_and_is_told_once(self):
        self.target_pr(100, state="CLOSED", draft=False)
        self.add_issues(A, 1)
        [r] = self.goal_routes(**{key(1): 100})
        self.assertEqual((r["to"], r["pr"]), ("target_closed", pr(100)))
        self.assertEqual(self.precheck().returncode, 0)
        [e] = self.state_file("pending.json")["events"]
        self.assertEqual((e["kind"], e["goal"], e["tasks"]), ("target_closed", "pr#100", [key(1)]))
        self.ok("claim")
        self.ok("release")
        self.precheck()
        self.assertEqual(self.state_file("pending.json")["events"], [])

    def test_a_number_that_is_neither_an_issue_nor_a_pr_is_no_candidate_and_stops_nothing(self):
        self.target_pr(100)
        self.write_gh(dict(self.gh, missing=[333333], issues={issue(1): {"body": "color #333333 since #100"}}))
        self.add_issues(A, 1)
        self.assertEqual(self.triage()[key(1)]["candidates"], [100])

    def test_the_goal_pr_of_a_join_target_bundle_stays_a_candidate(self):
        self.target_pr(100)
        self.add_issues(A, 1)
        self.goal_routes(**{key(1): 100})
        self.write_gh(dict(self.gh, issues={issue(2): {"body": "another regression from #100"}}))
        self.add_issues(E, 2)
        self.assertEqual(self.triage()[key(2)]["candidates"], [100])

    def test_two_running_bundles_of_one_ticket_each_append_once(self):
        self.target_pr(100, state="MERGED", draft=False)
        self.target_pr(101, state="MERGED", draft=False)
        self.add_issues(A, 1, 2)
        self.goal_routes(**{key(1): 100, key(2): 101})
        started = []
        while (b := self.start()) is not None:
            started.append(b["bundle"])
        self.assertIn("pr#100-b1", started)
        self.assertIn("pr#101-b1", started)
        for bid in ("pr#101-b1", "pr#100-b1"):
            payload = {"id": A, "bundle": bid, "heading": f"Bot: {bid}", "text": "PR: https://example.com/pr/1"}
            r = self.run_script("notion_codex_adapter.py", "append", stdin=json.dumps(payload))
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        bundles = self.ledger()["bundles"]
        self.assertEqual((bundles["pr#100-b1"]["appended_runs"], bundles["pr#101-b1"]["appended_runs"]),
                         ([[1, A]], [[1, A]]))

    def test_naming_a_closed_goal_pr_again_does_not_tell_it_twice(self):
        self.target_pr(100, state="CLOSED", draft=False)
        self.add_issues(A, 1)
        self.goal_routes(**{key(1): 100})
        self.precheck()
        self.ok("claim")
        self.ok("release")
        self.add_issues(A, 1, 2, edited="2026-12-03T00:00:00.000Z")
        self.goal_routes(**{key(2): 100})
        self.precheck()
        self.assertEqual(self.state_file("pending.json")["events"], [])

    def test_before_must_name_a_pr(self):
        self.target_pr(100, state="MERGED", draft=False)
        self.add_issues(A, 1)
        self.precheck()
        r = self.run_script("state.py", "target", key(1), "100", "--source", "candidates", "--evidence", "x",
                            "--before", "7")
        self.assertEqual(r.returncode, 1)
        self.assertIn("not a PR: #7", r.stderr)

    def test_retarget_ignores_a_body_task(self):
        b = self.start()
        self.report(b["bundle"], pr=pr(130), handled=[body(A)], retarget={body(A): "no"})
        self.assertEqual(self.ledger()["tasks"][body(A)]["goal"]["key"], A)

    def test_a_queued_join_target_bundle_whose_goal_pr_merged_opens_a_new_pr_where_it_landed(self):
        self.target_pr(100, base="release/x")
        self.add_issues(A, 1)
        self.goal_routes(**{key(1): 100})
        self.assertEqual(self.ledger()["bundles"]["pr#100-b1"]["mode"], "join_target")
        self.target_pr(100, state="MERGED", draft=False, base="release/x")
        self.precheck()
        b = self.ledger()["bundles"]["pr#100-b1"]
        self.assertEqual((b["mode"], b["pr"], b["base"], b["state"]), ("new_pr", None, "release/x", "queued"))

    def test_a_goal_pr_that_is_one_of_its_own_bundles_prs_is_that_bundles_goal(self):
        self.ok("stop", f"{E}-b1", "make room")
        b = self.start()
        self.report(b["bundle"], pr=pr(105), handled=[body(A)])
        self.target_pr(105)
        self.add_issues(E, 1)
        self.precheck()
        _, routes = self.agent_run(targets={key(1): 105})
        self.assertEqual(self.ledger()["tasks"][key(1)]["goal"]["key"], A)
        [r] = [r for r in routes if key(1) in r["tasks"]]
        self.assertEqual((r["to"], r["bundle"], r["tickets"]), ("reopen", f"{A}-b1", [A, E]))


class Workers(BotHome):
    def setUp(self):
        super().setUp()
        self.fx["rows"] += [row(F), row(G)]
        self.write_fixture(self.fx)
        self.precheck()
        self.agent_run()

    def bundle_ids(self, n):
        return [(b or {}).get("bundle") for b in (self.start() for _ in range(n))]

    # route makes the bundles in ticket id order: G (1...), A, D, E, F.

    def test_bundles_over_the_limit_wait(self):
        self.assertEqual(self.bundle_ids(3), [f"{G}-b1", f"{A}-b1", None])
        self.assertEqual(self.precheck().returncode, 1, "full: nothing to wake for")

    def test_a_free_slot_starts_the_oldest_queued_bundle_next_run(self):
        self.bundle_ids(2)
        self.report(f"{G}-b1", pr=None)
        r = self.precheck()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        workers = self.state_file("pending.json")["workers"]
        self.assertEqual((workers["running"], workers["queued"], workers["startable"]), (1, 3, 1))
        self.assertEqual(self.bundle_ids(2), [f"{D}-b1", None])

    def test_a_run_that_died_before_started_puts_its_bundle_back(self):
        self.assertEqual(self.run_script("state.py", "next").returncode, 0)
        self.assertEqual(self.ledger()["bundles"][f"{G}-b1"]["state"], "running")
        self.precheck()
        self.assertEqual(self.ledger()["bundles"][f"{G}-b1"]["state"], "queued")

    def test_a_bundle_is_never_started_twice(self):
        self.assertEqual(self.bundle_ids(1), [f"{G}-b1"])
        self.assertEqual(self.run_script("state.py", "started", f"{D}-b1", "--item", "2", "--dispatch", "x").returncode,
                         1, "only a bundle next started takes a worker")
        self.assertEqual(self.bundle_ids(2), [f"{A}-b1", None])

    def test_the_limit_is_configurable(self):
        cfg = base_config()
        cfg["max_parallel_workers"] = "1"
        self.write_config(cfg)
        self.assertEqual(self.bundle_ids(2), [f"{G}-b1", None])

    def test_a_bad_limit_stops(self):
        cfg = base_config()
        cfg["max_parallel_workers"] = "0"
        self.write_config(cfg)
        r = self.precheck()
        self.assertEqual(r.returncode, 10)
        self.assertIn("max_parallel_workers: must be a whole number of 1 or more", r.stdout)


class Changes(BotHome):
    def setUp(self):
        super().setUp()
        self.precheck()
        self.agent_run()
        self.start()

    def changed(self):
        return {c["id"]: c for c in self.state_file("pending.json")["changed"]}

    def test_status_and_assignee_changes_of_tickets_with_an_open_bundle_are_told_once(self):
        self.edit_rows(**{A: {"status": "In review"}, D: {"assignees": [OWNER, OTHER]}, E: {"assignees": [OTHER]}})
        self.assertEqual(self.precheck().returncode, 0)
        changed = self.changed()
        self.assertEqual(sorted(changed), [A, D, E])
        self.assertEqual((changed[A]["reason"], changed[A]["before"]["status"], changed[A]["bundles"]),
                         ("status changed", "Todo", [f"{A}-b1"]))
        self.assertEqual(changed[D]["reason"], "assignees changed")
        self.assertEqual(changed[E]["reason"], "assignee removed")
        self.ok("claim")
        self.ok("release")
        self.precheck()
        self.assertEqual(self.changed(), {})

    def test_an_unclaimed_change_is_told_by_the_next_pending(self):
        self.edit_rows(**{A: {"status": "In review"}})
        self.precheck()
        path = os.path.join(self.state, "pending.json")
        old = time.time() - 20 * 60
        os.utime(path, (old, old))
        self.assertEqual(self.precheck().returncode, 0)
        self.assertEqual(sorted(self.changed()), [A])

    def test_a_deleted_or_finished_ticket_is_told(self):
        with open(self.fixture) as f:
            fx = json.load(f)
        fx["rows"] = [r for r in fx["rows"] if r["id"] != A]
        self.write_fixture(fx)
        self.edit_rows(**{D: {"status": "Done"}})
        self.assertEqual(self.precheck().returncode, 0)
        changed = self.changed()
        self.assertEqual((changed[A]["reason"], changed[A]["ticket"]), ("missing", None))
        self.assertEqual(changed[D]["reason"], "status is now Done")


class EditedColumn(BotHome):
    def without_column(self):
        with open(self.fixture) as f:
            fx = json.load(f)
        del fx["schema"]["Edited"]
        self.write_fixture(fx)

    def test_stops_asks_once_and_starts_when_the_column_is_added(self):
        before = self.ledger()
        self.without_column()
        r = self.precheck()
        self.assertEqual(r.returncode, 16, r.stdout + r.stderr)
        self.assertIn('add a "Last edited time" property', r.stdout)
        self.assertEqual(self.state_file("stop.json")["kind"], "edited_column")
        self.assertEqual(self.ledger(), before, "a stop writes nothing")
        self.assertIsNone(self.state_file("pending.json"))
        wake = lambda: self.run_script("automation-precheck.sh", self.home).returncode  # noqa: E731
        self.assertEqual(wake(), 0, "wakes the agent to ask the owner")
        self.ok("ack-stop")
        self.assertEqual(wake(), 1, "asked once")
        self.assertEqual(self.state_file("stop.json")["kind"], "edited_column", "the ask stays recorded")
        self.write_fixture(base_fixture())
        self.assertEqual(self.precheck().returncode, 0)
        self.assertIsNone(self.state_file("stop.json"), "the column is there: the record of the ask goes")

    def test_the_baseline_needs_the_column(self):
        shutil.rmtree(self.state)
        self.without_column()
        self.assertEqual(self.run_script("precheck.py", "--baseline").returncode, 16)
        self.assertIsNone(self.ledger())


class Baseline(BotHome):
    def setUp(self):
        super().setUp()
        shutil.rmtree(self.state)

    def test_stops_until_the_baseline_is_recorded(self):
        r = self.precheck()
        self.assertEqual(r.returncode, 14, r.stdout + r.stderr)
        self.assertIn("stopped (14 baseline):", r.stdout)
        self.assertIn("--baseline", r.stdout)
        self.assertIsNone(self.state_file("pending.json"))
        self.assertEqual(self.state_file("stop.json")["kind"], "baseline")
        self.assertEqual(self.run_script("automation-precheck.sh", self.home).returncode, 0,
                         "wakes the agent once to tell the owner")

    def test_after_the_baseline_only_new_tickets_and_issues_are_worked(self):
        self.edit_rows(**{A: {"body": issue(1)}})
        r = self.baseline()
        self.assertIn("recorded 3 tickets", r.stdout)
        self.assertEqual(self.tasks(A), {body(A): "baseline", key(1): "baseline"})
        self.assertIsNone(self.state_file("stop.json"))
        self.assertEqual(self.precheck().returncode, 1)
        self.fx["rows"].append(row(F))
        self.write_fixture(self.fx)
        self.assertEqual(self.precheck().returncode, 0)
        self.assertEqual([e["ticket"]["id"] for e in self.state_file("pending.json")["triage"]], [F])

    def test_running_the_baseline_again_keeps_the_records_it_has(self):
        self.baseline()
        self.fx["rows"].append(row(F))
        self.write_fixture(self.fx)
        self.assertEqual(self.precheck().returncode, 0)
        self.agent_run()
        self.fx["rows"].append(row(G))
        self.write_fixture(self.fx)
        self.assertIn("recorded 1 tickets", self.baseline().stdout)
        self.assertEqual((self.tasks(F), self.tasks(G)), ({body(F): "bundled"}, {body(G): "baseline"}))


class PropertyFilters(BotHome):
    def setUp(self):
        super().setUp()
        self.fx["rows"] = [row(A, props={"Priority": "High"}), row(D, props={"Priority": ""}),
                           row(E, props={"Priority": "Low", "Tags": json.dumps(["ops", "ui"])}),
                           row(F, props={"Priority": "High", "Tags": json.dumps(["ops"])})]
        self.write_fixture(self.fx)

    def picked(self, **notion):
        cfg = base_config()
        cfg["notion"].update(notion)
        self.write_config(cfg)
        r = self.precheck()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return [e["ticket"]["id"] for e in self.state_file("pending.json")["triage"]]

    def test_exclude_empty_values(self):
        self.assertEqual(self.picked(exclude={"Priority": ['""']}), [A, E, F])

    def test_include_only_some_values(self):
        self.assertEqual(self.picked(include={"Priority": ["High"]}), [A, F])

    def test_include_and_exclude_on_a_multi_value_property(self):
        self.assertEqual(self.picked(include={"Priority": ["High", "Low"]}, exclude={"Tags": ["ui"]}), [A, F])

    def test_the_baseline_records_only_filtered_tickets_and_a_ticket_that_starts_matching_is_new(self):
        shutil.rmtree(self.state)
        cfg = base_config()
        cfg["notion"]["exclude"] = {"Priority": ['""']}
        self.write_config(cfg)
        self.assertIn("recorded 3 tickets", self.baseline().stdout)
        self.edit_rows(**{D: {"props": {"Priority": "Low"}}})
        self.assertEqual(self.precheck().returncode, 0)
        self.assertEqual([e["ticket"]["id"] for e in self.state_file("pending.json")["triage"]], [D])

    def test_an_unknown_filter_property_stops(self):
        cfg = base_config()
        cfg["notion"]["include"] = {"Severity": ["High"]}
        self.write_config(cfg)
        r = self.precheck()
        self.assertEqual(r.returncode, 12, r.stdout)
        self.assertIn("'Severity' is not a property", r.stdout)

    def test_an_unknown_url_property_stops(self):
        cfg = base_config()
        cfg["notion"]["url_properties"] = ["PR URL"]
        self.write_config(cfg)
        r = self.precheck()
        self.assertEqual(r.returncode, 12, r.stdout)
        self.assertIn("notion.url_properties 'PR URL' is not a property", r.stdout)

    def test_a_filter_must_be_a_list(self):
        cfg = base_config()
        cfg["notion"]["include"] = {"Priority": "High"}
        self.write_config(cfg)
        r = self.precheck()
        self.assertEqual(r.returncode, 10, r.stdout)
        self.assertIn("notion.include.Priority: must be a non-empty list", r.stdout)


class Busy(BotHome):
    def age(self, name, seconds):
        path = os.path.join(self.state, name)
        t = time.time() - seconds
        os.utime(path, (t, t))

    def test_a_fresh_processing_file_means_busy_and_a_stale_one_is_dropped(self):
        self.precheck()
        self.run_script("state.py", "claim")
        r = self.precheck()
        self.assertEqual(r.returncode, 1)
        self.assertIn("busy", r.stdout)
        self.age("processing.json", 2 * 3600)
        self.assertEqual(self.precheck().returncode, 0)
        self.assertIsNone(self.state_file("processing.json"))
        self.assertIsNotNone(self.state_file("pending.json"))

    def test_a_fresh_pending_file_means_busy_and_an_old_one_is_recomputed(self):
        self.assertEqual(self.precheck().returncode, 0)
        self.assertEqual(self.precheck().returncode, 1)
        pending = self.state_file("pending.json")
        pending["generated_at"] = "old"
        with open(os.path.join(self.state, "pending.json"), "w") as f:
            json.dump(pending, f)
        self.age("pending.json", 20 * 60)
        self.assertEqual(self.precheck().returncode, 0)
        self.assertNotEqual(self.state_file("pending.json")["generated_at"], "old")

    def test_claim_without_pending_fails(self):
        self.assertEqual(self.run_script("state.py", "claim").returncode, 1)


class Stops(BotHome):
    def assert_stop(self, code, kind, needle):
        r = self.precheck()
        self.assertEqual(r.returncode, code, r.stdout + r.stderr)
        self.assertIn(f"stopped ({code} {kind}):", r.stdout)
        self.assertIn(f"stopped ({code} {kind}):", r.stderr)
        self.assertIn(needle, r.stdout)
        stop = self.state_file("stop.json")
        self.assertEqual((stop["code"], stop["kind"], stop["reported"]), (code, kind, False))
        self.assertIn(needle, stop["message"])
        self.assertIsNone(self.state_file("pending.json"))
        return stop

    def test_missing_config_key(self):
        cfg = base_config()
        del cfg["repository"]
        del cfg["notion"]["assignee_user_id"]
        self.write_config(cfg)
        stop = self.assert_stop(10, "config", "repository: missing")
        self.assertIn("notion.assignee_user_id: missing", stop["message"])

    def test_an_unknown_key_is_named(self):
        cfg = base_config()
        cfg["ask"] = {"feature_request": {"mode": "skip"}}
        self.write_config(cfg)
        self.assert_stop(10, "config", "ask: unknown key")

    def test_post_fix_comments_is_true_or_false(self):
        self.write_config(dict(base_config(), post_fix_comments="yes"))
        r = self.precheck()
        self.assertEqual(r.returncode, 10)
        self.assertIn("post_fix_comments: must be true or false, not yes", r.stdout)

    def test_broken_yaml_names_the_line(self):
        with open(os.path.join(self.home, "config", "automations", "aerosmith.yaml"), "a") as f:
            f.write("not a mapping line\n")
        self.assert_stop(10, "config", "line ")

    def test_wrong_property_name(self):
        cfg = base_config()
        cfg["notion"]["assignee_property"] = "Owner"
        self.write_config(cfg)
        self.assert_stop(12, "schema", "'Owner' is not a property")

    def test_wrong_property_type(self):
        cfg = base_config()
        cfg["notion"]["assignee_property"] = "Due"
        self.write_config(cfg)
        self.assert_stop(12, "schema", "'Due' is a date property, not person")

    def test_wrong_link_name(self):
        cfg = base_config()
        cfg["codex"]["link_name"] = "Elsewhere"
        self.write_config(cfg)
        self.assert_stop(11, "account", "no Notion link named 'Elsewhere'")

    def test_wrong_workspace(self):
        cfg = base_config()
        cfg["codex"]["workspace_name"] = "Other Inc."
        self.write_config(cfg)
        self.assert_stop(11, "account", "not 'Other Inc.'")

    def test_no_links_says_to_log_in(self):
        fx = base_fixture()
        fx["links"] = []
        self.write_fixture(fx)
        self.assert_stop(11, "account", "log in to Codex")

    def test_a_repeated_stop_keeps_since_and_reported_and_a_good_run_clears_it(self):
        fx = base_fixture()
        fx["links"] = []
        self.write_fixture(fx)
        first = self.assert_stop(11, "account", "log in")
        self.assertEqual(self.run_script("state.py", "ack-stop").returncode, 0)
        self.precheck()
        again = self.state_file("stop.json")
        self.assertEqual(again["since"], first["since"])
        self.assertTrue(again["reported"])
        self.write_fixture(base_fixture())
        self.assertEqual(self.precheck().returncode, 0)
        self.assertIsNone(self.state_file("stop.json"))


class AutomationPrecheck(BotHome):
    def wake(self):
        return self.run_script("automation-precheck.sh", self.home).returncode

    def test_wakes_for_work_and_not_for_nothing(self):
        self.assertEqual(self.wake(), 0)
        self.agent_run(default="feature")
        self.assertEqual(self.wake(), 1)

    def test_wakes_once_per_new_stop(self):
        cfg = base_config()
        cfg["codex"]["link_name"] = "Elsewhere"
        self.write_config(cfg)
        self.assertEqual(self.wake(), 0)
        self.assertEqual(self.wake(), 0, "not reported yet: wake again")
        self.run_script("state.py", "ack-stop")
        self.assertEqual(self.wake(), 1)
        cfg["codex"]["link_name"] = "Another"
        self.write_config(cfg)
        self.assertEqual(self.wake(), 0, "a different stop wakes the agent")


SECRET = "-".join(["fake", "jev", "value", "for", "tests"])


class FakeServer:
    """A local stand-in for Jev (POST /v1/systemone) and for Notion's upload URL (POST /upload)."""

    def __init__(self):
        self.answers = {}  # ticket title -> the label Jev answers ("bug" when unlisted)
        self.mode = "ok"   # ok, error (HTTP 500 that echoes the Authorization header), slow, or redirect
        self.requests, self.uploads, self.redirected = [], [], []
        fake = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                fake.redirected.append(self.headers.get("Authorization"))
                return self.reply(200, {"answers": {"label": {"choice": "bug"}}})

            def do_POST(self):
                body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
                if self.path == "/redirected":
                    fake.redirected.append(self.headers.get("Authorization"))
                    return self.reply(200, {"answers": {"label": {"choice": "bug"}}})
                if self.path == "/upload":
                    upload_id = self.headers.get("X-Upload")
                    fake.uploads.append({"x_upload": upload_id, "body": body})
                    return self.reply(200, {"file_upload_id": upload_id, "status": "uploaded",
                                            "suggested_markdown": f'<file source="file-upload://{upload_id}" />'})
                req = json.loads(body)
                fake.requests.append({"auth": self.headers.get("Authorization"), "body": req})
                if fake.mode == "slow":
                    time.sleep(2.5)
                if fake.mode == "redirect":
                    self.send_response(302)
                    self.send_header("Location", fake.url + "/redirected")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return None
                if fake.mode == "error":
                    return self.reply(500, {"echo": self.headers.get("Authorization")})
                choice = fake.answers.get(req["state"]["title"], "bug")
                return self.reply(200, {"model": req["model"], "answers": {"label": {"type": "choice",
                                                                                      "choice": choice}}})

            def reply(self, code, data):
                out = json.dumps(data).encode()
                try:
                    self.send_response(code)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(out)))
                    self.end_headers()
                    self.wfile.write(out)
                except (BrokenPipeError, ConnectionResetError):
                    pass

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_port}"

    def close(self):
        self.server.shutdown()
        self.server.server_close()


class JevHome(BotHome):
    """Jev on, answered by FakeServer; tickets A (bug), D (improvement), E (feature), F (verification)."""

    def setUp(self):
        super().setUp()
        self.jev = FakeServer()
        self.addCleanup(self.jev.close)
        self.key_file = os.path.join(self.home, "keys", "api-key")
        os.makedirs(os.path.dirname(self.key_file))
        with open(self.key_file, "w") as f:
            f.write(SECRET + "\n")
        self.fx["rows"] = [row(A, title="saving crashes", text="Pressing save shows an error."),
                           row(D, title="make the list faster"), row(E, title="add an export button"),
                           row(F, title="check the access logs")]
        self.write_fixture(self.fx)
        self.jev.answers = {"saving crashes": "bug", "make the list faster": "improvement",
                            "add an export button": "feature", "check the access logs": "verification"}
        self.write_config(self.jev_config())

    def jev_config(self, **jev):
        cfg = base_config()
        cfg["jev"] = dict({"enabled": "true", "api_key_file": self.key_file,
                           "url": self.jev.url + "/v1/systemone", "timeout_seconds": "1"}, **jev)
        return cfg

    def run_script(self, name, *args, stdin=""):
        r = super().run_script(name, *args, stdin=stdin)
        self.__dict__.setdefault("outputs", []).append(r.stdout + r.stderr)
        return r

    def body_labels(self):
        tasks = self.ledger()["tasks"]
        return {t: (tasks[body(t)]["label"], tasks[body(t)]["state"]) for t in (A, D, E, F)}

    def test_labels_send_bugs_and_improvements_to_a_bundle_and_skip_the_rest(self):
        r = self.precheck()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.body_labels(), {A: ("bug", "open"), D: ("improvement", "open"),
                                              E: ("feature", "skipped"), F: ("verification", "skipped")})
        pending = self.state_file("pending.json")
        self.assertEqual((pending["triage"], pending["route"]), ([], [A, D]))
        self.assertEqual(self.appends(), [])
        sent = {q["body"]["state"]["title"]: q for q in self.jev.requests}
        self.assertEqual(sent["saving crashes"]["body"]["state"]["body"], "Pressing save shows an error.")
        self.assertEqual(sent["saving crashes"]["auth"], "Bearer " + SECRET)
        criteria = sent["saving crashes"]["body"]["questions"]["label"]["criteria"]
        self.assertEqual(list(criteria), ["bug", "improvement", "feature", "verification"])
        self.assertIn("検証", criteria["verification"])
        self.assertEqual(sent["saving crashes"]["body"]["model"], "jev-1.14.0")
        _, routes = self.agent_run()
        self.assertEqual([r["ticket"] for r in routes], [A, D])
        self.assertEqual(self.start()["tasks"][0]["action"], "fix")

    def test_only_skipped_tasks_do_not_wake_the_agent(self):
        self.fx["rows"] = [r for r in self.fx["rows"] if r["id"] in (E, F)]
        self.write_fixture(self.fx)
        self.assertEqual(self.precheck().returncode, 1)
        self.assertEqual(self.tasks(E), {body(E): "skipped"})
        self.assertEqual(self.run_script("automation-precheck.sh", self.home).returncode, 1)

    def test_a_jev_error_leaves_the_tasks_unlabeled_and_the_agent_picks(self):
        self.jev.mode = "error"
        r = self.precheck()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("HTTP 500", r.stdout)
        self.assertEqual(self.body_labels(), {t: (None, "unlabeled") for t in (A, D, E, F)})
        self.assertEqual(len(self.jev.requests), 1, "one failure stops asking Jev for this run")
        r = self.run_script("state.py", "label", body(A))
        self.assertEqual(r.returncode, 1)
        self.assertIn("pick one of the labels: bug, improvement, feature, verification", r.stderr)
        self.assertEqual(self.run_script("state.py", "label", body(A), "chore").returncode, 1)
        self.assertEqual(self.ok("label", body(A), "improvement")["state"], "open")
        self.assertEqual(self.ok("label", body(E), "feature")["state"], "skipped")
        self.assertEqual(self.ledger()["tasks"][body(A)]["action"], "improve")

    def test_a_jev_timeout_leaves_the_tasks_unlabeled(self):
        self.jev.mode = "slow"
        self.assertEqual(self.precheck().returncode, 0)
        self.assertEqual(self.body_labels(), {t: (None, "unlabeled") for t in (A, D, E, F)})

    def test_a_redirect_is_not_followed_with_the_key(self):
        self.jev.mode = "redirect"
        self.assertEqual(self.precheck().returncode, 0)
        self.assertEqual(self.jev.redirected, [])
        self.assertEqual(self.body_labels()[A], (None, "unlabeled"))

    def test_the_key_goes_only_over_https(self):
        self.write_config(self.jev_config(url="http://jev.example.com/v1/systemone"))
        r = self.precheck()
        self.assertEqual(r.returncode, 10, r.stdout)
        self.assertIn("jev.url: must be https", r.stdout)

    def test_the_agent_cannot_relabel_a_task_jev_labeled(self):
        self.precheck()
        r = self.run_script("state.py", "label", body(A), "feature")
        self.assertEqual(r.returncode, 1)
        self.assertIn("labeled bug", r.stderr)

    def test_issue_tasks_are_left_to_the_agent(self):
        self.edit_rows(**{A: {"body": f"Pressing save shows an error. {issue(1)}"}})
        self.precheck()
        self.assertEqual(self.tasks(A), {body(A): "open", key(1): "unlabeled"})
        self.assertEqual(len(self.jev.requests), 4, "one request per ticket body")

    def test_enabled_without_a_key_stops_and_names_where_the_key_goes(self):
        for content in (None, "  \n"):
            os.remove(self.key_file) if os.path.exists(self.key_file) else None
            if content is not None:
                with open(self.key_file, "w") as f:
                    f.write(content)
            r = self.precheck()
            self.assertEqual(r.returncode, 15, r.stdout + r.stderr)
            self.assertIn("stopped (15 jev_key): jev.enabled is true but no typesafe API key is registered at "
                          + self.key_file, r.stdout)
            self.assertEqual(self.state_file("stop.json")["kind"], "jev_key")
            self.assertIsNone(self.state_file("pending.json"))
        self.assertEqual(self.jev.requests, [])
        self.assertEqual(self.run_script("automation-precheck.sh", self.home).returncode, 0, "tells the owner once")
        self.assertEqual(self.run_script("precheck.py", "--baseline").returncode, 0, "the baseline needs no key")

    def test_the_key_never_appears_in_output_or_state(self):
        self.jev.mode = "error"
        self.precheck()
        self.jev.mode = "ok"
        self.fx["rows"].append(row(G, title="saving crashes"))
        self.write_fixture(self.fx)
        os.remove(os.path.join(self.state, "pending.json"))
        self.precheck()
        self.assertTrue(self.jev.requests and all(q["auth"] == "Bearer " + SECRET for q in self.jev.requests))
        for out in self.outputs:
            self.assertNotIn(SECRET, out)
        for name in os.listdir(self.state):
            with open(os.path.join(self.state, name)) as f:
                self.assertNotIn(SECRET, f.read(), name)

    def test_labels_and_their_actions_are_configurable(self):
        cfg = self.jev_config()
        cfg["labels"] = {"defect": {"description": "it is broken", "action": "improve"},
                         "chore": {"description": "no code change", "action": "skip"}}
        self.write_config(cfg)
        self.jev.answers = {"saving crashes": "defect", "make the list faster": "chore",
                            "add an export button": "defect", "check the access logs": "chore"}
        self.assertEqual(self.precheck().returncode, 0)
        self.assertEqual(self.body_labels(), {A: ("defect", "open"), D: ("chore", "skipped"),
                                              E: ("defect", "open"), F: ("chore", "skipped")})
        self.assertEqual(self.ledger()["tasks"][body(A)]["action"], "improve")
        self.assertEqual(self.jev.requests[0]["body"]["questions"]["label"]["criteria"],
                         {"defect": "it is broken", "chore": "no code change"})

    def test_a_label_jev_did_not_offer_counts_as_an_error(self):
        self.jev.answers["saving crashes"] = "question"
        self.assertEqual(self.precheck().returncode, 0)
        self.assertEqual(self.body_labels()[A], (None, "unlabeled"))

    def test_a_bad_label_config_stops(self):
        cfg = self.jev_config(enabled="yes")
        cfg["labels"] = {"bug": {"description": "broken", "action": "later"}, "other": {"action": "skip"}}
        self.write_config(cfg)
        r = self.precheck()
        self.assertEqual(r.returncode, 10, r.stdout)
        for needle in ("labels.bug.action: later is not one of fix, improve, skip",
                       "labels.other.description: missing", "jev.enabled: must be true or false"):
            self.assertIn(needle, r.stdout)

    def test_jev_off_sends_nothing_and_the_agent_labels(self):
        os.remove(self.key_file)
        self.write_config(base_config())
        r = self.precheck()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.body_labels(), {t: (None, "unlabeled") for t in (A, D, E, F)})
        self.assertEqual(self.jev.requests, [])
        self.assertEqual([lab["name"] for lab in self.state_file("pending.json")["labels"]],
                         ["bug", "improvement", "feature", "verification"])


class AppendGuard(BotHome):
    """A's bundle runs; D's and E's are queued; C is not the owner's."""

    def setUp(self):
        super().setUp()
        self.uploads = FakeServer()
        self.addCleanup(self.uploads.close)
        self.fx["upload_url"] = self.uploads.url + "/upload"
        self.write_fixture(self.fx)
        self.precheck()
        self.agent_run()
        self.assertEqual(self.start()["bundle"], f"{A}-b1")
        self.files = []
        for name, data in (("before.png", b"\x89PNG fake"), ("after.mp4", b"fake video")):
            path = os.path.join(self.home, name)
            with open(path, "wb") as f:
                f.write(data)
            self.files.append(path)

    def raw_update(self, **args):
        return self.run_script("notion_codex_adapter.py", "raw", "call", "notion.notion-update-page",
                               "--args", json.dumps(args))

    def test_appends_one_section_with_the_files_once_per_run_of_the_running_bundle(self):
        r = self.append(f"https://app.notion.com/p/{A}", self.files)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(json.loads(r.stdout), {"ok": True, "files": 2})
        [call] = self.appends()
        args = call["arguments"]
        self.assertEqual((args["page_id"], args["command"], args["position"]), (A, "insert_content", {"type": "end"}))
        self.assertTrue(args["content"].startswith("## Bot: reproduced and fixed\n"))
        self.assertIn("PR: https://example.com/pr/1", args["content"])
        self.assertIn("file-upload://upload-before.png", args["content"])
        self.assertIn("file-upload://upload-after.mp4", args["content"])
        self.assertEqual(sorted(u["x_upload"] for u in self.uploads.uploads),
                         ["upload-after.mp4", "upload-before.png"])
        bodies = {u["x_upload"]: u["body"] for u in self.uploads.uploads}
        self.assertIn(b"fake video", bodies["upload-after.mp4"])
        self.assertIn(b"Content-Type: video/mp4", bodies["upload-after.mp4"], "a video is shown as a video")
        self.assertIn(b"Content-Type: image/png", bodies["upload-before.png"])
        second = self.append(A)
        self.assertEqual(second.returncode, 3)
        self.assertIn(f"already has the section of this run of {A}-b1", second.stdout)
        self.assertEqual(len(self.appends()), 1)
        self.assertEqual(self.ledger()["bundles"][f"{A}-b1"]["appended_runs"], [[1, A]])

    def test_refuses_every_ticket_but_one_whose_bundle_runs(self):
        for page, needle in ((D, "no running worker"), (C, "not a ticket aerosmith holds")):
            r = self.append(page, self.files)
            self.assertEqual(r.returncode, 3, r.stdout)
            self.assertEqual(json.loads(r.stdout)["error"]["kind"], "refused")
            self.assertIn(needle, r.stdout)
        self.report(f"{A}-b1", pr=None)
        self.assertIn("no running worker", self.append(A).stdout)
        self.assertEqual((self.appends(), self.uploads.uploads), ([], []))

    def test_refuses_a_page_outside_the_data_source(self):
        self.edit_rows(**{A: {"in_data_source": False}})
        r = self.append(A)
        self.assertEqual(r.returncode, 3, r.stdout)
        self.assertIn("not a row of the configured data source", r.stdout)
        self.assertEqual(self.appends(), [])

    def test_uploads_only_images_and_videos(self):
        r = self.append(A, [self.files[0], self.key_like()])
        self.assertEqual(r.returncode, 3, r.stdout)
        self.assertIn("is not an image or a video", r.stdout)
        self.assertEqual((self.calls("notion.notion-create-file-upload"), self.appends()), ([], []))

    def key_like(self):
        path = os.path.join(self.home, "api-key")
        with open(path, "w") as f:
            f.write("secret")
        return path

    def test_refuses_text_that_names_a_page_or_database(self):
        for text in ('<page url="https://app.notion.com/p/' + C + '">x</page>', "< Database url=x>"):
            r = self.append(A, text=text)
            self.assertEqual(r.returncode, 3, r.stdout)
            self.assertIn("would move it", r.stdout)
            r = self.raw_update(page_id=A, command="insert_content", content="## h\n\n" + text)
            self.assertEqual(r.returncode, 3, r.stderr)
        self.assertEqual(self.appends(), [])

    def test_refuses_a_missing_file_before_uploading_anything(self):
        r = self.append(A, self.files + [os.path.join(self.home, "nope.png")])
        self.assertEqual(r.returncode, 3, r.stdout)
        self.assertIn("not a file", r.stdout)
        self.assertEqual((self.calls("notion.notion-create-file-upload"), self.appends()), ([], []))

    def test_raw_call_inserts_only_at_the_end_of_the_running_ticket(self):
        for args, needle in (({"page_id": A, "command": "replace_content", "new_str": "x"}, "only page_id"),
                             ({"page_id": A, "command": "update_content", "content": "## x"}, "insert_content"),
                             ({"page_id": A, "command": "insert_content", "content": "## x",
                               "position": {"type": "start"}}, "insert_content"),
                             ({"page_id": A, "command": "insert_content", "content": "no heading"}, "## heading"),
                             ({"page_id": D, "command": "insert_content", "content": "## x"}, "no running worker"),
                             ({"page_id": f"https://www.notion.so/Other-{C}?v={A}", "command": "insert_content",
                               "content": "## x"}, "not a URL")):
            r = self.raw_update(**args)
            self.assertEqual(r.returncode, 3, args)
            self.assertIn(needle, r.stderr)
        r = self.run_script("notion_codex_adapter.py", "raw", "call", "notion.notion-create-file-upload",
                            "--args", json.dumps({"filename": "x.png"}))
        self.assertEqual(r.returncode, 3)
        self.assertEqual(self.appends(), [])
        r = self.raw_update(page_id=A, command="insert_content", content="## Bot\n\ndone")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.raw_update(page_id=A, command="insert_content", content="## again").returncode, 3)
        self.assertEqual(len(self.appends()), 1)
        self.assertEqual(self.ledger()["tickets"][A]["own_writes"][-1]["heading"], "Bot")

    def test_raw_call_refuses_a_tool_outside_the_allowlist(self):
        for tool in ("notion.search", "notion.notion-create-comment"):
            r = self.run_script("notion_codex_adapter.py", "raw", "call", tool, "--args", "{}")
            self.assertEqual(r.returncode, 3)
            self.assertIn(f"{tool} is not allowed", r.stderr)

    def test_fetch_bodies_and_history_refuse_a_page_outside_the_data_source(self):
        self.edit_rows(**{C: {"in_data_source": False}})
        for op, payload in (("fetch", {"id": C}), ("history", {"id": C}), ("bodies", {"ids": [A, C]})):
            r = self.run_script("notion_codex_adapter.py", op, stdin=json.dumps(payload))
            self.assertEqual(r.returncode, 3, r.stdout)
        r = self.run_script("notion_codex_adapter.py", "bodies", stdin=json.dumps({"ids": [A]}))
        self.assertEqual(json.loads(r.stdout), {"bodies": {A: "body of ticket a"}})


class ExampleConfig(unittest.TestCase):
    def setUp(self):
        self.bot = tempfile.mkdtemp(prefix="aerosmith-bot.")
        self.addCleanup(shutil.rmtree, self.bot)

    def test_the_example_config_parses_and_the_scripts_run(self):
        os.makedirs(os.path.join(self.bot, "config", "automations"))
        shutil.copyfile(os.path.join(AUTOMATION, "config.example.yaml"), os.path.join(self.bot, "config", "automations", "aerosmith.yaml"))
        env = dict(os.environ, CODEX_BIN="/nonexistent/codex")
        r = subprocess.run([sys.executable, os.path.join(SCRIPTS, "precheck.py"),
                            "--home", self.bot], capture_output=True, text=True, env=env)
        self.assertEqual(r.returncode, 13, r.stdout + r.stderr)
        self.assertIn("cannot start /nonexistent/codex", r.stdout)

    def test_the_example_labels_are_the_documented_defaults(self):
        sys.path.insert(0, SCRIPTS)
        import aerosmith
        with open(os.path.join(AUTOMATION, "config.example.yaml")) as f:
            text = f.read()
        block = text[text.index("# labels:"):text.index("\njev:")]
        uncommented = "\n".join(line[2:] for line in block.splitlines() if line.startswith("# ") and
                                 (line.startswith("# labels:") or line.startswith("#  ")))
        example = aerosmith.parse_yaml(text.replace(block, uncommented + "\n"))
        defaults = aerosmith.parse_config(aerosmith.parse_yaml(text), self.bot)
        self.assertEqual(aerosmith.parse_config(example, self.bot).labels, defaults.labels)
        self.assertEqual([lab.action for lab in defaults.labels], ["fix", "improve", "skip", "skip"])
        self.assertFalse(defaults.jev.enabled, "Jev is off by default")


class WorkerModels(unittest.TestCase):
    def setUp(self):
        self.bots_root = tempfile.mkdtemp(prefix="aerosmith-bots.")
        self.addCleanup(shutil.rmtree, self.bots_root)
        self.home = os.path.join(self.bots_root, "bot")
        os.makedirs(self.home)
        self.state = os.path.join(self.home, "state", "aerosmith")
        self.fixture = os.path.join(self.home, "fixture.json")
        self.gh_fixture = os.path.join(self.home, "gh.json")
        self.log = os.path.join(self.home, "calls.jsonl")
        self.gh_log = os.path.join(self.home, "gh-calls.jsonl")
        self.bin = os.path.join(self.home, "bin")
        os.makedirs(self.bin)
        with open(os.path.join(self.bin, "gh"), "w") as f:
            f.write(f'#!/bin/sh\nexec "{sys.executable}" "{FAKE_GH}" "$@"\n')
        os.chmod(os.path.join(self.bin, "gh"), 0o755)
        self.write_json(self.gh_fixture, {})
        self.write_config(base_config())
        self.write_json(self.fixture, dict(base_fixture(), rows=[]))
        self.assertEqual(self.run_script("precheck.py", "--baseline").returncode, 0)
        self.write_json(self.fixture, base_fixture())

    def write_json(self, path, data):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f)

    def write_text(self, path, text):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)

    def write_config(self, cfg):
        self.write_text(os.path.join(self.home, "config", "automations", "aerosmith.yaml"), to_yaml(cfg) + "\n")

    def write_bot_json(self, data):
        self.write_json(os.path.join(self.home, "bot.json"), data)

    def write_bot_models(self, text):
        self.write_text(os.path.join(self.home, "config", "worker-models.yaml"), text)

    def write_global_models(self, text, root=None):
        self.write_text(os.path.join(root or self.bots_root, "_orca", "worker-models.yaml"), text)

    def run_script(self, name, *args, extra_env=None):
        env = dict(os.environ, CODEX_BIN=FAKE, FAKE_CODEX_FIXTURE=self.fixture, FAKE_CODEX_LOG=self.log,
                   FAKE_GH_FIXTURE=self.gh_fixture, FAKE_GH_LOG=self.gh_log,
                   PATH=self.bin + os.pathsep + os.environ.get("PATH", ""))
        env.pop("ORCA_BOTS_ROOT", None)
        if extra_env:
            env.update(extra_env)
        cmd = [sys.executable, os.path.join(SCRIPTS, name), "--home", self.home]
        return subprocess.run(cmd + list(args), capture_output=True, text=True, env=env, timeout=120)

    def state_file(self, name):
        path = os.path.join(self.state, name)
        if not os.path.exists(path):
            return None
        with open(path, encoding="utf-8") as f:
            return json.load(f)

    def queue_one_bundle(self):
        r = self.run_script("precheck.py")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        pending = self.state_file("pending.json")
        self.assertEqual(self.run_script("state.py", "claim").returncode, 0)
        batch = self.state_file("processing.json")
        for entry in batch["triage"]:
            for t in entry["tasks"]:
                if "label" in t["needs"]:
                    r = self.run_script("state.py", "label", t["id"], "bug")
                    self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.run_script("state.py", "route").returncode, 0)
        self.assertEqual(self.run_script("state.py", "release").returncode, 0)
        return pending

    def clear_logs(self):
        for p in (self.log, self.gh_log):
            if os.path.exists(p):
                os.remove(p)

    def test_override_and_inheritance_order_without_effort_leak(self):
        self.write_global_models(
            "claude:\n  model: global-claude\n  effort: low\n"
            "antigravity:\n  model: global-ag\n  effort: medium\n"
            "codex:\n  model: global-codex\n  effort: high\n"
        )
        self.write_bot_models(
            "antigravity:\n  model: bot-ag\n"
            "claude:\n  model: bot-claude\n  effort: medium\n"
        )
        cfg = base_config()
        cfg["worker_models"] = {"default": {"claude": {"model": "override-claude"}}}
        self.write_config(cfg)
        self.write_bot_json({"agent": "claude"})

        pending = self.queue_one_bundle()
        self.assertEqual(pending["worker_model"], {
            "agent": "claude", "model": "override-claude", "effort": None, "source": "override"})
        self.assertEqual(pending["worker_start_args"], ["--agent", "claude", "--model", "override-claude"])

        r = self.run_script("state.py", "next", "--agent", "antigravity")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        out = json.loads(r.stdout)
        self.assertEqual(out["worker_model"], {
            "agent": "antigravity", "model": "bot-ag", "effort": None, "source": "bot"})
        self.assertEqual(out["worker_start_args"], ["--agent", "antigravity", "--model", "bot-ag"])

        r = self.run_script("state.py", "next", "--agent", "codex")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        out = json.loads(r.stdout)
        self.assertEqual(out["worker_model"], {
            "agent": "codex", "model": "global-codex", "effort": "high", "source": "global"})
        self.assertEqual(out["worker_start_args"], ["--agent", "codex", "--model", "global-codex", "--effort", "high"])

        raw_state = json.dumps(self.state_file("state.json"))
        self.assertNotIn("worker_model", raw_state)
        self.assertNotIn("worker_start_args", raw_state)

    def test_claude_with_effort_and_antigravity_without_effort(self):
        cfg = base_config()
        cfg["worker_models"] = {"default": {
            "claude": {"model": "claude-opus-5-6", "effort": "high"},
            "antigravity": {"model": "gemini-helium-xhigh"},
        }}
        self.write_config(cfg)
        self.write_bot_json({"agent": "claude"})

        pending = self.queue_one_bundle()
        self.assertEqual(pending["worker_model"], {
            "agent": "claude", "model": "claude-opus-5-6", "effort": "high", "source": "override"})
        self.assertEqual(pending["worker_start_args"],
                         ["--agent", "claude", "--model", "claude-opus-5-6", "--effort", "high"])

        r = self.run_script("state.py", "next")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        out = json.loads(r.stdout)
        self.assertEqual(out["worker_start_args"],
                         ["--agent", "claude", "--model", "claude-opus-5-6", "--effort", "high"])

        r = self.run_script("state.py", "next", "--agent", "antigravity")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        out = json.loads(r.stdout)
        self.assertEqual(out["worker_model"], {
            "agent": "antigravity", "model": "gemini-helium-xhigh", "effort": None, "source": "override"})
        self.assertEqual(out["worker_start_args"], ["--agent", "antigravity", "--model", "gemini-helium-xhigh"])

    def test_orca_bots_root_env_var_and_agent_default(self):
        alt_root = tempfile.mkdtemp(prefix="aerosmith-alt-root.")
        self.addCleanup(shutil.rmtree, alt_root)
        self.write_global_models("claude:\n  model: parent-claude\n")
        self.write_global_models("claude:\n  model: env-claude\n  effort: low\n", root=alt_root)
        self.write_bot_json({"agent": "claude"})

        r = self.run_script("precheck.py", extra_env={"ORCA_BOTS_ROOT": alt_root})
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        pending = self.state_file("pending.json")
        self.assertEqual(pending["worker_model"], {
            "agent": "claude", "model": "env-claude", "effort": "low", "source": "global"})
        self.assertEqual(pending["worker_start_args"],
                         ["--agent", "claude", "--model", "env-claude", "--effort", "low"])

        os.remove(os.path.join(self.state, "pending.json"))
        r = self.run_script("precheck.py", "--agent", "other-agent", extra_env={"ORCA_BOTS_ROOT": alt_root})
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        pending = self.state_file("pending.json")
        self.assertEqual(pending["worker_model"], {
            "agent": "other-agent", "model": None, "effort": None, "source": "default"})
        self.assertEqual(pending["worker_start_args"], ["--agent", "other-agent"])

    def test_missing_bot_json_omits_fields_and_agent_flag_supplies_them(self):
        cfg = base_config()
        cfg["worker_models"] = {"default": {"claude": {"model": "claude-opus-5-6", "effort": "high"}}}
        self.write_config(cfg)

        pending = self.queue_one_bundle()
        self.assertNotIn("worker_model", pending)
        self.assertNotIn("worker_start_args", pending)

        r = self.run_script("state.py", "next")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        out = json.loads(r.stdout)
        self.assertNotIn("worker_model", out)
        self.assertNotIn("worker_start_args", out)

        r = self.run_script("state.py", "next", "--agent", "claude")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        out = json.loads(r.stdout)
        self.assertEqual(out["worker_start_args"],
                         ["--agent", "claude", "--model", "claude-opus-5-6", "--effort", "high"])

        r = self.run_script("precheck.py", "--agent", "claude")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.state_file("pending.json")["worker_model"]["agent"], "claude")

    def test_reads_the_antigravity_quota_once_and_next_keeps_what_changed_meanwhile(self):
        self.write_bot_json({"agent": "antigravity"})
        self.write_bot_models("antigravity:\n  model: gemini-helium-high\n  fallbacks: [claude-opus-5-5-high]\n")
        agy, agy_log = os.path.join(self.bin, "agy"), os.path.join(self.home, "agy-calls")
        ledger_path = os.path.join(self.state, "state.json")
        groups = [{"name": "Gemini Models", "buckets": [{"remaining_fraction": 0.02}]},
                  {"name": "Claude and GPT models", "buckets": [{"remaining_fraction": 0.8}]}]
        answer = json.dumps({"status": "SUCCESS", "command": {"name": "usage", "data": {"groups": groups}}})
        self.write_text(agy, f"""#!{sys.executable}
import json
with open({agy_log!r}, "a") as f:
    f.write("called\\n")
with open({ledger_path!r}) as f:
    ledger = json.load(f)
for ticket in ledger["tickets"].values():
    ticket["item"] = 77  # another session writes while agy answers
with open({ledger_path!r}, "w") as f:
    json.dump(ledger, f)
print({answer!r})
""")
        os.chmod(agy, 0o755)

        def agy_calls():
            with open(agy_log) as f:
                n = len(f.readlines())
            os.remove(agy_log)
            return n

        pending = self.queue_one_bundle()
        self.assertEqual(pending["worker_model"]["model"], "claude-opus-5-5-high")
        self.assertEqual(agy_calls(), 1)
        r = self.run_script("state.py", "next")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(json.loads(r.stdout)["worker_model"]["model"], "claude-opus-5-5-high")
        self.assertEqual(agy_calls(), 1)
        self.assertEqual({t["item"] for t in self.state_file("state.json")["tickets"].values()}, {77})

    def test_corrupt_bot_json_dangling_symlink_and_bad_agent_args(self):
        self.queue_one_bundle()
        before_ledger = self.state_file("state.json")
        bot_json = os.path.join(self.home, "bot.json")

        for cmd in (("precheck.py", "--agent"), ("state.py", "next", "--agent")):
            r = self.run_script(*cmd)
            self.assertEqual(r.returncode, 2, f"{cmd}: {r.stdout}{r.stderr}")

        self.clear_logs()
        r = self.run_script("precheck.py", "--agent", "")
        self.assertEqual(r.returncode, 10, r.stdout + r.stderr)
        self.assertFalse(os.path.exists(self.log))
        self.assertFalse(os.path.exists(self.gh_log))
        r = self.run_script("state.py", "next", "--agent", "")
        self.assertEqual(r.returncode, 10, r.stdout + r.stderr)
        self.assertEqual(self.state_file("state.json"), before_ledger)

        cases = [
            ("text", "{not json"),
            ("text", '{"name": "bot"}'),
            ("text", '["claude"]'),
            ("text", '{"agent": "claude code"}'),
            ("symlink", os.path.join(self.home, "nonexistent.json")),
            ("dir", None),
        ]
        for kind, value in cases:
            if os.path.lexists(bot_json):
                shutil.rmtree(bot_json) if os.path.isdir(bot_json) and not os.path.islink(bot_json) else os.remove(bot_json)
            if kind == "text":
                self.write_text(bot_json, value)
            elif kind == "symlink":
                os.symlink(value, bot_json)
            else:
                os.mkdir(bot_json)
            self.clear_logs()
            r = self.run_script("precheck.py")
            self.assertEqual(r.returncode, 10, f"{kind}={value!r}: {r.stdout}{r.stderr}")
            self.assertFalse(os.path.exists(self.log), f"{kind}={value!r} called Codex")
            self.assertFalse(os.path.exists(self.gh_log), f"{kind}={value!r} called gh")
            r = self.run_script("state.py", "next")
            self.assertEqual(r.returncode, 10, f"{kind}={value!r}: {r.stdout}{r.stderr}")
            self.assertEqual(self.state_file("state.json"), before_ledger)

    def test_corrupt_bot_and_global_worker_models_fail_fast(self):
        self.queue_one_bundle()
        before_ledger = self.state_file("state.json")
        self.write_bot_json({"agent": "claude"})

        for target in ("bot", "global"):
            bot_path = os.path.join(self.home, "config", "worker-models.yaml")
            global_path = os.path.join(self.bots_root, "_orca", "worker-models.yaml")
            for p in (bot_path, global_path):
                if os.path.exists(p):
                    os.remove(p)
            broken = "claude:\n  effort: high\n"
            if target == "bot":
                self.write_bot_models(broken)
            else:
                self.write_global_models(broken)
            cfg = base_config()
            cfg["jev"] = {"enabled": "true", "api_key_file": os.path.join(self.home, "missing-key")}
            self.write_config(cfg)
            self.clear_logs()
            r = self.run_script("precheck.py")
            self.assertEqual(r.returncode, 10, f"{target}: {r.stdout}{r.stderr}")
            self.assertFalse(os.path.exists(self.log), f"{target} called Codex")
            self.assertFalse(os.path.exists(self.gh_log), f"{target} called gh")
            r = self.run_script("state.py", "next")
            self.assertEqual(r.returncode, 10, f"{target}: {r.stdout}{r.stderr}")
            self.assertEqual(self.state_file("state.json"), before_ledger)

    def test_baseline_ignores_corrupt_bot_json(self):
        self.write_text(os.path.join(self.home, "bot.json"), "{not json")
        r = self.run_script("precheck.py", "--baseline", "--agent", "claude")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_validation_errors(self):
        sys.path.insert(0, SCRIPTS)
        import aerosmith

        def parse_raw(yaml_tail):
            cfg_path = os.path.join(self.home, "config", "automations", "aerosmith.yaml")
            self.write_text(cfg_path, to_yaml(base_config()) + "\n" + yaml_tail)
            return self.run_script("precheck.py")

        r = parse_raw("worker_models:\n  by_event:\n    claude:\n      model: m\n")
        self.assertEqual(r.returncode, 10, r.stdout)
        self.assertIn("worker_models.by_event: unknown key; allowed keys are default", r.stdout)

        r = parse_raw("worker_models: nope\n")
        self.assertEqual(r.returncode, 10, r.stdout)
        self.assertIn("worker_models: must be a mapping", r.stdout)
        self.assertNotIn("unknown key", r.stdout)

        bad_cases = [
            ("worker_models:\n  default: nope\n", "worker_models.default: must be a mapping"),
            ("worker_models:\n  default:\n    claude:\n", "worker_models.default.claude: must be a mapping"),
            ("worker_models:\n  default:\n    claude: scalar\n", "worker_models.default.claude: must be a mapping"),
            ("worker_models:\n  default:\n    claude:\n      - item\n", "worker_models.default.claude: must be a mapping"),
            ("worker_models:\n  default:\n    claude:\n      effort: high\n", "worker_models.default.claude.model: missing"),
            ('worker_models:\n  default:\n    claude:\n      model: ""\n',
             "worker_models.default.claude.model: must be a non-empty string"),
            ('worker_models:\n  default:\n    claude:\n      model: "   "\n',
             "worker_models.default.claude.model: must be a non-empty string"),
            ("worker_models:\n  default:\n    claude:\n      model: m\n      effort:\n",
             "worker_models.default.claude.effort: must be a non-empty string"),
            ('worker_models:\n  default:\n    claude:\n      model: m\n      effort: ""\n',
             "worker_models.default.claude.effort: must be a non-empty string"),
            ('worker_models:\n  default:\n    claude:\n      model: m\n      effort: "   "\n',
             "worker_models.default.claude.effort: must be a non-empty string"),
            ("worker_models:\n  default:\n    claude:\n      model: m\n      effort:\n        - high\n",
             "worker_models.default.claude.effort: must be a non-empty string"),
            ("worker_models:\n  default:\n    claude:\n      model: m\n      extra: x\n",
             "worker_models.default.claude.extra: unknown key"),
            ("worker_models:\n  default:\n    bad agent:\n      model: m\n",
             "agent must be a non-empty string with no whitespace"),
        ]
        for yaml_tail, needle in bad_cases:
            r = parse_raw(yaml_tail)
            self.assertEqual(r.returncode, 10, f"{yaml_tail!r}: {r.stdout}{r.stderr}")
            self.assertIn(needle, r.stdout, yaml_tail)

        parsed = aerosmith.parse_config(
            aerosmith.parse_yaml(
                to_yaml(base_config()) + "\nworker_models:\n  default:\n    claude:\n      model: m\n      effort: null\n"
            ),
            self.home,
        )
        self.assertEqual(parsed.worker_models["claude"].effort, "null")

        data = aerosmith.parse_yaml(to_yaml(base_config()))
        data["worker_models"] = {"default": {"": {"model": "m"}}}
        with self.assertRaises(aerosmith.ConfigError) as ctx:
            aerosmith.parse_config(data, self.home)
        self.assertIn("agent must be a non-empty string with no whitespace", str(ctx.exception))

        for tail in ("worker_models:\n", "worker_models:\n  default:\n"):
            parsed = aerosmith.parse_config(aerosmith.parse_yaml(to_yaml(base_config()) + "\n" + tail), self.home)
            self.assertEqual(parsed.worker_models, {})

    def test_example_and_readme_worker_models_blocks_parse_and_match(self):
        sys.path.insert(0, SCRIPTS)
        import aerosmith

        def parse_block(yaml_text):
            raw = to_yaml(base_config()) + "\n" + yaml_text + "\n"
            return aerosmith.parse_config(aerosmith.parse_yaml(raw), self.home).worker_models

        with open(os.path.join(AUTOMATION, "config.example.yaml"), encoding="utf-8") as f:
            example_text = f.read()
        marker = "# worker_models:"
        block = example_text[example_text.index(marker):]
        uncommented = "\n".join(line[2:] for line in block.splitlines() if line.startswith("# "))
        example_models = parse_block(uncommented)
        self.assertEqual(example_models["claude"], aerosmith.ModelSpec(model="claude-opus-5-6", effort="high"))
        self.assertEqual(example_models["antigravity"], aerosmith.ModelSpec(model="gemini-helium-xhigh", effort=None))

        for readme_name in ("README.md", "README.ja.md"):
            with open(os.path.join(AUTOMATION, readme_name), encoding="utf-8") as f:
                text = f.read()
            start = text.index("```yaml\nworker_models:") + len("```yaml\n")
            end = text.index("\n```", start)
            readme_models = parse_block(text[start:end])
            self.assertEqual(readme_models, example_models, readme_name)


if __name__ == "__main__":
    unittest.main()
