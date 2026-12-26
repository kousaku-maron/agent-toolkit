"""Behavior of the replies to review comments: replies.py, and the precheck that finds the ones that were left.

GitHub is tests/fake_reviews.py, which keeps comments and the owner's pending review between calls. Orca is
tests/fake_orca.py with an item whose events have the shape Orca prints.
"""
import json
import os
import subprocess
import sys

import test_crazy_diamond as base
from die_before import KILLED
from test_crazy_diamond import REPO, BotHome, base_config, pr_node

KEY = f"{REPO}#1"
FIX_IT, POST_IT, KEEP_IT = "直す", "直さない。下の返信を投稿する", "直さない。返信は下書きのまま残す"
APPROVE_IT, HOLD_BACK = "この返信を投稿する", "投稿せず、下書きのまま残す"
DECLINED = "今のままにします。呼び出し元は 1 つだけです。"
HOURS_7 = 7 * 60


def mark(cid):
    return f"<!-- crazy-diamond reply:{cid} -->"


def fixed(text="直しました（abc1234）。", **more):
    return {"kind": "fixed", "text": text, **more}


def refused(text="今のままにします。この名前は公開 API です。", **more):
    return {"kind": "wont_fix", "text": text, **more}


def asks(text="オーナーに確認しています。", **more):
    return {"kind": "needs_owner", "text": text, "question": "この名前を変えますか？", "declined": DECLINED, **more}


def human(**kinds):
    return dict(base_config(), replies={"human": {"needs_owner": "draft", **kinds}})


class ReplyHome(BotHome):
    """PR 1 has bob's comments C1 and C2 in the threads T1 and T2, and his conversation comment C3."""

    def setUp(self):
        super().setUp()
        self.reviews = os.path.join(self.home, "reviews.json")
        os.environ["FAKE_GH_REVIEWS"] = self.reviews
        self.addCleanup(os.environ.pop, "FAKE_GH_REVIEWS", None)

        def said(n, kind, thread=None, **more):
            return {"id": f"C{n}", "db": n, "type": kind, "thread": thread, "author": "bob", "body": "Rename this?",
                    "state": "SUBMITTED", "at": "2026-12-14T01:00:00Z", **more}
        self.save_reviews({"pr": {"state": "OPEN"}, "pending": None, "writes": [], "next": 1, "trouble": [],
                           "reply_beside_pending": "joins", "empty_review": "stays",
                           "comments": [said(1, "PullRequestReviewComment", "T1"),
                                        said(2, "PullRequestReviewComment", "T2"), said(3, "IssueComment")]})
        self.events_on_item, self.items = [], {}
        self.write_config(human(fixed="post", wont_fix="draft"))

    def save_reviews(self, gh):
        self.write_json("reviews.json", gh)

    def github(self):
        with open(self.reviews, encoding="utf-8") as f:
            return json.load(f)

    def on_github(self, **changes):
        self.save_reviews({**self.github(), **changes})

    def mine(self, state):
        return [c["body"] for c in self.github()["comments"] if c["author"] == "alice" and c["state"] == state]

    def drafts(self):
        return self.mine("PENDING")

    def posted(self):
        return self.mine("SUBMITTED")

    def replies(self, *args, code=0):
        r = self.run_script("replies.py", *args)
        self.assertEqual(r.returncode, code, r.stdout + r.stderr)
        return r

    def pr(self, cmd, *args, code=0):
        r = self.replies(cmd, "--repo", REPO, "--pr", "1", *args, code=code)
        return json.loads(r.stdout) if r.stdout else r

    def write(self, *entries, code=0):
        """entries are (comment id, [findings])."""
        given = [{"comment": cid, "findings": findings, **({"thread": f"T{cid[1:]}"} if cid != "C3" else {})}
                 for cid, findings in entries]
        out = self.pr("write", "--input-file", self.write_json("replies-in.json", {"replies": given}), code=code)
        return out["replies"] if isinstance(out, dict) else out

    def thread(self, cid, *args, code=0):
        return self.pr("thread", "--comment", cid, *args, code=code)

    def says(self, body, cid="C1", author="bob", **more):
        """Somebody writes in the thread of the comment, and what they wrote is returned as GitHub keeps it."""
        gh = self.github()
        gh["next"] += 1
        said = dict(next(c for c in gh["comments"] if c["id"] == cid), id=f"S{gh['next']}", db=500 + gh["next"], body=body,
                    author=author, **more)
        gh["comments"].append(said)
        self.save_reviews(gh)
        return said

    def edit(self, cid, **changes):
        gh = self.github()
        next(c for c in gh["comments"] if c["id"] == cid).update(changes)
        self.save_reviews(gh)

    def settle(self, *args, code=0):
        return self.pr("settle", *args, code=code)["replies"]

    def ask(self):
        """Asks the open questions on the item as Orca records them, and returns [(question, [options])]."""
        path = os.path.join(self.home, "comment.md")
        args = self.pr("ask", "--comment-file", path)["orca_args"]
        self.assertEqual(args[:2], ["--comment-file", path])
        with open(path, encoding="utf-8") as f:
            context = f.read()
        questions = []
        for flag, value in zip(args[2::2], args[3::2]):
            if flag == "--ask":
                questions.append({"prompt": value, "options": []})
            else:
                questions[-1]["options"].append({"label": value})
        self.happened("bot", text=context, ask={"context": context, "questions": questions})
        return [(q["prompt"], [o["label"] for o in q["options"]]) for q in questions]

    def happened(self, who, **data):
        self.events_on_item.append({"id": f"e{len(self.events_on_item) + 1}", "kind": "commented", "actor": {"kind": who},
                                    "data": data, "at": 1})
        self.item(7, title="PR 1", events=self.events_on_item)

    def item(self, number, events=(), **fields):
        self.items[str(number)] = {"events": events, "item": {"number": number, "title": "x", "closedAt": None, "links": [],
                                                              **fields}}
        self.write_json("orca.json", {"items": self.items})

    def owner_says(self, text):
        asked = next((e["id"] for e in reversed(self.events_on_item) if e["data"].get("ask")), None)
        self.happened("owner", text=text, answers=asked)

    def answer(self, *args, code=0):
        self.spec = os.path.join(self.home, "spec.md")
        return self.pr("answer", "--item", "7", "--spec-file", self.spec, *args, code=code)

    def run_killed_at(self, n, *args):
        """Runs replies.py on PR 1, killed right before its n-th write to the state, and returns the exit code."""
        r = subprocess.run(
            [sys.executable, os.path.join(base.HERE, "die_before.py"), str(n), "replies.py", "--home", self.home, args[0],
             "--repo", REPO, "--pr", "1", *args[1:]], capture_output=True, text=True, timeout=60,
            env={**os.environ, "PATH": self.bin + os.pathsep + os.environ["PATH"], "FAKE_GH_FIXTURE": self.fixture,
                 "FAKE_GH_LOG": self.log, "FAKE_ORCA": os.path.join(self.home, "orca.json"),
                 "FAKE_ORCA_LOCK": os.path.join(self.state, "state.lock")})
        self.assertIn(r.returncode, (0, KILLED), r.stderr)
        return r.returncode

    def ask_and_answer(self, text, *args, **options):
        self.ask()
        self.owner_says(text)
        return self.answer(*args, **options)


class Listed(ReplyHome):
    def test_each_reply_names_its_thread(self):
        self.write(("C1", [refused()]), ("C3", [refused()]))
        self.assertEqual({r["comment"]: r["thread"] for r in self.pr("list")}, {"C1": "T1", "C3": None})


class OwnerDecides(ReplyHome):
    def test_a_change_the_owner_chose_is_posted_once_it_is_made(self):
        [reply] = self.write(("C1", [asks()]))
        self.assertEqual((reply["result"], reply["questions"]), ("draft", ["R1"]))
        self.assertEqual(self.drafts(), [f"オーナーに確認しています。\n\n{mark('C1')}"])

        out = self.ask_and_answer(FIX_IT)
        self.assertEqual((out["decided"][0]["decision"], out["worker_spec"]), ("fix", self.spec))
        self.assertEqual((len(self.drafts()), self.posted()), (1, []), "nothing is posted before the change is made")

        [reply] = self.write(("C1", [fixed(id="R1")]))
        self.assertEqual((reply["result"], reply["step"], reply["why"]), ("post", "settled", None))
        self.assertEqual(self.posted(), [f"直しました（abc1234）。\n\n{mark('C1')}"])
        self.assertEqual((self.drafts(), self.github()["pending"]), ([], None))

    def test_the_worker_of_an_answer_gets_the_rule_for_the_reply(self):
        self.write(("C1", [asks(changes=["userId にする", "accountId にする"])]))
        self.ask_and_answer("accountId にする")
        with open(self.spec, encoding="utf-8") as f:
            spec = f.read()
        self.assertIn("accountId にする", spec)
        self.assertIn(f"replies.py --home {self.home} write --repo {REPO} --pr 1", spec)
        self.assertIn("also when another instruction says to submit nothing", spec)
        for part in ("## 4. Worker instructions", "### When someone else pushed to the PR", "### Replies",
                     "### When the person allows leaving it", "### Propagating to stacked PRs", f"hold {REPO} 1 --for"):
            self.assertIn(part, spec)
        self.assertNotIn("<bot home>", spec)

        template = json.loads(spec.split("```json\n")[1].split("\n```")[0])
        template["replies"][0]["findings"][0]["text"] = "accountId にしました（abc1234）。"
        path = self.write_json("from-spec.json", template)
        self.assertEqual(self.pr("write", "--input-file", path)["replies"][0]["result"], "post")

    def test_a_comment_with_an_open_finding_stays_a_draft(self):
        self.write(("C1", [asks(), asks(question="型も変えますか？")]))
        self.assertEqual(len(self.ask()), 2)
        first, second = [q["prompt"] for q in self.events_on_item[-1]["data"]["ask"]["questions"]]
        self.owner_says(f"{first} → {FIX_IT}")
        self.answer()
        [reply] = self.write(("C1", [fixed(id="R1"), {"id": "R2", "kind": "needs_owner", "text": "型は確認中です。"}]))
        self.assertEqual((reply["result"], reply["step"], reply["questions"]), ("draft", "waiting", ["R2"]))
        self.assertEqual(self.posted(), [])
        self.assertEqual(self.drafts(), [f"直しました（abc1234）。\n型は確認中です。\n\n{mark('C1')}"])

        self.assertEqual([q for q, _ in self.ask()], [second])
        self.owner_says(POST_IT)
        self.answer()
        self.assertEqual(self.posted(), [f"直しました（abc1234）。\n{DECLINED}\n\n{mark('C1')}"])

    def test_the_setting_decides_what_becomes_of_a_fix(self):
        for value, result, left in (("post", "post", 0), ("draft", "draft", 1), ("none", "none", 0), ("react", "react", 0)):
            with self.subTest(fixed=value):
                self.setUp()
                self.write_config(human(fixed=value, wont_fix="draft"))
                self.write(("C1", [asks()]))
                self.ask_and_answer(FIX_IT)
                [reply] = self.write(("C1", [fixed(id="R1")]))
                self.assertEqual((reply["result"], reply["step"]), (result, "settled"))
                self.assertEqual(len(self.drafts()), left)
                self.assertEqual(len(self.posted()), int(value == "post"))
                self.assertEqual("addReaction" in self.github()["writes"], value == "react")
                if value == "draft":
                    self.assertEqual(self.drafts(), [f"直しました（abc1234）。\n\n{mark('C1')}"])

    def test_a_refusal_the_owner_picked_is_posted_although_the_setting_drafts_it(self):
        self.write(("C1", [asks()]))
        [(question, options)] = self.ask()
        self.assertEqual((question, options), ("#1 R1. この名前を変えますか？", [FIX_IT, POST_IT, KEEP_IT]))
        self.assertIn(f"> {DECLINED}", self.events_on_item[-1]["data"]["text"])
        self.owner_says(POST_IT)
        out = self.answer()
        self.assertEqual(self.posted(), [f"{DECLINED}\n\n{mark('C1')}"])
        self.assertEqual((self.drafts(), out["worker_spec"]), ([], None))
        owner = self.pr("list")[0]["findings"][0]["owner"]
        self.assertEqual({k: owner[k] for k in ("decision", "label", "item", "event", "asked_in", "text")},
                         {"decision": "decline_and_post", "label": POST_IT, "item": 7, "event": "e2", "asked_in": "e1",
                          "text": DECLINED})

    def test_a_drafted_refusal_is_posted_once_the_owner_approved_its_text(self):
        [reply] = self.write(("C1", [refused()]))
        self.assertEqual((reply["result"], self.posted()), ("draft", []))
        [(_, options)] = self.ask()
        self.assertEqual(options[:2], [APPROVE_IT, HOLD_BACK])
        self.owner_says(APPROVE_IT)
        self.answer()
        self.assertEqual((len(self.posted()), self.drafts()), (1, []))

    def test_the_owner_can_keep_the_draft(self):
        self.write(("C1", [refused()]), ("C2", [asks()]))
        self.ask()
        first, second = [q["prompt"] for q in self.events_on_item[-1]["data"]["ask"]["questions"]]
        self.owner_says(f"{first} → {HOLD_BACK}\n{second} → {KEEP_IT}")
        self.answer()
        self.assertEqual((len(self.drafts()), self.posted()), (2, []))
        self.assertIn(f"{DECLINED}\n\n{mark('C2')}", self.drafts())
        self.pr("ask", "--comment-file", os.path.join(self.home, "x.md"), code=1)

    def test_a_vague_answer_posts_nothing(self):
        self.write(("C1", [asks()]))
        out = self.ask_and_answer("うーん、そのままでいいかも")
        self.assertEqual((out["decided"], out["unclear"][0]["finding"]), ([], "R1"))
        self.assertEqual((len(self.drafts()), self.posted()), (1, []))

        # The agent may read the words as a refusal, and even then only the owner's pick posts it.
        out = self.answer("--read", "R1=decline")
        self.assertEqual((out["decided"][0]["words"], self.posted()), ("うーん、そのままでいいかも", []))
        self.assertEqual(self.drafts(), [f"{DECLINED}\n\n{mark('C1')}"])
        self.assertIn(APPROVE_IT, self.ask()[0][1])
        self.answer("--read", "R1=decline_and_post", code=2)
        self.assertEqual(self.posted(), [])
        self.owner_says(APPROVE_IT)
        self.answer()
        self.assertEqual(len(self.posted()), 1)

    def test_words_of_a_bot_that_match_an_option_are_no_answer(self):
        self.write(("C1", [asks()]))
        self.ask()
        self.happened("bot", text=POST_IT, answers="e1")
        self.assertEqual(self.answer()["decided"], [])
        self.assertEqual(self.posted(), [])

    def test_a_refusal_beside_a_fix_that_the_setting_drafts_stays_a_draft(self):
        self.write_config(human(fixed="draft", wont_fix="draft"))
        self.write(("C1", [fixed(), asks()]))
        [(_, options)] = self.ask()
        self.assertEqual(options, [FIX_IT, "直さない"], "it does not offer a post that would not happen")
        self.owner_says("直さない")
        out = self.answer()
        self.assertEqual((out["replies"][0]["result"], out["replies"][0]["step"]), ("draft", "settled"))
        self.assertEqual((self.drafts(), self.posted()), ([f"直しました（abc1234）。\n{DECLINED}\n\n{mark('C1')}"], []))

    def test_a_fix_that_the_setting_drafts_keeps_a_refusal_that_may_be_posted(self):
        self.write_config(human(fixed="draft", wont_fix="post"))
        self.write(("C1", [asks(), fixed()]))
        self.ask()
        self.owner_says("直さない")
        self.answer()
        self.assertEqual((len(self.drafts()), self.posted()), (1, []))

    def test_a_refusal_changed_after_the_approval_is_asked_about_again(self):
        self.write(("C1", [asks(), asks(question="型も変えますか？")]))
        self.ask()
        first, second = [q["prompt"] for q in self.events_on_item[-1]["data"]["ask"]["questions"]]
        self.owner_says(f"{first} → {POST_IT}\n{second} → {FIX_IT}")
        self.answer()
        [reply] = self.write(("C1", [refused("この PR では直しません。", id="R1"), fixed(id="R2")]))
        self.assertEqual((reply["result"], reply["questions"], self.posted()), ("draft", ["R1"], []))
        self.answer()
        self.assertEqual(self.posted(), [], "the old answer was about the old text")
        self.ask()
        self.owner_says(APPROVE_IT)
        self.answer()
        self.assertEqual(self.posted(), [f"この PR では直しません。\n直しました（abc1234）。\n\n{mark('C1')}"])

    def test_an_answer_to_a_question_that_showed_another_text_posts_nothing(self):
        self.write(("C1", [refused("古い理由です。")]))
        self.ask()
        self.write(("C1", [refused("新しい理由です。", id="R1")]))
        self.owner_says(APPROVE_IT)
        self.answer()
        self.assertEqual(self.posted(), [])
        self.assertEqual(self.pr("list")[0]["questions"], ["R1"])

    def test_an_answer_counts_once(self):
        self.write(("C1", [asks()]))
        self.ask_and_answer(FIX_IT)
        [reply] = self.write(("C1", [asks("直せませんでした。確認しています。", id="R1")]))
        self.assertEqual(reply["questions"], ["R1"])
        self.assertEqual(self.answer()["decided"], [], "the old answer was about the first try")
        self.assertEqual(self.pr("list")[0]["questions"], ["R1"])

    def test_nothing_is_posted_beside_an_open_finding_whose_kind_gets_no_reply(self):
        self.write_config(human(fixed="post", wont_fix="draft", needs_owner="none"))
        self.write(("C1", [asks(), asks(question="型も変えますか？")]))
        self.ask()
        first, second = [q["prompt"] for q in self.events_on_item[-1]["data"]["ask"]["questions"]]
        self.owner_says(f"{first} → {POST_IT}")
        self.answer()
        self.assertEqual(self.posted(), [])
        self.ask()
        self.owner_says(POST_IT)
        self.answer()
        self.assertEqual(len(self.posted()), 1)

    def test_a_kind_that_gets_no_reply_keeps_the_others_in_its_comment_back(self):
        for value in ("none", "react"):
            with self.subTest(fixed=value):
                self.setUp()
                self.write_config(human(fixed=value, wont_fix="draft"))
                self.write(("C1", [asks(), asks(question="型も変えますか？")]))
                self.ask()
                first, second = [q["prompt"] for q in self.events_on_item[-1]["data"]["ask"]["questions"]]
                self.owner_says(f"{first} → {POST_IT}\n{second} → {FIX_IT}")
                self.answer()
                self.write(("C1", [refused(DECLINED, id="R1"), fixed(id="R2")]))
                self.assertEqual((self.posted(), self.drafts()), ([], []))

    def test_a_refusal_that_gets_no_reply_by_the_setting_is_not_posted_beside_a_fix(self):
        self.write_config(human(fixed="post", wont_fix="none"))
        self.write(("C1", [asks(), fixed()]))
        self.ask()
        self.assertIn("設定により、投稿しません。", self.events_on_item[-1]["data"]["text"])
        self.owner_says("直さない")
        self.answer()
        self.assertEqual(self.posted(), [])

    def test_words_after_a_pick_may_take_it_back(self):
        stop = "待って、やっぱり投稿しないで"
        for linked in (True, False):
            with self.subTest(linked=linked):
                self.setUp()
                self.write(("C1", [asks()]), ("C2", [asks()]))
                self.ask()
                first, second = [q["prompt"] for q in self.events_on_item[-1]["data"]["ask"]["questions"]]
                self.owner_says(f"{first} → {POST_IT}\n{second} → {POST_IT}")
                self.happened("owner", text=stop, **({"answers": "e1"} if linked else {}))
                out = self.answer()
                self.assertEqual([(u["finding"], u["words"]) for u in out["unclear"]], [("R1", stop), ("R2", stop)])
                self.answer("--read", "R1=keep_draft", "--read", "R2=keep_draft")
                self.assertEqual((len(self.drafts()), self.posted()), (2, []))

    def test_words_after_an_approval_that_could_not_be_posted_hold_it_back(self):
        for words in ("どうなった？", KEEP_IT):
            with self.subTest(words=words):
                self.setUp()
                self.write(("C1", [asks()]))
                self.ask()
                self.on_github(trouble=[{"op": "reply", "how": "fail", "times": 1}])
                self.owner_says(POST_IT)
                self.answer(code=1)
                self.owner_says(words)
                out = self.answer(code=1)
                self.assertEqual((out["unclear"][0]["words"], self.posted()), (words, []))
                self.assertIn("after they approved", out["replies"][0]["why"])
                if words == KEEP_IT:
                    self.answer("--read", "R1=keep_draft")
                    self.settle()
                    self.assertEqual((len(self.drafts()), self.posted()), (1, []))
                else:
                    self.settle()
                    self.assertEqual(len(self.posted()), 1, "the agent saw that the words do not take it back")

    def test_a_pick_for_another_question_takes_nothing_back(self):
        self.write(("C1", [asks()]))
        self.ask()
        self.owner_says(POST_IT)
        self.happened("bot", text="?", ask={"context": "", "questions": [{"prompt": "続けますか？", "options": [{"label": "はい"}]}]})
        self.owner_says("はい")
        self.answer()
        self.assertEqual(len(self.posted()), 1)

    def test_words_that_answer_several_questions_reach_the_agent(self):
        self.write(("C1", [asks()]), ("C2", [asks()]))
        self.ask()
        self.owner_says("両方とも直して")
        self.assertEqual([u["finding"] for u in self.answer()["unclear"]], ["R1", "R2"])

    def test_what_the_agent_reads_never_posts_whatever_the_setting_is(self):
        self.write_config(human(fixed="draft", wont_fix="post"))
        self.write(("C1", [asks()]), ("C2", [fixed()]))
        self.ask_and_answer("うーん、そのままでいいかも", "--read", "R1=decline")
        self.assertEqual((self.posted(), self.pr("list")[0]["questions"]), ([], ["R1"]))
        self.answer("--read", "R2=decline", code=2)
        self.assertEqual(self.posted(), [])

    def test_the_setting_of_today_counts(self):
        self.write(("C1", [asks()]))
        self.on_github(trouble=[{"op": "reply", "how": "fail", "times": 1}])
        self.write(("C2", [fixed()]), code=1)
        self.write_config(human(fixed="draft", wont_fix="draft"))
        self.settle()
        self.assertEqual((len(self.drafts()), self.posted()), (2, []))

    def test_a_worker_is_not_started_again_unless_asked(self):
        self.write(("C1", [asks()]), ("C2", [asks()]))
        self.ask()
        first, second = [q["prompt"] for q in self.events_on_item[-1]["data"]["ask"]["questions"]]
        self.owner_says(f"{first} → {FIX_IT}")
        self.assertTrue(self.answer()["worker_spec"])
        self.assertIsNone(self.answer()["worker_spec"])
        self.assertTrue(self.answer("--restart")["worker_spec"])

    def test_an_answer_starts_one_worker_only(self):
        self.write(("C1", [asks()]), ("C2", [asks()]))
        self.ask()
        first, second = [q["prompt"] for q in self.events_on_item[-1]["data"]["ask"]["questions"]]
        self.owner_says(f"{first} → {FIX_IT}")
        self.assertTrue(self.answer()["worker_spec"])
        self.ask()
        self.owner_says(FIX_IT)
        self.answer()
        with open(self.spec, encoding="utf-8") as f:
            spec = f.read()
        self.assertIn("pull/1#C2", spec)
        self.assertNotIn("pull/1#C1", spec, "the first worker is on that one")

    def test_the_most_cautious_finding_decides_before_the_owner_answered(self):
        self.write_config(dict(base_config(), replies={
            "machine": {"fixed": "post", "wont_fix": "post", "needs_owner": "draft", "agree": "none"},
            "human": {"fixed": "post", "agree": "react"}}))
        thanks = {"kind": "agree"}
        for author, findings, result in (
                ("bot", [fixed(), fixed()], "post"), ("bot", [fixed(), asks(), fixed()], "draft"),
                ("bot", [thanks, refused()], "post"), ("bot", [thanks], "none"),
                ("bob", [thanks, fixed()], "post"), ("bob", [fixed(), refused()], "draft"), ("bob", [thanks], "react")):
            with self.subTest(author=author, findings=[f["kind"] for f in findings]):
                gh = self.github()
                gh.update(pending=None, comments=[dict(c, bot=author == "bot") for c in gh["comments"]
                                                  if c["author"] != "alice"])
                self.save_reviews(gh)
                if os.path.exists(os.path.join(self.state, "replies.json")):
                    os.remove(os.path.join(self.state, "replies.json"))
                self.assertEqual(self.write(("C1", findings))[0]["result"], result)

    def test_without_a_config_every_reply_is_drafted_as_before(self):
        self.write_config(base_config())
        for cid, finding in (("C1", fixed()), ("C2", refused())):
            self.assertEqual(self.write((cid, [finding]))[0]["result"], "draft")
        self.assertEqual((len(self.drafts()), self.posted()), (2, []))
        [reply] = self.write(("C3", [fixed()]))
        self.assertEqual((reply["result"], self.posted()), ("text", []), "GitHub has no drafts of conversation comments")


class PendingReview(ReplyHome):
    def owner_writes(self, body="A note of my own", thread="T2"):
        gh = self.github()
        gh["pending"] = gh["pending"] or {"id": "OWNERS", "body": ""}
        gh["comments"].append({"id": "MINE", "db": 700, "type": "PullRequestReviewComment", "thread": thread,
                               "author": "alice", "body": body, "state": "PENDING", "at": "2026-12-20T00:00:00Z"})
        self.save_reviews(gh)

    def test_a_draft_of_the_owner_is_never_touched(self):
        self.write(("C1", [asks()]))
        self.owner_writes()
        out = self.ask_and_answer(POST_IT, code=1)
        self.assertIn("comments they wrote or edited", out["replies"][0]["why"])
        self.assertEqual(self.posted(), [])
        self.assertEqual(sorted(self.drafts()), sorted(["A note of my own", f"{DECLINED}\n\n{mark('C1')}"]))
        self.assertNotIn("deletePullRequestReviewComment", self.github()["writes"])

        gh = self.github()  # the owner deletes it on GitHub, and the next try goes through
        gh["comments"] = [c for c in gh["comments"] if c["id"] != "MINE"]
        self.save_reviews(gh)
        self.settle()
        self.assertEqual((self.posted(), self.drafts()), ([f"{DECLINED}\n\n{mark('C1')}"], []))

    def test_the_text_of_the_owners_review_keeps_the_replies_drafts(self):
        self.write(("C1", [asks()]))
        self.on_github(pending=dict(self.github()["pending"], body="My summary"))
        self.ask_and_answer(POST_IT, code=1)
        self.assertEqual((len(self.drafts()), self.posted(), self.github()["pending"]["body"]), (1, [], "My summary"))
        self.assertNotIn("deletePullRequestReviewComment", self.github()["writes"], "the review could go with its last draft")

    def test_a_review_too_long_to_read_is_left_alone(self):
        self.write(("C1", [asks()]))
        self.owner_writes()
        self.on_github(page=1)
        self.ask_and_answer(POST_IT, code=1)
        self.assertEqual((len(self.drafts()), self.posted()), (2, []))
        self.assertNotIn("deletePullRequestReviewComment", self.github()["writes"])

    def test_a_draft_the_owner_edited_stays_as_they_wrote_it(self):
        self.write(("C1", [asks()]))
        gh = self.github()
        mine = next(c for c in gh["comments"] if c["state"] == "PENDING")
        mine["body"] = f"I will look at this myself.\n\n{mark('C1')}"
        self.save_reviews(gh)
        out = self.ask_and_answer(POST_IT, code=1)
        self.assertIn("edited", out["replies"][0]["why"])
        self.assertEqual((self.drafts(), self.posted()), ([f"I will look at this myself.\n\n{mark('C1')}"], []))

    def test_a_draft_that_still_waits_keeps_the_others_beside_it(self):
        self.write(("C1", [asks()]), ("C2", [asks()]))
        self.ask()
        first, second = [q["prompt"] for q in self.events_on_item[-1]["data"]["ask"]["questions"]]
        self.owner_says(f"{first} → {POST_IT}")
        out = self.answer(code=1)
        self.assertIn("still has to stay a draft", out["replies"][0]["why"])
        self.assertEqual((len(self.drafts()), self.posted()), (2, []))
        self.ask()
        self.owner_says(POST_IT)
        self.answer()
        self.assertEqual((self.drafts(), len(self.posted())), ([], 2), "the second answer lets both go")

    def test_a_new_reply_joins_the_owners_review_as_a_draft(self):
        self.owner_writes()
        [reply] = self.write(("C1", [fixed()]), code=1)
        self.assertEqual((reply["result"], reply["step"]), ("draft", "unwritten"))
        self.assertEqual((len(self.drafts()), self.posted()), (2, []))

    def test_every_way_github_may_treat_a_pending_review_ends_the_same(self):
        for beside in ("joins", "refused"):
            for empty in ("stays", "goes"):
                with self.subTest(reply_beside_pending=beside, empty_review=empty):
                    self.setUp()
                    self.on_github(reply_beside_pending=beside, empty_review=empty)
                    self.write(("C1", [asks()]))
                    self.ask_and_answer(POST_IT)
                    self.assertEqual((len(self.posted()), self.drafts(), self.github()["pending"]), (1, [], None))

    def test_a_review_the_owner_starts_in_the_middle_is_left_alone(self):
        for op in ("deletePullRequestReviewComment", "reply"):
            for beside in ("joins", "refused"):
                with self.subTest(before=op, reply_beside_pending=beside):
                    self.setUp()
                    self.write(("C1", [asks()]))
                    self.on_github(reply_beside_pending=beside, empty_review="goes",
                                   trouble=[{"op": op, "how": "owner_starts_review", "times": 1}])
                    out = self.ask_and_answer(POST_IT, code=1)
                    self.assertEqual((out["replies"][0]["result"], self.posted()), ("draft", []))
                    self.assertEqual(sorted(self.drafts()),
                                     sorted(["A note of my own", f"{DECLINED}\n\n{mark('C1')}"]))

    def test_a_draft_deleted_on_github_is_not_written_again(self):
        self.write(("C1", [refused()]))
        gh = self.github()
        gh.update(pending=None, comments=[c for c in gh["comments"] if c["state"] != "PENDING"])
        self.save_reviews(gh)
        [reply] = self.settle()
        self.assertIn("deleted on GitHub", reply["why"])
        self.settle()
        self.assertEqual((self.drafts(), self.posted()), ([], []))

    def test_an_answer_counts_after_the_draft_was_deleted_on_github(self):
        for pick, posted, spec in ((POST_IT, 1, False), (FIX_IT, 0, True)):
            with self.subTest(pick=pick):
                self.setUp()
                self.write(("C1", [asks()]))
                self.ask()
                gh = self.github()
                self.save_reviews(dict(gh, pending=None, comments=[c for c in gh["comments"] if c["state"] != "PENDING"]))
                self.settle()
                self.owner_says(pick)
                self.assertEqual(bool(self.answer()["worker_spec"]), spec)
                self.assertEqual(len(self.posted()), posted)

    def test_a_reply_to_post_survives_the_owner_discarding_their_review(self):
        self.owner_writes()
        self.write(("C1", [fixed()]), code=1)
        gh = self.github()
        self.save_reviews(dict(gh, pending=None, comments=[c for c in gh["comments"] if c["state"] != "PENDING"]))
        self.settle()
        self.assertEqual((len(self.posted()), self.drafts()), (1, []))

    def test_a_post_that_fell_into_a_review_is_not_taken_for_public(self):
        self.write(("C1", [asks()]))
        self.on_github(empty_review="goes", trouble=[{"op": "reply", "how": "owner_starts_review", "times": 1},
                                                     {"op": "read", "how": "fail", "times": 1, "skip": 2}])
        out = self.ask_and_answer(POST_IT, code=1)
        self.assertEqual((self.posted(), out["replies"][0]["result"]), ([], "not_written"))
        [reply] = self.settle(code=1)
        self.assertEqual((reply["result"], len(self.drafts())), ("draft", 2))
        self.on_github(comments=[c for c in self.github()["comments"] if c["body"] != "A note of my own"])
        self.settle()
        self.assertEqual((len(self.posted()), self.drafts()), (1, []))

    def test_a_review_the_owner_sends_in_the_middle_makes_no_second_reply(self):
        for first in ("C1", "C2"):
            with self.subTest(first=first):
                self.setUp()
                self.write((first, [asks()]))
                self.on_github(trouble=[{"op": "deletePullRequestReviewComment", "how": "owner_submits", "times": 1}])
                self.ask_and_answer(POST_IT)
                self.settle()
                self.assertEqual((len(self.posted()), self.drafts()), (1, []))

    def test_what_the_owner_wrote_below_the_mark_makes_no_second_reply(self):
        self.write(("C1", [asks()]))
        gh = self.github()
        for c in gh["comments"]:
            if c["state"] == "PENDING":
                c.update(body=c["body"] + "\nP.S. thanks", state="SUBMITTED")
        self.save_reviews(dict(gh, pending=None))
        self.ask_and_answer(FIX_IT)
        [reply] = self.write(("C1", [fixed(id="R1")]))
        self.assertIn("posted before", reply["why"])
        self.assertEqual((len(self.posted()), self.drafts()), (1, []))

    def test_a_draft_beyond_what_can_be_read_is_neither_lost_nor_written_twice(self):
        self.owner_writes()
        self.write(("C1", [fixed()]), code=1)
        self.on_github(page=1)
        self.assertIn("more comments than can be read", self.settle(code=1)[0]["why"])
        self.assertEqual(len(self.drafts()), 2)

    def test_a_reply_the_owner_sent_themselves_is_done(self):
        self.write(("C1", [refused()]))
        gh = self.github()
        for c in gh["comments"]:
            c["state"] = "SUBMITTED"
        self.save_reviews(dict(gh, pending=None))
        self.settle()
        self.assertEqual(self.pr("list")[0]["result"], "post")
        self.assertEqual(len(self.posted()), 1)


class Retries(ReplyHome):
    def test_a_post_that_fails_after_the_delete_loses_no_text_and_is_posted_once(self):
        for how in ("fail", "lost"):
            for cid in ("C1", "C3"):
                with self.subTest(how=how, comment=cid):
                    self.setUp()
                    self.write((cid, [asks()]))
                    self.on_github(trouble=[{"op": "reply" if cid == "C1" else "comment", "how": how, "times": 1}])
                    found_at_once = how == "lost" and cid == "C1"
                    out = self.ask_and_answer(POST_IT, code=0 if found_at_once else 1)
                    text = f"{DECLINED}\n\n{mark(cid)}"
                    self.assertEqual(out["replies"][0]["text"], text)
                    self.assertEqual(self.posted(), [text] if how == "lost" else [])
                    self.settle()
                    self.settle()
                    self.assertEqual((self.posted(), self.drafts()), ([text], []))
                    self.assertEqual(self.pr("list")[0]["step"], "settled")

    def test_a_draft_whose_answer_was_lost_is_still_known_as_ours(self):
        for op in ("addPullRequestReviewThreadReply", "updatePullRequestReviewComment"):
            with self.subTest(op=op):
                self.setUp()
                first = ("C1", [asks()])
                if op.startswith("update"):
                    self.write(first)
                    first = ("C1", [asks("まだ確認中です。", id="R1")])
                self.on_github(trouble=[{"op": op, "how": "lost", "times": 1}])
                self.write(first, code=1 if op.startswith("add") else 0)
                self.ask_and_answer(POST_IT)
                self.assertEqual((self.posted(), self.drafts()), ([f"{DECLINED}\n\n{mark('C1')}"], []))

    def test_a_new_text_for_a_posted_reply_is_said_not_to_be_on_github(self):
        self.write(("C1", [fixed()]))
        [reply] = self.write(("C1", [fixed("別の文面です。", id="R1")]))
        self.assertIn("the new text is not on GitHub", reply["why"])
        self.assertEqual(self.posted(), [f"直しました（abc1234）。\n\n{mark('C1')}"])

    def test_writing_again_posts_nothing_twice(self):
        for _ in range(2):
            [reply] = self.write(("C1", [fixed()]))
            self.assertEqual(reply["result"], "post")
        self.assertEqual(len(self.posted()), 1)

    def test_a_run_killed_anywhere_ends_in_one_reply_each(self):
        kills = 0
        for n in range(1, 40):
            self.setUp()
            self.write(("C1", [asks()]), ("C2", [refused(DECLINED)]))  # one draft gets a new text, and one keeps its own
            self.ask()
            first, second = [q["prompt"] for q in self.events_on_item[-1]["data"]["ask"]["questions"]]
            self.owner_says(f"{first} → {POST_IT}\n{second} → {APPROVE_IT}")
            code = self.run_killed_at(n, "answer", "--item", "7", "--spec-file", os.path.join(self.home, "spec.md"))
            self.answer()
            self.settle()
            self.assertEqual(sorted(self.posted()), [f"{DECLINED}\n\n{mark(c)}" for c in ("C1", "C2")], f"killed at {n}")
            self.assertEqual((self.drafts(), self.github()["pending"]), ([], None), f"killed at {n}")
            if code == 0:
                break
            kills += 1
        self.assertGreater(kills, 5)

    def test_github_that_cannot_be_read_keeps_the_text(self):
        self.on_github(trouble=[{"op": "read", "how": "fail", "times": 1}])
        self.write(("C1", [fixed()]), code=12)
        self.write(("C1", [asks()]))
        self.ask()
        self.owner_says(POST_IT)
        self.on_github(trouble=[{"op": "read", "how": "fail", "times": 1}])
        out = self.answer(code=1)
        self.assertIn("GitHub: gh exited 1", out["replies"][0]["why"])
        self.assertEqual((len(self.drafts()), self.posted()), (1, []))
        self.settle()
        self.assertEqual((len(self.drafts()), len(self.posted())), (0, 1))


class Thread(ReplyHome):
    def test_it_prints_the_thread_and_whether_the_commenter_said_something_new(self):
        self.says("I agree.", author="carol")
        self.says("これは下書きです。", state="PENDING")
        out = self.thread("C1", "--thread", "T1")
        self.assertEqual((out["author"], [(s["author"], s["body"], s["by_commenter"]) for s in out["said"]]),
                         ("bob", [("bob", "Rename this?", True), ("carol", "I agree.", False)]))

        def mark_now():
            return self.thread("C1", "--thread", "T1")["read"]
        self.says("Me too.", author="alice")
        self.edit("C2", body="edited in another thread")
        self.assertEqual(mark_now(), out["read"], "nothing new by bob in this thread")
        seen = [out["read"]]
        said = self.says("Never mind.")
        seen.append(mark_now())
        self.edit(said["id"], body="Never mind it.")
        seen.append(mark_now())
        self.assertEqual(len(set(seen)), 3)
        self.on_github(comments=[c for c in self.github()["comments"] if c["id"] != said["id"]])
        self.assertEqual(mark_now(), out["read"])

    def test_it_reads_every_page_of_a_long_thread(self):
        for n in range(5):
            self.says(f"{n}")
        self.on_github(thread_page=2)
        self.assertEqual([s["body"] for s in self.thread("C1", "--thread", "T1")["said"]], ["Rename this?", *"01234"])

    def test_outside_a_thread_there_is_only_the_comment(self):
        self.says("Something else.", cid="C3")
        out = self.thread("C3")
        self.assertEqual([(s["body"], s["url"]) for s in out["said"]], [("Rename this?", out["url"])])

    def test_it_refuses_what_is_no_comment_of_the_pr(self):
        self.assertIn("C9 is no comment on", self.thread("C9", "--thread", "T9", code=2).stderr)
        self.assertIn("its thread is", self.thread("C1", code=2).stderr)
        self.write(("C1", [fixed()]))
        self.assertEqual(self.thread("C1")["author"], "bob", "an earlier write named the thread")


class Input(ReplyHome):
    def refuse(self, entry, message):
        r = self.write(entry, code=2)
        self.assertIn(message, r.stderr)
        self.assertEqual(self.github()["writes"], [])

    def test_it_refuses_what_it_cannot_write_or_ask(self):
        self.refuse(("C9", [fixed()]), "C9 is no comment on")
        self.refuse(("C1", [{"kind": "fixed"}]), "text")
        self.refuse(("C1", [{"kind": "done", "text": "x"}]), "is not one of")
        self.refuse(("C1", [fixed("two\nlines")]), "must be one line")
        self.refuse(("C1", [asks(question="変える")]), "must end with ?")
        self.refuse(("C1", [asks(changes=["a | b"])]), "hold no |")
        self.refuse(("C1", [asks(changes=[POST_IT])]), "each must differ")
        self.refuse(("C1", [fixed(f"直した {mark('C2')}")]), "hidden mark")
        self.refuse(("C1", [fixed(question="x?")]), "belong to needs_owner")

    def test_a_finding_the_owner_was_asked_about_cannot_go_missing(self):
        self.write(("C1", [asks()]))
        r = self.write(("C1", [fixed()]), code=2)
        self.assertIn("name the finding(s) R1 by id", r.stderr)

    def test_the_policy_of_a_team_counts(self):
        self.write_config(dict(base_config(), replies={"overrides": {"example-org/core": {"fixed": "post"}}}))
        self.write_fixture(dict(self.fx, teams={"example-org/core": ["bob"]}))
        self.assertEqual(self.write(("C1", [fixed()]))[0]["result"], "post")


class Leftovers(ReplyHome):
    def close(self, state="MERGED"):
        self.on_github(pr={"state": state})
        self.set_prs(pr_node(2), states={KEY: state})

    def left(self):
        """Runs the precheck, routes its events, and returns the replies_left ones the owner is told about."""
        r = self.precheck()
        if r.returncode == 1:
            return []
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return [x["event"] for x in self.route_all() if x["to"] == "owner" and x["event"]["kind"] == "replies_left"]

    def age(self, minutes):
        self.edit_state("replies.json", lambda d: [r.update(changed_at=base.minutes_ago(minutes))
                                                   for r in d["prs"][KEY]["comments"].values()])

    def fixed_but_blocked(self):
        """C1 is fixed and stays a draft beside a note of the owner, as in the PR this was written for."""
        self.write(("C1", [asks()]))
        gh = self.github()
        gh["comments"].append({"id": "MINE", "db": 700, "type": "PullRequestReviewComment", "thread": "T2",
                               "author": "alice", "body": "note", "state": "PENDING", "at": "2026-12-20T00:00:00Z"})
        self.save_reviews(gh)
        self.ask_and_answer(FIX_IT)
        self.write(("C1", [fixed(id="R1")]), code=1)

    def test_a_draft_left_on_a_merged_pr_reaches_the_owner_once(self):
        self.fixed_but_blocked()
        self.assertEqual(self.left(), [], "the worker's report told the owner already")
        for state in ("MERGED", "CLOSED"):
            with self.subTest(state=state):
                self.setUp()
                self.fixed_but_blocked()
                self.close(state)
                before = len(self.calls())
                [ev] = self.left()
                self.assertEqual(len(self.calls()) - before, 2, "the search, and the call that a closed PR costs anyway")
                self.assertEqual((ev["detail"]["state"], ev["pr"]["key"]), (state, KEY))
                [reply] = ev["detail"]["replies"]
                self.assertEqual((reply["comment"], reply["step"], reply["to_post"]), ("C1", "unwritten", True))
                before = len(self.calls())
                self.assertEqual([self.precheck().returncode for _ in range(2)], [1, 1], "it wakes no agent again")
                self.assertEqual(len(self.calls()) - before, 2, "one search each, as without replies")

    def test_a_reply_to_post_that_went_with_the_owners_review_is_told(self):
        for closed in (False, True):
            with self.subTest(closed=closed):
                self.setUp()
                self.fixed_but_blocked()
                gh = self.github()
                self.save_reviews(dict(gh, pending=None, comments=[c for c in gh["comments"] if c["state"] != "PENDING"]))
                if closed:
                    self.close()
                else:
                    self.age(HOURS_7)
                    self.set_prs(pr_node(1), pr_node(2), states={KEY: "OPEN"})
                self.assertEqual(len(self.left()), 1)

    def test_an_event_no_agent_routed_comes_again(self):
        self.fixed_but_blocked()
        self.close()
        self.assertEqual(self.precheck().returncode, 0)
        os.remove(os.path.join(self.state, "pending.json"))
        self.assertEqual(len(self.left()), 1)
        self.assertEqual(self.left(), [])

    def test_nothing_is_posted_on_a_merged_pr_without_the_owners_word(self):
        self.fixed_but_blocked()
        gh = self.github()
        gh["comments"] = [c for c in gh["comments"] if c["id"] != "MINE"]
        self.save_reviews(gh)
        self.close()
        before = self.github()["writes"]
        [reply] = self.settle(code=1)
        self.assertIn("the PR is merged", reply["why"])
        self.assertEqual((self.github()["writes"], self.posted()), (before, []))
        self.settle("--owner-approved")
        self.assertEqual((len(self.posted()), self.drafts()), (1, []))

    def test_a_question_still_open_when_the_pr_is_merged_is_left_too(self):
        self.write(("C1", [asks()]))
        self.close()
        [ev] = self.left()
        self.assertEqual((ev["detail"]["replies"][0]["step"], ev["detail"]["replies"][0]["to_post"]), ("waiting", False))

    def test_a_reply_that_is_on_github_is_not_left(self):
        self.write(("C2", [fixed()]))
        self.write(("C1", [refused()]))
        gh = self.github()  # the owner sent the draft by hand, and replies.json does not know it
        for c in gh["comments"]:
            c["state"] = "SUBMITTED"
        self.save_reviews(dict(gh, pending=None))
        self.close()
        self.assertEqual(self.left(), [])

    def test_an_answer_no_worker_took_up_is_found_on_an_open_pr(self):
        self.write(("C1", [asks()]))
        self.ask_and_answer(FIX_IT)
        before = len(self.calls())
        self.assertEqual(self.left(), [], "a worker may still be at it")
        self.assertEqual(len(self.calls()) - before, 1)
        self.age(HOURS_7)
        self.set_prs(pr_node(1), pr_node(2), states={KEY: "OPEN"})
        before = len(self.calls())
        [ev] = self.left()
        self.assertEqual(len(self.calls()) - before, 2, "one lookup, once")
        self.assertEqual((ev["detail"]["state"], ev["detail"]["replies"][0]["step"]), ("OPEN", "answered"))
        before = len(self.calls())
        self.assertEqual(self.left(), [])
        self.assertEqual(len(self.calls()) - before, 1)
        self.close()
        self.assertEqual(len(self.left()), 1, "once more when the PR is merged with it")
        self.assertEqual(self.left(), [])

    def test_a_draft_the_owner_sends_by_the_setting_is_not_left_while_the_pr_is_open(self):
        self.write_config(base_config())
        self.write(("C1", [fixed()]), ("C2", [asks()]))
        self.age(HOURS_7)
        before = len(self.calls())
        self.assertEqual(self.left(), [])
        self.assertEqual(len(self.calls()) - before, 1)

    def test_an_excluded_pr_wakes_nobody_and_a_held_one_waits(self):
        self.write(("C1", [asks()]))
        self.ask_and_answer(FIX_IT)
        self.age(HOURS_7)
        self.set_prs(pr_node(1), pr_node(2), states={KEY: "OPEN"})
        self.run_script("state.py", "hold", REPO, "1", "--for", "1h")
        self.assertEqual(self.left(), [])
        self.run_script("state.py", "release", REPO, "1")
        self.assertEqual(len(self.left()), 1)

    def test_a_github_that_cannot_be_read_tells_nobody_and_forgets_nothing(self):
        self.fixed_but_blocked()
        self.close()
        ok = self.fx
        self.write_fixture(dict(ok, fail={"exit": 1, "stderr": "HTTP 502"}))
        self.assertEqual(self.precheck().returncode, 12)
        self.assertIsNone(self.state_file("reply-notices.json"))
        self.write_fixture(ok)
        self.assertEqual(len(self.left()), 1)

    def test_a_pr_that_cannot_be_read_is_told_as_such(self):
        self.fixed_but_blocked()
        self.set_prs(pr_node(2), states={})
        [ev] = self.left()
        self.assertEqual(ev["detail"]["state"], "UNREADABLE")
        self.assertEqual(self.left(), [])


if __name__ == "__main__":
    import unittest
    unittest.main()
