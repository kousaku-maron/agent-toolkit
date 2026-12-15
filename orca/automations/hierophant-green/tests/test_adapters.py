"""The bundled adapters: slack_codex.py against an in-memory Codex app-server, and slack_orca.py against a fake
`orca` on ORCA_BIN. Neither reaches the real Slack."""
import datetime
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.join(os.path.dirname(HERE), "scripts")
sys.path.insert(0, SCRIPTS)
import hierophant  # noqa: E402
import slack_codex  # noqa: E402

CH, TS = "C0EXAMPLE", "1700000000.000100"
URL = f"https://example.slack.com/archives/{CH}/p{TS.replace('.', '')}"
THREAD_TEXT = """=== THREAD PARENT MESSAGE ===
From: Owner Name (UOWNER)
Message TS: 1700000000.000100
> Here is the summary.
> Second line.

--- Reply 1 of 1 ---
From: Alice (UALICE)
Message TS: 1700000060.000200
> When does it ship?"""


def make_home(registered=True, expired=False):
    home = tempfile.mkdtemp()
    os.makedirs(os.path.join(home, "config"))
    with open(os.path.join(home, "config", "hierophant-green.yaml"), "w") as f:
        f.write('slack:\n  workspaces:\n    example.slack.com:\n      adapter: "codex"\n      link_name: "Example"\n'
                'owner_ids:\n  - "UOWNER"\n')
    if registered:
        at = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=-1 if expired else 1)
        hierophant.write_json(hierophant.state_path(home, "threads.json"), {"threads": [
            {"id": hierophant.thread_id(CH, TS), "workspace": "example", "channel": CH, "thread_ts": TS, "url": URL,
             "to": "others", "expires_at": hierophant.iso(at), "note": "", "consult": "", "created_at": ""}]})
    return home


class FakeServer:
    def __init__(self):
        self.calls = []

    def links(self, app):
        return [{"link_name": "Example", "link_id": "L1"}]

    def call_tool(self, tool, args):
        self.calls.append((tool, args))
        if tool == slack_codex.READ:
            return json.dumps({"messages": THREAD_TEXT})
        return f"Message sent: https://example.slack.com/archives/{CH}/p1700000120000300?thread_ts={TS}"


def reply_ts(answer):
    return hierophant.posted_ts(answer, CH, TS)


class Codex(unittest.TestCase):
    def run_op(self, home, op, payload):
        self.addCleanup(shutil.rmtree, home)
        server = FakeServer()
        return server, slack_codex.run(server, home, op, dict(payload, link_name="Example"))

    def test_reads_a_thread_into_messages(self):
        server, out = self.run_op(make_home(), "read_thread", {"channel": CH, "thread_ts": TS, "cursor": "",
                                                               "limit": 15})
        self.assertEqual(out, {"messages": [
            {"ts": TS, "user": "UOWNER", "text": "Here is the summary.\nSecond line."},
            {"ts": "1700000060.000200", "user": "UALICE", "text": "When does it ship?"}], "next_cursor": ""})
        self.assertEqual(server.calls, [(slack_codex.READ, {"link_id": "L1", "channel_id": CH, "message_ts": TS,
                                                            "limit": 15})])

    def test_reads_on_from_a_cursor_and_says_when_a_page_is_full(self):
        server, out = self.run_op(make_home(), "read_thread", {"channel": CH, "thread_ts": TS, "cursor": TS,
                                                               "limit": 2})
        reply = {"ts": "1700000060.000200", "user": "UALICE", "text": "When does it ship?"}
        # Slack returns the parent too, which is not newer than the cursor but fills the page.
        self.assertEqual(out, {"messages": [reply], "next_cursor": "1700000060.000200"})
        self.assertEqual(server.calls[0][1]["oldest"], TS)

    def test_posts_a_reply_in_a_registered_thread(self):
        server, out = self.run_op(make_home(), "post_reply", {"channel": CH, "thread_ts": TS, "text": "Friday."})
        self.assertEqual(out, {"ok": True, "ts": "1700000120.000300"})  # from the link in Slack's answer
        self.assertEqual(server.calls, [(slack_codex.SEND, {"link_id": "L1", "channel_id": CH, "thread_ts": TS,
                                                            "message": "Friday."})])

    def test_refuses_an_unregistered_expired_or_top_level_post(self):
        for home, payload in ((make_home(registered=False), {"channel": CH, "thread_ts": TS}),
                              (make_home(expired=True), {"channel": CH, "thread_ts": TS}),
                              (make_home(), {"channel": "C0OTHER", "thread_ts": TS}),
                              (make_home(), {"channel": CH})):
            with self.subTest(payload=payload):
                self.addCleanup(shutil.rmtree, home)
                server = FakeServer()
                with self.assertRaises(PermissionError):
                    slack_codex.run(server, home, "post_reply", dict(payload, text="x", link_name="Example"))
                self.assertEqual(server.calls, [])

    def test_the_reply_ts_is_never_one_from_the_posted_text(self):
        answer = json.dumps({"ok": True, "ts": "1700000120.000300", "message": {
            "text": f"See https://example.slack.com/archives/{CH}/p1690000000000100"}})
        self.assertEqual(reply_ts(answer), "1700000120.000300")
        self.assertEqual(reply_ts(f"sent https://example.slack.com/archives/{CH}/p1700000120000300"
                                    f" (see https://example.slack.com/archives/C0OTHER/p1690000000000100)"),
                         "1700000120.000300")
        self.assertEqual(reply_ts("Message sent. It mentions 1690000000.000100 and "
                                    "https://example.slack.com/archives/C0OTHER/p1690000000000100"), "")

    def test_reads_enterprise_grid_users_and_apps(self):
        text = THREAD_TEXT.replace("Alice (UALICE)", "Alice (W0ALICE)") + \
            "\n\n--- Reply 2 of 2 ---\nFrom: Some App (B0APP)\nMessage TS: 1700000090.000300\n> done"
        self.assertEqual([m["user"] for m in slack_codex.parse_thread(text)], ["UOWNER", "W0ALICE", "B0APP"])

    def test_a_reply_matches_with_or_without_the_line_slack_adds_for_an_app(self):
        posted = "**Friday**, see the doc"
        for read in ("*Friday*, see the doc", "*Friday*, see the doc\nSent using @ChatGPT",
                     "*Friday*, see the doc\n\n  Sent using @Some App \n\n"):
            self.assertTrue(hierophant.same_text(read, posted), read)
        self.assertFalse(hierophant.same_text("Sent using @ChatGPT", posted))
        self.assertFalse(hierophant.same_text("*Friday*, see the doc\nSent using email", posted))
        self.assertFalse(hierophant.same_text("Sent using @ChatGPT is how I post\n*Friday*, see the doc", posted))

    def test_post_refusal_is_the_one_check(self):
        home = make_home()
        self.addCleanup(shutil.rmtree, home)
        self.assertIsNone(hierophant.post_refusal(home, CH, TS))
        self.assertIn("not registered", hierophant.post_refusal(home, CH, "1700000000.000999"))
        self.assertIn("thread_ts", hierophant.post_refusal(home, CH, ""))


FAKE_ORCA = """#!/usr/bin/env python3
import json, os, sys
with open(os.environ["FAKE_ORCA_LOG"], "a") as f:
    f.write(json.dumps({"argv": sys.argv[1:], "stdin": sys.stdin.read()}) + "\\n")
if sys.argv[2] == "read":
    print(os.environ["FAKE_ORCA_READ"])
"""


class Orca(unittest.TestCase):
    def setUp(self):
        self.home = make_home()
        self.addCleanup(shutil.rmtree, self.home)
        self.bin = os.path.join(self.home, "orca")
        with open(self.bin, "w") as f:
            f.write(FAKE_ORCA)
        os.chmod(self.bin, 0o755)
        self.log = os.path.join(self.home, "orca.jsonl")

    def adapter(self, op, payload, read=None):
        env = dict(os.environ, ORCA_BIN=self.bin, FAKE_ORCA_LOG=self.log, FAKE_ORCA_READ=json.dumps(read))
        r = subprocess.run([sys.executable, os.path.join(SCRIPTS, "slack_orca.py"), "--home", self.home, op],
                           input=json.dumps(payload), capture_output=True, text=True, env=env)
        return r.returncode, json.loads(r.stdout)

    def calls(self):
        if not os.path.exists(self.log):
            return []
        with open(self.log) as f:
            return [json.loads(line) for line in f]

    def test_reads_a_thread_by_its_link(self):
        read = {"messages": [{"ref": f"slack:T1:{CH}:{TS}:{TS}", "user": "UOWNER", "text": "summary"},
                             {"ts": "1700000060.000200", "userId": "UALICE", "text": "question?"}]}
        code, out = self.adapter("read_thread", {"url": URL, "cursor": "", "limit": 15}, read)
        self.assertEqual(code, 0, out)
        self.assertEqual(out, {"messages": [{"ts": TS, "user": "UOWNER", "text": "summary"},
                                            {"ts": "1700000060.000200", "user": "UALICE", "text": "question?"}],
                               "next_cursor": ""})
        code, out = self.adapter("read_thread", {"url": URL, "cursor": TS, "limit": 15}, read)
        self.assertEqual([m["ts"] for m in out["messages"]], ["1700000060.000200"])
        self.assertEqual(self.calls()[0]["argv"], ["slack", "read", URL, "--limit", "100", "--json"])

    def test_a_rate_limit_is_its_own_error_kind(self):
        with open(self.bin, "a") as f:
            f.write('sys.exit("error: Slack is rate limiting this app (ratelimited)")\n')
        code, out = self.adapter("read_thread", {"url": URL, "cursor": "", "limit": 15}, {"messages": []})
        self.assertEqual((code, out["error"]["kind"]), (1, "rate_limited"))
        for text in ("slack.slack_read_thread: {'error': 'ratelimited'}", "HTTP 429 Too Many Requests"):
            self.assertRegex(text, hierophant.RATE_LIMIT_TEXT)

    def test_an_unknown_read_format_is_an_error(self):
        code, out = self.adapter("read_thread", {"url": URL}, {"rows": []})
        self.assertEqual((code, out["error"]["kind"]), (1, "slack"))

    def test_posts_only_in_a_registered_thread(self):
        code, out = self.adapter("post_reply", {"url": URL, "channel": CH, "thread_ts": TS, "text": "Friday."})
        self.assertEqual((code, out), (0, {"ok": True, "ts": ""}))  # orca answered before Slack gave a ts
        self.assertEqual(self.calls(), [{"argv": ["slack", "post", URL, "--text-file", "-", "--json"],
                                         "stdin": "Friday."}])
        other = "https://example.slack.com/archives/C0OTHER/p1699999999000100"
        code, out = self.adapter("post_reply", {"url": other, "channel": CH, "thread_ts": TS, "text": "x"})
        self.assertEqual((code, out["error"]["kind"]), (1, "refused"))  # checked where it would post: the url
        self.assertEqual(len(self.calls()), 1)


if __name__ == "__main__":
    unittest.main()
