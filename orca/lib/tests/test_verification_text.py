"""Tests the Japanese reports about a verified PR and its triage that verification_text renders."""
import os
import re
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from verification_artifacts import finding_fingerprint  # noqa: E402
from verification_text import render_verification_report, render_verification_triage  # noqa: E402

REPO = "example-org/example-app"
SHA1 = "1111111aaaaaaa"
SHA2 = "2222222bbbbbbb"
SHA3 = "3333333ccccccc"
FAILURE = "再現"


def decision(decision_id, kind, **overrides):
    return {
        "id": decision_id,
        "topic": f"{decision_id} の話題",
        "summary": f"{decision_id} の要約",
        "value": f"{decision_id} の値",
        "reason": f"{decision_id} の理由",
        "source": {"kind": kind, "ref": f"{decision_id} の記録"},
        **overrides,
    }


def finding(summary, severity="suggestion", **overrides):
    return {
        "id": "F1", "skill": "interrogate", "severity": severity, "file": "src/a.py", "line": 1, "summary": summary, "title": summary,
        "situation": "空の行があるとき", "impact": "取り込みが止まる", "proposed_fix": "空の行を飛ばす",
        "failure_path": f"{summary} の{FAILURE}", "decision_ids": [], **overrides,
    }


def spec(**overrides):
    return {"purpose": "空の行があっても取り込める。", "example": None, "note": None, "exceptions": [], "decisions": [],
            **overrides}


def artifact(**overrides):
    return {
        "schema_version": 1,
        "repo": REPO,
        "pr_number": 12,
        "pr_title": "空の行を飛ばす",
        "target_sha": SHA2,
        "created_at": "2026-12-21T10:00:00Z",
        "skills_run": ["interrogate"],
        "verdict": "pass",
        "spec": spec(),
        "production_impact": "なし。まだ公開していない。",
        "before_release": None,
        "checked": [{"by": "verifier", "text": "空の行を取り込んだ"}],
        "unchecked": [],
        "findings": [],
        "past_findings": [],
        **overrides,
    }


def past(summary, status="resolved", checked_by="verifier", **overrides):
    """The past_findings entry of finding(summary)."""
    source = finding(summary, **{k: v for k, v in overrides.items() if k == "file"})
    return {**{k: source[k] for k in ("title", "situation", "impact", "proposed_fix", "decision_ids")},
            "fingerprint": finding_fingerprint(source), "status": status, "checked_by": checked_by,
            "status_note": f"{summary}を見た", **{k: v for k, v in overrides.items() if k != "file"}}


def folds(report):
    """{title: body} of the folds."""
    parts = report.split("<details>\n<summary>")[1:]
    return dict(part.split("</details>")[0].split("</summary>", 1) for part in parts)


def visible(report):
    return "".join(part.split("</details>")[-1] for part in report.split("<details>"))


class VerificationReportTests(unittest.TestCase):
    def assert_order(self, text, *parts):
        self.assertEqual([p for p in parts if p not in text], [])
        self.assertEqual(sorted(parts, key=text.index), list(parts))

    def test_everything_the_owner_reads_comes_in_order(self):
        report = render_verification_report(artifact(
            before_release="本物のファイルを 1 つ取り込む。",
            spec=spec(
                example={"situation": "3 行のファイルを送る。", "steps": ["送る", "2 件できる"]},
                note="元のファイルは残る。",
                exceptions=[{"when": "文字でない", "what": "断る"}],
                decisions=[decision("D1", "ai")],
            ),
            unchecked=["1 GB を超えるファイル"],
            findings=[finding("止まる", decision_ids=["D1"])],
        ), [artifact(target_sha=SHA1, created_at="2026-12-20T10:00:00Z")])
        self.assert_order(
            report,
            f"# 検証レポート\n\n対象: [#12 空の行を飛ばす](https://github.com/{REPO}/pull/12)\n",
            "\n**結果: 合格。** 今回の指摘は、マージを止めるもの 0 件、止めないもの 1 件。\n",
            "\n**今の本番への影響: なし。** まだ公開していない。\n",
            "\n**リリース前に人が確かめること**: 本物のファイルを 1 つ取り込む。\n",
            "\n## この PR でできるようになること\n\n空の行があっても取り込める。\n\n例: 3 行のファイルを送る。\n\n"
            "1. 送る\n2. 2 件できる\n\n元のファイルは残る。\n",
            "<summary>うまくいかないときの動き（1件）</summary>",
            "\n## 指摘（1件、マージは止めない）\n",
            "\n### 指摘1. 止まる\n\n- **いつ起きるか**: 空の行があるとき\n- **何が起きるか**: 取り込みが止まる\n"
            "- **もとの決めごと**: D1 の要約（AI が決めた）\n- **直し方の案**: 空の行を飛ばす\n",
            "<summary>場所と再現の細部</summary>",
            "<summary>この PR の決めごと（AI が決めた 1件）</summary>",
            "<summary>確かめたこと（1件）と、確かめていないこと（1件）</summary>",
            "<summary>検証の記録</summary>",
            "**過去の検証（1回）**",
        )
        self.assertNotIn("提案", report)
        self.assertNotIn(FAILURE, visible(report))

    def test_a_small_pr_has_no_empty_parts(self):
        report = render_verification_report(artifact())
        self.assertEqual([line for line in report.splitlines() if line.startswith("## ")],
                         ["## この PR でできるようになること"])
        self.assertEqual(list(folds(report)), ["確かめたこと（1件）と、確かめていないこと（0件）", "検証の記録"])
        for text in ("リリース前", "例:", "None"):
            self.assertNotIn(text, report)

    def test_the_first_sentence_of_the_impact_is_bold(self):
        for text, line in (
            ("なし。まだ公開していない。", "**今の本番への影響: なし。** まだ公開していない。"),
            ("None. It is not live yet.", "**今の本番への影響: None.** It is not live yet."),
            ("v1.5 の会員だけ。", "**今の本番への影響: v1.5 の会員だけ。**"),
            ("ない", "**今の本番への影響: ない**"),
            ("`a. b` が**止まる**。直す。", "**今の本番への影響: `a. b` が止まる。** 直す。"),
        ):
            with self.subTest(text=text):
                self.assertIn(f"\n{line}\n", render_verification_report(artifact(production_impact=text)))

    def test_blocking_findings_are_named_and_come_first(self):
        mixed = render_verification_report(artifact(findings=[
            finding("名前"), finding("壊れる", "blocking"), finding("重複")]))
        self.assertIn("**結果: 不合格。** 今回の指摘は、マージを止めるもの 1 件（指摘2）、止めないもの 2 件。", mixed)
        self.assert_order(mixed, "## マージを止める指摘（1件）", "### 指摘2. 壊れる", "## マージを止めない指摘（2件）",
                          "### 指摘1. 名前", "### 指摘3. 重複")
        for severity, heading in (("blocking", "## 指摘（2件、どれもマージを止める）"),
                                  ("suggestion", "## 指摘（2件、どれもマージは止めない）")):
            self.assertIn(heading, render_verification_report(
                artifact(findings=[finding("a", severity), finding("b", severity)])))

    def test_what_a_partial_run_covers_is_said(self):
        partial = {"review_mode": "incremental", "previous_sha": SHA1}
        self.assertIn("前回の検証からの変更分だけを検証した", render_verification_report(artifact(**partial)))
        merge = render_verification_report(artifact(**partial, skills_run=[]))
        self.assertIn("base ブランチの取り込みだけなので、検証は何も流していない", merge)
        self.assertNotIn("変更分だけ", merge)
        self.assertNotIn("だけなので", render_verification_report(artifact(review_mode="full", previous_sha=None)))

    def test_decisions_are_grouped_by_who_decided_ai_first(self):
        report = render_verification_report(artifact(
            spec=spec(decisions=[
                decision("D1", "owner", source={"kind": "owner", "ref": "[案] の記録", "url": "https://example.com/c/1",
                                                "date": "2026-12-01"}),
                decision("D2", "design"), decision("D3", "external"), decision("D4", "unknown"),
                decision("D5", "ai", summary="3 回までやり直す。"), decision("D6", "ai"),
            ]),
            findings=[finding("a", decision_ids=["D5", "D1", "D2"]), finding("b", decision_ids=["D5"])],
        ))
        fold = folds(report)["この PR の決めごと（AI が決めた 2件、誰が決めたか不明 1件、オーナーが決めた 1件、"
                             "設計書で決まっている 1件、外からの制約 1件）"]
        self.assert_order(
            fold,
            "**AI が決めたこと（2件）** 違うと思うものがあれば教えてください。\n\n- 3 回までやり直す（指摘1、指摘2）\n- D6 の要約\n",
            "**誰が決めたか不明なこと（1件）**\n\n- D4 の要約\n",
            "**オーナーが決めたこと（1件）**\n\n- D1 の要約（指摘1）\n",
            "**設計書で決まっていること（1件）**", "**外からの制約（1件）**",
            "**理由と出どころ**\n\n- **D5 の話題**: D5 の値\n  - 理由: D5 の理由\n  - 出どころ: D5 の記録\n",
            "- **D1 の話題**: D1 の値\n  - 理由: D1 の理由\n"
            "  - 出どころ: [\\[案\\] の記録](https://example.com/c/1)（2026-12-01）\n",
        )
        # The finding shows the closest decision, and the fold the others.
        self.assertIn("- **もとの決めごと**: 3 回までやり直す（AI が決めた）\n", visible(report))
        self.assertNotIn("D1 の要約", visible(report))
        self.assertIn("場所: `src/a.py:1`\n\nほかに関係する決めごと:\n\n"
                      "- D1 の要約（オーナーが決めた）\n- D2 の要約（設計書で決まっている）\n", report)

    def test_how_each_thing_was_checked_is_said(self):
        body = folds(render_verification_report(artifact(
            checked=[{"by": by, "text": by} for by in ("verifier", "pr_test", "code_read")], unchecked=["同時の取り込み"],
        )))["確かめたこと（3件）と、確かめていないこと（1件）"]
        for line in ("- verifier（検証で動かして確かめた）", "- pr_test（PR の自動テスト）", "- code_read（コードを読んだだけ）",
                     "- 同時の取り込み"):
            self.assertIn(f"{line}\n", body)

    def test_every_past_finding_of_every_run_comes_once_by_number(self):
        def run(sha, day, *findings):
            return artifact(target_sha=sha, created_at=f"2026-12-{day}T10:00:00Z", findings=list(findings),
                            review_mode="incremental")

        history = [
            run("4" * 14, 21, finding("四回目", line=9)),
            run(SHA3, 20, finding("三回目"), finding("二回出た", line=20)),
            run(SHA2, 19, finding("二回目")),
            # Before the report fields existed; its ids start at F1 again.
            {"schema_version": 1, "target_sha": SHA1, "created_at": "2026-12-18T19:00:00+09:00", "findings": [
                {"id": "F1", "skill": "interrogate", "file": "src/a.py", "line": 1, "summary": "二回出た"},
                {"id": "F2", "skill": "interrogate", "severity": "blocking", "file": "src/b.py", "summary": "長い " * 30}]},
        ]
        current = artifact(
            target_sha="5" * 14, created_at="2026-12-22T10:00:00Z", review_mode="incremental", previous_sha="4" * 14,
            spec=spec(decisions=[decision("D1", "ai")]), findings=[finding("今回", decision_ids=["D1"])],
            past_findings=[past("二回出た", decision_ids=["D1"]), past("長い " * 30, file="src/b.py", title="短い見出し"),
                           past("二回目", "remains", "code_read"), past("三回目", "not_checked", None),
                           past("四回目", checked_by="pr_test")])
        report = render_verification_report(current, [current, *history])
        self.assertIn("過去の指摘 5 件のうち、直っているもの 3 件、まだ残っているもの 1 件、"
                      "今回は確かめていないもの 1 件。\n", report)
        self.assertEqual(re.findall(r"^#+ (.+)$", visible(report), re.M)[2:], [
            "指摘（1件、マージは止めない）", "指摘6. 今回", "過去の指摘（5件）", "指摘1. 二回出た", "指摘2. 短い見出し",
            "指摘3. 二回目", "指摘4. 三回目", "指摘5. 四回目"])
        self.assert_order(
            report,
            "### 指摘1. 二回出た\n\n- **今の状態**: **直っている**（動かして確かめた）。二回出たを見た。\n"
            "- **いつ起きていたか**: 空の行があるとき\n- **何が起きていたか**: 取り込みが止まる\n"
            "- **もとの決めごと**: D1 の要約（AI が決めた）\n- **直し方の案**: 空の行を飛ばす\n"
            f"- **見つけた検証**: 2026-12-18T19:00:00+09:00 の検証（`{SHA1[:12]}`）。マージを止めない指摘だった。\n",
            "場所: `src/a.py:20`\n\n> 二回出た の再現\n",
            "- **今の状態**: **直っている**（動かして確かめた）。長い 長い", "マージを止める指摘だった。\n", "場所: `src/b.py`\n\nもとの要約: 長い 長い",
            "- **今の状態**: **まだ残っている**（コードを読んで確かめただけ）。二回目を見た。\n- **いつ起きるか**: 空の行があるとき\n- **何が起きるか**: ",
            "- **今の状態**: **今回は確かめていない**。三回目を見た。\n",
            "- **今の状態**: **直っている**（PR の自動テストで確かめた）。",
            "<summary>この PR の決めごと", "- D1 の要約（指摘1、指摘6）\n",
        )
        record = folds(report)["検証の記録"]
        self.assertIn(f"**過去の検証（4回）**\n\n- 2026-12-21 10:00 UTC、`{'4' * 12}`、前回からの差分、"
                      "マージを止める指摘 0 件、止めない指摘 1 件\n", record)
        self.assertIn(f"- 2026-12-18T19:00:00+09:00、`{SHA1[:12]}`、マージを止める指摘 1 件、止めない指摘 0 件\n", record)

    def test_the_result_warns_of_a_past_blocking_finding_nobody_saw_solved(self):
        old = artifact(target_sha=SHA1, created_at="2026-12-20T10:00:00Z",
                       findings=[finding("a", "blocking"), finding("b", "blocking"), finding("c")])

        def result(a, b, *findings):
            current = artifact(findings=list(findings), past_findings=[past("a", a), past("b", b), past("c", "remains")])
            return render_verification_report(current, [old]).split("\n")[4]

        self.assertTrue(result("resolved", "resolved").startswith("**結果: 合格。** 今回の指摘は、マージ"))
        self.assertTrue(result("remains", "resolved").startswith(
            "**結果: 合格。ただし、マージを止める過去の指摘 1 件（指摘1）が残っている。** 今回の指摘は、マージ"))
        self.assertTrue(result("remains", "not_checked").startswith(
            "**結果: 合格。ただし、マージを止める過去の指摘 1 件（指摘1）が残っている。"
            "マージを止める過去の指摘 1 件（指摘2）を、今回は確かめていない。** 今回の指摘は、マージ"))
        self.assertTrue(result("not_checked", "resolved", finding("d", "blocking")).startswith(
            "**結果: 不合格。また、マージを止める過去の指摘 1 件（指摘1）を、今回は確かめていない。** 今回の指摘は、マージ"))

    def test_a_past_finding_nobody_checked_says_what_the_last_check_found(self):
        history = [
            artifact(target_sha=SHA2, created_at="2026-12-21T10:00:00Z", past_findings=[past("a", "not_checked", None)]),
            artifact(target_sha=SHA1, created_at="2026-12-20T10:00:00Z", past_findings=[past("a")]),
            artifact(target_sha=SHA3, created_at="2026-12-19T10:00:00Z", findings=[finding("a", "blocking")]),
        ]
        current = artifact(target_sha="4" * 14, created_at="2026-12-22T10:00:00Z", skills_run=[],
                           past_findings=[past("a", "not_checked", None, status_note=None)])
        report = render_verification_report(current, history)
        self.assertIn("を、今回は確かめていない（前に確かめたときは直っていた）。** ", report)
        self.assertIn("- **今の状態**: **今回は確かめていない**。base ブランチの取り込みだけなので、検証を流していない。"
                      f"2026-12-20 の検証（`{SHA1[:12]}`）では、直っていた（動かして確かめた）。\n", report)
        # A later run raised it again, so that check no longer counts.
        raised = artifact(target_sha=SHA2, created_at="2026-12-21T10:00:00Z", findings=[finding("a", "blocking")])
        self.assertNotIn("前に確かめたとき", render_verification_report(current, [raised, *history[1:]]))

        # A finding this run did check says only what this run saw.
        current["past_findings"] = [past("a", "remains")]
        self.assertNotIn("2026-12-20 の検証（", render_verification_report(current, history))

    def test_only_when_every_unchecked_blocking_finding_was_solved_the_result_says_so(self):
        old = artifact(target_sha=SHA1, created_at="2026-12-19T10:00:00Z",
                       findings=[finding("a", "blocking"), finding("b", "blocking")])
        checked = artifact(target_sha=SHA3, created_at="2026-12-20T10:00:00Z", past_findings=[past("a"), past("b", "remains")])
        current = artifact(past_findings=[past("a", "not_checked", None), past("b", "not_checked", None)])
        report = render_verification_report(current, [checked, old])
        self.assertIn("2 件（指摘1、指摘2）を、今回は確かめていない。** ", report)
        self.assertNotIn("前に確かめたとき", report)

    def test_a_saved_status_or_finding_of_another_shape_does_not_stop_the_report(self):
        entry = past("a")
        statuses = ({**entry, "status": "fixed"}, {**entry, "status": ["resolved"]}, {**entry, "checked_by": None},
                    {k: v for k, v in entry.items() if k != "checked_by"}, {**entry, "fingerprint": []})
        old = artifact(target_sha=SHA1, created_at="2026-12-19T10:00:00Z", findings=[
            {"source": "interrogate", "path": "src/a.py", "title": "a"}])
        for status in statuses:
            history = [artifact(target_sha=SHA3, created_at="2026-12-20T10:00:00Z", past_findings=[status]), old]
            report = render_verification_report(artifact(past_findings=[past("a", "not_checked", None)]), history)
            self.assertIn("- **今の状態**: **今回は確かめていない**。aを見た。\n", report)
            self.assertIn("場所: `src/a.py`\n", report)

    def test_a_past_finding_says_how_each_run_weighed_it(self):
        history = [artifact(target_sha=SHA3, created_at="2026-12-20T10:00:00Z", findings=[finding("a")]),
                   artifact(target_sha=SHA1, created_at="2026-12-19T10:00:00Z", findings=[finding("a", "blocking")])]
        self.assertIn(f"- **見つけた検証**: 2026-12-19 の検証（`{SHA1[:12]}`）。マージを止める指摘だった。"
                      "その後の検証では、マージを止めない指摘になった。\n",
                      render_verification_report(artifact(past_findings=[past("a")]), history))

    def test_the_findings_of_a_decision_come_by_number(self):
        names = [f"n{i}" for i in range(1, 11)]
        old = artifact(target_sha=SHA1, created_at="2026-12-19T10:00:00Z", findings=[finding(n) for n in names])
        report = render_verification_report(artifact(spec=spec(decisions=[decision("D1", "ai")]), past_findings=[
            past(n, decision_ids=["D1"] if n in ("n2", "n10") else []) for n in names]), [old])
        self.assertIn("- D1 の要約（指摘2、指摘10）\n", report)

    def test_the_report_names_the_triage_only_when_a_finding_still_stands(self):
        old = artifact(target_sha=SHA1, created_at="2026-12-19T10:00:00Z", findings=[finding("a")])
        solved = artifact(target_sha=SHA3, created_at="2026-12-20T10:00:00Z", past_findings=[past("a")])
        for history, now, findings, named in (
            ([old], past("a"), [], False),
            ([old], past("a", "remains"), [], True),
            ([old], past("a", "not_checked", None), [], True),
            ([solved, old], past("a", "not_checked", None), [], False),
            ([old], past("a"), [finding("b")], True),
        ):
            report = render_verification_report(artifact(findings=findings, past_findings=[now]), history)
            self.assertIn("前の検証で見つけて、今回の指摘には載っていないもの。", report)
            self.assertEqual("指摘の仕分け" in report, named)

    def test_what_costs_users_money_by_design_comes_first_from_the_table(self):
        def shown(*losses):
            rows = [{"when": f"w{i}", "what": f"d{i}", **loss} for i, loss in enumerate(losses, 1)]
            report = render_verification_report(artifact(spec=spec(exceptions=rows)))
            before, after = visible(report).split("## この PR でできるようになること")
            self.assertNotIn("お金", after)
            self.assertIn("**結果: 合格。** 今回の指摘は、マージを止めるもの 0 件、止めないもの 0 件。\n", before)
            return "".join(before.partition(heading)[1:]).strip(), report

        heading = "**利用者のお金に損が出る動き（設計どおり）**"
        self.assertNotIn("お金", shown({}, {"money_loss": None})[1])
        text, report = shown({"money_loss": None}, {"money_loss": "二重に払う。後で返金する。"})
        self.assertEqual(text, f"{heading}\n\n- **いつ**: w2 → 二重に払う。後で返金する。")
        self.assertIn("| w1 | d1 |\n| w2 | d2<br>（利用者のお金に損が出る） |\n", report)
        lines = "- **いつ**: w1 → 損1\n- **いつ**: w2 → 損2"
        self.assertEqual(shown(*({"money_loss": f"損{i}"} for i in range(1, 3)))[0], f"{heading}\n\n{lines}")
        for count in (3, 4):
            self.assertEqual(
                shown(*({"money_loss": f"損{i}"} for i in range(1, count + 1)))[0],
                f"{heading} ほかの {count - 2} 件は、下の「うまくいかないときの動き」の表にある。\n\n{lines}")
        self.assertEqual(shown({"when": "*印の\n注文 <b>", "money_loss": "</details> 損"})[0],
                         f"{heading}\n\n- **いつ**: *印の 注文 <\u200bb> → <\u200b/details> 損")

    def test_a_run_of_the_same_commit_is_no_history(self):
        current = artifact()
        for history in ((), [current]):
            self.assertNotIn("過去の検証", render_verification_report(current, history))
        self.assertNotIn("今回は出ていない", render_verification_report(current, [current, artifact(target_sha=SHA1)]))

    def test_text_cannot_break_what_is_around_it(self):
        hostile = finding("stops\nhalfway", title="stops halfway", situation="an empty\nline", impact="</details> it stops",
                          failure_path="</details>\n```python\nboom()")
        old = {**hostile, "summary": "</summary> gone\n# x", "file": "src/b.py"}
        report = render_verification_report(
            artifact(
                pr_title="[WIP] `a[0]` を ] 直す <b>",
                spec=spec(purpose="``` を書いても続く", exceptions=[{"when": "a | b\nc", "what": "</details>"}],
                          decisions=[decision("D1", "ai", summary="# 見出しでない", reason="a\n\nb")]),
                checked=[{"by": "verifier", "text": "a\n\nb </details>"}],
                findings=[hostile],
                past_findings=[past(old["summary"], file="src/b.py", title="<table>", status_note="</details> x")],
            ),
            [artifact(target_sha=SHA1, created_at="2026-12-20T10:00:00Z", findings=[old])],
        )
        self.assertIn(r"[#12 \[WIP\] `a[0]` を \] 直す &lt;b>](https://github.com/", report)
        self.assertIn("### 指摘2. stops halfway\n", report)
        self.assertIn("- **いつ起きるか**: an empty line\n", report)
        self.assertIn("> ```python\n> boom()\n\n</details>", report)
        self.assertIn("| a \\| b<br>c | <\u200b/details> |", report)
        self.assertIn("\n\\``` を書いても続く\n", report)
        self.assertIn("\n- \\# 見出しでない\n", report)
        self.assertIn("### 指摘1. <\u200btable>\n\n- **今の状態**: **直っている**（動かして確かめた）。<\u200b/details> x。\n", report)
        self.assertIn("場所: `src/b.py:1`\n\nもとの要約: <\u200b/summary> gone # x\n\n> <\u200b/details>\n", report)
        self.assertEqual(report.count("<details>"), report.count("</details>"))
        self.assertEqual(report.count("<summary>"), report.count("</summary>"))

    def test_html_in_text_is_shown_and_code_is_left_as_it_is(self):
        cases = {
            "<?php の設定": "<_?php の設定",
            "<s> と <table> と <![CDATA[": "<_s> と <_table> と <_![CDATA[",
            "`<details>` と a < b と x<=1": "`<_details>` と a < b と x<=1",
            "<https://example.com/a>": "<https://example.com/a>",
            "2026. の予定": "2026\\. の予定",
            "---": "\\---",
        }
        for text, shown in cases.items():
            with self.subTest(text=text):
                self.assertIn(f"\n{shown}\n", self.shown(artifact(spec=spec(purpose=text))))
        report = self.shown(artifact(findings=[finding("a", failure_path="  ```\n<b>\n  ```\n</details>",
                                                       file="src/`</details>`\n.py")]))
        self.assertIn(">   ```\n> <_b>\n>   ```\n> <_/details>\n", report)
        self.assertIn("src/`<_/details>` .py:1`", report)
        self.assertIn("影響: <_table> が出る。**", self.shown(artifact(production_impact="<**table> が出る。")))
        row = [{"when": "a\nb", "what": "<br>"}]
        self.assertIn("| a<br>b | <br> |", self.shown(artifact(spec=spec(exceptions=row))))

    def shown(self, current, history=()):
        """The report with the zero-width space that stops HTML as _."""
        return render_verification_report(current, history).replace("\u200b", "_")

    def test_findings_come_by_number(self):
        old = artifact(target_sha=SHA1, created_at="2026-12-20T10:00:00Z", findings=[finding("a")])
        report = render_verification_report(artifact(findings=[finding("b"), finding("a")]), [old])
        self.assertLess(report.index("### 指摘1. a\n"), report.index("### 指摘2. b\n"))


class VerificationTriageTests(unittest.TestCase):
    def render(self, records, questions=()):
        """The triage of findings a, b, ..., which have the numbers 1, 2, ..."""
        entries = [{"recorded_at": "2026-12-21T10:00:00Z", "target_sha": SHA1, "disposition": "wontfix",
                    "actor": "worker", "reason": "理由", "commit_sha": None, "detail": None, **r} for r in records]
        return render_verification_triage(
            REPO, 12, "", entries, [(q, {}) for q in questions],
            lambda fp, _: {"number": ord(fp) - ord("a") + 1, "file": "src/a.py", "line": 1, "summary": f"要約 {fp}"})

    def test_findings_come_by_number_and_a_reason_starts_no_block(self):
        triage = self.render([{"fingerprint": "b", "reason": "# x </details>"}, {"fingerprint": "a", "reason": "<?php"}])
        self.assertIn("## 指摘1. 要約 a\n\n**見送り**（AI の判断）\n\n<\u200b?php\n\n## 指摘2. 要約 b\n\n"
                      "**見送り**（AI の判断）\n\n\\# x <\u200b/details>\n", triage)

    def test_a_record_follows_the_newest_answer_given_until_its_second(self):
        def answered(qid, at):
            return {"id": qid, "ask": "？", "target_sha": SHA1, "state": "answered", "undecided": [],
                    "owner_answered_at": at, "examples": [{"findings": ["a"]}],
                    "answer": {"recorded_at": at, "option": None, "text": "直す", "actor": "owner"}}

        questions = [answered("Q3", "2026-12-21T10:00:01Z"), answered("Q2", "2026-12-21T19:00:00+09:00"),
                     answered("Q1", "2026-12-21T09:00:00Z")]
        self.assertIn("**見送り**（オーナーの判断: Q2 の答え）", self.render([{"fingerprint": "a"}], questions))
        self.assertIn("**見送り**（AI の判断）", self.render([{"fingerprint": "a"}], questions[:1]))


if __name__ == "__main__":
    unittest.main()
