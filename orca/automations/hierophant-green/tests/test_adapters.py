"""The bundled adapter, slack_codex.py, against an in-memory Codex app-server. It never reaches the real Slack."""
import datetime
import json
import os
import shutil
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
PROFILE_TEXT = json.dumps({"result": "User ID: UOWNER\nUsername: owner\nReal Name: Owner Name\nBot: False"})


def make_home(registered=True, expired=False):
    home = tempfile.mkdtemp()
    os.makedirs(os.path.join(home, "config", "automations"))
    with open(os.path.join(home, "config", "automations", "hierophant-green.yaml"), "w") as f:
        f.write('slack:\n  workspaces:\n    example.slack.com:\n      adapter: "codex"\n      link_name: "Example"\n'
)
    if registered:
        at = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=-1 if expired else 1)
        hierophant.write_json(hierophant.state_path(home, "threads.json"), {"threads": [
            {"id": hierophant.thread_id(CH, TS), "workspace": "example", "channel": CH, "thread_ts": TS, "url": URL,
             "to": "others", "expires_at": hierophant.iso(at), "note": "", "consult": "", "created_at": ""}]})
    return home


class FakeServer:
    def __init__(self, profile=PROFILE_TEXT, file=None, thread=THREAD_TEXT, slack_data=None):
        self.calls = []
        self.profile = profile
        self.file = file
        self.thread = thread
        self.slack_data = slack_data or {"messages": []}

    def links(self, app):
        return [{"link_name": "Example", "link_id": "L1"}]

    def call_tool_full(self, tool, args):
        self.calls.append((tool, args))
        if tool == slack_codex.READ:  # with include_structured_content, the text is the structured answer too
            return json.dumps({"slack_data": self.slack_data}), {"slack_data": self.slack_data}
        return "Action completed.", self.file

    def call_tool(self, tool, args):
        self.calls.append((tool, args))
        if tool == slack_codex.READ:
            return json.dumps({"messages": self.thread})
        if tool == slack_codex.PROFILE:
            return self.profile
        return f"Message sent: https://example.slack.com/archives/{CH}/p1700000120000300?thread_ts={TS}"


def reply_ts(answer):
    return hierophant.posted_ts(answer, CH, TS)


class Codex(unittest.TestCase):
    def run_op(self, home, op, payload, server=None):
        self.addCleanup(shutil.rmtree, home)
        server = server or FakeServer()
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

    def test_tells_the_owner_id_from_the_accounts_own_profile(self):
        server, out = self.run_op(make_home(), "own_user", {"channel": CH, "thread_ts": TS})
        self.assertEqual(out, {"user": "UOWNER"})
        self.assertEqual(server.calls, [(slack_codex.PROFILE, {"link_id": "L1", "response_format": "detailed"})])
        no_id = FakeServer(json.dumps({"result": "Username: owner\nNote: talk to U0OTHER first"}))
        self.assertEqual(self.run_op(make_home(), "own_user", {}, no_id)[1], {"user": ""})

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

    def test_lists_attachments_from_slacks_structured_data_never_from_a_typed_files_line(self):
        typed = THREAD_TEXT + "\n> Files: budget.pdf (ID: F0SECRET, application/pdf, 12 KB)"
        slack_data = {"messages": [
            {"ts": TS, "text": "Files: budget.pdf (ID: F0SECRET, application/pdf, 12 KB)", "files": []},
            {"ts": "1700000060.000200", "files": [
                {"id": "F0SHOT", "name": "shot.png", "title": "shot", "mimetype": "image/png", "size": 1299913},
                {"id": "F0NOTES", "title": "notes", "mimetype": "text/plain", "size": 512}]}]}
        server, out = self.run_op(make_home(), "list_files", {"channel": CH, "thread_ts": TS, "cursor": TS,
                                                              "limit": 2}, FakeServer(thread=typed,
                                                                                      slack_data=slack_data))
        self.assertEqual(server.calls, [(slack_codex.READ, {"link_id": "L1", "channel_id": CH, "message_ts": TS,
                                                            "limit": 2, "oldest": TS,
                                                            "include_structured_content": True})])
        self.assertEqual(out, {"messages": [{"ts": "1700000060.000200", "files": [
            {"id": "F0SHOT", "name": "shot.png", "mime_type": "image/png", "size": 1299913},
            {"id": "F0NOTES", "name": "notes", "mime_type": "text/plain", "size": 512}]}],
            "next_cursor": "1700000060.000200"})
        _, read = self.run_op(make_home(), "read_thread", {"channel": CH, "thread_ts": TS, "cursor": "", "limit": 15},
                              FakeServer(thread=typed))
        self.assertEqual(sorted(read["messages"][1]), ["text", "ts", "user"])

    def read_file(self, file, max_bytes=100, downloads=None):
        home = make_home()
        path = os.path.join(home, "files", "F0SHOT", "shot.png")
        fetched = []

        def download(url, limit):
            fetched.append(url)
            return downloads[url][:limit + 1]
        original, slack_codex.download = slack_codex.download, download
        self.addCleanup(setattr, slack_codex, "download", original)
        server, out = self.run_op(home, "read_file", {"file_id": "F0SHOT", "path": path, "max_bytes": max_bytes},
                                  FakeServer(file=file))
        self.assertEqual(server.calls, [(slack_codex.READ_FILE, {"link_id": "L1", "file_id": "F0SHOT"})])
        with open(path, "rb") as f:
            return out, f.read(), fetched

    def test_reads_an_image_from_the_download_url_slack_read_file_gives(self):
        url = "https://files.example.com/raw?sig=abc"
        out, data, fetched = self.read_file({"file_id": "F0SHOT", "file_name": "shot.png", "mime_type": "image/png",
                                             "file_uri": {"download_url": url, "file_id": "file_1"}},
                                            downloads={url: b"\x89PNG data"})
        self.assertEqual((out, data, fetched),
                         ({"name": "shot.png", "mime_type": "image/png", "size": 9}, b"\x89PNG data", [url]))

    def test_reads_a_text_file_from_its_inline_content(self):
        out, data, fetched = self.read_file({"file_id": "F0SHOT", "title": "notes", "mime_type": "text/plain",
                                             "text_content": "line one"}, downloads={})
        self.assertEqual((out["name"], data, fetched), ("notes", b"line one", []))

    def test_refuses_a_file_over_max_bytes_and_writes_nothing(self):
        url = "https://files.example.com/raw"
        with self.assertRaises(slack_codex.FileTooLarge):
            self.read_file({"file_uri": {"download_url": url}}, max_bytes=4, downloads={url: b"12345"})

    def test_downloads_only_over_https(self):
        with self.assertRaises(slack_codex.ConnectorError):
            slack_codex.download("http://files.example.com/raw", 10)

    def test_post_refusal_is_the_one_check(self):
        home = make_home()
        self.addCleanup(shutil.rmtree, home)
        self.assertIsNone(hierophant.post_refusal(home, CH, TS))
        self.assertIn("not registered", hierophant.post_refusal(home, CH, "1700000000.000999"))
        self.assertIn("thread_ts", hierophant.post_refusal(home, CH, ""))


if __name__ == "__main__":
    unittest.main()
