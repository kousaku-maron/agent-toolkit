"""Behavior of the reply kind wont_fix_allowed: when a refusal is posted without asking the owner, because the person who
raised the finding wrote that it need not be fixed in this PR."""
import json
import os
import unittest

from die_before import KILLED
from test_crazy_diamond import REPO, base_config
from test_replies import APPROVE_IT, FIX_IT, HOLD_BACK, POST_IT, ReplyHome, asks, fixed, human, mark, refused

ALLOWED = "wont_fix_allowed"
TASTE = "この書き方は好みが分かれそうです。\n好みなので、このままでも OK です"
TASTE_QUOTE = "好みなので、このままでも OK です"
SPLIT = "このファイルは大きいので、分けたいです。\nこのPRでなく後続の別PRで大丈夫です"
SPLIT_QUOTE = "このPRでなく後続の別PRで大丈夫です"
LINE = "今の書き方のままにします。ほかの呼び出しと同じ形です。"
URL = "https://example.com/pull/1#C1"
NAMED = {"description": f"分割する。{URL}\nここまで"}


class PermissionHome(ReplyHome):
    def setUp(self):
        super().setUp()
        self.write_config(human(fixed="post", wont_fix="draft", wont_fix_allowed="post"))
        self.edit("C1", body=TASTE)

    def finding(self, quote=TASTE_QUOTE, cid="C1", without=(), text=LINE, **more):
        """A finding with everything a worker gives, as of now."""
        thread = () if cid == "C3" else ("--thread", f"T{cid[1:]}")
        given = {"sorted": "wait", "why_not_act": "動きは同じで、好みの違いだから", "quote": quote,
                 "read": self.thread(cid, *thread)["read"], "follow_up": None}
        ids = {k: more.pop(k) for k in ("id",) if k in more}
        return {"kind": ALLOWED, "text": text, **ids,
                "allowed": {k: v for k, v in {**given, **more}.items() if k not in without}}

    def assertPosted(self, reply, text=LINE, cid="C1"):
        self.assertEqual((reply["result"], reply["step"], reply["why"]), ("post", "settled", None))
        self.assertEqual((self.posted()[-1], self.drafts()), (f"{text}\n\n{mark(cid)}", []))

    def assertRefused(self, reply, why):
        """It is a draft, its `why` says so, and the owner is asked."""
        self.assertEqual((reply["result"], reply["step"], reply["questions"]),
                         ("draft", "waiting", [reply["findings"][0]["id"]]), reply)
        self.assertIn("not posted, because", reply["why"])
        self.assertIn(why, reply["why"])
        self.assertEqual((self.posted(), len(self.drafts())), ([], 1))

    def tries(self, *cases):
        """cases are (what is on GitHub, changes of the finding, why it is refused or None)."""
        for prepare, changes, why in cases:
            with self.subTest(changes=changes, why=why):
                self.setUp()
                prepare()
                [reply] = self.write(("C1", [self.finding(**changes)]))
                if why:
                    self.assertRefused(reply, why)
                else:
                    self.assertPosted(reply)

    def body(self, text):
        return lambda: self.edit("C1", body=text)


class Checks(PermissionHome):
    def test_a_permission_that_holds_is_posted_without_the_owner(self):
        [reply] = self.write(("C1", [self.finding()]))
        self.assertPosted(reply)
        self.pr("ask", "--comment-file", os.path.join(self.home, "x.md"), code=1)
        proof = reply["findings"][0]["proof"]
        self.assertEqual((proof["refused"], proof["quote_url"]), (None, URL))

    def test_the_reason_a_worker_did_not_act_must_be_there(self):
        nothing = self.body(TASTE)
        self.tries((nothing, {"without": ("why_not_act",)}, "why_not_act"), (nothing, {"without": ("sorted",)}, "sorted"))

    def test_an_act_finding_is_refused_whatever_the_permission_says(self):
        r = self.write(("C1", [self.finding(sorted="act")]), code=2)
        self.assertIn("fix an act finding and report it as fixed; the permission changes nothing", r.stderr)
        self.assertEqual((self.github()["writes"], self.pr("list")), ([], []))

    def test_without_allowed_it_is_a_draft_and_not_an_error(self):
        [reply] = self.write(("C1", [{"kind": ALLOWED, "text": LINE}]))
        self.assertRefused(reply, "`allowed`")

    def test_the_quote_is_whole_sentences_of_the_person_who_raised_it(self):
        speed, whole = "性能に問題がなければ、このままで", "quote the whole sentence: "
        denied = "「直さなくていいです。」とは言っていません"
        self.tries(
            (lambda: self.says("このままで大丈夫です。"), {"quote": "このままで大丈夫です"}, None),
            (self.body("- 好みです。\n- 直さなくて いいです。\n以上"), {"quote": "直さなくていいです。\n以上"}, None),
            (self.body("好みなので、\nこのままで OK です。ありがとう"), {"quote": "好みなので、このままで OK です。"}, None),
            (self.body("It is v1.2 style. No need to fix it here."), {"quote": "No need to fix it here."}, None),
            (self.body(TASTE), {"quote": "直さなくていいです"}, "not in what they wrote"),
            (self.body(TASTE), {"without": ("quote",)}, "`quote`"),
            (self.body(speed), {"quote": "このままで"}, whole + speed),
            (self.body("性能に問題がなければ、\nこのままで"), {"quote": "このままで"}, whole + "性能に問題がなければ、 このままで"),
            (self.body("性能に問題がなければ、\n> 遅い\nこのままで"), {"quote": "このままで"}, whole),
            (self.body("このままでいいです、性能に問題がなければ。"), {"quote": "このままでいいです"}, whole),
            (self.body(denied), {"quote": "直さなくていいです。"}, whole + denied),
            (self.body("Leave it as is if v1.2 stays."), {"quote": "Leave it as is if v1."}, whole),
            (self.body("名前を変えませんか？\n> このままでいいです。\nどうですか？"), {"quote": "このままでいいです。"},
             "only in a line that starts with >"),
            (self.body("名前は\n> 変\nこのままでいいです"), {"quote": "名前はこのままでいいです"}, "not in what they wrote"))

    def test_a_condition_after_the_sentence_belongs_to_it(self):
        for body, quote in (("Fine to leave as is... as long as the tests pass.", "Fine to leave as is..."),
                            ("Leave it as is, etc. if the tests pass.", "Leave it as is, etc."),
                            ("Leave it as is.  **unless** the tests fail.", "Leave it as is."),
                            ("Leave it as is… as long as the tests pass.", "Leave it as is…"),
                            ("このままで大丈夫です。（性能に問題がなければ）", "このままで大丈夫です。"),
                            ("このままで大丈夫です。 (性能に問題がなければ)", "このままで大丈夫です。"),
                            ("このままで大丈夫です。\n（性能に問題がなければ）", "このままで大丈夫です。"),
                            ("No need to change this in this PR\nunless the tests fail.", "No need to change this in this PR"),
                            ("No need to change this.\n\nunless the tests fail.", "No need to change this."),
                            ("このままで大丈夫です。　（性能に問題がなければ）", "このままで大丈夫です。"),
                            ("このままで大丈夫です。<br>（性能に問題がなければ）", "このままで大丈夫です。"),
                            ("このままで大丈夫です。\n※性能に問題がなければ", "このままで大丈夫です。"),
                            ("このままで大丈夫です。【性能に問題がなければ】", "このままで大丈夫です。"),
                            ("このままで大丈夫です。 — 性能に問題がなければ", "このままで大丈夫です。"),
                            ("Leave it as is! unless the tests fail.", "Leave it as is!"),
                            ("Leave it as is. - unless the tests fail.", "Leave it as is."),
                            ("**性能に問題がなければ、**\nこのままで大丈夫です", "このままで大丈夫です"),
                            ("性能に問題がなければ、<br>\nこのままで大丈夫です", "このままで大丈夫です"),
                            ("性能に問題がなければ、\\\nこのままで大丈夫です", "このままで大丈夫です"),
                            ("性能に問題がなければ､\nこのままで大丈夫です", "このままで大丈夫です"),
                            ("性能に問題がなければ、\n<br>\nこのままで大丈夫です", "このままで大丈夫です"),
                            ("性能に問題がなければ ~~たぶん~~ このままで大丈夫です", "このままで大丈夫です"),
                            ("性能に問題がなければ<!-- 計測 -->このままで大丈夫です", "このままで大丈夫です")):
            self.tries((self.body(body), {"quote": quote}, "quote the whole sentence: "), *(
                [] if "~~" in body or "<!--" in body else [(self.body(body), {"quote": body}, None)]))
        for body, quote in (("Fine to leave as is... Thanks!", "Fine to leave as is..."),
                            ("このままで大丈夫です。npm の名前も同じです。", "このままで大丈夫です。"),
                            ("このままで大丈夫です。\n---\n性能の話です", "このままで大丈夫です。"),
                            ("性能の話です\nこのままで大丈夫です", "このままで大丈夫です")):
            self.tries((self.body(body), {"quote": quote}, None))

    def test_words_that_are_not_said_do_not_count(self):
        words, hidden = "このままで大丈夫です", "only in a line that starts with >"
        for body in (f"<!-- {words} -->\n直してください", f"<!--\n{words}\n-->\n直してください", f"```\n{words}\n```\n直してください",
                     f"~~~text\r\n{words}\r\n~~~\r\n直してください", f"```\n{words}", f"~~{words}~~\n直してください",
                     f"<del>{words}</del> 直してください", f"<blockquote>\n\n{words}\n\n</blockquote>\n直してください",
                     f"<blockquote><blockquote>前</blockquote>\n{words}</blockquote>\n直してください"):
            self.tries((self.body(body), {"quote": words}, hidden))
        for body in (f"> 直しますか？\n{words}", f"```suggestion\nfoo\n```\n{words}", f"{words} <!-- bot:1 -->",
                     f"~~直してください~~ {words}", f"<blockquote>直しますか？</blockquote>\n\n{words}",
                     f"```\r\nfoo\r\n```\r\n{words}",
                     f"<blockquote><blockquote>前</blockquote>\n後</blockquote>\n{words}"):
            self.tries((self.body(body), {"quote": words}, None))
        self.tries((self.body("名前は\n<!-- 変 -->\nこのままでいいです"), {"quote": "名前はこのままでいいです"}, "not in what they wrote"))

    def test_only_the_person_who_raised_it_can_say_so(self):
        quote = "このままでいいです。"
        someone = "not by the person who raised the finding"
        self.tries(
            (lambda: self.says(quote, author="carol"), {"quote": quote}, "not in what they wrote"),
            (lambda: self.says(quote, bot=True), {"quote": quote}, "not in what they wrote"),
            (lambda: self.says(quote, state="PENDING"), {"quote": quote}, "not in what they wrote"),
            (lambda: self.says(quote, cid="C2"), {"quote": quote}, "not in what they wrote"),
            (self.first_is(author="carol"), {}, someone), (self.first_is(author="bob", bot=True), {}, someone),
            (self.first_is(author="Bob"), {}, None),
            (lambda: self.edit("C1", author=None), {}, "is gone"))

    def first_is(self, **changes):
        def prepare():
            gh = self.github()
            first = dict(gh["comments"][0], id="C0", db=100, body="分けませんか？", **changes)
            self.save_reviews(dict(gh, comments=[first, *gh["comments"]]))
        return prepare

    def test_in_the_conversation_only_the_comment_itself_counts(self):
        self.edit("C3", body=TASTE)
        self.says("直さなくていいです。", cid="C3")
        [reply] = self.write(("C3", [self.finding(cid="C3", quote="直さなくていいです。")]))
        self.assertEqual((reply["result"], reply["step"], self.posted()), ("text", "waiting", []))
        self.assertIn("not in what they wrote", reply["why"])
        [reply] = self.write(("C3", [self.finding(cid="C3", id="R1")]))
        self.assertPosted(reply, cid="C3")

    def test_what_the_person_did_after_the_worker_read_counts(self):
        quote = {"quote": "このままでいいです。"}
        for change, why in ((lambda: self.says("やっぱり直してください。"), "`replies.py thread`"),
                            (lambda: self.edit("C1", body=TASTE + "。でも急ぎます"), "`replies.py thread`"),
                            (lambda: self.says("賛成です。", author="carol"), None)):
            with self.subTest(why=why):
                self.setUp()
                self.says(quote["quote"])
                finding = self.finding(**quote)
                change()
                [reply] = self.write(("C1", [finding]))
                if not why:
                    self.assertPosted(reply)
                    continue
                self.assertRefused(reply, why)
                [reply] = self.write(("C1", [self.finding(id="R1", **quote)]))
                self.assertPosted(reply)
        self.setUp()
        self.assertRefused(self.write(("C1", [self.finding(without=("read",))]))[0], "`replies.py thread`")

    def test_work_for_another_pr_needs_an_open_item_that_names_the_comment(self):
        split = {"quote": SPLIT_QUOTE, "follow_up": 9}

        def with_item(**fields):
            def prepare():
                self.edit("C1", body=SPLIT)
                if fields:
                    self.item(9, **fields)
            return prepare
        self.tries(
            (with_item(**NAMED), split, None),
            (with_item(events=[{"id": "e1", "kind": "commented", "data": {"text": f"次の作業\n{URL}\n以上"}}]), split, None),
            (with_item(**NAMED), {**split, "follow_up": None}, "open Orca item"),
            (with_item(**NAMED), {**split, "without": ("follow_up",)}, "`follow_up`"),
            (with_item(), split, "does not exist in Orca"),
            (with_item(closedAt=1, **NAMED), split, "is closed"),
            (with_item(links=[{"kind": "pr", "ref": f"{REPO}#1"}], **NAMED), split, "the PR's own item"),
            (with_item(description=f"{URL}2"), split, f"does not name {URL}"))

    def test_words_that_send_the_work_elsewhere_need_an_item(self):
        for words in ("後日でいいです。", "あとで直せば大丈夫です。", "別 issue にしましょう。", "後続で大丈夫です", "別でやりましょう",
                      "次で大丈夫です", "将来的に直せばいいです", "issue にしておいてもらえれば OK です", "チケット化だけお願いします",
                      "違う PR でいいです", "別の小さなPRで大丈夫です", "PR を分けて対応で大丈夫です", "次の PR に回しましょう",
                      "ほかの PR でも大丈夫です", "A follow-up is fine.", "Fine to do in a separate PR.", "You can fix it later.",
                      "Feel free to defer this.", "Not needed here, file an issue for it.", "OK in a new PR."):
            self.tries((self.body(words), {"quote": words}, "When they do not send it elsewhere, leave the reply as it is"))

    def test_words_that_only_name_what_is_elsewhere_need_no_item(self):
        for words in ("この PR では直さなくていいです。", "いずれにしても、直さなくて大丈夫です", "改めて見ると、このままで大丈夫です",
                      "他のPRと同じ書き方なので、このままで大丈夫です", "ほかの対応は不要です", "別に直さなくていいです",
                      "PR は分けなくて大丈夫です", "No need to fix this.", "The new version is fine, no need to fix this.",
                      "The other PR has the same style, so leave it."):
            self.tries((self.body(words), {"quote": words}, None))

    def test_the_rest_of_the_comment_can_send_the_work_elsewhere(self):
        words, needs = "このPRでは直さなくていいです。", "open Orca item"
        self.tries((self.body(f"{words}別PRでお願いします。"), {"quote": words}, needs),
                   (self.body(f"別PRでお願いします。\n> なぜ？\n{words}"), {"quote": words}, needs),
                   (self.body(f"> 別PRでお願いします。\n{words}"), {"quote": words}, None))

    def test_an_item_added_later_lets_the_reply_go(self):
        for cid in ("C1", "C3"):
            with self.subTest(comment=cid):
                self.setUp()
                self.edit(cid, body=SPLIT)
                [reply] = self.write((cid, [self.finding(cid=cid, quote=SPLIT_QUOTE, follow_up=9)]))
                self.assertEqual((reply["step"], self.posted()), ("waiting", []))
                self.item(9, description=f"https://example.com/pull/1#{cid}")
                self.settle()
                self.assertPosted(self.pr("list")[0], cid=cid)

    def test_an_orca_that_does_not_answer_posts_nothing(self):
        self.edit("C1", body=SPLIT)
        self.write_json("orca.json", {"fail": {"exit": 1, "stderr": "no runtime"}})
        self.assertRefused(self.write(("C1", [self.finding(quote=SPLIT_QUOTE, follow_up=9)]))[0], "could not be checked in Orca")

    def test_it_refuses_a_shape_it_does_not_know(self):
        for changes, message in (({"sorted": "later"}, "sorted: must be act or wait"), ({"follow_up": "9"}, "whole number"),
                                 ({"quote": ""}, "quote: must be a non-empty"), ({"force": True}, "unknown key(s): force"),
                                 ({"why_not_act": "a\nb"}, "must be one line")):
            self.assertIn(message, self.write(("C1", [self.finding(**changes)]), code=2).stderr)
        for finding in (refused(allowed={}), fixed(allowed={}), asks(allowed={})):
            self.assertIn("allowed belongs to wont_fix_allowed", self.write(("C1", [finding]), code=2).stderr)
        self.assertEqual(self.github()["writes"], [])


class RightBeforeAPost(PermissionHome):
    def note_of_the_owner(self):
        gh = self.github()
        gh["pending"] = {"id": "OWNERS", "body": ""}
        gh["comments"].append({"id": "MINE", "db": 700, "type": "PullRequestReviewComment", "thread": "T2", "author": "alice",
                               "body": "note", "state": "PENDING", "at": "2026-12-20T00:00:00Z"})
        self.save_reviews(gh)

    def sent(self):
        self.on_github(comments=[c for c in self.github()["comments"] if c["id"] != "MINE"])

    def test_a_change_while_the_reply_was_blocked_keeps_it_back(self):
        for changed in (False, True):
            with self.subTest(changed=changed):
                self.setUp()
                self.note_of_the_owner()
                [reply] = self.write(("C1", [self.finding()]), code=1)
                self.assertEqual((reply["result"], reply["questions"]), ("draft", []))
                self.assertIn("the owner's pending review", reply["why"])
                if changed:
                    self.says("やっぱり直してください。")
                self.sent()
                replies = self.settle()
                if changed:
                    self.assertRefused(replies[0], "`replies.py thread`")
                else:
                    self.assertPosted(self.pr("list")[0])

    def test_a_change_while_a_draft_is_taken_back_keeps_it_back(self):
        self.note_of_the_owner()
        self.write(("C1", [self.finding()]), code=1)
        self.sent()
        self.on_github(trouble=[{"op": "read_places", "how": "bob_writes", "times": 1, "skip": 1}])
        self.assertRefused(self.settle()[0], "`replies.py thread`")

    def test_github_that_cannot_be_read_posts_nothing_and_asks_nobody(self):
        for cid in ("C1", "C3"):
            with self.subTest(comment=cid):
                self.setUp()
                self.edit(cid, body=TASTE)
                finding = self.finding(cid=cid)
                self.on_github(trouble=[{"op": "read_places", "how": "fail", "times": 1}])
                [reply] = self.write((cid, [finding]), code=1)
                self.assertEqual((reply["result"], reply["step"], reply["questions"]), ("not_written", "unwritten", []))
                self.assertIn("GitHub:", reply["why"])
                self.assertEqual((self.posted(), self.drafts()), ([], []))
                self.settle()
                self.assertPosted(self.pr("list")[0], cid=cid)

    def test_a_comment_that_is_gone_keeps_only_its_own_reply_back(self):
        self.edit("C3", body=TASTE)
        self.edit("C2", body=TASTE)
        mine = self.finding(cid="C3")
        self.note_of_the_owner()
        self.write(("C2", [self.finding(cid="C2")]), code=1)
        self.sent()
        self.on_github(trouble=[{"op": "comment", "how": "fail", "times": 1}])
        self.write(("C3", [mine]), code=1)
        self.on_github(comments=[c for c in self.github()["comments"] if c["id"] != "C3"])
        self.settle()
        self.assertEqual(self.posted(), [f"{LINE}\n\n{mark('C2')}"])
        self.assertIn("is gone", next(r["why"] for r in self.pr("list") if r["comment"] == "C3"))

    def test_a_merged_pr_gets_the_checks_too(self):
        self.note_of_the_owner()
        self.write(("C1", [self.finding()]), code=1)
        self.sent()
        self.on_github(pr={"state": "MERGED"})
        self.says("やっぱり直してください。")
        self.settle("--owner-approved")
        self.assertEqual(self.posted(), [])

    def test_a_run_killed_anywhere_posts_once_and_keeps_its_proof(self):
        for n in range(1, 20):
            self.setUp()
            self.edit("C3", body=TASTE)
            path = self.write_json("in.json", {"replies": [
                {"comment": cid, "findings": [self.finding(cid=cid)], **({"thread": "T1"} if cid == "C1" else {})}
                for cid in ("C1", "C3")]})
            code = self.run_killed_at(n, "write", "--input-file", path)
            if n == 1:
                self.assertEqual(code, KILLED)
                continue  # nothing was saved, so the worker's next try writes it
            for cid in ("C1", "C3"):
                if any(mark(cid) in body for body in self.posted()):
                    self.says("ありがとう。", cid=cid)  # after the reply, so it takes nothing back
            self.settle()
            self.assertEqual(sorted(self.posted()), [f"{LINE}\n\n{mark(c)}" for c in ("C1", "C3")], f"killed at {n}")
            self.assertEqual([r["findings"][0]["proof"]["refused"] for r in self.pr("list")], [None, None], f"killed at {n}")
            if code == 0:
                break
        self.assertGreater(n, 5)

    def test_a_worker_that_writes_again_after_a_killed_run_posts_no_second_reply(self):
        for n in range(1, 20):
            self.setUp()
            self.edit("C3", body=TASTE)
            path = self.write_json("in.json", {"replies": [{"comment": "C3", "findings": [self.finding(cid="C3")]}]})
            code = self.run_killed_at(n, "write", "--input-file", path)
            self.write(("C3", [self.finding(cid="C3")]))
            self.assertEqual(self.posted(), [f"{LINE}\n\n{mark('C3')}"], f"killed at {n}")
            if code == 0:
                break
        self.assertGreater(n, 3)

    def test_a_draft_whose_permission_could_not_be_checked_is_not_settled(self):
        self.note_of_the_owner()
        self.write(("C1", [self.finding()]), code=1)
        again = self.finding()
        self.on_github(trouble=[{"op": "read_places", "how": "fail", "times": 1}])
        [reply] = self.write(("C1", [again]), code=1)
        self.assertEqual((reply["result"], reply["step"], reply["questions"]), ("draft", "unwritten", []))

    def test_what_was_found_about_an_earlier_permission_is_not_asked_about(self):
        self.write(("C1", [self.finding(without=("read",))]))
        again = self.finding(id="R1")
        self.on_github(trouble=[{"op": "read_places", "how": "fail", "times": 1}])
        [reply] = self.write(("C1", [again]), code=1)
        self.assertEqual((reply["result"], reply["step"], reply["questions"]), ("draft", "unwritten", []))
        self.settle()
        self.assertPosted(self.pr("list")[0])


class Settings(PermissionHome):
    def test_draft_asks_the_owner_first(self):
        self.write_config(human(fixed="post", wont_fix="post", wont_fix_allowed="draft"))
        [reply] = self.write(("C1", [self.finding()]))
        self.assertEqual((reply["result"], reply["questions"], reply["why"]), ("draft", ["R1"], None))
        self.ask_and_answer(APPROVE_IT)
        self.assertEqual((len(self.posted()), self.drafts()), (1, []))
        self.assertEqual(self.pr("list")[0]["findings"][0]["kind"], ALLOWED)

    def test_unset_it_does_what_wont_fix_does(self):
        for value in ("post", "draft", "react", "none"):
            for replies in ({"human": {"wont_fix": value}}, {"overrides": {"bob": {"wont_fix": value}}}):
                results = []
                for finding in (lambda: refused(LINE), self.finding):
                    self.setUp()
                    self.write_config(dict(base_config(), replies=replies))
                    [reply] = self.write(("C1", [finding()]))
                    results.append((reply["result"], reply["step"], reply["goal"], reply["questions"], self.posted(),
                                    self.drafts(), self.github()["writes"]))
                with self.subTest(replies=replies):
                    self.assertEqual(*results)

    def test_the_setting_of_today_counts(self):
        self.write_config(human(wont_fix="draft"))
        self.write(("C1", [self.finding()]))
        self.assertEqual(self.posted(), [])
        self.write_config(human(wont_fix="draft", wont_fix_allowed="post"))
        self.settle()
        self.assertPosted(self.pr("list")[0])

    def test_beside_a_refusal_that_is_never_posted_the_owner_is_not_asked_to_post(self):
        for value in ("none", "react"):
            with self.subTest(wont_fix=value):
                self.setUp()
                self.write_config(human(fixed="post", wont_fix=value, wont_fix_allowed="post"))
                [reply] = self.write(("C1", [refused(), self.finding(quote="書いていない文です")]))
                self.assertEqual((reply["result"], reply["step"], reply["questions"]), (value, "settled", []))
                self.pr("ask", "--comment-file", os.path.join(self.home, "x.md"), code=1)
                self.write(("C2", [refused(), asks()]))
                [(_, options)] = self.ask()
                self.assertEqual(options, [FIX_IT, "直さない"])

    def test_beside_other_findings_every_one_must_be_allowed_to_go(self):
        def kinds(**values):
            return human(**{"fixed": "post", "wont_fix": "draft", ALLOWED: "post", **values})
        good, bad = self.finding, lambda: self.finding(quote="書いていない文です")
        for config, findings, result, asked in (
                (kinds(), [good, fixed], "post", []), (kinds(), [good, good], "post", []),
                (kinds(), [good, bad], "draft", ["R2"]), (kinds(), [good, asks], "draft", ["R2"]),
                (kinds(), [good, refused], "draft", ["R2"]), (kinds(wont_fix="post"), [good, refused], "post", []),
                (kinds(wont_fix="post"), [bad, refused], "draft", ["R1"]),
                (kinds(wont_fix="post", wont_fix_allowed="draft"), [good, refused], "draft", ["R1"]),
                (kinds(needs_owner="post"), [bad, asks], "draft", ["R1", "R2"])):
            with self.subTest(result=result, asked=asked):
                self.setUp()
                self.write_config(config)
                [reply] = self.write(("C1", [f() for f in findings]))
                self.assertEqual((reply["result"], reply["questions"]), (result, asked))
                self.assertEqual((len(self.posted()), len(self.drafts())), (int(result == "post"), int(result != "post")))


class OwnersWord(PermissionHome):
    def test_a_refused_one_is_posted_when_the_owner_picks_that(self):
        [reply] = self.write(("C1", [self.finding(without=("read",))]))
        self.assertRefused(reply, "`replies.py thread`")
        self.ask_and_answer(APPROVE_IT)
        self.assertEqual((self.posted(), self.drafts()), ([f"{LINE}\n\n{mark('C1')}"], []))

    def test_after_the_owner_decided_it_never_goes_by_itself(self):
        for pick, step in ((HOLD_BACK, "settled"), ("やっぱり直す", "answered")):
            with self.subTest(pick=pick):
                self.setUp()
                self.write(("C1", [self.finding(without=("read",))]))
                self.ask_and_answer(pick)
                [reply] = self.write(("C1", [self.finding(id="R1")]))
                self.assertEqual((reply["result"], reply["step"], self.posted()), ("draft", step, []))
                self.settle()
                self.assertEqual(self.posted(), [])

    def test_a_question_the_owner_answered_with_a_fix_stays_answered(self):
        self.write(("C1", [asks()]))
        self.ask_and_answer(FIX_IT)
        [reply] = self.write(("C1", [self.finding(id="R1")]))
        self.assertEqual((reply["step"], self.posted()), ("answered", []))
        self.write(("C1", [asks(id="R1")]))
        [reply] = self.write(("C1", [self.finding(id="R1")]))
        self.assertEqual((reply["questions"], self.posted()), (["R1"], []), "the owner spoke, also when that answer is used up")

    def test_words_that_match_no_option_stop_it_too(self):
        self.edit("C1", body=SPLIT)
        self.write(("C1", [self.finding(quote=SPLIT_QUOTE, follow_up=9)]))
        self.ask()
        self.owner_says("うーん、直したほうがいいかも")
        self.item(9, **NAMED)
        self.assertEqual(self.answer()["unclear"][0]["finding"], "R1")
        self.settle()
        self.write(("C1", [self.finding(quote=SPLIT_QUOTE, follow_up=9, id="R1")]))
        self.assertEqual((self.posted(), self.pr("list")[0]["questions"]), ([], ["R1"]))
        self.assertIn("name the finding(s) R1 by id", self.write(("C1", [self.finding()]), code=2).stderr)
        self.answer("--read", "R1=fix")
        self.assertEqual(self.pr("list")[0]["step"], "answered")

    def test_once_asked_only_their_answer_posts_it(self):
        """They may have answered on the item, and no command has read that yet."""
        unread = {"without": ("read",)}

        def item():
            self.edit("C1", body=SPLIT)
            self.write(("C1", [self.finding(quote=SPLIT_QUOTE, follow_up=9)]))

        def settles():
            self.item(9, **NAMED)
            self.settle()

        def writes(finding=self.finding, **more):
            return lambda: self.write(("C1", [finding(**more)]))
        for name, before, after, kept in (
                ("the item appears", item, settles, "keep_draft"),
                ("sorted again", writes(**unread), writes(id="R1"), "keep_draft"),
                ("asked as another kind", writes(refused), writes(id="R1"), "keep_draft"),
                ("fixed in between", writes(asks), lambda: (writes(fixed, id="R1")(), writes(id="R1")()), None)):
            with self.subTest(name):
                self.setUp()
                self.write_config(human(fixed="draft", wont_fix="draft", wont_fix_allowed="post"))
                before()
                self.ask()
                self.owner_says(HOLD_BACK)
                after()
                self.assertEqual((self.posted(), len(self.drafts()), self.pr("list")[0]["questions"]), ([], 1, ["R1"]))
                self.assertEqual([d["decision"] for d in self.answer()["decided"]], [kept] if kept else [])
                self.assertEqual(self.posted(), [])

    def test_the_words_they_wrote_about_an_earlier_kind_count(self):
        self.write(("C1", [asks()]))
        self.ask_and_answer("変えたいけど、後で考えます")
        [reply] = self.write(("C1", [self.finding(id="R1")]))
        self.assertEqual((reply["result"], reply["questions"], self.posted()), ("draft", ["R1"], []))

    def test_a_finding_that_was_asked_about_cannot_be_left_behind(self):
        """A finding with a new id may be the same one."""
        later = "2026-12-15T01:00:00Z"
        for name, first, answer, edited in (("an edited comment", lambda: self.finding(without=("read",)), HOLD_BACK, True),
                                            ("asked and edited", lambda: self.finding(without=("read",)), None, True),
                                            ("a refusal", refused, None, False)):
            for between in ((), (refused("ほかの指摘です。"),), (fixed(),)):
                with self.subTest(name, between=between):
                    self.setUp()
                    self.write_config(human(fixed="draft", wont_fix="draft", wont_fix_allowed="post"))
                    self.write(("C1", [first()]))
                    self.ask_and_answer(answer) if answer else self.ask()
                    if edited:
                        self.edit("C1", body=TASTE + "。", at=later)
                    if between:
                        self.write(("C1", list(between)))
                    [reply] = self.write(("C1", [self.finding()]))
                    self.assertEqual((reply["result"], reply["questions"], self.posted()),
                                     ("draft", [reply["findings"][0]["id"]], []))
        self.setUp()
        self.write(("C1", [self.finding(without=("read",))]))
        self.ask()
        self.assertIn("name the finding(s) R1 by id", self.write(("C1", [self.finding()]), code=2).stderr)

    def test_a_draft_they_deleted_is_not_posted(self):
        def item():
            self.item(9, **NAMED)
            self.settle()

        def writes(finding=self.finding, **more):
            return lambda: self.write(("C1", [finding(**more)]))
        split = {"quote": SPLIT_QUOTE, "follow_up": 9}
        for name, first, after, asked in (
                ("the item appears", writes(**split), (item,), []),
                ("the same text", writes(**split), (self.settle, writes(id="R1", **split)), []),
                ("another text", writes(**split), (self.settle, writes(id="R1", text=f"{LINE}。", quote=SPLIT_QUOTE)), ["R1"]),
                ("another text at once", writes(**split), (item, writes(id="R1", text=f"{LINE}。", **split)), ["R1"]),
                ("nobody saw it", writes(**split), (writes(id="R1", text=f"{LINE}。", **split),), ["R1"]),
                ("another kind", writes(refused), (self.settle, writes(**split)), ["R2"]),
                ("another kind, nobody saw it", writes(refused), (writes(**split),), ["R2"])):
            with self.subTest(name):
                self.setUp()
                self.edit("C1", body=SPLIT)
                first()
                self.on_github(comments=[c for c in self.github()["comments"] if c["state"] != "PENDING"], pending=None)
                if name not in ("the item appears", "another text at once"):
                    self.item(9, **NAMED)
                for step in after:
                    step()
                [reply] = self.pr("list")
                self.assertEqual((self.posted(), len(self.drafts()), reply["result"], reply["questions"]),
                                 ([], len(asked), "draft" if asked else "dropped", asked))

    def test_words_they_wrote_unasked_count_once_they_are_read(self):
        self.write(("C1", [self.finding(without=("read",))]))
        self.happened("bot", text="report")
        self.owner_says("直してください")
        self.answer("--read", "R1=fix")
        self.write(("C1", [asks(id="R1")]))
        [reply] = self.write(("C1", [self.finding(id="R1")]))
        self.assertEqual((reply["result"], reply["questions"], self.posted()), ("draft", ["R1"], []))

    def test_a_finding_that_is_left_out_still_counts_when_it_comes_back(self):
        """Its question went to the owner, and the comment changed. Which later finding is the same one is not known."""
        self.write(("C1", [asks(), self.finding(without=("read",))]))
        self.pr("ask", "--comment-file", os.path.join(self.home, "x.md"), "--max", "1")
        self.edit("C1", at="2026-12-15T01:00:00Z")
        self.write(("C1", [self.finding(id="R2", without=("read",))]))
        [reply] = self.write(("C1", [self.finding(id="R2"), self.finding(text="R1 をやめない理由です。")]))
        self.assertEqual((reply["result"], reply["questions"], self.posted()), ("draft", ["R2", "R3"], []))

    def test_a_later_comment_in_the_thread_waits_for_the_owner_too(self):
        words = "やっぱりこのままで大丈夫です。"

        def later(cid="C1"):
            said = self.says(words, cid=cid)
            thread = f"T{cid[1:]}"
            finding = {"kind": ALLOWED, "text": LINE, "allowed": {
                "sorted": "wait", "why_not_act": "好みの違いだから", "quote": words, "follow_up": None,
                "read": self.thread(said["id"], "--thread", thread)["read"]}}
            path = self.write_json("later.json", {"replies": [{"comment": said["id"], "thread": thread, "findings": [finding]}]})
            return self.pr("write", "--input-file", path)["replies"][0]
        for name, answer in (("no answer yet", None), ("not read", FIX_IT), ("read", FIX_IT)):
            with self.subTest(name):
                self.setUp()
                self.write_config(human(needs_owner="none", wont_fix="none", wont_fix_allowed="post"))
                self.write(("C1", [asks()]))
                self.ask()
                if answer:
                    self.owner_says(answer)
                if name == "read":
                    self.answer()
                reply = later()
                self.assertEqual((reply["result"], reply["step"], self.posted()), ("draft", "waiting", []))
                self.settle()
                self.assertEqual(self.posted(), [])
        with self.subTest("another thread"):
            self.setUp()
            self.write_config(human(needs_owner="none", wont_fix="none", wont_fix_allowed="post"))
            self.write(("C1", [asks()]))
            self.ask()
            self.assertEqual((later("C2")["result"], len(self.posted())), ("post", 1))

    def test_a_draft_they_deleted_is_not_posted_after_its_checks_passed(self):
        """Their own pending review kept it a draft."""
        note = dict(self.says("自分のメモ", cid="C2", author="alice"), state="PENDING")
        self.on_github(comments=[*self.github()["comments"][:-1], note], pending={"id": "OWNERS", "body": ""})
        [reply] = self.write(("C1", [self.finding()]), code=1)
        self.assertEqual((reply["goal"], reply["result"], len(self.drafts())), ("post", "draft", 2))
        self.on_github(comments=[{**c, "state": "SUBMITTED"} for c in self.github()["comments"] if mark("C1") not in c["body"]],
                       pending=None)
        self.settle()
        [reply] = self.pr("list")
        self.assertEqual((reply["result"], self.posted(), self.drafts()), ("dropped", ["自分のメモ"], []))

    def test_the_words_they_pick_post_it_also_when_they_deleted_the_draft(self):
        for first, pick in ((refused, APPROVE_IT), (asks, POST_IT)):
            with self.subTest(pick=pick):
                self.setUp()
                self.write(("C1", [first(), self.finding()]))
                self.ask()
                self.on_github(comments=[c for c in self.github()["comments"] if c["state"] != "PENDING"], pending=None)
                self.owner_says(pick)
                self.answer()
                [reply] = self.pr("list")
                self.assertEqual((reply["result"], len(self.posted()), self.drafts()), ("post", 1, []))

    def test_beside_a_question_without_an_answer_it_waits(self):
        """What they wrote on the item, and no command has read, may be about every finding of the comment."""
        for other in (lambda: {"kind": "agree", "id": "R1"}, lambda: fixed(id="R1")):
            with self.subTest(kind=other()["kind"]):
                self.setUp()
                self.write(("C1", [asks(), self.finding()]))
                self.ask()
                self.owner_says("どちらも直してください")
                [reply] = self.write(("C1", [other(), self.finding(id="R2")]))
                self.assertEqual((reply["result"], reply["questions"], self.posted()), ("draft", ["R2"], []))

    def test_in_the_conversation_the_worker_is_not_told_to_try_again(self):
        self.edit("C3", body=TASTE)
        [reply] = self.write(("C3", [self.finding(cid="C3", without=("read",))]))
        self.assertIn("write again", reply["why"])
        self.ask()
        [reply] = self.write(("C3", [self.finding(cid="C3", id="R1")]))
        self.assertEqual((reply["result"], reply["questions"], reply["why"], self.posted()), ("text", ["R1"], None, []))

    def test_a_question_that_did_not_fit_was_not_asked(self):
        self.edit("C2", body=TASTE)
        self.write(*((cid, [self.finding(cid=cid, without=("read",))]) for cid in ("C1", "C2")))
        out = self.pr("ask", "--comment-file", os.path.join(self.home, "x.md"), "--max", "1")
        self.assertEqual((out["findings"], out["left_out"]), (["R1"], 1))
        self.write(*((cid, [self.finding(cid=cid, id=fid)]) for cid, fid in (("C1", "R1"), ("C2", "R2"))),
                   code=1)
        self.assertEqual([(r["goal"], r["questions"]) for r in self.pr("list")], [("draft", ["R1"]), ("post", [])])

    def test_the_worker_of_an_answer_keeps_what_the_permission_was(self):
        self.write(("C1", [self.finding(), asks()]))
        self.ask_and_answer(FIX_IT)
        with open(self.spec, encoding="utf-8") as f:
            template = json.loads(f.read().split("```json\n")[1].split("\n```")[0])
        template["replies"][0]["findings"][1]["text"] = "直しました（abc1234）。"
        path = self.write_json("from-spec.json", template)
        [reply] = self.pr("write", "--input-file", path)["replies"]
        self.assertPosted(reply, f"{LINE}\n直しました（abc1234）。")


class OnTheItem(PermissionHome):
    def note(self, code=0):
        """What the bot comments on the item, or None when there is nothing to say."""
        path = os.path.join(self.home, "note.md")
        out = self.pr("note", "--item", "7", "--comment-file", path, code=code)
        if code:
            return None
        self.assertEqual(out, {"orca_args": ["--text-file", path]})
        with open(path, encoding="utf-8") as f:
            text = f.read()
        self.happened("bot", text=text.strip())
        return text

    def posted_for_another_pr(self):
        self.edit("C1", body=SPLIT)
        self.item(9, **NAMED)
        self.write(("C1", [self.finding(quote=SPLIT_QUOTE, follow_up=9)]))

    def test_a_reply_posted_without_the_owner_is_noted_once(self):
        self.happened("bot", text=f"The worker's report links {URL} too.")
        self.note(code=1)
        self.posted_for_another_pr()
        [reply] = self.pr("list")
        text = self.note()
        for part in (reply["reply_url"], f"[元のコメント]({URL})", f"「{SPLIT_QUOTE}」（[元の文]({URL})）",
                     "動きは同じで、好みの違いだから", "**作業を持つ item**: 9", LINE):
            self.assertIn(part, text)
        self.note(code=1)
        self.edit("C2", body=TASTE)
        self.write(("C2", [self.finding(cid="C2")]))
        text = self.note()
        self.assertIn("#C2", text)
        self.assertNotIn("#C1", text)
        self.note(code=1)

    def test_a_worker_that_writes_again_takes_no_note_away(self):
        self.happened("bot", text="PR 1")
        for more in ({"id": "R1"}, {}):
            for n in range(2, 20):
                with self.subTest(more=more, killed_at=n):
                    self.setUp()
                    self.edit("C3", body=TASTE)
                    path = self.write_json("in.json", {"replies": [{"comment": "C3", "findings": [self.finding(cid="C3")]}]})
                    code = self.run_killed_at(n, "write", "--input-file", path)
                    self.write(("C3", [self.finding(cid="C3", **more)]))
                    self.happened("bot", text="PR 1")
                    self.assertIn(LINE, self.note())
                    self.note(code=1)
                if code == 0:
                    break
            self.assertGreater(n, 3)

    def test_a_worker_that_leaves_out_a_posted_one_takes_no_note_away(self):
        self.happened("bot", text="PR 1")
        self.write(("C1", [asks(), self.finding()]))
        self.ask_and_answer(FIX_IT)
        self.write(("C1", [fixed(id="R1"), self.finding(id="R2")]))
        again = [fixed(id="R1"), self.finding()]
        self.assertIn("name the finding(s) R2 by id", self.write(("C1", again), code=2).stderr)
        self.edit("C1", at="2026-12-15T01:00:00Z")
        self.write(("C1", again))
        self.assertIn(TASTE_QUOTE, self.note())

    def test_a_refused_draft_that_the_owner_sent_is_not_noted(self):
        self.happened("bot", text="PR 1")
        self.write(("C1", [self.finding(without=("read",))]))
        gh = self.github()
        self.save_reviews(dict(gh, comments=[dict(c, state="SUBMITTED") for c in gh["comments"]], pending=None))
        self.settle()
        self.write(("C1", [self.finding(id="R1")]))
        self.assertEqual(self.pr("list")[0]["result"], "post")
        self.note(code=1)

    def test_only_what_a_permission_posted_is_noted(self):
        self.happened("bot", text="PR 1")
        self.write(("C1", [self.finding(without=("read",))]), ("C2", [refused()]))
        self.note(code=1)
        self.ask()
        first, second = [q["prompt"] for q in self.events_on_item[-1]["data"]["ask"]["questions"]]
        self.owner_says(f"{first} → {APPROVE_IT}\n{second} → {APPROVE_IT}")
        self.answer()
        self.assertEqual(len(self.posted()), 2)
        self.note(code=1)

    def test_a_reply_that_is_not_posted_yet_is_not_noted(self):
        self.happened("bot", text="PR 1")
        self.write(("C2", [refused()]))
        [reply] = self.write(("C1", [self.finding()]), code=1)
        self.assertEqual((reply["goal"], reply["result"]), ("post", "draft"), "the draft of the other reply is in the way")
        self.note(code=1)
        self.ask_and_answer(APPROVE_IT)
        self.assertIn(LINE, self.note())

    def test_an_item_that_cannot_be_read_gets_no_note(self):
        self.posted_for_another_pr()
        self.write_json("orca.json", {"fail": {"exit": 1}})
        self.note(code=2)

    def test_the_question_says_why_it_was_not_posted_by_itself(self):
        def says():
            self.says("待って。")
        why = "**そのまま投稿しなかった理由**: "
        for changes, after, config, expected in (
                ({"without": ("why_not_act",)}, None, {}, "worker が確かめた記録がない"),
                ({"quote": "書いていない文"}, None, {}, "指摘した人の言葉として確かめられなかった"),
                ({}, says, {}, "worker が読んだ後に"), ({"follow_up": 8}, None, {}, "item を、確かめられなかった"),
                ({}, None, {ALLOWED: "draft"}, "投稿の前に聞く設定")):
            with self.subTest(expected=expected):
                self.setUp()
                self.write_config(human(**{"fixed": "post", ALLOWED: "post", **config}))
                finding = self.finding(**changes)
                if after:
                    after()
                self.write(("C1", [finding]))
                [(_, options)] = self.ask()
                self.assertEqual(options, [APPROVE_IT, HOLD_BACK, "やっぱり直す"])
                text = self.events_on_item[-1]["data"]["text"]
                self.assertIn(expected, text[text.index(why):])
                self.assertIn(f"「{changes.get('quote', TASTE_QUOTE)}」", text)
                if "without" not in changes:
                    self.assertIn("動きは同じで、好みの違いだから", text)

    def test_a_question_that_is_asked_again_says_so(self):
        self.write(("C1", [self.finding(without=("read",))]))

        def why():
            self.ask()
            return self.events_on_item[-1]["data"]["text"].split("**そのまま投稿しなかった理由**: ")[1]
        self.assertNotIn("聞いた", why())
        self.assertRegex(why(), "前にもあなたに聞いたか.*消したため.*worker が読んだ後に")
        self.write(("C1", [self.finding(id="R1")]))
        self.assertRegex(why(), "前にもあなたに聞いたか.*消したため\n")
        self.owner_says("うーん")
        self.answer("--read", "R1=fix")
        self.write(("C1", [asks(id="R1")]))
        self.write(("C1", [self.finding(id="R1")]))
        self.assertIn("あなたがもう答えているため", why())


class Examples(PermissionHome):
    """The kinds the owner gave for these phrases, as far as a command can tell."""

    def test_phrases_that_allow_it(self):
        def split():
            self.edit("C1", body=SPLIT)
            self.item(9, **NAMED)
        self.tries((split, {"quote": SPLIT_QUOTE, "follow_up": 9}, None), (self.body(TASTE), {}, None))

    def test_an_act_finding_with_a_permission_is_fixed(self):
        for words in ("直さなくてもいいです", "別PRでいいです"):
            self.edit("C1", body=f"ここが抜けています。{words}")
            self.write(("C1", [self.finding(quote=words, sorted="act")]), code=2)
        [reply] = self.write(("C1", [fixed()]))
        self.assertEqual(reply["result"], "post")

    def test_a_condition_cannot_be_left_out(self):
        for words, cut in (("性能に問題がなければ、このままで", "このままで"),
                           ("どちらでもいいですが、個人的には直したいです", "どちらでもいいです")):
            self.tries((self.body(words), {"quote": cut}, f"quote the whole sentence: {words}"))


if __name__ == "__main__":
    unittest.main()
