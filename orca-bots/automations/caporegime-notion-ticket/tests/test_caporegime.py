"""Behavior of caporegime-notion-ticket against a fake Codex app-server (tests/fake_codex.py).

Every test runs the real scripts as subprocesses in a temporary bot home and asserts exit codes,
state files, and output. Run: python3 -m unittest discover -s tests (dev/test-caporegime-notion-ticket.sh).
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
        "state_dir": "state/caporegime-notion-ticket",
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
        self.home = tempfile.mkdtemp(prefix="caporegime-home.")
        self.addCleanup(shutil.rmtree, self.home)
        self.state = os.path.join(self.home, "state", "caporegime-notion-ticket")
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
        with open(os.path.join(self.home, "config", "caporegime-notion-ticket.yaml"), "w") as f:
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

    def calls(self, tool):
        if not os.path.exists(self.log):
            return []
        with open(self.log) as f:
            return [c for c in (json.loads(line) for line in f) if c["tool"] == tool]

    def appends(self):
        return self.calls("notion.notion-update-page")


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
            r = self.run_script("state.py", "label", t, "bug")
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
        self.assertEqual(self.run_script("state.py", "label", A, "bug").returncode, 1)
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

    def test_the_removed_ask_section_says_to_remove_it(self):
        cfg = base_config()
        cfg["ask"] = {"feature_request": {"mode": "skip"}}
        self.write_config(cfg)
        self.assert_stop(10, "config", "ask: no longer used; remove it")

    def test_broken_yaml_names_the_line(self):
        with open(os.path.join(self.home, "config", "caporegime-notion-ticket.yaml"), "a") as f:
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
        self.fx["rows"] = [row(A, title="saving crashes"), row(D, title="make the list faster"),
                           row(E, title="add an export button", props={}),
                           row(F, title="check the access logs")]
        self.fx["rows"][0]["body"] = "Pressing save shows an error."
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

    def pending_labels(self):
        return {t["id"]: (t["label"], t["action"]) for t in self.state_file("pending.json")["new"]}

    def test_labels_send_bugs_to_fix_improvements_to_improve_and_skip_the_rest(self):
        r = self.precheck()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.pending_labels(), {A: ("bug", "fix"), D: ("improvement", "improve")})
        processed = self.state_file("processed.json")
        self.assertEqual({t: (processed[t]["outcome"], processed[t]["label"]) for t in (E, F)},
                         {E: ("skipped", "feature"), F: ("skipped", "verification")})
        self.assertNotIn(A, processed, "fix and improve tickets are left to the agent")
        self.assertEqual(self.appends(), [])
        sent = {q["body"]["state"]["title"]: q for q in self.jev.requests}
        self.assertEqual(sent["saving crashes"]["body"]["state"]["body"], "Pressing save shows an error.")
        self.assertEqual(sent["saving crashes"]["auth"], "Bearer " + SECRET)
        criteria = sent["saving crashes"]["body"]["questions"]["label"]["criteria"]
        self.assertEqual(list(criteria), ["bug", "improvement", "feature", "verification"])
        self.assertIn("検証", criteria["verification"])
        self.assertEqual(sent["saving crashes"]["body"]["model"], "jev-1.14.0")
        self.take_all()
        self.assertEqual(self.precheck().returncode, 1, "skipped tickets are never picked again")

    def test_only_skipped_tickets_do_not_wake_the_agent(self):
        self.fx["rows"] = [r for r in self.fx["rows"] if r["id"] in (E, F)]
        self.write_fixture(self.fx)
        self.assertEqual(self.precheck().returncode, 1)
        self.assertEqual(self.state_file("processed.json")[E]["outcome"], "skipped")
        self.assertEqual(self.run_script("automation-precheck.sh", self.home).returncode, 1)

    def test_a_jev_error_leaves_the_tickets_unlabeled_and_the_agent_picks(self):
        self.jev.mode = "error"
        r = self.precheck()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("HTTP 500", r.stdout)
        self.assertEqual(self.pending_labels(), {t: (None, None) for t in (A, D, E, F)})
        self.assertEqual(len(self.jev.requests), 1, "one failure stops asking Jev for this run")
        self.run_script("state.py", "claim")
        for t in (A, E):
            self.run_script("state.py", "mark", t, "in_progress")
        r = self.run_script("state.py", "label", A)
        self.assertEqual(r.returncode, 1)
        self.assertIn("pick one of the labels: bug, improvement, feature, verification", r.stderr)
        self.assertEqual(self.run_script("state.py", "label", A, "chore").returncode, 1)
        self.assertEqual(json.loads(self.run_script("state.py", "label", A, "improvement").stdout)["worker"], "queued")
        self.assertEqual(json.loads(self.run_script("state.py", "label", E, "feature").stdout)["outcome"], "skipped")
        processed = self.state_file("processed.json")
        self.assertEqual((processed[A]["action"], processed[E]["outcome"]), ("improve", "skipped"))
        self.assertEqual(json.loads(self.run_script("state.py", "next").stdout)["action"], "improve")

    def test_a_jev_timeout_leaves_the_tickets_unlabeled(self):
        self.jev.mode = "slow"
        r = self.precheck()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.pending_labels(), {t: (None, None) for t in (A, D, E, F)})

    def test_a_redirect_is_not_followed_with_the_key(self):
        self.jev.mode = "redirect"
        self.assertEqual(self.precheck().returncode, 0)
        self.assertEqual(self.jev.redirected, [])
        self.assertEqual(self.pending_labels()[A], (None, None))

    def test_the_key_goes_only_over_https(self):
        self.write_config(self.jev_config(url="http://jev.example.com/v1/systemone"))
        r = self.precheck()
        self.assertEqual(r.returncode, 10, r.stdout)
        self.assertIn("jev.url: must be https", r.stdout)

    def test_the_agent_cannot_relabel_a_ticket_jev_labeled(self):
        self.precheck()
        self.run_script("state.py", "claim")
        self.run_script("state.py", "mark", A, "in_progress")
        r = self.run_script("state.py", "label", A, "feature")
        self.assertEqual(r.returncode, 1)
        self.assertIn("labeled bug", r.stderr)
        out = json.loads(self.run_script("state.py", "label", A).stdout)
        self.assertEqual((out["label"], out["action"], out["worker"]), ("bug", "fix", "queued"))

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
        os.remove(os.path.join(self.state, "pending.json"))
        self.jev.mode = "ok"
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
        self.assertEqual(self.pending_labels(), {A: ("defect", "improve"), E: ("defect", "improve")})
        self.assertEqual(self.state_file("processed.json")[D]["label"], "chore")
        self.assertEqual(self.jev.requests[0]["body"]["questions"]["label"]["criteria"],
                         {"defect": "it is broken", "chore": "no code change"})

    def test_a_label_jev_did_not_offer_counts_as_an_error(self):
        self.jev.answers["saving crashes"] = "question"
        self.assertEqual(self.precheck().returncode, 0)
        self.assertEqual(self.pending_labels()[A], (None, None))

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
        self.assertEqual(self.pending_labels(), {t: (None, None) for t in (A, D, E, F)})
        self.assertEqual(self.jev.requests, [])
        self.assertEqual([lab["name"] for lab in self.state_file("pending.json")["labels"]],
                         ["bug", "improvement", "feature", "verification"])


class AppendGuard(BotHome):
    """A is in_progress with a running worker; D and E are in_progress without one."""

    def setUp(self):
        super().setUp()
        self.uploads = FakeServer()
        self.addCleanup(self.uploads.close)
        self.fx["upload_url"] = self.uploads.url + "/upload"
        self.write_fixture(self.fx)
        self.precheck()
        self.take_all()
        self.assertEqual(self.run_script("state.py", "label", A, "bug").returncode, 0)
        self.assertEqual(json.loads(self.run_script("state.py", "next").stdout)["id"], A)
        self.files = []
        for name, data in (("before.png", b"\x89PNG fake"), ("after.mp4", b"fake video")):
            path = os.path.join(self.home, name)
            with open(path, "wb") as f:
                f.write(data)
            self.files.append(path)

    def append(self, page, files=(), heading="Bot: reproduced and fixed", text="PR: https://example.com/pr/1"):
        payload = {"id": page, "heading": heading, "text": text, "files": list(files)}
        return self.run_script("notion_codex_adapter.py", "append", stdin=json.dumps(payload))

    def raw_update(self, **args):
        return self.run_script("notion_codex_adapter.py", "raw", "call", "notion.notion-update-page",
                               "--args", json.dumps(args))

    def test_appends_one_section_with_the_files_at_the_end_of_the_running_ticket(self):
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
        self.assertIn("already has this worker's section", second.stdout)
        self.assertEqual(len(self.appends()), 1)

    def test_refuses_every_ticket_but_the_one_whose_worker_runs(self):
        self.run_script("state.py", "mark", E, "done")
        for page, needle in ((D, "no running worker"), (E, "not the ticket being processed"),
                             (C, "not the ticket being processed")):
            r = self.append(page, self.files)
            self.assertEqual(r.returncode, 3, r.stdout)
            self.assertEqual(json.loads(r.stdout)["error"]["kind"], "refused")
            self.assertIn(needle, r.stdout)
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


class Install(unittest.TestCase):
    def setUp(self):
        self.bot = tempfile.mkdtemp(prefix="caporegime-bot.")
        self.addCleanup(shutil.rmtree, self.bot)

    def install(self):
        return subprocess.run([os.path.join(AUTOMATION, "install.sh"), self.bot], capture_output=True, text=True)

    def test_links_copies_and_keeps_an_edited_config(self):
        r = self.install()
        self.assertEqual(r.returncode, 0, r.stderr)
        skill = os.path.join(self.bot, "skills", "caporegime-notion-ticket")
        scripts = os.path.join(self.bot, "scripts", "caporegime-notion-ticket")
        self.assertEqual(os.path.realpath(skill), os.path.realpath(os.path.join(AUTOMATION, "skills", "caporegime-notion-ticket")))
        self.assertEqual(os.path.realpath(scripts), os.path.realpath(SCRIPTS))
        self.assertTrue(os.path.isfile(os.path.join(skill, "SKILL.md")))
        config = os.path.join(self.bot, "config", "caporegime-notion-ticket.yaml")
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
        r = subprocess.run([sys.executable, os.path.join(self.bot, "scripts", "caporegime-notion-ticket", "precheck.py"),
                            "--home", self.bot], capture_output=True, text=True, env=env)
        self.assertEqual(r.returncode, 13, r.stdout + r.stderr)
        self.assertIn("cannot start /nonexistent/codex", r.stdout)

    def test_the_example_labels_are_the_documented_defaults(self):
        sys.path.insert(0, SCRIPTS)
        import caporegime
        with open(os.path.join(AUTOMATION, "config.example.yaml")) as f:
            text = f.read()
        block = text[text.index("# labels:"):text.index("\njev:")]
        uncommented = "\n".join(line[2:] for line in block.splitlines() if line.startswith("# ") and
                                 (line.startswith("# labels:") or line.startswith("#  ")))
        example = caporegime.parse_yaml(text.replace(block, uncommented + "\n"))
        defaults = caporegime.parse_config(caporegime.parse_yaml(text), self.bot)
        self.assertEqual(caporegime.parse_config(example, self.bot).labels, defaults.labels)
        self.assertEqual([lab.action for lab in defaults.labels], ["fix", "improve", "skip", "skip"])
        self.assertFalse(defaults.jev.enabled, "Jev is off by default")

    def test_refuses_to_replace_a_path_it_did_not_create(self):
        os.makedirs(os.path.join(self.bot, "skills", "caporegime-notion-ticket"))
        r = self.install()
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("is not a link", r.stderr)


if __name__ == "__main__":
    unittest.main()
