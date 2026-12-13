"""Behavior of notion-ticket-broker against a fake Codex app-server (tests/fake_codex.py).

Every test runs the real scripts as subprocesses in a temporary bot home and asserts exit codes,
state files, and output. Run: python3 -m unittest discover -s tests (dev/test-notion-ticket-broker.sh).
"""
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
FAKE = os.path.join(HERE, "fake_codex.py")

DS = "00000000-0000-0000-0000-000000000000"
OWNER = "00000000-0000-0000-0000-000000000001"
OTHER = "00000000-0000-0000-0000-000000000002"
A, B, C, D, E = ("a" * 32, "b" * 32, "c" * 32, "d" * 32, "e" * 32)
F, G, H = ("f" * 32, "1" * 32, "2" * 32)


def base_config():
    return {
        "codex": {"home": "", "link_name": "Example", "workspace_name": "Example Inc."},
        "notion": {"data_source_id": DS, "title_property": "Name", "status_property": "Status",
                   "assignee_property": "Assignee", "assignee_user_id": OWNER,
                   "exclude_statuses": ["Done", "Canceled"]},
        "repository": "example-org/example-app",
        "state_dir": "state/notion-ticket-broker",
        "ask": {"unclear_category": {"via": "orca", "to": "owner"},
                "feature_request": {"via": "orca", "to": "owner"}},
        "adapter": "",
    }


def to_yaml(value, indent=0):
    pad = " " * indent
    lines = []
    for key, v in value.items():
        if isinstance(v, dict):
            lines.append(f"{pad}{key}:  # a comment")
            lines.append(to_yaml(v, indent + 2))
        elif isinstance(v, list):
            lines.append(f"{pad}{key}:")
            lines += [f"{pad}  - {item}" for item in v]
        else:
            lines.append(f'{pad}{key}: "{v}"')
    return "\n".join(lines)


def row(rid, status="Todo", assignees=(OWNER,), title=None, inside=True, props=None):
    return {"id": rid, "title": title or f"ticket {rid[0]}", "status": status, "assignees": list(assignees),
            "in_data_source": inside, "props": props or {}}


def base_fixture():
    return {
        "links": [{"link_id": "link-1", "link_name": "Example", "profile_workspace_name": "Example Inc."}],
        "data_source_id": DS,
        "schema": {"Name": "title", "Status": "status", "Assignee": "person", "Due": "date",
                   "Priority": "select", "Tags": "multi_select"},
        "rows": [row(A), row(B, status="Done"), row(C, assignees=(OTHER,)), row(D, status="In progress"), row(E)],
        "history": "Status: Todo -> In progress",
    }


class BotHome(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp(prefix="ntb-home.")
        self.addCleanup(shutil.rmtree, self.home)
        self.state = os.path.join(self.home, "state", "notion-ticket-broker")
        self.fixture = os.path.join(self.home, "fixture.json")
        self.log = os.path.join(self.home, "calls.jsonl")
        self.write_config(base_config())
        self.write_fixture(dict(base_fixture(), rows=[]))
        self.baseline()
        self.write_fixture(base_fixture())

    def baseline(self):
        r = self.run_script("precheck.py", "--baseline")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return r

    def write_config(self, cfg):
        os.makedirs(os.path.join(self.home, "config"), exist_ok=True)
        with open(os.path.join(self.home, "config", "notion-ticket-broker.yaml"), "w") as f:
            f.write(to_yaml(cfg) + "\n")

    def write_fixture(self, fx):
        self.fx = fx
        with open(self.fixture, "w") as f:
            json.dump(fx, f)

    def edit_rows(self, **changes):
        fx = self.fx
        for r in fx["rows"]:
            r.update(changes.get(r["id"], {}))
        self.write_fixture(fx)

    def run_script(self, name, *args, stdin=""):
        env = dict(os.environ, CODEX_BIN=FAKE, FAKE_CODEX_FIXTURE=self.fixture, FAKE_CODEX_LOG=self.log)
        cmd = ([os.path.join(SCRIPTS, name)] if name.endswith(".sh")
               else [sys.executable, os.path.join(SCRIPTS, name), "--home", self.home])
        return subprocess.run(cmd + list(args), input=stdin, capture_output=True, text=True, env=env, timeout=120)

    def precheck(self):
        return self.run_script("precheck.py")

    def state_file(self, name):
        path = os.path.join(self.state, name)
        if not os.path.exists(path):
            return None
        with open(path) as f:
            return json.load(f)

    def take_all(self, outcome="in_progress"):
        """What the agent does with a batch: claim, mark each ticket, release."""
        claimed = self.run_script("state.py", "claim")
        self.assertEqual(claimed.returncode, 0, claimed.stderr)
        batch = json.loads(claimed.stdout)
        for n, t in enumerate(batch["new"], 1):
            self.assertEqual(self.run_script("state.py", "mark", t["url"], outcome, "--item", str(n)).returncode, 0)
        self.assertEqual(self.run_script("state.py", "release").returncode, 0)
        return batch

    def comments(self):
        if not os.path.exists(self.log):
            return []
        with open(self.log) as f:
            calls = [json.loads(line) for line in f]
        return [c for c in calls if c["tool"] == "notion.notion-create-comment"]


class Picking(BotHome):
    def test_picks_only_new_tickets_assigned_to_the_owner(self):
        r = self.precheck()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        pending = self.state_file("pending.json")
        self.assertEqual(sorted(t["id"] for t in pending["new"]), [A, D, E])
        self.assertEqual(pending["changed"], [])
        self.assertIsNone(self.state_file("stop.json"))

    def test_rechecks_assignee_and_status_from_a_replaced_adapter(self):
        script = os.path.join(self.home, "my-adapter")
        rows = [{"id": A, "url": "u", "title": "a", "status": "Todo", "assignees": [OWNER]},
                {"id": B, "url": "u", "title": "b", "status": "Done", "assignees": [OWNER]},
                {"id": C, "url": "u", "title": "c", "status": "Todo", "assignees": [OTHER]}]
        answers = {"accounts": {"accounts": [{"name": "Example", "workspace": "Example Inc."}]},
                   "schema": {"properties": {"Name": "title", "Status": "status", "Assignee": "person"}},
                   "query": {"tickets": rows}}
        with open(script, "w") as f:
            f.write(f"#!{sys.executable}\nimport json, sys\nprint(json.dumps({answers!r}[sys.argv[-1]]))\n")
        os.chmod(script, 0o755)
        cfg = base_config()
        cfg["adapter"] = "my-adapter"
        self.write_config(cfg)
        self.assertEqual(self.precheck().returncode, 0)
        self.assertEqual([t["id"] for t in self.state_file("pending.json")["new"]], [A])

    def test_does_not_pick_a_ticket_twice(self):
        self.assertEqual(self.precheck().returncode, 0)
        self.take_all()
        processed = self.state_file("processed.json")
        self.assertEqual(processed[A]["outcome"], "in_progress")
        self.assertEqual(processed[A]["item"], 1)
        self.assertFalse(processed[A]["commented"])
        r = self.precheck()
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("nothing to do", r.stdout)
        self.assertIsNone(self.state_file("pending.json"))
        self.assertIsNone(self.state_file("processing.json"))

    def test_picks_status_and_assignee_changes_of_in_progress_tickets(self):
        self.precheck()
        self.take_all()
        self.edit_rows(**{A: {"status": "In review"}, D: {"assignees": [OWNER, OTHER]},
                          E: {"assignees": [OTHER]}})
        r = self.precheck()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        changed = {c["id"]: c for c in self.state_file("pending.json")["changed"]}
        self.assertEqual(sorted(changed), [A, D, E])
        self.assertEqual(changed[A]["reason"], "status changed")
        self.assertEqual(changed[A]["before"]["status"], "Todo")
        self.assertEqual(changed[A]["ticket"]["status"], "In review")
        self.assertEqual(changed[D]["reason"], "assignees changed")
        self.assertEqual(changed[E]["reason"], "assignee removed")

    def test_reports_a_deleted_or_finished_ticket_as_changed(self):
        self.precheck()
        self.take_all()
        fx = self.fx
        fx["rows"] = [r for r in fx["rows"] if r["id"] != A]
        self.write_fixture(fx)
        self.edit_rows(**{D: {"status": "Done"}})
        self.assertEqual(self.precheck().returncode, 0)
        changed = {c["id"]: c for c in self.state_file("pending.json")["changed"]}
        self.assertEqual(changed[A]["reason"], "missing")
        self.assertIsNone(changed[A]["ticket"])
        self.assertEqual(changed[D]["reason"], "status is now Done")

    def test_ignores_changes_of_done_tickets(self):
        self.precheck()
        self.take_all(outcome="done")
        self.edit_rows(**{A: {"status": "In review"}, D: {"assignees": [OTHER]}})
        r = self.precheck()
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIsNone(self.state_file("pending.json"))

    def test_marking_a_change_takes_the_new_snapshot(self):
        self.precheck()
        self.take_all()
        self.edit_rows(**{A: {"status": "In review"}})
        self.precheck()
        self.run_script("state.py", "claim")
        self.assertEqual(self.run_script("state.py", "mark", A, "in_progress").returncode, 0)
        self.run_script("state.py", "release")
        self.assertEqual(self.state_file("processed.json")[A]["status"], "In review")
        self.assertEqual(self.state_file("processed.json")[A]["item"], 1)
        self.assertEqual(self.precheck().returncode, 1)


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

    def test_after_the_baseline_only_new_tickets_are_picked(self):
        r = self.baseline()
        self.assertIn("recorded 3 tickets", r.stdout)
        self.assertEqual(self.state_file("processed.json")[A]["outcome"], "baseline")
        self.assertIsNone(self.state_file("stop.json"))
        self.assertEqual(self.precheck().returncode, 1)
        self.fx["rows"].append(row(F))
        self.write_fixture(self.fx)
        self.assertEqual(self.precheck().returncode, 0)
        self.assertEqual([t["id"] for t in self.state_file("pending.json")["new"]], [F])

    def test_changes_of_baseline_tickets_are_not_picked(self):
        self.baseline()
        self.edit_rows(**{A: {"status": "In review"}, D: {"assignees": [OWNER, OTHER]},
                          E: {"assignees": [OTHER]}})
        self.assertEqual(self.precheck().returncode, 1)
        self.edit_rows(**{E: {"assignees": [OWNER]}})
        self.assertEqual(self.precheck().returncode, 1, "reassigned back: still a baseline ticket")

    def test_running_the_baseline_again_keeps_the_records_it_has(self):
        self.baseline()
        self.precheck()
        self.fx["rows"].append(row(F))
        self.write_fixture(self.fx)
        self.assertEqual(self.precheck().returncode, 0)
        self.take_all()
        self.fx["rows"].append(row(G))
        self.write_fixture(self.fx)
        self.assertIn("recorded 1 tickets", self.baseline().stdout)
        processed = self.state_file("processed.json")
        self.assertEqual((processed[F]["outcome"], processed[G]["outcome"]), ("in_progress", "baseline"))


class Workers(BotHome):
    def setUp(self):
        super().setUp()
        self.fx["rows"] += [row(F), row(G)]
        self.write_fixture(self.fx)
        self.assertEqual(self.precheck().returncode, 0)
        self.take_all()

    def queue(self, *ids):
        for t in ids:
            r = self.run_script("state.py", "queue", t)
            self.assertEqual(r.returncode, 0, r.stderr)

    def next(self):
        r = self.run_script("state.py", "next")
        return json.loads(r.stdout)["id"] if r.returncode == 0 else None

    def test_every_new_ticket_is_picked_in_one_run(self):
        self.assertEqual(sorted(self.state_file("processed.json")), sorted([A, D, E, F, G]))

    def test_tickets_over_the_limit_wait(self):
        self.queue(A, D, E)
        self.assertEqual([self.next(), self.next(), self.next()], [A, D, None])
        processed = self.state_file("processed.json")
        self.assertEqual([processed[t]["worker"]["state"] for t in (A, D, E)], ["running", "running", "queued"])
        r = self.precheck()
        self.assertEqual(r.returncode, 1, "full: nothing to wake for")

    def test_a_free_slot_starts_the_oldest_queued_ticket_next_run(self):
        self.queue(A, D, G, E)
        self.next()
        self.next()
        self.run_script("state.py", "mark", A, "done")
        r = self.precheck()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        workers = self.state_file("pending.json")["workers"]
        self.assertEqual((workers["running"], workers["queued"], workers["startable"]), (1, 2, 1))
        self.assertEqual([self.next(), self.next()], [G, None])

    def test_a_queued_ticket_is_never_started_twice(self):
        self.queue(A)
        self.assertEqual(self.next(), A)
        self.queue(A)
        self.assertEqual(self.state_file("processed.json")[A]["worker"]["state"], "running")
        self.assertIsNone(self.next())
        self.queue(D)
        self.assertEqual([self.next(), self.next()], [D, None])

    def test_a_queued_ticket_is_not_picked_again_as_unfinished(self):
        self.queue(A)
        self.run_script("state.py", "mark", D, "done")
        self.run_script("state.py", "mark", E, "done")
        self.run_script("state.py", "mark", F, "done")
        self.run_script("state.py", "mark", G, "done")
        self.next()
        self.assertEqual(self.precheck().returncode, 1)

    def test_stopping_a_queued_ticket_takes_it_out_of_the_queue(self):
        self.queue(A, D)
        self.run_script("state.py", "mark", A, "stopped")
        self.assertEqual(self.next(), D)
        self.assertNotIn("worker", self.state_file("processed.json")[A])

    def test_the_limit_is_configurable(self):
        cfg = base_config()
        cfg["max_parallel_workers"] = "1"
        self.write_config(cfg)
        self.queue(A, D)
        self.assertEqual([self.next(), self.next()], [A, None])

    def test_a_bad_limit_stops(self):
        cfg = base_config()
        cfg["max_parallel_workers"] = "0"
        self.write_config(cfg)
        r = self.precheck()
        self.assertEqual(r.returncode, 10)
        self.assertIn("max_parallel_workers: must be a whole number of 1 or more", r.stdout)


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
        return [t["id"] for t in self.state_file("pending.json")["new"]]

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
        self.assertEqual([t["id"] for t in self.state_file("pending.json")["new"]], [D])

    def test_an_unknown_filter_property_stops(self):
        cfg = base_config()
        cfg["notion"]["include"] = {"Severity": ["High"]}
        self.write_config(cfg)
        r = self.precheck()
        self.assertEqual(r.returncode, 12, r.stdout)
        self.assertIn("'Severity' is not a property", r.stdout)

    def test_a_filter_must_be_a_list(self):
        cfg = base_config()
        cfg["notion"]["include"] = {"Priority": "High"}
        self.write_config(cfg)
        r = self.precheck()
        self.assertEqual(r.returncode, 10, r.stdout)
        self.assertIn("notion.include.Priority: must be a non-empty list", r.stdout)


class Asks(BotHome):
    def test_feature_requests_are_skipped_by_default(self):
        self.precheck()
        self.take_all()
        r = self.run_script("state.py", "ask", A, "feature_request", "Build it?")
        self.assertEqual(r.returncode, 1)
        self.assertIn("state.py skip", r.stderr)
        r = self.run_script("state.py", "skip", A, "feature_request")
        self.assertEqual(r.returncode, 0, r.stderr)
        record = self.state_file("processed.json")[A]
        self.assertEqual((record["outcome"], record["skipped_as"]), ("skipped", "feature_request"))
        self.assertEqual(json.loads(self.run_script("state.py", "asks").stdout)["asks"], [])
        self.assertEqual(self.comment_on(A).returncode, 3, "no comment on a skipped ticket")
        self.edit_rows(**{A: {"status": "In review"}})
        self.assertEqual(self.precheck().returncode, 1, "a skipped ticket is never picked again")

    def test_skip_is_refused_when_the_scene_asks(self):
        cfg = base_config()
        cfg["ask"]["feature_request"]["mode"] = "digest"
        self.write_config(cfg)
        self.precheck()
        self.take_all()
        r = self.run_script("state.py", "skip", A, "feature_request")
        self.assertEqual(r.returncode, 1)
        self.assertIn("not skip", r.stderr)
        self.assertEqual(self.run_script("state.py", "skip", A, "unclear_category").returncode, 1)
        self.assertEqual(self.run_script("state.py", "ask", A, "feature_request", "Build it?").returncode, 0)

    def test_unclear_category_cannot_be_skipped(self):
        cfg = base_config()
        cfg["ask"]["unclear_category"]["mode"] = "skip"
        self.write_config(cfg)
        r = self.precheck()
        self.assertEqual(r.returncode, 10, r.stdout)
        self.assertIn("ask.unclear_category.mode: skip is not one of digest, each", r.stdout)

    def test_ask_modes_can_be_digest_or_each(self):
        cfg = base_config()
        cfg["ask"]["feature_request"]["mode"] = "each"
        self.write_config(cfg)
        self.precheck()
        self.take_all()
        self.run_script("state.py", "mark", A, "in_progress", "--item", "9")
        self.assertEqual(self.run_script("state.py", "ask", A, "feature_request", "Build it?").returncode, 0)
        self.assertEqual(self.run_script("state.py", "ask", D, "unclear_category", "Bug or request?").returncode, 0)
        r = self.run_script("state.py", "asks")
        self.assertEqual(r.returncode, 0, r.stderr)
        asks = {a["id"]: a for a in json.loads(r.stdout)["asks"]}
        self.assertEqual((asks[A]["mode"], asks[A]["item"], asks[A]["question"]), ("each", 9, "Build it?"))
        self.assertEqual((asks[D]["mode"], asks[D]["scene"]), ("digest", "unclear_category"))

    def test_answered_and_finished_tickets_leave_the_open_questions(self):
        self.precheck()
        self.take_all()
        for t in (A, D, E):
            self.run_script("state.py", "ask", t, "unclear_category", "Bug or request?")
        self.assertEqual(self.run_script("state.py", "answered", A).returncode, 0)
        self.run_script("state.py", "mark", D, "stopped")
        self.assertEqual([a["id"] for a in json.loads(self.run_script("state.py", "asks").stdout)["asks"]], [E])

    def test_the_digest_item_is_kept_apart_from_the_tickets(self):
        self.precheck()
        self.take_all()
        self.assertIsNone(json.loads(self.run_script("state.py", "asks").stdout)["digest_item"])
        self.assertEqual(self.run_script("state.py", "digest-item", "7").returncode, 0)
        self.run_script("state.py", "ask", A, "unclear_category", "Bug or request?")
        asks = json.loads(self.run_script("state.py", "asks").stdout)
        self.assertEqual((asks["digest_item"], asks["asks"][0]["item"]), (7, 1))
        self.assertEqual(self.run_script("state.py", "digest-item", "--clear").returncode, 0)
        self.assertIsNone(json.loads(self.run_script("state.py", "asks").stdout)["digest_item"])
        self.assertEqual(self.run_script("state.py", "digest-item", "x").returncode, 2)

    def test_a_ticket_left_without_an_item_or_a_question_is_picked_again(self):
        self.precheck()
        batch = json.loads(self.run_script("state.py", "claim").stdout)
        for t in batch["new"]:
            self.run_script("state.py", "mark", t["id"], "in_progress")
        self.run_script("state.py", "mark", A, "in_progress", "--item", "4")
        self.run_script("state.py", "ask", D, "unclear_category", "Bug or request?")
        self.run_script("state.py", "release")
        self.edit_rows(**{E: {"status": "In review"}})
        self.assertEqual(self.precheck().returncode, 0)
        pending = self.state_file("pending.json")
        self.assertEqual([t["id"] for t in pending["new"]], [E])
        self.assertEqual(pending["changed"], [])

    def test_only_an_in_progress_ticket_can_ask(self):
        self.precheck()
        self.take_all(outcome="done")
        r = self.run_script("state.py", "ask", A, "unclear_category", "Bug or request?")
        self.assertEqual(r.returncode, 1)
        self.assertIn("not an in_progress ticket", r.stderr)
        self.assertEqual(self.run_script("state.py", "ask", A, "other_scene", "?").returncode, 2)

    def comment_on(self, page):
        return self.run_script("notion_codex_adapter.py", "comment", stdin=json.dumps({"id": page, "text": "x"}))

    def test_an_unknown_ask_key_stops(self):
        cfg = base_config()
        cfg["ask"]["unclear_category"]["mod"] = "each"
        self.write_config(cfg)
        r = self.precheck()
        self.assertEqual(r.returncode, 10, r.stdout)
        self.assertIn("ask.unclear_category.mod: unknown key", r.stdout)

    def test_a_bad_mode_stops(self):
        cfg = base_config()
        cfg["ask"]["unclear_category"]["mode"] = "batch"
        self.write_config(cfg)
        r = self.precheck()
        self.assertEqual(r.returncode, 10, r.stdout)
        self.assertIn("ask.unclear_category.mode: batch is not one of digest, each", r.stdout)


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

    def test_unsupported_ask_channel(self):
        cfg = base_config()
        cfg["ask"]["feature_request"]["via"] = "slack"
        self.write_config(cfg)
        self.assert_stop(10, "config", "ask.feature_request.via: slack is not supported yet (only orca)")

    def test_broken_yaml_names_the_line(self):
        with open(os.path.join(self.home, "config", "notion-ticket-broker.yaml"), "a") as f:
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
        self.take_all()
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


class CommentGuard(BotHome):
    def comment(self, page, text="Fixed in the linked PR."):
        return self.run_script("notion_codex_adapter.py", "comment", stdin=json.dumps({"id": page, "text": text}))

    def test_comments_once_on_the_ticket_being_processed(self):
        self.precheck()
        self.take_all()
        r = self.comment(f"https://app.notion.com/p/{A}")
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertEqual(json.loads(r.stdout), {"ok": True})
        self.assertTrue(self.state_file("processed.json")[A]["commented"])
        second = self.comment(A)
        self.assertEqual(second.returncode, 3)
        self.assertEqual(json.loads(second.stdout)["error"]["kind"], "refused")
        self.assertIn("already has its one comment", second.stdout)
        self.assertEqual([c["arguments"]["page_id"] for c in self.comments()], [A])

    def test_marking_again_keeps_the_comment_used(self):
        self.precheck()
        self.take_all()
        self.assertEqual(self.comment(A).returncode, 0)
        self.assertEqual(self.run_script("state.py", "mark", A, "in_progress").returncode, 0)
        self.assertEqual(self.comment(A).returncode, 3)
        self.assertEqual(len(self.comments()), 1)

    def test_refuses_a_ticket_not_being_processed(self):
        self.precheck()
        self.take_all(outcome="done")
        for page in (A, C):
            r = self.comment(page)
            self.assertEqual(r.returncode, 3, r.stdout)
            self.assertIn("not the ticket being processed", r.stdout)
        self.assertEqual(self.comments(), [])

    def test_refuses_a_page_outside_the_data_source(self):
        self.precheck()
        self.take_all()
        self.edit_rows(**{A: {"in_data_source": False}})
        r = self.comment(A)
        self.assertEqual(r.returncode, 3, r.stdout)
        self.assertIn("not a row of the configured data source", r.stdout)
        self.assertEqual(self.comments(), [])

    def test_raw_call_refuses_a_tool_outside_the_allowlist(self):
        r = self.run_script("notion_codex_adapter.py", "raw", "call", "notion.search", "--args", "{}")
        self.assertEqual(r.returncode, 3)
        self.assertIn("notion.search is not allowed", r.stderr)

    def test_raw_call_uses_the_same_comment_guard(self):
        self.precheck()
        self.take_all()
        args = json.dumps({"page_id": C, "markdown": "hello"})
        r = self.run_script("notion_codex_adapter.py", "raw", "call", "notion.notion-create-comment", "--args", args)
        self.assertEqual(r.returncode, 3)
        self.assertIn("not the ticket being processed", r.stderr)
        args = json.dumps({"page_id": A, "markdown": "hello", "discussion_id": "discussion://elsewhere"})
        r = self.run_script("notion_codex_adapter.py", "raw", "call", "notion.notion-create-comment", "--args", args)
        self.assertEqual(r.returncode, 3)
        self.assertIn("only page_id and markdown", r.stderr)
        args = json.dumps({"page_id": A, "markdown": "hello"})
        r = self.run_script("notion_codex_adapter.py", "raw", "call", "notion.notion-create-comment", "--args", args)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(self.state_file("processed.json")[A]["commented"])
        self.assertEqual(len(self.comments()), 1)

    def test_fetch_and_history_refuse_a_page_outside_the_data_source(self):
        self.edit_rows(**{C: {"in_data_source": False}})
        for op in ("fetch", "history"):
            r = self.run_script("notion_codex_adapter.py", op, stdin=json.dumps({"id": C}))
            self.assertEqual(r.returncode, 3, r.stdout)
        r = self.run_script("notion_codex_adapter.py", "fetch", stdin=json.dumps({"id": A}))
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertIn("body of ticket a", json.loads(r.stdout)["text"])


class Install(unittest.TestCase):
    def setUp(self):
        self.bot = tempfile.mkdtemp(prefix="ntb-bot.")
        self.addCleanup(shutil.rmtree, self.bot)

    def install(self):
        return subprocess.run([os.path.join(AUTOMATION, "install.sh"), self.bot], capture_output=True, text=True)

    def test_links_copies_and_keeps_an_edited_config(self):
        r = self.install()
        self.assertEqual(r.returncode, 0, r.stderr)
        skill = os.path.join(self.bot, "skills", "notion-ticket-broker")
        scripts = os.path.join(self.bot, "scripts", "notion-ticket-broker")
        self.assertEqual(os.path.realpath(skill), os.path.realpath(os.path.join(AUTOMATION, "skills", "notion-ticket-broker")))
        self.assertEqual(os.path.realpath(scripts), os.path.realpath(SCRIPTS))
        self.assertTrue(os.path.isfile(os.path.join(skill, "SKILL.md")))
        config = os.path.join(self.bot, "config", "notion-ticket-broker.yaml")
        with open(config) as f, open(os.path.join(AUTOMATION, "config.example.yaml")) as g:
            self.assertEqual(f.read(), g.read())
        with open(config, "a") as f:
            f.write("# edited\n")
        r = self.install()
        self.assertEqual(r.returncode, 0, r.stderr)
        with open(config) as f:
            self.assertTrue(f.read().endswith("# edited\n"))

    def test_the_example_config_parses_and_the_linked_scripts_run(self):
        self.install()
        env = dict(os.environ, CODEX_BIN="/nonexistent/codex")
        r = subprocess.run([sys.executable, os.path.join(self.bot, "scripts", "notion-ticket-broker", "precheck.py"),
                            "--home", self.bot], capture_output=True, text=True, env=env)
        self.assertEqual(r.returncode, 13, r.stdout + r.stderr)
        self.assertIn("cannot start /nonexistent/codex", r.stdout)

    def test_refuses_to_replace_a_path_it_did_not_create(self):
        os.makedirs(os.path.join(self.bot, "skills", "notion-ticket-broker"))
        r = self.install()
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("is not a link", r.stderr)


if __name__ == "__main__":
    unittest.main()
