"""Behavior of precheck.py --shadow, ledger.py import, and compare.py, against the fakes of test_harvest.py."""
import json
import os
import subprocess
import sys
import unittest

from test_harvest import REPO, SCRIPTS, T1, T2, T3, BotHome, gh_url, issue, pr, ticket, tracker_url

READ_OPS = {"accounts", "schema", "list", "get", "find_by_url", "body"}


def jsonl(*records):
    return "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records)


class ShadowTest(BotHome):
    def write(self, name, text):
        path = os.path.join(self.home, name)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        return path

    def compare(self, old, new):
        return subprocess.run([sys.executable, os.path.join(SCRIPTS, "compare.py"), old, new],
                              capture_output=True, text=True)

    def snapshot(self):
        with open(os.path.join(self.state, "snapshot.jsonl"), encoding="utf-8") as f:
            return [json.loads(line) for line in f]

    def test_shadow_writes_a_snapshot_and_never_wakes_or_writes_out(self):
        self.gh["items"] = [issue(1), pr(2, body=f"Ticket: {tracker_url(T1)}")]
        self.tracker["tickets"] = [ticket(T1, "Not started", urls=[gh_url(2)])]
        for _ in range(2):  # the baseline run and a later one
            r = self.precheck("--shadow")
            self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
            self.assertIn("shadow: 1 links, 2 drifts", r.stdout)
        records = self.snapshot()
        self.assertEqual(records[0]["type"], "run")
        self.assertEqual(records[0]["github_calls"], 1)
        self.assertEqual(records[1:], [
            {"type": "link", "item": f"{REPO}#2", "ticket": T1, "by": "url"},
            {"type": "drift", "kind": "status_mismatch", "subject": T1},
            {"type": "drift", "kind": "ticket_missing", "subject": f"{REPO}#1"},
        ])
        self.gh["items"].append(issue(3))  # a new drift would wake a live run
        r = self.precheck("--shadow")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("3 drifts, 1 events", r.stdout)
        self.assertIsNone(self.read("pending"))
        self.assertEqual({c["op"] for c in self.calls(self.tr_log)} - READ_OPS, set())

    def test_a_shadow_stop_is_not_recorded_for_the_agent(self):
        self.gh["fail"] = {"exit": 1, "stderr": "HTTP 502"}
        r = self.precheck("--shadow")
        self.assertEqual(r.returncode, 12)
        self.assertIsNone(self.read("stop"))

    def test_shadow_and_live_runs_refuse_each_other_s_state(self):
        self.baseline()
        r = self.precheck("--shadow")
        self.assertEqual(r.returncode, 10)
        self.assertIn("holds the state of live runs", r.stdout)
        self.assertIsNone(self.read("stop"))
        self.config["state_dir"] = "state/shadow"
        self.write_config()
        self.state = os.path.join(self.home, "state", "shadow")
        self.assertEqual(self.precheck("--shadow").returncode, 1)
        r = self.precheck()
        self.assertEqual(r.returncode, 10)
        self.assertIn("holds the state of --shadow runs", r.stdout)

    def test_import_adds_owner_and_ai_links_once(self):
        self.ledger("ai-link", f"{REPO}#5", T2, "x")
        self.ledger("reject-ai", f"{REPO}#5")
        self.ledger("link", f"{REPO}#6", T1)
        path = self.write("old.jsonl", jsonl(
            {"type": "run", "at": "2026-12-14T00:00:00+00:00", "github_calls": 3, "tracker_calls": 9},
            {"type": "link", "item": gh_url(2), "ticket": T1, "by": "owner"},
            {"type": "link", "item": f"{REPO}#3", "ticket": None, "by": "owner"},
            {"type": "link", "item": f"{REPO}#4", "ticket": T3, "by": "ai", "reason": "same work"},
            {"type": "link", "item": f"{REPO}#5", "ticket": T2, "by": "ai"},
            {"type": "link", "item": f"{REPO}#6", "ticket": T2, "by": "owner"},
            {"type": "link", "item": f"{REPO}#7", "ticket": T1, "by": "url"},
            {"type": "drift", "kind": "ticket_missing", "subject": f"{REPO}#8"},
        ))
        r = self.ledger("import", path)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout.splitlines()[-1]),
                         {"imported": 3, "kept": 0, "differs": 1, "rejected": 1, "url": 1})
        self.assertIn(f"kept {REPO}#6 -> {T1} (owner)", r.stdout)
        links = json.loads(self.ledger("show").stdout)["links"]
        self.assertEqual({k: (v["ticket"], v["by"]) for k, v in links.items()}, {
            f"{REPO}#2": (T1, "owner"), f"{REPO}#3": (None, "owner"), f"{REPO}#4": (T3, "ai"),
            f"{REPO}#6": (T1, "owner")})
        self.assertEqual(links[f"{REPO}#4"]["reason"], "same work")
        again = json.loads(self.ledger("import", path).stdout.splitlines()[-1])
        self.assertEqual((again["imported"], again["kept"]), (0, 3))

    def test_import_lets_an_owner_link_replace_an_ai_link(self):
        self.ledger("ai-link", f"{REPO}#4", T3, "x")
        path = self.write("old.jsonl", jsonl(
            {"type": "link", "item": f"{REPO}#4", "ticket": tracker_url(T3), "by": "owner",
             "reason": "line\u2028separator"}))
        r = self.ledger("import", path)
        self.assertEqual(json.loads(r.stdout)["imported"], 1, r.stdout + r.stderr)
        link = json.loads(self.ledger("show").stdout)["links"][f"{REPO}#4"]
        self.assertEqual((link["ticket"], link["by"]), (T3, "owner"))

    def test_malformed_files_are_refused_with_the_line(self):
        cases = [
            (jsonl({"type": "link", "item": f"{REPO}#2", "ticket": "-", "by": "ai"}), ":1: ticket '-' is not"),
            (jsonl({"type": "drift", "kind": "status_mismatch", "subject": None}), ":1: subject None is not"),
            (jsonl({"type": "link", "item": f"{REPO}#2", "ticket": T1, "by": "ai"},
                   {"type": "link", "item": f"{REPO}#2", "ticket": T1, "by": "owner"}), ":2: a second link line"),
            (b"\xff\n", "not UTF-8"),
        ]
        for text, message in cases:
            path = os.path.join(self.home, "bad.jsonl")
            with open(path, "wb") as f:
                f.write(text if isinstance(text, bytes) else text.encode())
            for r in (self.ledger("import", path), self.compare(path, path)):
                self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
                self.assertIn(message, r.stderr)
        self.assertIsNone(self.read("decisions"))

    def test_import_refuses_a_malformed_file_and_writes_nothing(self):
        path = self.write("bad.jsonl", jsonl({"type": "link", "item": f"{REPO}#2", "ticket": T1, "by": "owner"},
                                             {"type": "link", "item": f"{REPO}#3", "ticket": None, "by": "ai"}))
        r = self.ledger("import", path)
        self.assertEqual(r.returncode, 2)
        self.assertIn("bad.jsonl:2: ticket is null but by is not owner", r.stderr)
        self.assertIsNone(self.read("decisions"))

    def test_compare_against_the_shadow_snapshot(self):
        self.gh["items"] = [issue(1), pr(2, body=tracker_url(T1))]
        self.tracker["tickets"] = [ticket(T1, "Not started")]
        self.precheck("--shadow")
        old = self.write("old.jsonl", jsonl(
            {"type": "run", "at": "2026-12-14T00:00:00+00:00", "github_calls": 7, "tracker_calls": 20},
            {"type": "link", "item": f"https://github.com/{REPO.upper()}/pull/2", "ticket": T1.upper(), "by": "url"},
            {"type": "link", "item": f"{REPO}#9", "ticket": T2, "by": "owner"},
            {"type": "drift", "kind": "status_mismatch", "subject": T1},
            {"type": "drift", "kind": "issue_left_open", "subject": f"{REPO}#4"},
        ))
        r = self.compare(old, os.path.join(self.state, "snapshot.jsonl"))
        self.assertEqual(r.returncode, 0, r.stderr)
        lines = r.stdout.splitlines()
        self.assertIn("old: at 2026-12-14T00:00:00+00:00  github_calls 7  tracker_calls 20", lines)
        self.assertTrue(lines[1].startswith("new: at ") and "github_calls 1" in lines[1], lines[1])
        self.assertIn("links: agreement 0.50 (1 common / 2 union; old 2, new 1)", lines)
        self.assertIn(f"  only old  {REPO}#9 {T2} owner", lines)
        self.assertIn("drifts: agreement 0.25 (1 common / 4 union; old 2, new 3)", lines)
        self.assertIn(f"  only new (found or false?)  pr_link_missing {T1}", lines)
        self.assertIn(f"  only old (missed?)  issue_left_open {REPO}#4", lines)
        self.assertIn(f"  only new (found or false?)  ticket_missing {REPO}#1", lines)

    def test_compare_rejects_an_unknown_kind_and_takes_empty_files(self):
        empty = self.write("empty.jsonl", "")
        r = self.compare(empty, empty)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("links: agreement 1.00 (0 common / 0 union; old 0, new 0)", r.stdout)
        self.assertIn("old: no run line", r.stdout)
        bad = self.write("bad.jsonl", "\n" + jsonl({"type": "drift", "kind": "closed_tickets", "subject": T1}))
        r = self.compare(empty, bad)
        self.assertEqual(r.returncode, 2)
        self.assertIn("bad.jsonl:2: kind 'closed_tickets' is not one of", r.stderr)


if __name__ == "__main__":
    unittest.main()
