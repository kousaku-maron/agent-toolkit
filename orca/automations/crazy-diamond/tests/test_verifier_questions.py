"""Behavior of the questions crazy-diamond asks the owner about verifier findings: state.py record-round, needs-you,
answer-question, and list-questions, and what they put in the verification-triage report and the precheck.
"""
import json
import os
import sys
from unittest import mock

import test_crazy_diamond as base
from test_crazy_diamond import OTHER_REPO, REPO, pr_node

sys.path.insert(0, base.SCRIPTS)
import standing_triage  # noqa: E402

SHA1, SHA2, SHA3 = "1" * 40, "2" * 40, "3" * 40
PUSHED = "c" * 40
ARTIFACTS = os.path.join("state", "verifications")
CRASH, RENAME, SPLIT = "空のカートで注文すると 500 になる", "変数名が古い", "同じ計算が 2 か所にある"
SPEC = {
    "purpose": "カートから注文を作れるようにする。",
    "flow": [],
    "decisions": [{"id": "D1", "topic": "空のカート", "value": "注文できない", "reason": "明細のない注文を作らないため",
                   "source": {"kind": "owner", "ref": "注文の仕様", "url": "https://example.com/spec",
                              "date": "2026-12-01"}}],
}


def fp(summary):
    return base.expected_fingerprint("thermos", "src/cart.py", summary)


def question(*summaries, **changes):
    """A question about these findings that passes every check."""
    return {
        "ask": "空のカートの注文は、どう断りますか？",
        "happens": {"basis": "fact", "text": "起きます。空のまま注文を押すと、毎回エラー画面になりました。"},
        "premise": ["空のカートでは注文できないと決まっている。"],
        "decision_ids": [],
        "changeable": "断り方はまだ決まっていないので、選べる。",
        "examples": [
            {"title": "商品が 1 つあるカート", "steps": [{"when": "注文を押す", "what": "注文ができる"}], "findings": []},
            {"title": "空のカート", "steps": [{"when": "注文を押す", "what": "エラー画面になる"}],
             "findings": [fp(s) for s in summaries]},
        ],
        "options": [
            {"label": "ボタンを押せなくする", "recommended": False, "spec_after": "空なら押せない", "loses": "理由が伝わらない"},
            {"label": "理由を画面に出す", "recommended": True, "spec_after": "押すと理由が出る", "loses": "文言が増える"},
        ],
        "recommend_reason": "次に何をすればよいかが伝わるから。",
        **changes,
    }


def record(summary, disposition="fixed", **changes):
    more = {"fixed": {"commit_sha": PUSHED}, "wontfix": {"grounds": base.NOT_WRONG}}.get(disposition, {})
    return {"fingerprint": fp(summary), "disposition": disposition, "reason": "why", **more, **changes}


class QuestionHome(base.BotHome):
    """A bot home whose PR has a verifier artifact, and the commands of its findings."""

    def setUp(self):
        super().setUp()
        self.configure(publish_pr_artifact="true")

    def configure(self, **extra):
        self.write_config(dict(base.base_config(), verifier_artifacts_dir=ARTIFACTS, **extra))

    def verify(self, sha, *findings, number=1, **fields):
        """PR number is at sha, and its verifier artifact holds findings, each a (summary, severity)."""
        os.makedirs(os.path.join(self.home, ARTIFACTS), exist_ok=True)
        items = [{"id": f"F{i}", "skill": "thermos", "severity": severity, "file": "src/cart.py", "line": i,
                  "summary": summary, "failure_path": "a -> b" if severity == "blocking" else ""}
                 for i, (summary, severity) in enumerate(findings, 1)]
        verdict = "fail" if any(severity == "blocking" for _, severity in findings) else "pass"
        with open(os.path.join(self.home, ARTIFACTS, f"example-org__example-app__{number}__{sha}.json"), "w") as f:
            json.dump({**base.verifier_artifact(number=number, sha=sha, verdict=verdict, findings=items), **fields}, f)
        self.set_prs(*(pr_node(n, sha=sha) if n == number else pr_node(n) for n in (1, 2)))

    def state_py(self, *args, code=0, **options):
        r = self.run_script("state.py", *args, **options)
        self.assertEqual(r.returncode, code, r.stdout + r.stderr)
        return r

    def round(self, questions=(), records=(), sha=SHA1, number=1, code=0, extra=(), **fields):
        path = self.write_json("round.json", {"questions": list(questions), "records": list(records), **fields})
        return self.state_py("record-round", "--repo", REPO, "--pr", str(number), "--target-sha", sha,
                             "--input-file", path, *extra, code=code)

    def answer(self, qid, *args, code=0, **options):
        return self.state_py("answer-question", "--repo", REPO, "--pr", "1", "--question", qid, *args, code=code,
                             **options)

    def record_as_owner(self, summary, disposition, sha=SHA1):
        commit = ("--commit-sha", PUSHED) if disposition == "fixed" else ()
        self.state_py("record-triage", "--repo", REPO, "--pr", "1", "--target-sha", sha, "--artifact", "a.json",
                      "--fingerprint", fp(summary), "--disposition", disposition, "--actor", "owner",
                      "--reason", "why", *commit)

    def questions(self, *args):
        return json.loads(self.state_py("list-questions", *args).stdout)

    def states(self):
        return {q["id"]: q["state"] for q in self.questions("--repo", REPO, "--pr", "1")}

    def triage(self):
        return json.loads(self.state_py("list-triage", "--repo", REPO, "--pr", "1").stdout)

    def needs_you(self, code=0):
        path = os.path.join(self.home, "comment.md")
        r = self.state_py("needs-you", "--repo", REPO, "--pr", "1", "--comment-file", path, code=code)
        if code:
            self.assertFalse(os.path.exists(path))
            return None, None
        with open(path, encoding="utf-8") as f:
            return json.loads(r.stdout), f.read()

    def reports(self):
        return [json.loads(c["stdin"]) for c in self.calls() if "stdin" in c]

    def logs(self):
        """The raw content of both logs."""
        content = []
        for name in ("verifier-questions.jsonl", "verifier-triage.jsonl"):
            path = os.path.join(self.state, name)
            if os.path.exists(path):
                with open(path, encoding="utf-8") as f:
                    content.append(f.read())
            else:
                content.append(None)
        return content

    def edit_log(self, name, change):
        path = os.path.join(self.state, name)
        with open(path, encoding="utf-8") as f:
            lines = [json.loads(line) for line in f]
        for line in lines:
            change(line)
        with open(path, "w", encoding="utf-8") as f:
            f.writelines(json.dumps(line, ensure_ascii=False) + "\n" for line in lines)

    def in_one_second(self):
        for name in ("verifier-questions.jsonl", "verifier-triage.jsonl"):
            self.edit_log(name, lambda line: line.update(recorded_at="2026-12-20T00:00:00+00:00"))

    def write_old_needs_human(self, summary, severity, sha=SHA1):
        """What record-triage wrote for needs_human before questions existed."""
        with open(os.path.join(self.state, "verifier-triage.jsonl"), "a", encoding="utf-8") as f:
            f.write(json.dumps({
                "schema_version": 1, "recorded_at": "2026-12-14T01:00:00+00:00", "repo": REPO, "pr_number": 1,
                "target_sha": sha, "artifact": f"example-org__example-app__1__{sha}.json", "fingerprint": fp(summary),
                "severity": severity, "disposition": "needs_human", "actor": "worker", "reason": "古い相談",
                "commit_sha": None}) + "\n")


class QuestionTests(QuestionHome):
    # ------------------------------------------------------------ record-round

    def test_one_question_covers_a_blocking_finding_and_a_suggestion(self):
        self.verify(SHA1, (CRASH, "blocking"), (RENAME, "suggestion"), (SPLIT, "suggestion"), spec=SPEC)
        self.events()
        out = json.loads(self.round([question(CRASH, SPLIT, decision_ids=["D1"])], [record(RENAME)]).stdout)
        self.assertEqual(out["questions"], ["Q1"])
        self.assertTrue(out["pr_artifact_published"])
        self.assertEqual(out["numbers"], {fp(CRASH): 1, fp(RENAME): 2, fp(SPLIT): 3})
        ask = "Q1: 空のカートの注文は、どう断りますか？"
        self.assertEqual([(e["fingerprint"], e["severity"], e["disposition"], e["actor"], e["reason"], e["commit_sha"])
                          for e in self.triage()], [
            (fp(CRASH), "blocking", "needs_human", "worker", ask, None),
            (fp(SPLIT), "suggestion", "needs_human", "worker", ask, None),
            (fp(RENAME), "suggestion", "fixed", "worker", "why", PUSHED),
        ])
        [q] = self.questions()
        self.assertEqual((q["id"], q["state"], q["answer"], q["target_sha"], q["artifact"]),
                         ("Q1", "open", None, SHA1, f"example-org__example-app__1__{SHA1}.json"))
        self.assertEqual((q["background"], q["common_spec"], q["details"]), ([], "", []))

        # An asked suggestion never wakes a worker again. The blocking finding does until the owner declines it.
        self.verify(SHA2, (RENAME, "suggestion"), (SPLIT, "suggestion"))
        self.assert_quiet()
        self.verify(SHA3, (CRASH, "blocking"), (SPLIT, "suggestion"))
        [ev] = self.events()
        self.assertEqual([[f["summary"] for f in ev["detail"][k]] for k in ("blocking", "suggestions")], [[CRASH], []])

    def test_a_past_finding_that_remains_wakes_no_worker(self):
        self.verify(SHA1, past_findings=[
            {"id": "F1", "fingerprint": fp(CRASH), "status": "remains", "checked_by": "verifier", "title": CRASH}])
        self.assert_quiet()

    def test_a_question_that_breaks_a_rule_is_refused_and_records_nothing(self):
        self.verify(SHA1, (CRASH, "blocking"), (RENAME, "suggestion"), spec=SPEC)
        good = question(CRASH)
        normal, broken = good["examples"]
        first, second = good["options"]

        def options(**changes):
            return {"options": [{**first, **changes}, second]}

        cases = [
            ({"title": "x"}, "questions[0]: unknown key(s): title"),
            ({"ask": "  "}, "questions[0].ask"),
            ({"ask": "どうする\nか？"}, "one line"),
            ({"ask": "決めてください。"}, "question mark"),
            ({"ask": "あ" * 132 + "？"}, "under 133 characters, got 133"),
            ({"happens": "起きます。"}, "questions[0].happens: must be an object"),
            ({"happens": {"text": "起きます。"}}, "questions[0].happens: missing key(s): basis"),
            ({"happens": {"basis": "fact"}}, "questions[0].happens: missing key(s): text"),
            ({"happens": {"basis": "maybe", "text": "a"}}, "happens.basis: must be one of fact, guess, not_checked"),
            ({"happens": {"basis": ["fact"], "text": "a"}}, "questions[0].happens.basis"),
            ({"happens": {"basis": "guess", "text": " "}}, "questions[0].happens.text"),
            ({"happens": {"basis": "guess", "text": "a\nb"}}, "questions[0].happens.text: must be one line"),
            ({"happens": {"basis": "guess", "text": "あ" * 133}}, "happens.text: must be under 133 characters, got 133"),
            ({"premise": []}, "questions[0].premise"),
            ({"premise": ["a", "b", "c"]}, "questions[0].premise"),
            ({"premise": [" "]}, "questions[0].premise[0]"),
            ({"background": "text"}, "questions[0].background"),
            ({"decision_ids": ["D9"]}, "not in spec.decisions of the artifact: D9"),
            ({"changeable": ""}, "questions[0].changeable"),
            ({"examples": [normal]}, "questions[0].examples"),
            ({"examples": [{**normal, "findings": [fp(RENAME)]}, broken]}, "the first example is the normal behavior"),
            ({"examples": [normal, {**broken, "findings": []}]}, "must name its findings"),
            ({"examples": [normal, {**broken, "steps": []}]}, "questions[0].examples[1].steps"),
            ({"examples": [normal, {**broken, "steps": [{"when": "a", "what": "b", "who": "c"}]}]}, "unknown key(s): who"),
            ({"examples": [normal, {**broken, "findings": ["F1"]}]}, "must be the fingerprint of a finding"),
            ({"common_spec": 1}, "questions[0].common_spec"),
            ({"options": [second]}, "must have 2 to 8 items, got 1"),
            ({"options": [{**first, "label": f"案 {i}", "recommended": i == 0} for i in range(9)]},
             "must have 2 to 8 items, got 9"),
            (options(recommended=True), "exactly one must be recommended"),
            ({"options": [first, {**second, "recommended": False}]}, "exactly one must be recommended"),
            (options(recommended="no"), "options[0].recommended"),
            (options(label=second["label"]), "labels must be unique"),
            (options(label="直す | 今"), "must not contain '|'"),
            (options(label="直す\n今"), "one line"),
            (options(label="あ" * 148), "within 150 characters with its letter, got 151"),
            (options(loses=""), "options[0].loses"),
            ({"recommend_reason": None}, "questions[0].recommend_reason"),
            ({"details": [""]}, "questions[0].details[0]"),
        ]
        for changes, message in cases:
            with self.subTest(changes):
                r = self.round([{**good, **changes}], [record(RENAME)], code=2)
                self.assertIn(message, r.stderr)
        for key in ("premise", "happens"):
            without = {k: v for k, v in good.items() if k != key}
            self.assertIn(f"missing key(s): {key}", self.round([without], [record(RENAME)], code=2).stderr)
        r = self.round([{**good, "premise": ["あ" * 2000]}], [record(RENAME)], code=2)
        self.assertRegex(r.stderr, r"would read \d{4} characters .* limit is 2000; move text to background or details")
        self.assertEqual(self.logs(), [None, None])

        # The same text folded away is fine, and so is the longest ask and label.
        self.round([{**good, "ask": "あ" * 131 + "?", "background": ["あ" * 2000], "decision_ids": ["D1"],
                     **options(label="あ" * 147)}], [record(RENAME)])

    def test_the_visible_limit_counts_the_question_and_not_what_the_artifact_says(self):
        self.verify(SHA1, (CRASH, "blocking"), spec={**SPEC, "purpose": "あ" * 2000}, production_impact="い" * 2000,
                    pr_title="う" * 2000)
        r = self.round([question(CRASH, premise=["<details>" + "あ" * 2000 + "</details>"])], code=2)
        self.assertIn("limit is 2000", r.stderr)
        self.round([question(CRASH, common_spec="</details> の後")])
        body = self.reports()[-1]["body"]
        self.assertIn("あ" * 2000, body)
        self.assertIn("い" * 2000, body)
        self.assertEqual(body.count("<details>"), body.count("</details>"))

    def test_every_finding_left_is_in_the_input_exactly_once(self):
        self.verify(SHA1, (CRASH, "blocking"), (RENAME, "suggestion"), (SPLIT, "suggestion"))
        for questions, records, fields, message in (
            ([question(CRASH)], [record(RENAME)], {}, "not in the input"),
            ([question(CRASH)], [record(RENAME), record(SPLIT)], {"not_landed": [fp(SPLIT)]}, "more than once"),
            ([question(CRASH, SPLIT)], [record(RENAME), record(SPLIT)], {}, "more than once"),
            ([question(CRASH, CRASH)], [record(RENAME), record(SPLIT)], {}, "more than once"),
            ([question(CRASH)], [record(RENAME), record(SPLIT), record("別の PR の指摘")], {}, "not a finding of the artifact"),
        ):
            with self.subTest(message=message, records=len(records)):
                r = self.round(questions, records, code=2, **fields)
                self.assertIn(message, r.stderr)
        r = self.round([question(CRASH)], code=2)
        self.assertIn(f"{fp(RENAME)} src/cart.py: {RENAME}", r.stderr)
        self.assertIn(f"{fp(SPLIT)} src/cart.py: {SPLIT}", r.stderr)
        self.assertNotIn(CRASH, r.stderr)
        self.assertEqual(self.logs(), [None, None])

        self.round([question(CRASH)], [record(RENAME)], not_landed=[fp(SPLIT)])
        self.assertEqual({e["fingerprint"] for e in self.triage()}, {fp(CRASH), fp(RENAME)})
        # What did not land wakes a worker once it is verified again; the rest has a record for this commit.
        self.verify(SHA2, (RENAME, "suggestion"), (SPLIT, "suggestion"))
        [ev] = self.events()
        self.assertEqual([f["summary"] for f in ev["detail"]["suggestions"]], [SPLIT])
        self.verify(SHA1, (CRASH, "blocking"), (RENAME, "suggestion"), (SPLIT, "suggestion"))
        self.round(records=[record(SPLIT, "wontfix")])

    def test_what_the_owner_declined_need_not_be_in_the_input(self):
        self.verify(SHA1, (CRASH, "blocking"), (RENAME, "suggestion"))
        self.record_as_owner(CRASH, "wontfix", sha=SHA3)
        self.round(records=[record(RENAME)])

    def test_a_record_the_worker_may_not_make_refuses_the_whole_round(self):
        self.verify(SHA1, (CRASH, "blocking"), (RENAME, "suggestion"), (SPLIT, "suggestion"))
        self.round(records=[record(RENAME), record(CRASH), record(SPLIT, "wontfix")])
        self.verify(SHA2, (CRASH, "blocking"), ("新しい提案", "suggestion"))
        before, published = self.logs(), len(self.reports())
        for changes, message in (
            ({"disposition": "wontfix", "commit_sha": None}, "requires actor 'owner'"),
            ({"disposition": "false_positive", "commit_sha": None}, "requires actor 'owner'"),
            ({"disposition": "needs_human", "commit_sha": None}, "goes in a question"),
            ({"disposition": "not_triaged", "commit_sha": None}, "records[0].disposition"),
            ({"disposition": "wontfix", "commit_sha": PUSHED}, "only for fixed"),
            ({"commit_sha": None}, "commit_sha is required"),
            ({"reason": "a\nb"}, "single line"),
            ({"actor": "owner"}, "unknown key(s): actor"),
        ):
            with self.subTest(changes):
                r = self.round([question("新しい提案")], [record(CRASH, **changes)], sha=SHA2, code=2)
                self.assertIn(message, r.stderr)
        long = [record(CRASH, reason="a" * 111), record("新しい提案", reason="a" * 120)]
        self.assertIn("records[0].reason: at most 110 characters, got 111; put the rest in detail\n"
                      "records[1].reason: at most 110 characters, got 120; put the rest in detail",
                      self.round(records=long, sha=SHA2, code=2).stderr)
        self.assertIn("no valid verifier artifact", self.round(sha=SHA3, code=2).stderr)
        self.assertIn("unknown key(s): notes", self.round(sha=SHA2, notes=[], code=2).stderr)
        self.assertEqual(self.logs(), before)
        self.assertEqual(len(self.reports()), published)

    def test_a_fifth_open_question_is_refused_until_one_is_closed(self):
        summaries = [f"相談 {i}" for i in range(5)]
        self.verify(SHA1, *((s, "suggestion") for s in summaries))
        self.assertIn("5 open questions", self.round([question(s) for s in summaries], code=2).stderr)
        self.assertEqual(self.logs(), [None, None])
        self.round([question(s) for s in summaries[:4]], not_landed=[fp(summaries[4])])
        before = self.logs()
        self.assertIn("answer-question --actor worker --answer, or merge the new ones: Q1, Q2, Q3, Q4, Q5",
                      self.round([question(summaries[4])], code=2).stderr)
        self.assertEqual(self.logs(), before)
        self.answer("Q2", "--answer", "聞いていたコードがなくなった", "--actor", "worker")
        self.assertEqual(json.loads(self.round([question(summaries[4])]).stdout)["questions"], ["Q5"])
        self.assertEqual(self.needs_you()[0]["questions"], ["Q1", "Q3", "Q4", "Q5"])

    def test_a_comment_over_the_orca_limit_drops_the_background(self):
        self.verify(SHA1, (CRASH, "blocking"), (SPLIT, "suggestion"), spec=SPEC)
        self.round([question(CRASH, background=["あ" * 5000]), question(SPLIT, details=["い" * 5000])])
        comment = self.needs_you()[1]
        self.assertLessEqual(len(comment), 8000)
        self.assertNotIn("<details>", comment)
        self.assertEqual(comment.count("おすすめは B"), 2)

    def test_two_questions_in_the_same_words_reach_orca_as_distinct_asks(self):
        self.verify(SHA1, (CRASH, "blocking"), (SPLIT, "suggestion"))
        self.round([question(CRASH), question(SPLIT)])
        args = self.needs_you()[0]["orca_args"]
        self.assertEqual(len({b for a, b in zip(args, args[1:]) if a == "--ask"}), 2)

    def test_a_line_cut_off_by_a_crash_does_not_swallow_the_next_question(self):
        self.verify(SHA1, (CRASH, "blocking"))
        os.makedirs(self.state, exist_ok=True)
        with open(os.path.join(self.state, "verifier-questions.jsonl"), "w", encoding="utf-8") as f:
            f.write('{"kind": "asked", "re')
        self.round([question(CRASH)])
        self.assertEqual(self.states(), {"Q1": "open"})

    def test_a_dry_run_prints_the_question_and_writes_nothing(self):
        self.verify(SHA1, (CRASH, "blocking"), (RENAME, "suggestion"), spec=SPEC)
        r = self.round([question(CRASH)], [record(RENAME)], extra=["--dry-run"])
        self.assertEqual((self.logs(), self.reports()), ([None, None], []))
        self.round([question(CRASH)], code=2, extra=["--dry-run"])
        self.round([question(CRASH)], [record(RENAME)])
        self.assertEqual(self.needs_you()[1], r.stdout)

    def test_ids_count_up_per_pr_and_are_not_reused(self):
        self.verify(SHA1, (CRASH, "blocking"), (SPLIT, "suggestion"))
        self.round([question(CRASH), question(SPLIT)])
        self.answer("Q2", "--answer", "直して")
        self.verify(SHA2, (CRASH, "blocking"))
        self.assertEqual(json.loads(self.round([question(CRASH)], sha=SHA2).stdout)["questions"], ["Q3"])
        self.verify(SHA1, (CRASH, "blocking"), number=2)
        self.assertEqual(json.loads(self.round([question(CRASH)], number=2).stdout)["questions"], ["Q1"])
        self.assertEqual([q["id"] for q in self.questions("--repo", REPO, "--pr", "2")], ["Q1"])
        self.assertEqual(self.questions("--repo", OTHER_REPO), [])
        self.assertEqual(len(json.loads(self.state_py("show").stdout)["verifier_questions"]), 4)

    # ------------------------------------------------------------ needs-you

    def test_needs_you_gives_the_comment_and_the_orca_arguments(self):
        self.verify(SHA1, (CRASH, "blocking"), (SPLIT, "suggestion"), spec=SPEC, production_impact="まだ公開していない。",
                    pr_title="注文を [作る]")
        self.needs_you(code=1)
        self.round([question(CRASH, decision_ids=["D1"], background=["折りたたむ背景"]),
                    question(SPLIT, ask="計算を 1 か所にまとめますか?")])
        out, comment = self.needs_you()
        labels = ["--option", "A. ボタンを押せなくする", "--option", "B. 理由を画面に出す", "--recommended", "2"]
        self.assertEqual(out, {"questions": ["Q1", "Q2"], "orca_args": [
            "--comment-file", os.path.join(self.home, "comment.md"),
            "--ask", "Q1. 空のカートの注文は、どう断りますか？", *labels,
            "--ask", "Q2. 計算を 1 か所にまとめますか?", *labels,
        ]})
        parts = ["Q1. 空のカートの注文は", "[#1 注文を \\[作る\\]](https://github.com/", SPEC["purpose"], "空のカートでは注文できない",
                 "**実際に起きるか（確かめた事実）**: 起きます。空のまま", "**起きること**", "まだ公開していない。",
                 "A. ボタンを押せなくする", "おすすめは B", "<details>", "商品が 1 つあるカート", "折りたたむ背景",
                 "[注文の仕様](https://example.com/spec)", f"指摘1. {CRASH}（`src/cart.py:1`）", "</details>", "Q2. 計算を"]
        self.assertEqual(sorted(parts, key=comment.index), parts)

    def test_a_question_asked_before_happens_existed_stays_open_and_readable(self):
        self.verify(SHA1, (SPLIT, "suggestion"))
        self.round([question(SPLIT)])
        self.edit_log("verifier-questions.jsonl", lambda line: line.pop("happens"))
        r = self.state_py("list-questions")
        self.assertEqual((r.stderr, self.states()), ("", {"Q1": "open"}))
        comment = self.needs_you()[1]
        self.assertIn("**起きること**", comment)
        self.assertNotIn("実際に起きるか", comment)
        self.assert_quiet()

    # ------------------------------------------------------------ the report on a commit no record command publishes

    def past(self, summary, status, **fields):
        return {"fingerprint": fp(summary), "status": status, "title": summary,
                "checked_by": None if status == "not_checked" else "verifier", **fields}

    def verify_later(self, sha, day, *past, findings=(), **fields):
        self.verify(sha, *findings, past_findings=list(past), created_at=f"2026-12-{day}T10:00:00Z", **fields)

    def publish_triage(self, code=0):
        return json.loads(self.state_py("publish-triage", "--repo", REPO, "--pr", "1", code=code).stdout)

    def on(self, sha):
        return [r["body"] for r in self.reports() if r["commit_oid"] == sha]

    def decline(self, *more):
        """SHA1 has a suggestion a worker declined, and the ones in more, which nobody recorded."""
        self.verify(SHA1, (SPLIT, "suggestion"), *more)
        self.round(records=[record(SPLIT, "wontfix", reason="計算を 1 か所にまとめる話で、画面の数字は同じ。")],
                   not_landed=[fp(summary) for summary, _ in more])

    def test_a_standing_finding_gets_the_report_on_a_commit_without_new_ones(self):
        self.decline((RENAME, "suggestion"))
        self.verify_later(SHA2, 21, self.past(SPLIT, "remains", status_note="まだ 2 つある。"), self.past(RENAME, "resolved"))
        self.assert_quiet()
        [body] = self.on(SHA2)
        self.assertIn("**決めてほしいこと: なし。** 指摘 2 件のうち、見送り 1 件（指摘1）、扱いの記録がない 1 件（指摘2）。", body)
        self.assertIn(f"## 指摘1. {SPLIT}\n\n- **対応**: **見送り**（AI の判断）。計算を 1 か所にまとめる話で、画面の数字は同じ。\n"
                      f"- **見送った理由**: 動きは間違わない。{base.NOT_WRONG['seen']}\n"
                      f"- **検証で確かめた結果**: **まだ残っている**（動かして確かめた、`{SHA2[:12]}`）。まだ 2 つある。\n", body)
        self.assertIn(f"## 指摘2. {RENAME}\n\n- **対応**: **扱いの記録がない**。直すか見送るかを、誰かが決めた記録がない。\n"
                      f"- **検証で確かめた結果**: **直っている**（動かして確かめた、`{SHA2[:12]}`）。\n", body)
        self.assertEqual(len(self.triage()), 1)

        # Running it again asks GitHub nothing and publishes nothing.
        before = len(self.calls())
        self.assert_quiet()
        self.assertEqual([c["argv"][1] for c in self.calls()[before:]], ["graphql"])
        self.assertEqual(self.publish_triage()["result"], "current")
        self.assertEqual(len(self.on(SHA2)), 1)

        # A record made later is published on the commit it is about, and the head gets it too.
        self.record_as_owner(RENAME, "fixed")
        self.assert_quiet()
        self.assertEqual(len(self.on(SHA2)), 2)
        self.assertIn(f"## 指摘2. {RENAME}\n\n- **対応**: **直した**（オーナーの判断", self.on(SHA2)[-1])

    def test_the_report_github_has_is_not_replaced_by_the_same_one(self):
        self.decline()
        self.verify_later(SHA2, 21, self.past(SPLIT, "remains"))
        self.assertEqual(self.publish_triage(), {"result": "published", "target_sha": SHA2,
                                                 "why": f"the report on {SHA2} says all the logs do"})
        os.remove(os.path.join(self.state, "triage-reports.json"))
        self.assertEqual(self.publish_triage()["result"], "current")
        self.assertEqual(len(self.on(SHA2)), 1)

    def test_a_record_made_while_the_report_is_on_its_way_is_not_lost(self):
        self.decline()
        self.verify_later(SHA2, 21, self.past(SPLIT, "remains"))
        bodies = []

        def slow_put(repo, pr_number, identifier, body, **kwargs):
            if not bodies:
                self.record_as_owner(SPLIT, "false_positive")
                self.verify_later(SHA3, 22, self.past(SPLIT, "remains"))
            bodies.append(body)

        state = standing_triage.crazy_diamond.State(self.state)
        with mock.patch.object(standing_triage, "publish_pr_artifact", slow_put), \
                mock.patch.object(standing_triage, "read_pr_artifact", lambda *a, **k: bodies[-1] if bodies else None):
            result, _ = standing_triage.publish(state, os.path.join(self.home, ARTIFACTS), REPO, 1, SHA2, seconds=9)
        self.assertEqual((result, len(bodies)), ("published", 2))
        self.assertIn("**誤検知**（オーナーの判断）", bodies[-1])

    def test_a_slow_report_of_a_record_command_does_not_stay_over_a_newer_one(self):
        self.decline()
        self.verify_later(SHA2, 21, self.past(SPLIT, "remains"))
        self.assert_quiet()
        [newest] = self.on(SHA2)
        for repair in (self.assert_quiet, self.publish_triage):
            # The older report lands last, and then its command ends.
            standing_triage.record_command_published(standing_triage.crazy_diamond.State(self.state), REPO, 1)
            with open(self.log, "a", encoding="utf-8") as f:
                f.write(json.dumps({"argv": [], "failed": False, "full_argv": [f"/repos/{REPO}/pulls/1/artifacts/verification-triage"],
                                    "stdin": json.dumps({"commit_oid": SHA2, "body": "older"})}) + "\n")
            repair()
            self.assertEqual(self.on(SHA2)[-2:], ["older", newest])

        # Every record command says that it published.
        remembered = self.state_file("triage-reports.json")
        self.record_as_owner(SPLIT, "wontfix")
        self.assertNotEqual(self.state_file("triage-reports.json"), remembered)

    def test_by_hand_github_is_asked_whatever_is_remembered(self):
        self.decline()
        self.verify_later(SHA2, 21, self.past(SPLIT, "remains"))
        self.assert_quiet()
        os.remove(self.log)
        self.assertEqual((self.publish_triage()["result"], len(self.on(SHA2))), ("published", 1))

    def test_all_calls_of_a_run_share_its_seconds(self):
        self.decline()
        self.verify_later(SHA2, 21, self.past(SPLIT, "remains"))
        clock, given = [0.0], []

        def slow(*args, timeout, **kwargs):
            given.append(timeout)
            clock[0] += min(timeout, 6)

        state = standing_triage.crazy_diamond.State(self.state)
        with mock.patch.object(standing_triage, "publish_pr_artifact", slow), \
                mock.patch.object(standing_triage, "read_pr_artifact", slow), \
                mock.patch.object(standing_triage.time, "monotonic", lambda: clock[0]):
            for seconds in (10, 5):
                result, _ = standing_triage.publish(
                    state, os.path.join(self.home, ARTIFACTS), REPO, 1, SHA2, seconds, ask_github=True)
        self.assertEqual((given, result), ([10, 4, 5], "failed"))

    def test_a_run_with_an_event_for_another_pr_publishes_too(self):
        self.decline()
        self.assert_quiet()
        self.verify_later(SHA2, 21, self.past(SPLIT, "remains"))
        self.set_prs(pr_node(1, sha=SHA2), pr_node(2, mergeable="CONFLICTING"))
        self.assertEqual([e["pr"]["number"] for e in self.events()], [2])
        self.assertEqual(len(self.on(SHA2)), 1)
        self.set_prs(pr_node(2, mergeable="CONFLICTING"))
        self.assert_quiet()
        self.assertEqual(self.state_file("triage-reports.json"), {"prs": {}})

    def test_a_commit_the_record_commands_published_is_left_as_it_is(self):
        self.decline()
        os.remove(self.log)
        os.remove(os.path.join(self.state, "triage-reports.json"))  # recorded before the file existed
        self.assert_quiet()
        self.assertEqual(self.reports(), [])

    def test_a_question_whose_report_failed_can_be_published_later(self):
        self.verify(SHA1, (CRASH, "blocking"))
        self.write_fixture(dict(self.fx, fail_put={"exit": 1, "stderr": "HTTP 503"}))
        self.round([question(CRASH)])
        self.write_fixture(dict(self.fx, fail_put=None))
        self.assertEqual((self.publish_triage()["result"], len(self.on(SHA1))), ("published", 2))

    def test_a_commit_where_every_finding_is_solved_says_so_in_the_report(self):
        self.decline()
        self.verify_later(SHA2, 21, self.past(SPLIT, "resolved"))
        self.assert_quiet()
        [body] = self.on(SHA2)
        self.assertIn(f"**直っている**（動かして確かめた、`{SHA2[:12]}`）。\n", body)
        self.verify_later(SHA3, 22, self.past(SPLIT, "not_checked"))
        self.assert_quiet()
        [body] = self.on(SHA3)
        self.assertIn(f"**確かめていない**（`{SHA3[:12]}`）。2026-12-21 の検証（`{SHA2[:12]}`）では、直っていた（動かして確かめた）。\n",
                      body)
        self.assertEqual(self.publish_triage()["result"], "current")
        self.assertEqual(len(self.triage()), 1)

    def test_a_pr_without_any_finding_gets_no_report(self):
        self.verify(SHA1)
        self.assert_quiet()
        self.assertEqual(self.publish_triage()["why"], "the newest run lists no finding, new or past")
        self.assertEqual(self.reports(), [])

    def test_a_finding_nobody_checked_or_a_declined_one_raised_again_gets_the_report(self):
        self.decline()
        self.verify_later(SHA2, 21, self.past(SPLIT, "not_checked"))
        self.assert_quiet()
        self.verify_later(SHA3, 22, findings=[(SPLIT, "suggestion")])
        self.assert_quiet()
        self.assertEqual((len(self.on(SHA2)), len(self.on(SHA3))), (1, 1))

    def test_a_first_run_waits_for_the_round_of_its_worker(self):
        self.verify(SHA1, (CRASH, "blocking"))
        [ev] = self.events()
        self.assertEqual(ev["kind"], "verifier")
        self.assertIn("1 finding(s) wait for a worker", self.publish_triage()["why"])
        self.assertEqual(self.reports(), [])

    def assert_reported_while_the_new_one_waits(self, event_kind):
        self.verify_later(SHA2, 21, self.past(SPLIT, "resolved"), findings=[(CRASH, "blocking")])
        self.assertEqual([e["kind"] for e in self.events()], [event_kind])
        [body] = self.on(SHA2)
        self.assertIn("指摘 2 件のうち、見送り 1 件（指摘1）、扱いの記録がない 1 件（指摘2）。", body)
        self.assertIn(f"- **検証で確かめた結果**: **直っている**（動かして確かめた、`{SHA2[:12]}`）。\n", body)
        self.assertIn(f"## 指摘2. {CRASH}\n\n- **対応**: **扱いの記録がない**。直すか見送るかを、誰かが決めた記録がない。\n"
                      f"- **検証で確かめた結果**: 2026-12-21 の検証（`{SHA2[:12]}`）が指摘した。その後の検証はまだない。\n", body)

    def test_past_findings_get_the_report_while_a_new_one_waits_for_a_worker(self):
        self.decline()
        self.assert_reported_while_the_new_one_waits("verifier")

    def test_past_findings_get_the_report_at_a_round_limit(self):
        self.decline()
        self.assert_quiet()
        self.edit_state("rounds.json", lambda d: [e["rounds"].update(verifier=99) for e in d["prs"].values()])
        self.assert_reported_while_the_new_one_waits("limit_reached")

    def test_solved_findings_nobody_recorded_get_the_report(self):
        self.verify(SHA1, (SPLIT, "suggestion"))
        self.verify_later(SHA2, 21, self.past(SPLIT, "resolved"))
        self.assert_quiet()
        self.assertEqual(len(self.on(SHA2)), 1)

    def test_a_finding_raised_again_with_another_severity_says_so(self):
        self.decline()
        self.verify_later(SHA2, 21, findings=[(SPLIT, "blocking")])
        self.verify_later(SHA3, 22, self.past(SPLIT, "remains"))
        changed = "最初はマージを止めない指摘で、その後の検証でマージを止める指摘になった。"
        self.publish_triage()
        self.assertIn(f"**まだ残っている**（動かして確かめた、`{SHA3[:12]}`）。{changed}\n", self.on(SHA3)[-1])

    def test_only_the_newest_verified_commit_gets_the_report(self):
        self.decline()
        self.verify_later(SHA3, 22, self.past(SPLIT, "remains"))
        self.verify_later(SHA2, 21, self.past(SPLIT, "remains"))
        self.assert_quiet()
        self.assertEqual(self.on(SHA2), [])
        self.assertEqual(self.publish_triage()["target_sha"], SHA3)

    def test_the_standing_report_follows_the_config_and_a_failure_is_tried_again(self):
        self.decline()
        self.verify_later(SHA2, 21, self.past(SPLIT, "remains"))
        for extra in ({}, {"publish_pr_artifact": "true", "exclude": {"branches": ["*"]}},
                      {"publish_pr_artifact": "true", "actions": {"verifier": "ignore"}}):
            self.configure(**extra)
            self.assert_quiet()
        self.assertEqual(self.on(SHA2), [])
        self.configure()
        self.assertEqual(self.publish_triage(), {
            "result": "nothing", "why": "the config lacks publish_pr_artifact: true or verifier_artifacts_dir"})
        self.configure(publish_pr_artifact="true")
        self.write_fixture(dict(self.fx, fail_put={"exit": 1, "stderr": "HTTP 503"}))
        self.assertIn("HTTP 503", self.publish_triage(code=1)["why"])
        self.write_fixture(dict(self.fx, fail_put=None))
        self.assertEqual(self.publish_triage()["result"], "published")
        self.assertEqual(json.loads(self.state_py("publish-triage", "--repo", REPO, "--pr", "9").stdout)["result"], "nothing")
        self.state_py("publish-triage", "--repo", REPO, code=2)

    # ------------------------------------------------------------ the report and the answer

    def test_an_open_question_leads_the_report_until_it_is_answered(self):
        self.verify(SHA1, (CRASH, "blocking"), (RENAME, "suggestion"), spec=SPEC)
        self.round([question(CRASH)], [record(RENAME)])
        report = self.reports()[-1]
        self.assertEqual(report["commit_oid"], PUSHED)
        body = report["body"]
        self.assertIn("**決めてほしいこと: 1 件。** 指摘 2 件のうち、直した 1 件、オーナーの判断待ち 1 件（指摘1）。", body)
        self.assertLess(body.index("### Q1. 空のカートの注文は"), body.index(f"## 指摘2. {RENAME}"))
        self.assertIn("\n対象の指摘: 指摘1\n", body)
        self.assertNotIn("## 決まったこと", body)

        out = json.loads(self.answer("Q1", "--option", "B", "--answer", "文言は\n短く").stdout)
        self.assertEqual((out["question"], out["option"], out["text"], out["records"], out["pr_artifact_published"]),
                         ("Q1", 1, "文言は\n短く", [], True))
        report = self.reports()[-1]
        self.assertEqual(report["commit_oid"], SHA1)
        self.assertIn("**決めてほしいこと: なし。**", report["body"])
        self.assertNotIn("## 決めてほしいこと", report["body"])
        self.assertRegex(report["body"], r"- \*\*答え\*\*（\d{4}-\d\d-\d\d \d\d:\d\d UTC）: \*\*B\. 理由を画面に出す\*\*\n"
                         "  - 選んだ後の仕様: 押すと理由が出る\n  - オーナーのことば: 文言は 短く\n")
        self.assertEqual(self.states(), {"Q1": "answered"})
        self.needs_you(code=1)

        self.answer("Q1", "--option", "A")
        [q] = self.questions()
        self.assertEqual((q["answer"]["option"], q["answer"]["text"]), (0, None))
        self.assertIn("**A. ボタンを押せなくする**", self.reports()[-1]["body"])

    def test_answer_question_refuses_what_it_cannot_record(self):
        self.verify(SHA1, (CRASH, "blocking"))
        self.round([question(CRASH)])
        before = self.logs()
        for qid, args in (("Q2", ["--option", "A"]), ("Q1", ["--option", "C"]), ("Q1", ["--option", ""]), ("Q1", []),
                          ("Q1", ["--answer", " "]), ("Q1", ["--option", "A", "--disposition", "fixed"]),
                          ("Q1", ["--disposition", "wontfix"]), ("Q1", ["--answer", "a", "--actor", "precheck"]),
                          ("Q1", ["--actor", "worker"]), ("Q1", ["--option", "A", "--actor", "worker"]),
                          ("Q1", ["--answer", "a", "--option", "A", "--actor", "worker"]),
                          ("Q1", ["--answer", "a", "--disposition", "wontfix", "--actor", "worker"])):
            with self.subTest(qid=qid, args=args):
                self.answer(qid, *args, code=2)
        self.assertEqual(self.logs(), before)

    def test_what_the_worker_does_after_an_answer_is_the_owners_decision(self):
        self.verify(SHA1, (CRASH, "blocking"), (RENAME, "suggestion"), (SPLIT, "suggestion"))
        self.round([question(CRASH, SPLIT)], [record(RENAME, reason="名前を直した。", detail="`a` から `b` へ")])

        def body():
            return self.reports()[-1]["body"]

        # Fixed before the owner answered, so the worker decided it.
        self.edit_log("verifier-triage.jsonl", lambda e: e.update(recorded_at="2026-12-20T00:00:00+00:00"))
        self.edit_log("verifier-questions.jsonl", lambda q: q.update(recorded_at="2026-12-20T00:00:00+00:00"))
        self.verify(SHA2, (SPLIT, "blocking"))
        self.round(records=[record(SPLIT)], sha=SHA2)
        self.edit_log("verifier-triage.jsonl", lambda e: e["disposition"] == "fixed" and e.update(
            recorded_at="2026-12-20T01:00:00+00:00"))
        self.answer("Q1", "--option", "B")
        self.verify(SHA3, (CRASH, "blocking"))
        self.round(records=[record(CRASH, reason="理由を出した。")], sha=SHA3)
        # A second answer, later than what the worker did, does not take the decision back.
        self.edit_log("verifier-questions.jsonl", lambda q: q["type"] == "answered" and q.update(
            recorded_at="2026-12-20T02:00:00+00:00"))
        self.edit_log("verifier-triage.jsonl", lambda e: e["target_sha"] == SHA3 and e.update(
            recorded_at="2026-12-20T03:00:00+00:00"))
        self.answer("Q1", "--option", "A")
        self.assertIn("指摘 3 件のうち、直した 3 件。AI の判断 2 件、オーナーの判断 1 件（指摘1）。番号は検証レポートと同じ。", body())
        self.assertIn(f"\n## 指摘1. {CRASH}\n\n- **対応**: **直した**（オーナーの判断: Q1 の答え、`{PUSHED[:12]}`）。理由を出した。\n", body())
        self.assertIn(f"\n## 指摘3. {SPLIT}\n\n- **対応**: **直した**（AI の判断、`{PUSHED[:12]}`）。", body())
        self.assertIn("- 指摘2: `src/cart.py:2`\n\n  > `a` から `b` へ\n", body())
        self.assertIn("、指摘1: オーナーに聞いた。Q1: 空のカートの注文は", body())

    def test_a_worker_closes_a_question_whose_subject_is_gone(self):
        self.verify(SHA1, (CRASH, "blocking"), (SPLIT, "suggestion"))
        self.round([question(CRASH, SPLIT)])
        out = json.loads(self.answer("Q1", "--answer", "注文の画面を消した", "--actor", "worker").stdout)
        self.assertEqual((out["actor"], out["records"]), ("worker", []))
        self.assertEqual(self.questions()[0]["answer"]["actor"], "worker")
        self.needs_you(code=1)
        body = self.reports()[-1]["body"]
        self.assertRegex(body, r"- \*\*聞く必要がなくなった\*\*（AI の判断、.* UTC）: 注文の画面を消した\n")
        self.assertIn("**決めてほしいこと: なし。** 指摘 2 件のうち、聞く必要がなくなった 2 件（指摘1、指摘2）。どれも AI の判断。", body)

        # What a worker records after that is the worker's decision.
        self.verify(SHA2, (CRASH, "blocking"))
        self.round(records=[record(CRASH)], sha=SHA2)
        body = self.reports()[-1]["body"]
        self.assertIn(f"## 指摘1. {CRASH}\n\n- **対応**: **直した**（AI の判断、", body)
        self.assertNotIn("オーナーの判断", body)

        # The owner may still answer, and then no worker may say otherwise.
        self.answer("Q1", "--answer", "直して")
        self.assertIn("the owner already answered Q1",
                      self.answer("Q1", "--answer", "a", "--actor", "worker", code=2).stderr)
        self.assertEqual(self.questions()[0]["answer"]["text"], "直して")

    def test_an_answer_saved_without_an_actor_is_the_owners(self):
        self.verify(SHA1, (CRASH, "blocking"))
        self.round([question(CRASH)])
        self.answer("Q1", "--option", "B")
        self.edit_log("verifier-questions.jsonl", lambda line: line.pop("actor", None))
        self.assertEqual(self.questions()[0]["answer"]["actor"], "owner")
        self.verify(SHA2, (CRASH, "blocking"))
        self.round(records=[record(CRASH)], sha=SHA2)
        self.assertIn("（オーナーの判断: Q1 の答え、", self.reports()[-1]["body"])

    def test_an_answer_that_declines_suppresses_the_blocking_finding(self):
        self.verify(SHA1, (CRASH, "blocking"), (SPLIT, "suggestion"))
        self.round([question(CRASH, SPLIT)])
        self.answer("Q1", "--option", "A", "--answer", "この PR では\n直さない", "--disposition", "wontfix")
        self.assertEqual([(e["fingerprint"], e["severity"], e["disposition"], e["actor"], e["reason"])
                          for e in self.triage()[2:]], [
            (fp(s), severity, "wontfix", "owner", "Q1: A. ボタンを押せなくする; この PR では 直さない")
            for s, severity in ((CRASH, "blocking"), (SPLIT, "suggestion"))])
        self.verify(SHA2, (CRASH, "blocking"), (SPLIT, "suggestion"))
        self.assert_quiet()

    def test_an_answer_alone_does_not_suppress_the_blocking_finding(self):
        self.verify(SHA1, (CRASH, "blocking"))
        self.round([question(CRASH)])
        self.answer("Q1", "--option", "B")
        self.verify(SHA2, (CRASH, "blocking"))
        self.assertEqual([e["kind"] for e in self.events()], ["verifier"])

    def test_a_failed_publish_keeps_what_was_recorded(self):
        self.verify(SHA1, (CRASH, "blocking"))
        self.write_fixture(dict(self.fx, fail_put={"exit": 1, "stderr": "HTTP 503"}))
        for r in (self.round([question(CRASH)]), self.answer("Q1", "--option", "B")):
            out = json.loads(r.stdout)
            self.assertFalse(out["pr_artifact_published"])
            self.assertIn("HTTP 503", out["pr_artifact_error"])
        self.assertEqual(self.states(), {"Q1": "answered"})

    def test_nothing_is_published_when_publishing_is_off(self):
        self.configure()
        self.verify(SHA1, (CRASH, "blocking"))
        for r in (self.round([question(CRASH)]), self.answer("Q1", "--option", "B")):
            self.assertNotIn("pr_artifact_published", json.loads(r.stdout))
        self.assertEqual(self.reports(), [])

    def test_the_report_of_the_precheck_leads_with_the_open_question(self):
        self.configure(publish_pr_artifact="true", round_limits={"verifier": "1"})
        self.verify(SHA1, (CRASH, "blocking"))
        self.assertEqual(self.precheck().returncode, 0)
        self.route_all()
        self.start_all()
        self.round([question(CRASH)])
        self.state_py("done", f"{REPO}#1", "--head-sha", SHA2)
        self.verify(SHA2, (SPLIT, "suggestion"))
        self.assert_quiet()
        body = self.reports()[-1]["body"]
        self.assertLess(body.index("### Q1. "), body.index(f"## 指摘2. {SPLIT}\n\n- **対応**: **未確認**。"))

    # ------------------------------------------------------------ when a question closes without an answer

    def test_asking_every_finding_again_closes_the_older_question(self):
        self.verify(SHA1, (CRASH, "blocking"), (SPLIT, "blocking"))
        self.round([question(CRASH, SPLIT)])
        self.verify(SHA2, (CRASH, "blocking"))
        self.round([question(CRASH, ask="もう一度聞きます。どう断りますか？")], sha=SHA2)
        self.assertEqual(self.states(), {"Q1": "open", "Q2": "open"})
        self.verify(SHA3, (SPLIT, "blocking"))
        self.round([question(SPLIT)], sha=SHA3)
        self.assertEqual(self.states(), {"Q1": "settled", "Q2": "open", "Q3": "open"})
        self.assertEqual(self.needs_you()[0]["questions"], ["Q2", "Q3"])
        self.assertNotIn("### Q1. ", self.reports()[-1]["body"])

    def test_an_answered_question_says_what_became_of_its_findings(self):
        self.verify(SHA1, (CRASH, "blocking"))
        self.round([question(CRASH)])
        self.answer("Q1", "--option", "B")

        def now():
            body = self.reports()[-1]["body"]
            return body.split("### Q1. ")[1].split("**指摘の今**: ")[1].splitlines()[0]

        self.assertEqual(now(), "指摘1 答えた後の記録がまだない")
        self.assertIn("**決めてほしいこと: なし。** 指摘 1 件のうち、答えた後の記録がまだない 1 件（指摘1）。番号は",
                      self.reports()[-1]["body"])
        self.verify(SHA2, (CRASH, "blocking"))
        self.round([question(CRASH, ask="もう一度聞きます。どう断りますか？")], sha=SHA2)
        self.assertEqual(now(), "指摘1 聞き直し中")
        self.record_as_owner(CRASH, "fixed", sha=SHA2)
        self.assertEqual(now(), "指摘1 直した")

    def test_a_later_record_of_every_finding_closes_the_question(self):
        self.verify(SHA1, (CRASH, "blocking"), (SPLIT, "suggestion"))
        self.record_as_owner(CRASH, "fixed", sha=SHA3)
        self.record_as_owner(SPLIT, "fixed", sha=SHA3)
        self.round([question(CRASH, SPLIT)])
        self.in_one_second()
        self.assertEqual(self.states(), {"Q1": "open"})
        self.record_as_owner(CRASH, "fixed")
        self.in_one_second()
        self.assertEqual(self.states(), {"Q1": "open"})
        self.record_as_owner(SPLIT, "wontfix")
        self.in_one_second()
        self.assertEqual(self.states(), {"Q1": "settled"})

    def test_a_question_whose_records_were_lost_is_asked_again(self):
        self.verify(SHA1, (CRASH, "blocking"))
        self.record_as_owner(CRASH, "fixed", sha=SHA3)
        kept = self.logs()[1]
        self.round([question(CRASH)])
        with open(os.path.join(self.state, "verifier-triage.jsonl"), "w", encoding="utf-8") as f:
            f.write(kept)
        self.in_one_second()
        self.assertEqual(self.states(), {"Q1": "open"})
        self.round([question(CRASH)])
        self.assertEqual(self.states(), {"Q1": "settled", "Q2": "open"})
        self.assertIn("オーナーの判断待ち 1 件（指摘1）", self.reports()[-1]["body"])

    # ------------------------------------------------------------ what older or broken state does

    def test_state_saved_before_questions_existed_still_works(self):
        self.verify(SHA1, (CRASH, "blocking"), (SPLIT, "suggestion"))
        self.write_old_needs_human(CRASH, "blocking")
        self.write_old_needs_human(SPLIT, "suggestion")
        self.assertIsNone(json.loads(self.state_py("show").stdout)["verifier_questions"])
        self.needs_you(code=1)
        self.verify(SHA2, (SPLIT, "suggestion"), (RENAME, "suggestion"))
        [ev] = self.events()
        self.assertEqual([f["summary"] for f in ev["detail"]["suggestions"]], [RENAME])

        r = self.round(records=[record(RENAME)], sha=SHA2)
        self.assertEqual(r.stderr, "")
        body = self.reports()[-1]["body"]
        self.assertIn("**決めてほしいこと: 2 件。** 指摘 3 件のうち、直した 1 件、オーナーの判断待ち 2 件（指摘1、指摘2）。", body)
        for number, summary in ((1, CRASH), (2, SPLIT)):
            self.assertIn(f"\n### 指摘{number}. {summary}\n\n古い相談\n", body)

        # Both were recorded for SHA1, so nothing is left there, and asking one now replaces the old record.
        self.round(sha=SHA1)
        r = self.round([question(CRASH)], sha=SHA1)
        self.assertEqual(r.stderr, "")
        self.assertIn("decision_ids", self.round([question(CRASH, decision_ids=["D1"])], sha=SHA1, code=2).stderr)
        body = self.reports()[-1]["body"]
        self.assertLess(body.index("### Q1. "), body.index(f"### 指摘2. {SPLIT}\n\n古い相談"))
        self.assertNotIn(f"### 指摘1. {CRASH}", body)
        self.assertNotIn("今の影響", self.needs_you()[1])

    def test_a_question_outlives_its_artifact(self):
        self.verify(SHA1, (CRASH, "blocking"), spec=SPEC)
        self.round([question(CRASH, decision_ids=["D1"])])
        os.remove(os.path.join(self.home, ARTIFACTS, f"example-org__example-app__1__{SHA1}.json"))
        self.assertIn("Q1. ", self.needs_you()[1])
        self.answer("Q1", "--option", "A")
        self.assertTrue(self.reports()[-1]["body"])

    def test_a_line_the_scripts_cannot_have_written_is_skipped(self):
        self.verify(SHA1, (CRASH, "blocking"))
        self.round([question(CRASH)])
        self.answer("Q1", "--option", "A")
        asked, answered = map(json.loads, self.logs()[0].splitlines())
        path = os.path.join(self.state, "verifier-questions.jsonl")
        bad = [{**asked, "id": "Q0"}, {**asked, "id": "Q2", "options": []}, {**asked, "id": "Q2", "schema_version": 2},
               {**asked, "id": "Q2", "type": "closed"}, asked, {**answered, "option": 9}, {**answered, "id": "Q7"},
               {**answered, "option": None}, {**answered, "actor": "precheck"}, {**answered, "actor": "worker"}, []]
        with open(path, "ab") as f:
            f.write(b"{broken\n\xff\xfe\n")
            f.write("".join(json.dumps(line) + "\n" for line in bad).encode())
        r = self.state_py("list-questions")
        self.assertEqual(r.stderr.count("skipping invalid verifier question line"), len(bad) + 2)
        [q] = json.loads(r.stdout)
        self.assertEqual((q["id"], q["answer"]["option"]), ("Q1", 0))


if __name__ == "__main__":
    base.unittest.main()
