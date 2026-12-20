"""Behavior of hierophant-green against a fake Slack adapter (tests/fake_slack.py).

Every test runs the real scripts as subprocesses in a temporary bot home and asserts exit codes, state files,
output, and the calls the fake adapter saw. Run: python3 -m unittest discover -s tests (tests/test-hierophant-green.sh).
"""
import datetime
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.join(os.path.dirname(HERE), "scripts")
OWNER, ALICE, BOB, BOT = "UOWNER", "UALICE", "UBOB", "UBOT"
CH, TS = "C0EXAMPLE", "1700000000.000100"
LINK = f"https://example.slack.com/archives/{CH}/p{TS.replace('.', '')}"
ID = f"{CH}-{TS}"


NOW = int(time.time())
PARENT = {"ts": TS, "user": OWNER, "text": "parent"}  # posted long before the thread is registered


def msg(n, user, text="hi"):
    """The n-th message after the thread was registered."""
    return {"ts": f"{NOW + 60 + n}.000100", "user": user, "text": text}


def slack_config(adapter, host="example.slack.com"):
    return f'slack:\n  workspaces:\n    {host}:\n      adapter: "{adapter}"\n'


def link(n):
    return f"https://example.slack.com/archives/C0OTHER{n}/p17000000000001{n:02d}"


class Home(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.home)
        os.makedirs(os.path.join(self.home, "config", "automations"))
        self.fixture = os.path.join(self.home, "fixture.json")
        self.log = os.path.join(self.home, "calls.jsonl")
        self.config(max_active=5)
        self.threads({})

    def config(self, max_active, reply_to_owner="true"):
        with open(os.path.join(self.home, "config", "automations", "hierophant-green.yaml"), "w") as f:
            f.write(slack_config(os.path.join(HERE, "fake_slack.py")) + f'ignore_users:\n  - "{BOT}"\n'
                    f'reply_to_owner: "{reply_to_owner}"\n'
                    f'max_active: "{max_active}"\n')

    def threads(self, threads, no_ts=False, files=None):
        with open(self.fixture, "w") as f:
            json.dump({"threads": threads, "fail": {}, "no_ts": no_ts, "files": files or {}}, f)

    def fail_op(self, op, kind="slack", message="boom", times=None, skip=0):
        with open(self.fixture) as f:
            fx = json.load(f)
        fx["fail"][op] = dict({"kind": kind, "message": message, "skip": skip}, **({"times": times} if times else {}))
        with open(self.fixture, "w") as f:
            json.dump(fx, f)

    def age(self, reg_id=ID, **minutes):
        """Moves progress times back, as if that many minutes had passed since."""
        path = os.path.join(self.home, "state", "hierophant-green", "progress.json")
        progress = self.state("progress.json")
        for key, n in minutes.items():
            t = datetime.datetime.fromisoformat(progress[reg_id][key].replace("Z", "+00:00"))
            progress[reg_id][key] = (t - datetime.timedelta(minutes=n)).strftime("%Y-%m-%dT%H:%M:%SZ")
        with open(path, "w") as f:
            json.dump(progress, f)

    def run_script(self, script, *args, stdin=None):
        env = dict(os.environ, FAKE_SLACK_FIXTURE=self.fixture, FAKE_SLACK_LOG=self.log)
        return subprocess.run([sys.executable, os.path.join(SCRIPTS, script), "--home", self.home, *args],
                              capture_output=True, text=True, env=env, input=stdin)

    def calls(self, op=None):
        if not os.path.exists(self.log):
            return []
        with open(self.log) as f:
            return [c for c in map(json.loads, f) if op is None or c["op"] == op]

    def state(self, name):
        path = os.path.join(self.home, "state", "hierophant-green", name)
        if not os.path.exists(path):
            return None
        with open(path) as f:
            return json.load(f)

    def registered(self):
        return (self.state("threads.json") or {"threads": []})["threads"]

    def expire(self, reg_id=ID, ago=datetime.timedelta(minutes=1)):
        data = self.state("threads.json")
        past = datetime.datetime.now(datetime.timezone.utc) - ago
        for r in data["threads"]:
            if r["id"] == reg_id:
                r["expires_at"] = past.strftime("%Y-%m-%dT%H:%M:%SZ")
        with open(os.path.join(self.home, "state", "hierophant-green", "threads.json"), "w") as f:
            json.dump(data, f)

    def precheck(self):
        return self.run_script("precheck.py")

    def ok(self, script, *args):
        r = self.run_script(script, *args)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return r

    def post(self, text="answer", reg_id=ID):
        path = os.path.join(self.home, "reply.txt")
        with open(path, "w") as f:
            f.write(text)
        return self.run_script("slack.py", "post", reg_id, "--text-file", path)


class Register(Home):
    def hours_left(self, reg):
        left = datetime.datetime.fromisoformat(reg["expires_at"].replace("Z", "+00:00")) - \
            datetime.datetime.now(datetime.timezone.utc)
        return left.total_seconds() / 3600

    def test_add_list_and_stop(self):
        self.ok("register.py", "add", LINK, "--note", "be brief", "--consult", "bot:abc")
        [reg] = self.registered()
        self.assertEqual((reg["id"], reg["note"], reg["consult"], reg["url"]), (ID, "be brief", "bot:abc", LINK))
        listed = self.ok("register.py", "list").stdout
        self.assertIn(LINK, listed)
        self.assertIn("4h59m left", listed)
        self.ok("register.py", "stop", LINK)
        self.assertEqual(self.registered(), [])
        self.assertIn("no thread is registered", self.ok("register.py", "list").stdout)
        self.assertIn("not registered", self.ok("register.py", "stop", LINK).stdout)

    def test_a_link_to_a_reply_registers_its_thread(self):
        self.ok("register.py", "add", f"https://example.slack.com/archives/{CH}/p1700000999000200"
                                      f"?thread_ts={TS}&cid={CH}")
        self.assertEqual(self.registered()[0]["id"], ID)

    def test_the_deadline_defaults_to_5_hours_and_stops_at_14_days(self):
        self.ok("register.py", "add", LINK)
        [reg] = self.registered()
        self.assertAlmostEqual(self.hours_left(reg), 5, delta=0.05)
        self.ok("register.py", "add", LINK, "--for", "14d")
        self.assertAlmostEqual(self.hours_left(self.registered()[0]), 14 * 24, delta=0.05)
        for args in (["--for", "15d"], ["--for", "5"], ["--until", "2001-01-01T00:00+09:00"],
                     ["--for", "1h", "--until", "2099-01-01T00:00Z"]):
            r = self.run_script("register.py", "add", LINK, *args)
            self.assertEqual(r.returncode, 1, args)
            self.assertIn("refused", r.stderr)
        self.assertAlmostEqual(self.hours_left(self.registered()[0]), 14 * 24, delta=0.05)

    def test_registering_again_replaces_the_registration(self):
        self.ok("register.py", "add", LINK, "--note", "first")
        [first] = self.registered()
        time.sleep(1)
        self.ok("register.py", "add", LINK, "--for", "2d", "--note", "second")
        [reg] = self.registered()
        self.assertEqual(reg["note"], "second")
        self.assertEqual(reg["created_at"], first["created_at"])  # an extension skips no message
        self.expire()
        self.ok("register.py", "add", LINK)
        self.assertNotEqual(self.registered()[0]["created_at"], first["created_at"])

    def test_refuses_a_thread_over_max_active(self):
        self.config(max_active=2)
        self.ok("register.py", "add", link(1))
        self.ok("register.py", "add", link(2))
        r = self.run_script("register.py", "add", link(3))
        self.assertEqual(r.returncode, 1)
        self.assertIn("max_active", r.stderr)
        self.ok("register.py", "add", link(2), "--for", "1d")  # replacing one is not one more
        self.expire(self.registered()[0]["id"])
        self.ok("register.py", "add", link(3))  # an expired one does not count

    def test_drops_registrations_expired_more_than_a_day_ago(self):
        self.ok("register.py", "add", link(1))
        self.ok("register.py", "add", link(2))
        self.expire(self.registered()[0]["id"], ago=datetime.timedelta(days=2))
        self.expire(self.registered()[1]["id"])
        self.ok("register.py", "add", LINK)
        self.assertEqual([r["url"] for r in self.registered()], [link(2), LINK])
        self.assertIn("expired (until", self.ok("register.py", "list").stdout)


class Precheck(Home):
    def setUp(self):
        super().setUp()
        self.ok("register.py", "add", LINK)

    def woke(self):
        r = self.precheck()
        return r.returncode == 0, r

    def test_wakes_for_a_new_message_and_the_agent_reads_the_whole_thread(self):
        self.threads({ID: [PARENT, msg(1, ALICE, "question?")]})
        woke, r = self.woke()
        self.assertTrue(woke, r.stdout + r.stderr)
        [entry] = self.state("pending.json")["threads"]
        self.assertEqual(entry["id"], ID)
        self.assertEqual([m["text"] for m in entry["new"]], ["question?"])
        whole = json.loads(self.ok("slack.py", "read", ID).stdout)
        self.assertEqual([m["text"] for m in whole["messages"]], ["parent", "question?"])

    def test_messages_from_before_the_registration_wake_nobody(self):
        self.threads({ID: [PARENT, {"ts": "1700000500.000100", "user": ALICE, "text": "old question?"}]})
        self.assertFalse(self.woke()[0])

    def test_every_new_message_wakes_it_the_owners_too_and_all_go_in_one_batch(self):
        self.threads({ID: [PARENT, msg(1, ALICE, "question?"), msg(2, OWNER, "me too"), msg(3, BOB, "thanks")]})
        self.assertTrue(self.woke()[0])
        self.assertEqual([m["text"] for m in self.state("pending.json")["threads"][0]["new"]],
                         ["question?", "me too", "thanks"])

    def test_an_ignored_user_wakes_nobody(self):
        self.threads({ID: [PARENT, msg(1, BOT, "from the bot")]})
        self.assertFalse(self.woke()[0])

    def test_does_not_wake_twice_for_one_message(self):
        self.threads({ID: [PARENT, msg(1, ALICE, "question?")]})
        self.assertTrue(self.woke()[0])
        woke, r = self.woke()
        self.assertFalse(woke)
        self.assertIn("busy", r.stdout)
        self.assertEqual(self.post().returncode, 0)
        self.ok("state.py", "done")
        self.assertFalse(self.woke()[0])
        self.threads({ID: self.fixture_thread() + [msg(5, ALICE, "and another?")]})
        self.assertTrue(self.woke()[0])

    def fixture_thread(self):
        with open(self.fixture) as f:
            return json.load(f)["threads"][ID]

    def test_its_own_reply_never_wakes_it(self):
        self.threads({ID: [PARENT, msg(1, ALICE, "question?")]})
        self.assertTrue(self.woke()[0])
        r = self.post("the answer")
        self.assertEqual(r.returncode, 0, r.stderr)
        [call] = self.calls("post_reply")
        self.assertEqual((call["payload"]["channel"], call["payload"]["thread_ts"], call["payload"]["text"]),
                         (CH, TS, "the answer"))
        reply = self.fixture_thread()[-1]
        self.assertEqual(reply["user"], OWNER)  # posted as the owner: the user id cannot tell it apart
        p = self.state("progress.json")[ID]
        self.assertEqual((p["handled_ts"], p["posted"]), (msg(1, ALICE)["ts"], [reply["ts"]]))
        self.ok("state.py", "done")
        for _ in range(3):
            woke, r = self.woke()
            self.assertFalse(woke, r.stdout)
        self.assertIn(reply["ts"], [m["ts"] for m in self.state(f"mirror/{ID}.json")["messages"]])

    def test_a_reply_with_no_ts_marks_everything_up_to_the_post_handled(self):
        self.threads({ID: [PARENT, {"ts": f"{NOW - 30}.000100", "user": ALICE, "text": "question?"}]}, no_ts=True)
        self.ok("register.py", "stop", LINK)
        self.ok("register.py", "add", LINK)
        self.age_registration(minutes=5)
        self.assertTrue(self.woke()[0])
        self.assertEqual(self.post().returncode, 0)
        self.assertNotIn("posted", self.state("progress.json")[ID])
        self.ok("state.py", "done")
        self.assertFalse(self.woke()[0])

    def test_a_reply_with_no_ts_is_told_apart_by_its_text_when_slacks_clock_runs_ahead(self):
        self.reply_with_no_ts_is_told_apart("*Friday*, see the doc")

    def test_a_reply_with_no_ts_is_told_apart_with_the_line_slack_adds_for_an_app(self):
        self.reply_with_no_ts_is_told_apart("*Friday*, see the doc\n\nSent using @ChatGPT  \n")

    def reply_with_no_ts_is_told_apart(self, slack_text):
        self.threads({ID: [PARENT, msg(1, ALICE, "question?")]}, no_ts=True)
        self.assertTrue(self.woke()[0])
        self.assertEqual(self.post("**Friday**, see the doc").returncode, 0)
        with open(self.fixture) as f:  # Slack's clock is ahead, and it rewrote the formatting
            fx = json.load(f)
        fx["threads"][ID][-1].update(ts=f"{NOW + 600}.000100", text=slack_text)
        with open(self.fixture, "w") as f:
            json.dump(fx, f)
        self.ok("state.py", "done")
        for _ in range(2):
            woke, r = self.woke()
            self.assertFalse(woke, r.stdout)
        p = self.state("progress.json")[ID]
        self.assertEqual((p["posted"], "unmatched_reply" in p), ([f"{NOW + 600}.000100"], False))

    def test_nothing_to_post_is_marked_handled_and_does_not_wake_again(self):
        self.threads({ID: [PARENT, msg(1, ALICE, "thanks")]})
        self.assertTrue(self.woke()[0])
        self.ok("state.py", "handled", ID)
        self.ok("state.py", "done")
        self.assertFalse(self.woke()[0])

    def test_the_owners_own_question_wakes_it_and_once_handled_with_no_reply_stays_quiet(self):
        self.threads({ID: [PARENT, msg(1, OWNER, "@alice, can you check the numbers?")]})
        self.assertTrue(self.woke()[0])
        self.ok("state.py", "handled", ID)
        self.ok("state.py", "done")
        for _ in range(2):
            self.assertFalse(self.woke()[0])
        self.assertEqual(self.calls("post_reply"), [])
        self.threads({ID: [PARENT, msg(1, OWNER, "@alice, can you check the numbers?"), msg(2, ALICE, "Which ones?")]})
        self.assertEqual([m["text"] for m in (self.woke()[1] and self.state("pending.json"))["threads"][0]["new"]],
                         ["Which ones?"])

    def test_reading_or_posting_keeps_a_long_run_from_being_taken_for_dead(self):
        self.threads({ID: [PARENT, msg(1, ALICE, "question?")]})
        self.assertTrue(self.woke()[0])
        pending = os.path.join(self.home, "state", "hierophant-green", "pending.json")
        old = time.time() - 30 * 60
        os.utime(pending, (old, old))
        self.ok("slack.py", "read", ID)
        woke, r = self.woke()
        self.assertFalse(woke)
        self.assertIn("busy", r.stdout)

    def test_a_malformed_answer_stops_only_its_own_thread(self):
        bad = os.path.join(self.home, "bad_adapter.py")
        with open(bad, "w") as f:
            f.write(f"""#!{sys.executable}
import json, os, subprocess, sys
payload = sys.stdin.read()
if json.loads(payload)["channel"] == "C0OTHER1":
    print(json.dumps({{"messages": [{{"user": "UALICE"}}], "next_cursor": ""}}))
    sys.exit(0)
sys.exit(subprocess.run([sys.executable, {os.path.join(HERE, "fake_slack.py")!r}] + sys.argv[1:],
                        input=payload, text=True).returncode)
""")
        os.chmod(bad, 0o755)
        with open(os.path.join(self.home, "config", "automations", "hierophant-green.yaml"), "w") as f:
            f.write(slack_config(bad))
        self.ok("register.py", "add", link(1))
        self.threads({ID: [PARENT, msg(1, ALICE, "question?")]})
        woke, r = self.woke()
        self.assertTrue(woke, r.stderr)
        self.assertIn("no ts", r.stderr)
        self.assertEqual([t["id"] for t in self.state("pending.json")["threads"]], [ID])

    def test_a_cursor_that_does_not_move_is_an_error_not_a_loop(self):
        stuck = os.path.join(self.home, "stuck_adapter.py")
        with open(stuck, "w") as f:
            f.write(f"""#!{sys.executable}
import json, sys
sys.stdin.read()
print(json.dumps({{"user": "UOWNER"}} if sys.argv[-1] == "own_user" else
                 {{"messages": [], "next_cursor": "1700000000.000100"}}))
""")
        os.chmod(stuck, 0o755)
        with open(os.path.join(self.home, "config", "automations", "hierophant-green.yaml"), "w") as f:
            f.write(slack_config(stuck))
        r = self.precheck()
        self.assertIn("does not move", r.stderr)

    def age_registration(self, minutes):
        data = self.state("threads.json")
        t = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(minutes=minutes)
        data["threads"][0]["created_at"] = t.strftime("%Y-%m-%dT%H:%M:%SZ")
        with open(os.path.join(self.home, "state", "hierophant-green", "threads.json"), "w") as f:
            json.dump(data, f)

    def test_does_not_wake_again_while_consulting(self):
        self.threads({ID: [PARENT, msg(1, ALICE, "question?")]})
        self.assertTrue(self.woke()[0])
        self.ok("state.py", "consult", ID)
        self.ok("state.py", "done")
        self.threads({ID: [PARENT, msg(1, ALICE, "question?"), msg(2, ALICE, "any news?")]})
        woke, r = self.woke()
        self.assertFalse(woke)
        self.assertEqual(len(self.calls("read_thread")), 1)  # not read while consulting
        self.assertEqual(self.post().returncode, 0)  # the consult answer arrives and is posted
        self.assertNotIn("consult_until", self.state("progress.json")[ID])

    def test_an_expired_registration_wakes_once_and_refuses_posts(self):
        self.threads({ID: [msg(1, ALICE, "question?")]})
        self.expire()
        reads = len(self.calls("read_thread"))
        woke, r = self.woke()
        self.assertTrue(woke)
        pending = self.state("pending.json")
        self.assertEqual((pending["threads"], [e["id"] for e in pending["expired"]]), ([], [ID]))
        self.assertEqual(len(self.calls("read_thread")), reads)
        r = self.post()
        self.assertEqual(r.returncode, 1)
        self.assertIn("expired", r.stderr)
        self.assertEqual(self.calls("post_reply"), [])
        self.ok("state.py", "ack-expired", ID)
        self.ok("state.py", "done")
        self.assertFalse(self.woke()[0])

    def test_refuses_a_post_to_a_thread_that_is_not_registered(self):
        r = self.post(reg_id="C0NOPE-1700000000.000100")
        self.assertEqual(r.returncode, 1)
        self.assertEqual(self.calls("post_reply"), [])
        self.ok("register.py", "stop", LINK)
        r = self.post()
        self.assertEqual(r.returncode, 1)
        self.assertEqual(self.calls("post_reply"), [])

    def test_a_failed_read_wakes_nobody_until_it_stops(self):
        self.threads({ID: [msg(1, ALICE, "question?")]})
        self.fail_op("read_thread", message="timed out")
        woke, r = self.woke()
        self.assertFalse(woke)
        self.assertIn("timed out", r.stderr)

    def test_a_failed_post_marks_nothing_handled(self):
        self.threads({ID: [msg(1, ALICE, "question?")]})
        self.assertTrue(self.woke()[0])
        self.fail_op("post_reply", message="channel_not_found")
        r = self.post()
        self.assertEqual(r.returncode, 1)
        self.assertNotIn("handled_ts", self.state("progress.json")[ID])

    def test_the_precheck_writes_no_registration(self):
        before = self.state("threads.json")
        self.threads({ID: [msg(1, ALICE, "question?")]})
        self.expire()
        expired = self.state("threads.json")
        self.woke()
        self.ok("state.py", "ack-expired", ID)
        self.assertEqual(self.state("threads.json"), expired)
        self.assertNotEqual(before, expired)


class Attachments(Home):
    def setUp(self):
        super().setUp()
        self.ok("register.py", "add", LINK)

    def attach(self, n, *files):
        """The n-th message, with attachments (id, name, mime_type, size)."""
        return dict(msg(n, ALICE, "see the attached"),
                    files=[{"id": i, "name": name, "mime_type": mime, "size": size} for i, name, mime, size in files])

    def test_saves_the_attachments_of_the_new_messages_and_skips_what_it_cannot_read(self):
        big = 10 * 1000 * 1000 + 1
        self.threads({ID: [PARENT, self.attach(1, ("F0SHOT", "shot 1.png", "image/png", 2000),
                                               ("F0NOTES", "../notes.txt", "text/plain", 40)),
                           self.attach(2, ("F0ZIP", "src.zip", "application/zip", 100),
                                       ("F0HUGE", "huge.png", "image/png", big),
                                       ("F0LIAR", "small.pdf", "application/pdf", 10))]},
                     files={"F0SHOT": "PNG bytes", "F0NOTES": "the notes", "F0LIAR": "x" * big})
        self.assertTrue(self.precheck().returncode == 0)
        out = json.loads(self.ok("slack.py", "files", ID).stdout)
        saved = {f["name"]: f["path"] for f in out["files"]}
        self.assertEqual(sorted(saved), ["../notes.txt", "shot 1.png"])
        for name, content in (("shot 1.png", "PNG bytes"), ("../notes.txt", "the notes")):
            path = saved[name]
            self.assertTrue(path.startswith(os.path.join(self.home, "state", "hierophant-green", "files", ID)), path)
            with open(path) as f:
                self.assertEqual(f.read(), content)
        skipped = {f["name"]: f["reason"] for f in out["skipped"]}
        self.assertEqual(sorted(skipped), ["huge.png", "small.pdf", "src.zip"])
        self.assertIn("not an image, PDF, or text", skipped["src.zip"])
        self.assertIn("larger than 10 MB", skipped["huge.png"])
        self.assertIn("too_large", skipped["small.pdf"])  # listed as small, but larger when read
        self.assertEqual(sorted(c["payload"]["file_id"] for c in self.calls("read_file")),
                         ["F0LIAR", "F0NOTES", "F0SHOT"])

    def test_only_the_messages_that_woke_it_and_none_without_a_run(self):
        self.threads({ID: [PARENT, self.attach(1, ("F0OLD", "old.png", "image/png", 10)), msg(2, ALICE, "question?")]},
                     files={"F0OLD": "old"})
        self.assertTrue(self.precheck().returncode == 0)
        self.ok("state.py", "handled", ID)
        self.ok("state.py", "done")
        self.threads({ID: [PARENT, self.attach(1, ("F0OLD", "old.png", "image/png", 10)), msg(2, ALICE, "question?"),
                           msg(3, ALICE, "another?")]}, files={"F0OLD": "old"})
        r = self.run_script("slack.py", "files", ID)
        self.assertEqual(r.returncode, 1)
        self.assertIn("pending.json holds no messages", r.stderr)
        self.assertTrue(self.precheck().returncode == 0)
        self.assertEqual(json.loads(self.ok("slack.py", "files", ID).stdout), {"files": [], "skipped": []})
        self.assertEqual(self.calls("read_file"), [])

    def test_the_end_of_a_run_deletes_the_saved_files(self):
        self.threads({ID: [PARENT, self.attach(1, ("F0SHOT", "shot.png", "image/png", 10))]},
                     files={"F0SHOT": "PNG bytes"})
        self.assertTrue(self.precheck().returncode == 0)
        [saved] = json.loads(self.ok("slack.py", "files", ID).stdout)["files"]
        self.assertTrue(os.path.exists(saved["path"]))
        self.ok("slack.py", "files", ID)  # again: the same files, not a second copy
        self.assertEqual(len(os.listdir(os.path.join(self.home, "state", "hierophant-green", "files", ID))), 1)
        self.assertEqual(self.post().returncode, 0)
        self.ok("state.py", "done")
        self.assertFalse(os.path.exists(os.path.join(self.home, "state", "hierophant-green", "files")))

    def test_lists_the_attachments_from_the_message_before_the_new_ones_across_pages(self):
        old = [msg(i, ALICE, f"old {i}") for i in range(1, 20)]
        self.threads({ID: [PARENT] + old + [self.attach(30, ("F0SHOT", "shot.png", "image/png", 10))]},
                     files={"F0SHOT": "PNG bytes"})
        self.assertTrue(self.precheck().returncode == 0)
        self.ok("state.py", "handled", ID)
        self.ok("state.py", "done")
        self.threads({ID: [PARENT] + old + [self.attach(30, ("F0SHOT", "shot.png", "image/png", 10))] +
                      [self.attach(31 + i, (f"F0N{i}", f"n{i}.txt", "text/plain", 5)) for i in range(16)]},
                     files=dict({"F0SHOT": "PNG bytes"}, **{f"F0N{i}": "notes" for i in range(16)}))
        self.assertTrue(self.precheck().returncode == 0)
        out = json.loads(self.ok("slack.py", "files", ID).stdout)
        self.assertEqual(sorted(f["name"] for f in out["files"]), sorted(f"n{i}.txt" for i in range(16)))
        cursors = [c["payload"]["cursor"] for c in self.calls("list_files")]
        self.assertEqual(cursors[0], msg(30, ALICE)["ts"])  # the message before the first new one
        self.assertEqual(len(cursors), 2)

    def test_a_failed_or_malformed_listing_fails_and_saves_nothing(self):
        self.threads({ID: [PARENT, dict(msg(1, ALICE), files=[{"name": "no id"}])]})
        self.assertTrue(self.precheck().returncode == 0)
        r = self.run_script("slack.py", "files", ID)
        self.assertEqual(r.returncode, 1)
        self.assertIn("lists a malformed file", r.stderr)
        self.fail_op("list_files", kind="rate_limited", message="ratelimited")
        r = self.run_script("slack.py", "files", ID)
        self.assertEqual(r.returncode, 1)
        self.assertIn("rate_limited", r.stderr)
        self.assertEqual(self.calls("read_file"), [])


class ReplyToOwner(Home):
    """config reply_to_owner (default false) and /emerald-splash --reply-to-owner decide whether the owner's own
    messages wake the agent."""

    def owner_writes(self):
        self.threads({ID: [PARENT, msg(1, OWNER, "Can someone check the numbers?")]})
        return self.precheck().returncode == 0

    def test_by_default_the_owners_messages_wake_nobody_but_the_others_do(self):
        self.config(max_active=5, reply_to_owner="false")
        self.ok("register.py", "add", LINK)
        self.assertFalse(self.owner_writes())
        self.assertIn("replies to the owner: no (config)", self.ok("register.py", "list").stdout)
        self.threads({ID: [PARENT, msg(1, OWNER, "Can someone check?"), msg(2, ALICE, "Which ones?")]})
        self.assertEqual(self.precheck().returncode, 0)
        [entry] = self.state("pending.json")["threads"]
        self.assertEqual(([m["text"] for m in entry["new"]], entry["reply_to_owner"]), (["Which ones?"], False))

    def test_a_registration_can_turn_it_on(self):
        self.config(max_active=5, reply_to_owner="false")
        self.ok("register.py", "add", LINK, "--reply-to-owner", "yes")
        self.assertTrue(self.owner_writes())
        self.assertTrue(self.state("pending.json")["threads"][0]["reply_to_owner"])
        self.assertRegex(self.ok("register.py", "list").stdout, r"(?m)replies to the owner: yes$")  # not "(config)"

    def test_a_registration_can_turn_it_off(self):
        self.ok("register.py", "add", LINK, "--reply-to-owner", "no")
        self.assertFalse(self.owner_writes())
        self.ok("register.py", "add", LINK)  # registered again without it: the config's true applies
        self.assertTrue(self.owner_writes())

    def test_refuses_a_value_that_is_not_yes_or_no(self):
        r = self.run_script("register.py", "add", LINK, "--reply-to-owner", "maybe")
        self.assertEqual(r.returncode, 1)
        self.assertIn("yes or no", r.stderr)
        self.config(max_active=5, reply_to_owner="sometimes")
        self.assertIn("reply_to_owner: yes or no", self.precheck().stderr)


class Owner(Home):
    """The precheck learns the owner's Slack user id from each Slack link's own_user, the first time it reads a
    thread through that link, and keeps it in owners.json. A link that cannot tell it stops its registrations."""

    def setUp(self):
        super().setUp()
        self.config(max_active=5, reply_to_owner="false")
        self.ok("register.py", "add", LINK)

    def set_owner(self, owner):
        with open(self.fixture) as f:
            fx = json.load(f)
        fx["owner"] = owner
        with open(self.fixture, "w") as f:
            json.dump(fx, f)

    def test_learns_the_owner_from_the_link_once_and_skips_only_their_messages(self):
        self.threads({ID: [PARENT, msg(1, "UME", "Can someone check?"), msg(2, OWNER, "Which ones?")]})
        self.set_owner("UME")
        self.assertEqual(self.precheck().returncode, 0)
        self.assertEqual([m["text"] for m in self.state("pending.json")["threads"][0]["new"]], ["Which ones?"])
        [ask] = self.calls("own_user")
        self.assertEqual((ask["payload"]["channel"], ask["payload"]["link_name"]), (CH, ""))
        self.assertEqual(list(self.state("owners.json").values()), ["UME"])
        self.ok("state.py", "handled", ID)
        self.ok("state.py", "done")
        self.precheck()
        self.assertEqual(len(self.calls("own_user")), 1)  # kept, never asked again

    def test_a_link_that_cannot_tell_the_owner_stops_the_registration_and_tells_the_owner(self):
        self.threads({ID: [PARENT, msg(1, ALICE, "question?")]})
        for setup in (lambda: self.fail_op("own_user", kind="permanent", message="no profile"),
                      lambda: self.set_owner("")):
            with self.subTest(setup=setup):
                setup()
                r = self.precheck()
                self.assertEqual(r.returncode, 0, r.stderr)
                pending = self.state("pending.json")
                self.assertEqual(pending["threads"], [])
                [stop] = pending["stopped"]
                self.assertIn("the owner's Slack user id", stop["reason"])
                self.assertEqual(self.calls("read_thread"), [])
                self.assertIsNone(self.state("owners.json"))
                self.ok("state.py", "ack-stopped", ID)
                self.ok("state.py", "done")
                self.threads({ID: [PARENT, msg(1, ALICE, "question?")]})
                self.ok("register.py", "add", LINK)

    def test_a_failure_that_may_pass_counts_like_a_failed_read(self):
        self.threads({ID: [PARENT, msg(1, ALICE, "question?")]})
        self.fail_op("own_user", message="timed out", times=1)
        self.assertEqual(self.precheck().returncode, 1)
        p = self.state("progress.json")[ID]
        self.assertEqual(p["failures"], 1)
        self.assertNotIn("stopped", p)
        self.assertEqual(self.precheck().returncode, 0)

    def test_owner_ids_is_no_longer_a_setting(self):
        with open(os.path.join(self.home, "config", "automations", "hierophant-green.yaml"), "a") as f:
            f.write(f'owner_ids:\n  - "{OWNER}"\n')
        self.assertIn("owner_ids: unknown key", self.precheck().stderr)


class Config(Home):
    def test_a_malformed_config_or_state_is_a_problem_not_a_traceback(self):
        self.ok("register.py", "add", LINK)
        path = os.path.join(self.home, "config", "automations", "hierophant-green.yaml")
        for text in ('slack: "codex"\n', 'slack:\n  adapter: "codex"\npoll: "5m"\n'):
            with open(path, "w") as f:
                f.write(text)
            r = self.precheck()
            self.assertEqual(r.returncode, 1)
            self.assertIn("must be a mapping", r.stderr)
            self.assertNotIn("Traceback", r.stderr)
        self.config(max_active=5)
        with open(os.path.join(self.home, "state", "hierophant-green", "progress.json"), "w") as f:
            f.write("[]")
        r = self.precheck()
        self.assertIn("not a mapping of registrations", r.stderr)
        self.assertNotIn("Traceback", r.stderr)
        os.remove(os.path.join(self.home, "state", "hierophant-green", "progress.json"))
        with open(os.path.join(self.home, "state", "hierophant-green", "owners.json"), "w") as f:
            f.write("[]")
        r = self.precheck()
        self.assertIn("owners.json: not a mapping", r.stderr)
        self.assertNotIn("Traceback", r.stderr)


class Polling(Home):
    """The precheck reads a busy thread on every run and a quiet one every poll.quiet_every (5 minutes)."""

    def setUp(self):
        super().setUp()
        self.ok("register.py", "add", LINK)
        self.threads({ID: [PARENT]})

    def reads(self):
        return len(self.calls("read_thread"))

    def test_slows_to_every_5_minutes_when_quiet_and_speeds_up_on_a_new_message(self):
        self.precheck()
        self.precheck()
        self.assertEqual(self.reads(), 2)  # the parent was new a moment ago: every run
        self.age(changed_at=6, read_at=1)
        self.precheck()
        self.assertEqual(self.reads(), 2)  # quiet, read a minute ago: no read, so no Codex either
        self.age(read_at=4)
        self.precheck()
        self.assertEqual(self.reads(), 3)  # quiet, read 5 minutes ago
        self.threads({ID: [PARENT, msg(1, BOT, "an aside")]})
        self.age(read_at=1)
        self.precheck()
        self.assertEqual(self.reads(), 3)
        self.age(read_at=4)
        self.precheck()
        self.precheck()
        self.assertEqual(self.reads(), 5)  # the aside made it busy again, though it wakes nobody: every run

    def test_the_intervals_come_from_the_config(self):
        with open(os.path.join(self.home, "config", "automations", "hierophant-green.yaml"), "a") as f:
            f.write('poll:\n  quiet_after: "10m"\n  quiet_every: "15m"\n')
        self.precheck()
        self.age(changed_at=6, read_at=1)
        self.precheck()
        self.assertEqual(self.reads(), 2)  # 6 minutes is not quiet yet
        self.age(changed_at=5, read_at=1)
        self.precheck()
        self.assertEqual(self.reads(), 2)
        self.age(read_at=5)
        self.precheck()
        self.assertEqual(self.reads(), 2)  # 6 minutes since the last read: not 15 yet
        self.age(read_at=9)
        self.precheck()
        self.assertEqual(self.reads(), 3)

    def test_a_running_precheck_holds_off_another(self):
        sys.path.insert(0, SCRIPTS)
        import hierophant
        held = hierophant.lock(self.home, wait=False)
        try:
            r = self.precheck()
        finally:
            held.close()
        self.assertEqual(r.returncode, 1)
        self.assertIn("another precheck", r.stdout)
        self.assertEqual(self.reads(), 0)
        self.precheck()
        self.assertEqual(self.reads(), 1)

    def test_reads_15_messages_at_a_time_and_goes_on_after_a_rate_limit(self):
        thread = [PARENT] + [msg(i, BOB, f"m{i}") for i in range(1, 39)] + [msg(39, ALICE, "q?")]
        self.threads({ID: thread})
        self.fail_op("read_thread", kind="rate_limited", message="ratelimited", times=1)
        self.assertEqual(self.precheck().returncode, 1)  # refused: recorded, nothing read
        p = self.state("progress.json")[ID]
        self.assertEqual(p["rate_limited"], 1)
        self.assertIn("ratelimited", p["error"])
        self.assertNotIn("backoff_until", p)
        r = self.precheck()
        self.assertEqual(r.returncode, 0, r.stderr)
        pages = [c["payload"] for c in self.calls("read_thread")[1:]]
        self.assertEqual([(c["cursor"], c["limit"]) for c in pages],
                         [("", 15), (thread[14]["ts"], 15), (thread[29]["ts"], 15)])
        self.assertEqual(len(self.state("mirror/" + ID + ".json")["messages"]), 40)
        self.assertNotIn("rate_limited", self.state("progress.json")[ID])

    def test_a_thread_cut_off_mid_read_wakes_nobody_until_it_is_read_to_the_end(self):
        thread = [msg(i, ALICE, f"q{i}") for i in range(21)]
        self.threads({ID: thread})
        self.fail_op("read_thread", kind="rate_limited", message="ratelimited", times=1, skip=1)
        self.assertEqual(self.precheck().returncode, 1)  # 15 new messages so far, but not the end
        p = self.state("progress.json")[ID]
        self.assertEqual((p["complete"], p.get("rate_limited")), (False, None))  # a later page: not a backoff
        self.assertEqual(self.precheck().returncode, 0)
        self.assertEqual(len(self.state("pending.json")["threads"][0]["new"]), 21)
        self.assertEqual(self.calls("read_thread")[-1]["payload"]["cursor"], thread[14]["ts"])
        self.assertEqual(self.state("progress.json")[ID]["complete"], True)

    def test_a_rate_limit_on_another_thread_ends_the_run_without_counting_against_it(self):
        self.ok("register.py", "add", link(1))
        self.ok("register.py", "add", link(2))
        self.fail_op("read_thread", kind="rate_limited", message="ratelimited", times=1, skip=1)
        self.precheck()
        self.assertEqual([c["payload"]["channel"] for c in self.calls("read_thread")], [CH, "C0OTHER1"])
        limited = self.state("progress.json")["C0OTHER1-1700000000.000101"]
        self.assertIn("ratelimited", limited["error"])
        self.assertNotIn("rate_limited", limited)
        self.precheck()  # the threads not read yet go first
        self.assertEqual([c["payload"]["channel"] for c in self.calls("read_thread")][2:], ["C0OTHER1", "C0OTHER2", CH])

    def test_backs_off_when_rate_limited_twice_in_a_row(self):
        self.fail_op("read_thread", kind="rate_limited", message="ratelimited", times=2)
        self.precheck()
        self.precheck()
        p = self.state("progress.json")[ID]
        self.assertEqual(p["rate_limited"], 2)
        self.assertIn("backoff_until", p)
        self.precheck()
        self.assertEqual(self.reads(), 2)  # backing off: not read
        self.age(backoff_until=6)
        self.precheck()
        self.assertEqual(self.reads(), 3)
        p = self.state("progress.json")[ID]
        self.assertNotIn("rate_limited", p)
        self.assertNotIn("backoff_until", p)

    def test_the_agent_reads_the_whole_thread_15_at_a_time(self):
        thread = [msg(i, BOB, f"m{i}") for i in range(31)]
        self.threads({ID: thread})
        out = json.loads(self.ok("slack.py", "read", ID).stdout)
        self.assertEqual((len(out["messages"]), out["complete"]), (31, True))
        self.assertEqual([c["payload"]["limit"] for c in self.calls("read_thread")], [15, 15, 15])
        self.threads({ID: thread + [msg(31, ALICE, "new")]})
        self.fail_op("read_thread", kind="rate_limited", message="ratelimited", times=1)
        r = self.ok("slack.py", "read", ID)
        self.assertEqual(json.loads(r.stdout)["complete"], False)
        self.assertIn("run it again in a minute", r.stderr)
        out = json.loads(self.ok("slack.py", "read", ID).stdout)
        self.assertEqual((len(out["messages"]), out["complete"]), (32, True))
        self.assertEqual(self.calls("read_thread")[-1]["payload"]["cursor"], thread[-1]["ts"])  # only what is new


OTHER_LINK = "https://other-ws.slack.com/archives/C0SECOND/p1700000000000200"
OTHER_ID = "C0SECOND-1700000000.000200"


class Workspaces(Home):
    """config slack.workspaces names the adapter and link_name of each workspace; /emerald-splash --adapter and
    --link-name override it for one thread, and a thread in a workspace neither names is refused."""

    def setUp(self):
        super().setUp()
        self.tagged = os.path.join(self.home, "tagged.jsonl")
        self.second = self.adapter("second")

    def adapter(self, tag):
        """An adapter that logs its tag, then acts as the fake Slack."""
        path = os.path.join(self.home, f"{tag}_adapter.py")
        with open(path, "w") as f:
            f.write(f"""#!{sys.executable}
import json, subprocess, sys
payload = sys.stdin.read()
with open({self.tagged!r}, "a") as f:
    f.write(json.dumps({{"tag": {tag!r}, "channel": json.loads(payload)["channel"]}}) + "\\n")
sys.exit(subprocess.run([sys.executable, {os.path.join(HERE, "fake_slack.py")!r}] + sys.argv[1:],
                        input=payload, text=True).returncode)
""")
        os.chmod(path, 0o755)
        return path

    def two_workspaces(self):
        with open(os.path.join(self.home, "config", "automations", "hierophant-green.yaml"), "w") as f:
            f.write(f'slack:\n  workspaces:\n    example.slack.com:\n      adapter: "{os.path.join(HERE, "fake_slack.py")}"\n'
                    f'      link_name: "First"\n    other-ws.slack.com:\n      adapter: "{self.second}"\n'
                    '      link_name: "Second"\n')

    def tags(self):
        with open(self.tagged) as f:
            return [(t["tag"], t["channel"]) for t in map(json.loads, f)]

    def test_each_workspace_reads_and_posts_through_its_own_link(self):
        self.two_workspaces()
        self.ok("register.py", "add", LINK)
        self.ok("register.py", "add", OTHER_LINK)
        self.threads({ID: [PARENT, msg(1, ALICE, "q1?")], OTHER_ID: [msg(1, BOB, "q2?")]})
        self.assertEqual(self.precheck().returncode, 0)
        reads = {c["payload"]["channel"]: c["payload"]["link_name"] for c in self.calls("read_thread")}
        self.assertEqual(reads, {CH: "First", "C0SECOND": "Second"})
        self.assertEqual(self.tags(), [("second", "C0SECOND")] * 2)  # only the second workspace's adapter ran it
        self.assertEqual(self.post(reg_id=OTHER_ID).returncode, 0)
        self.assertEqual(self.calls("post_reply")[0]["payload"]["link_name"], "Second")
        self.assertEqual(self.tags()[-1], ("second", "C0SECOND"))
        listed = self.ok("register.py", "list").stdout
        self.assertIn(f"slack: {self.second} (Second)", listed)

    def test_refuses_a_thread_in_a_workspace_the_config_does_not_name_and_says_what_to_add(self):
        r = self.run_script("register.py", "add", OTHER_LINK)
        self.assertEqual(r.returncode, 1)
        for words in ("other-ws.slack.com", "config/automations/hierophant-green.yaml", "workspaces", "adapter", "link_name"):
            self.assertIn(words, r.stderr)
        self.assertEqual(self.registered(), [])

    def test_the_command_can_name_the_link_for_one_thread(self):
        self.ok("register.py", "add", OTHER_LINK, "--adapter", self.second, "--link-name", "Mine")
        self.ok("register.py", "add", LINK, "--link-name", "Override")  # the config's adapter, another account
        self.threads({ID: [PARENT], OTHER_ID: [msg(1, BOB, "q?")]})
        self.precheck()
        reads = {c["payload"]["channel"]: c["payload"]["link_name"] for c in self.calls("read_thread")}
        self.assertEqual(reads, {CH: "Override", "C0SECOND": "Mine"})
        self.assertEqual(self.tags(), [("second", "C0SECOND"), ("second", "C0SECOND")])  # own_user, read_thread

    def test_each_slack_account_is_asked_once_for_the_owners_id(self):
        self.two_workspaces()
        for reg_link in (LINK, link(1), OTHER_LINK):
            self.ok("register.py", "add", reg_link)
        self.precheck()
        self.assertEqual(sorted(c["payload"]["link_name"] for c in self.calls("own_user")), ["First", "Second"])
        self.assertEqual(sorted(self.state("owners.json").values()), [OWNER, OWNER])

    def test_a_config_with_no_workspace_or_the_old_single_link_is_a_problem(self):
        path = os.path.join(self.home, "config", "automations", "hierophant-green.yaml")
        for text, words in (('max_active: "5"\n', "slack.workspaces: missing"),
                            ('slack:\n  adapter: "codex"\n', "slack.adapter: unknown key"),
                            ('slack:\n  workspaces:\n    example:\n      adapter: "codex"\n',
                             "not a workspace host")):
            with open(path, "w") as f:
                f.write(text)
            r = self.run_script("register.py", "add", LINK)
            self.assertEqual(r.returncode, 1)
            self.assertIn(words, r.stderr)


class Stops(Home):
    """A read that retrying cannot fix stops the registration at once; other failures stop it after
    MAX_FAILURES runs in a row. The owner is told once, and list says why."""

    def setUp(self):
        super().setUp()
        self.ok("register.py", "add", LINK)
        self.threads({ID: [PARENT, msg(1, ALICE, "question?")]})

    def test_a_lasting_error_stops_the_registration_and_wakes_the_agent_once_to_tell_the_owner(self):
        self.fail_op("read_thread", message="slack.slack_read_thread: {'error': 'channel_not_found'}")
        r = self.precheck()
        self.assertEqual(r.returncode, 0, r.stderr)
        pending = self.state("pending.json")
        self.assertEqual(pending["threads"], [])
        [stop] = pending["stopped"]
        self.assertEqual(stop["id"], ID)
        self.assertEqual(stop["registration"]["url"], LINK)
        self.assertIn("channel_not_found", stop["reason"])
        self.assertIn("channel_not_found", self.state("progress.json")[ID]["stopped"]["reason"])
        listed = self.ok("register.py", "list").stdout
        self.assertRegex(listed, r"STOPPED at \S+: .*channel_not_found")
        self.ok("state.py", "ack-stopped", ID)
        self.ok("state.py", "done")
        reads = len(self.calls("read_thread"))
        for _ in range(3):
            self.assertEqual(self.precheck().returncode, 1)
        self.assertEqual(len(self.calls("read_thread")), reads)  # never read again
        r = self.post()
        self.assertEqual(r.returncode, 1)
        self.assertIn("stopped", r.stderr)
        self.assertEqual(self.calls("post_reply"), [])

    def test_a_stopped_registration_is_not_reported_as_expired_and_frees_its_place(self):
        self.config(max_active=1)
        self.fail_op("read_thread", message="not_in_channel")
        self.precheck()
        self.ok("state.py", "ack-stopped", ID)
        self.ok("state.py", "done")
        self.expire()
        self.assertEqual(self.precheck().returncode, 1)
        self.ok("register.py", "add", link(1))

    def test_registering_again_starts_it_again(self):
        self.fail_op("read_thread", message="invalid_auth", times=1)
        self.precheck()
        self.ok("state.py", "ack-stopped", ID)
        self.ok("state.py", "done")
        self.ok("register.py", "add", LINK)
        p = self.state("progress.json")[ID]
        self.assertFalse({"stopped", "stop_reported", "failures", "error"} & set(p), p)
        self.assertNotIn("STOPPED", self.ok("register.py", "list").stdout)
        r = self.precheck()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual([t["id"] for t in self.state("pending.json")["threads"]], [ID])

    def test_other_failures_stop_it_after_5_runs_in_a_row_and_a_success_resets_the_count(self):
        self.fail_op("read_thread", message="timed out", times=4)
        for _ in range(4):
            self.assertEqual(self.precheck().returncode, 1)
        self.assertEqual(self.state("progress.json")[ID]["failures"], 4)
        self.assertEqual(self.precheck().returncode, 0)  # the 5th read works
        self.assertNotIn("failures", self.state("progress.json")[ID])
        self.ok("state.py", "handled", ID)
        self.ok("state.py", "done")
        self.fail_op("read_thread", message="timed out")
        for _ in range(4):
            self.age(changed_at=10, read_at=10)  # quiet, and due on every run
            self.assertEqual(self.precheck().returncode, 1)
            self.assertNotIn("stopped", self.state("progress.json")[ID])
        self.age(changed_at=10, read_at=10)
        self.assertEqual(self.precheck().returncode, 0)
        self.assertIn("timed out", self.state("pending.json")["stopped"][0]["reason"])

    def test_an_ack_from_before_registering_again_does_not_hide_the_next_stop(self):
        self.fail_op("read_thread", message="channel_not_found", times=1)
        self.precheck()
        self.ok("register.py", "add", LINK)  # the owner registers again before the agent acks
        r = self.run_script("state.py", "ack-stopped", ID)
        self.assertEqual(r.returncode, 1)
        self.assertIn("not stopped", r.stderr)
        self.ok("state.py", "done")
        self.fail_op("read_thread", message="channel_not_found", times=1)
        self.assertEqual(self.precheck().returncode, 0)
        self.assertEqual([s["id"] for s in self.state("pending.json")["stopped"]], [ID])

    def test_a_usage_error_or_a_custom_adapters_429_counts_but_does_not_stop_at_once(self):
        for kind, message in (("usage", "Expecting value: line 1 column 1"), ("adapter", "HTTP 429 Too Many Requests")):
            self.fail_op("read_thread", kind=kind, message=message, times=1)
            self.precheck()
            self.assertNotIn("stopped", self.state("progress.json")[ID], kind)
        self.assertEqual(self.state("progress.json")[ID].get("failures"), 1)  # the 429 is a rate limit, not a failure

    def test_a_rate_limit_never_stops_it(self):
        self.fail_op("read_thread", kind="rate_limited", message="ratelimited")
        for _ in range(8):
            self.precheck()
            if "backoff_until" in self.state("progress.json")[ID]:
                self.age(backoff_until=60)
        self.assertEqual(len(self.calls("read_thread")), 8)
        self.assertNotIn("stopped", self.state("progress.json")[ID])

    def test_a_workspace_dropped_from_the_config_stops_its_registrations(self):
        with open(os.path.join(self.home, "config", "automations", "hierophant-green.yaml"), "w") as f:
            f.write(slack_config(os.path.join(HERE, "fake_slack.py"), "elsewhere.slack.com"))
        self.assertEqual(self.precheck().returncode, 0)
        self.assertIn("example.slack.com: no Slack link", self.state("pending.json")["stopped"][0]["reason"])
        self.assertEqual(self.calls("read_thread"), [])


if __name__ == "__main__":
    unittest.main()
