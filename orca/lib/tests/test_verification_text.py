"""Tests the Japanese reports about a verified PR and its triage that verification_text renders."""
import os
import re
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from verification_artifacts import finding_fingerprint  # noqa: E402
from verification_text import (  # noqa: E402
    render_needs_you,
    render_verification_report,
    render_verification_triage,
)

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
        "situation": "空の行があるとき", "impact": "取り込みが止まる", "cause": "空の行も数に入れる",
        "proposed_fix": "空の行を飛ばす",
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
    return {"fingerprint": finding_fingerprint(source), "status": status, "checked_by": checked_by,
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
            "\n## 指摘（1件、マージは止めない）\n",
            "\n### 指摘1. 止まる\n\n- **いつ起きるか**: 空の行があるとき\n- **何が起きるか**: 取り込みが止まる\n"
            "- **原因**: 空の行も数に入れる\n- **もとの決めごと**: D1 の要約（AI が決めた）\n- **直し方の案**: 空の行を飛ばす\n",
            "<summary>場所と再現の細部</summary>",
            "\n## 検証の記録（2回）\n",
        )
        self.assertNotIn("提案", report)
        self.assertNotIn(FAILURE, visible(report))
        # These stay in the JSON only.
        for text in ("断る", "D1 の理由", "空の行を取り込んだ", "1 GB を超えるファイル"):
            self.assertNotIn(text, report)

    def test_a_small_pr_has_no_empty_parts(self):
        report = render_verification_report(artifact())
        self.assertEqual([line for line in report.splitlines() if line.startswith("## ")],
                         ["## この PR でできるようになること", "## 検証の記録（1回）"])
        self.assertEqual(folds(report), {})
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

    def test_a_finding_shows_the_closest_decision_and_folds_the_others(self):
        report = render_verification_report(artifact(
            spec=spec(decisions=[decision("D1", "owner"), decision("D2", "design"), decision("D3", "external"),
                                 decision("D4", "unknown"), decision("D5", "ai", summary="3 回までやり直す。")]),
            findings=[finding("a", decision_ids=["D5", "D1", "D2", "D3", "D4"])]))
        self.assertIn("- **もとの決めごと**: 3 回までやり直す（AI が決めた）\n", visible(report))
        self.assertNotIn("D1 の要約", visible(report))
        self.assertIn("場所: `src/a.py:1`\n\nほかに関係する決めごと:\n\n- D1 の要約（オーナーが決めた）\n"
                      "- D2 の要約（設計書で決まっている）\n- D3 の要約（外からの制約）\n- D4 の要約（誰が決めたか不明）\n", report)

    def test_every_run_has_a_row_newest_first(self):
        history = [
            artifact(target_sha=SHA3, created_at="2026-12-20T10:00:00Z", review_mode="incremental", skills_run=[]),
            artifact(target_sha="4" * 14, created_at="2026-12-19T10:00:00Z", review_mode="full", verdict="fail",
                     findings=[finding("a", "blocking"), finding("b"), finding("c")]),
            # Before most fields existed, and one with values of another shape.
            {"schema_version": 1, "target_sha": SHA1, "created_at": "2026-12-18T19:00:00+09:00"},
            {"schema_version": 1, "target_sha": SHA1, "created_at": "2026-12-17T10:00:00Z", "verdict": ["fail"],
             "review_mode": {}}]
        current = artifact(review_mode="incremental", previous_sha=SHA3, past_findings=[past(s) for s in "abc"])
        self.assertTrue(render_verification_report(current, [current, *history]).endswith(
            "\n## 検証の記録（5回）\n\n"
            "| 日時 | コミット | 範囲 | 結果 | マージを止める指摘 | 止めない指摘 |\n| --- | --- | --- | --- | --- | --- |\n"
            f"| 2026-12-21 10:00 UTC（今回） | `{SHA2[:12]}` | 前回からの差分 | 合格 | 0 | 0 |\n"
            f"| 2026-12-20 10:00 UTC | `{SHA3[:12]}` | なし（base の取り込みだけ） | 合格 | 0 | 0 |\n"
            f"| 2026-12-19 10:00 UTC | `{'4' * 12}` | PR 全体 | 不合格 | 1 | 2 |\n"
            f"| 2026-12-18T19:00:00+09:00 | `{SHA1[:12]}` | - | - | 0 | 0 |\n"
            f"| 2026-12-17 10:00 UTC | `{SHA1[:12]}` | - | - | 0 | 0 |\n"))

    def test_every_past_finding_of_every_run_comes_once_by_number_as_it_was_found(self):
        def run(sha, day, *findings, **fields):
            return artifact(target_sha=sha, created_at=f"2026-12-{day}T10:00:00Z", findings=list(findings), **fields)

        long = "長い " * 30
        history = [
            run("4" * 14, 21, finding("四回目", line=9)),
            run(SHA3, 20, finding("三回目"), finding("二回出た", "suggestion", line=20, situation="後の状況", cause="後の原因",
                                                     failure_path="後の再現", title="後の見出し", decision_ids=["D1"]),
                spec=spec(decisions=[decision("D1", "owner", summary="後の決めごと")])),
            run(SHA2, 19, finding("二回目"), finding("二回出た", "blocking", decision_ids=["D1"]),
                spec=spec(decisions=[decision("D1", "ai")])),
            # Before the report fields existed; its ids start at F1 again.
            {"schema_version": 1, "target_sha": SHA1, "created_at": "2026-12-18T19:00:00+09:00", "findings": [
                {"id": "F1", "skill": "interrogate", "severity": "blocking", "file": "src/b.py", "summary": long}]},
        ]
        current = artifact(
            target_sha="5" * 14, created_at="2026-12-22T10:00:00Z",
            spec=spec(decisions=[decision("D1", "ai", summary="今の決めごと"), decision("D7", "design")]),
            findings=[finding("今回", decision_ids=["D1"])],
            past_findings=[past(long, "not_checked", None, file="src/b.py", title="短い見出し", situation="S",
                                impact="I", cause="C", proposed_fix="P", decision_ids=["D7"]),
                           past("二回目", "remains", "code_read"), past("二回出た"), past("三回目"), past("四回目")])
        report = render_verification_report(current, [current, *history])
        self.assertIn("過去の指摘は 5 件。\n", report)
        self.assertEqual(re.findall(r"^#+ (.+)$", visible(report), re.M)[2:], [
            "指摘（1件、マージは止めない）", "指摘6. 今回", "過去の指摘（5件）", "指摘1. 短い見出し", "指摘2. 二回目",
            "指摘3. 二回出た", "指摘4. 三回目", "指摘5. 四回目", "検証の記録（5回）"])
        self.assert_order(
            report,
            "どれも見つけた時点の内容で、その後どうなったかは「指摘の仕分け」にある。\n",
            f"### 指摘1. 短い見出し\n\n- **見つけた検証**: 2026-12-18T19:00:00+09:00 の検証（`{SHA1[:12]}`）。"
            "そのときは、マージを止める指摘だった。\n- **いつ起きるか**: S\n- **何が起きるか**: I\n- **原因**: C\n"
            "- **もとの決めごと**: D7 の要約（設計書で決まっている）\n- **直し方の案**: P\n",
            f"<summary>場所と再現の細部（`{SHA1[:12]}` の時点）</summary>\n\n場所: `src/b.py`\n\nもとの要約: 長い 長い",
            # Nothing of the run that raised it again, or of today's spec.
            f"### 指摘3. 二回出た\n\n- **見つけた検証**: 2026-12-19 の検証（`{SHA2[:12]}`）。そのときは、マージを止める指摘だった。\n"
            "- **いつ起きるか**: 空の行があるとき\n- **何が起きるか**: 取り込みが止まる\n- **原因**: 空の行も数に入れる\n"
            "- **もとの決めごと**: D1 の要約（AI が決めた）\n- **直し方の案**: 空の行を飛ばす\n",
            f"<summary>場所と再現の細部（`{SHA2[:12]}` の時点）</summary>\n\n場所: `src/a.py:1`\n\n> 二回出た の再現\n",
        )
        self.assertNotIn("後の", report)

    def test_the_past_findings_do_not_change_by_a_character_when_later_runs_see_them_differently(self):
        old = artifact(target_sha=SHA1, created_at="2026-12-19T10:00:00Z", spec=spec(decisions=[decision("D1", "ai")]),
                       findings=[finding("a", "blocking", decision_ids=["D1"]), finding("b", cause=None)])

        def section(history, *entries, **fields):
            report = render_verification_report(artifact(past_findings=list(entries), **fields), history)
            return report[report.index("## 過去の指摘"):report.index("## 検証の記録")]

        first = section([old], past("a", "remains"), past("b", "not_checked", None))
        self.assertIn("### 指摘2. b\n", first)
        self.assertEqual(first.count("**原因**"), 1)
        for word in ("直って", "残って", "確かめ", "見た"):
            self.assertNotIn(word, first)
        solved = artifact(target_sha=SHA3, created_at="2026-12-20T10:00:00Z", past_findings=[
            past("a", title="別", situation="別", impact="別", cause="別", proposed_fix="別", decision_ids=[]), past("b")])
        raised = artifact(target_sha="4" * 14, created_at="2026-12-20T11:00:00Z", past_findings=[past("b")],
                          findings=[finding("a", line=9, situation="別", decision_ids=[])])
        for history, entries, fields in (
            ([old], (past("a"), past("b", "remains", "pr_test")), {}),
            ([solved, old], (past("a", "not_checked", None), past("b", "not_checked", None)), {"skills_run": []}),
            ([raised, solved, old], (past("a", "remains"), past("b")), {"spec": spec(decisions=[decision("D1", "owner")])}),
        ):
            self.assertEqual(section(history, *entries, **fields), first)

    def test_a_decision_saved_before_it_had_a_summary_shows_its_topic_and_value(self):
        d1 = decision("D1", "ai")
        del d1["summary"]
        old = artifact(target_sha=SHA1, created_at="2026-12-19T10:00:00Z", spec={"decisions": [d1]},
                       findings=[finding("a", decision_ids=["D1", "D9"])])
        self.assertIn("- **もとの決めごと**: D1 の話題: D1 の値（AI が決めた）\n",
                      render_verification_report(artifact(past_findings=[past("a")]), [old]))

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

    def test_the_warning_goes_by_the_newest_severity_of_a_past_finding(self):
        first = artifact(target_sha=SHA1, created_at="2026-12-19T10:00:00Z", findings=[finding("a", "blocking"), finding("b")])
        again = artifact(target_sha=SHA3, created_at="2026-12-20T10:00:00Z", findings=[finding("a"), finding("b", "blocking")])
        report = render_verification_report(artifact(past_findings=[past("a", "remains"), past("b", "remains")]), [again, first])
        self.assertIn("ただし、マージを止める過去の指摘 1 件（指摘2）が残っている。", report)

    def test_an_unchecked_blocking_finding_the_last_check_saw_solved_is_named_so(self):
        history = [
            artifact(target_sha=SHA2, created_at="2026-12-21T10:00:00Z", past_findings=[past("a", "not_checked", None)]),
            artifact(target_sha=SHA1, created_at="2026-12-20T10:00:00Z", past_findings=[past("a")]),
            artifact(target_sha=SHA3, created_at="2026-12-19T10:00:00Z", findings=[finding("a", "blocking")]),
        ]
        current = artifact(target_sha="4" * 14, created_at="2026-12-22T10:00:00Z", skills_run=[],
                           past_findings=[past("a", "not_checked", None, status_note=None)])
        self.assertIn("を、今回は確かめていない（前に確かめたときは直っていた）。** ", render_verification_report(current, history))
        # A later run raised it again, so that check no longer counts.
        raised = artifact(target_sha=SHA2, created_at="2026-12-21T10:00:00Z", findings=[finding("a", "blocking")])
        self.assertNotIn("前に確かめたとき", render_verification_report(current, [raised, *history[1:]]))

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
        texts = {"situation": "S", "impact": "I", "cause": "C", "proposed_fix": "P"}
        for status in statuses:
            history = [artifact(target_sha=SHA3, created_at="2026-12-20T10:00:00Z", past_findings=[status]), old]
            report = render_verification_report(artifact(past_findings=[past("a", "not_checked", None, **texts)]), history)
            self.assertIn("### 指摘1. a\n", report)
            self.assertIn("場所: `src/a.py`\n", report)




    def test_everything_that_costs_users_money_by_design_comes_first(self):
        def shown(*losses):
            rows = [{"when": f"w{i}", "what": f"d{i}", **loss} for i, loss in enumerate(losses, 1)]
            report = render_verification_report(artifact(spec=spec(exceptions=rows)))
            before, after = report.split("## この PR でできるようになること")
            self.assertNotIn("お金", after)
            self.assertIn("**結果: 合格。** 今回の指摘は、マージを止めるもの 0 件、止めないもの 0 件。\n", before)
            return "".join(before.partition(heading)[1:]).strip()

        heading = "**利用者のお金に損が出る動き（設計どおり）**"
        self.assertEqual(shown({}, {"money_loss": None}), "")
        self.assertEqual(shown({"money_loss": None}, *({"money_loss": f"損{i}"} for i in range(2, 6))),
                         f"{heading}\n\n" + "\n".join(f"- **いつ**: w{i} → 損{i}" for i in range(2, 6)))
        self.assertEqual(shown({"when": "*印の\n注文 <b>", "money_loss": "</details> 損"}),
                         f"{heading}\n\n- **いつ**: *印の 注文 <\u200bb> → <\u200b/details> 損")

    def test_a_run_of_the_same_commit_is_no_history(self):
        current = artifact()
        for history in ((), [current]):
            self.assertIn("## 検証の記録（1回）", render_verification_report(current, history))

    def test_text_cannot_break_what_is_around_it(self):
        hostile = finding("stops\nhalfway", title="stops halfway", situation="an empty\nline", impact="</details> it stops",
                          failure_path="</details>\n```python\nboom()")
        old = {**hostile, "summary": "</summary> gone\n# x", "file": "src/b.py"}
        report = render_verification_report(
            artifact(
                pr_title="[WIP] `a[0]` を ] 直す <b>",
                spec=spec(purpose="``` を書いても続く", decisions=[decision("D1", "ai", summary="# 決め\n</details>")]),
                findings=[{**hostile, "cause": "# a\nb", "decision_ids": ["D1"]}],
                past_findings=[past(old["summary"], file="src/b.py")],
            ),
            [artifact(target_sha=SHA1, created_at="2026-12-20T10:00:00Z", findings=[{**old, "title": "<table>"}])],
        )
        self.assertIn(r"[#12 \[WIP\] `a[0]` を \] 直す &lt;b>](https://github.com/", report)
        self.assertIn("### 指摘2. stops halfway\n", report)
        self.assertIn("- **いつ起きるか**: an empty line\n", report)
        self.assertIn("> ```python\n> boom()\n\n</details>", report)
        self.assertIn("- **原因**: \\# a b\n- **もとの決めごと**: \\# 決め <\u200b/details>（AI が決めた）\n", report)
        self.assertIn("\n\\``` を書いても続く\n", report)
        self.assertIn("### 指摘1. <\u200btable>\n", report)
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

    def test_text_cannot_leave_its_cell_in_a_table(self):
        option = {"label": "a | b", "spec_after": "a\nb", "loses": "</details>", "recommended": True}
        comment = render_needs_you(REPO, 12, [({
            "id": "Q1", "ask": "？", "premise": [], "examples": [{"title": "t", "steps": []}], "common_spec": "",
            "options": [option], "recommend_reason": "r"}, {"purpose": "p", "production_impact": ""})], background=False)
        self.assertIn("| **A. a \\| b**（おすすめ） | a<br>b | <\u200b/details> |\n", comment)

    def shown(self, current, history=()):
        """The report with the zero-width space that stops HTML as _."""
        return render_verification_report(current, history).replace("\u200b", "_")

    def test_findings_come_by_number(self):
        old = artifact(target_sha=SHA1, created_at="2026-12-20T10:00:00Z", findings=[finding("a")])
        report = render_verification_report(artifact(findings=[finding("b"), finding("a")]), [old])
        self.assertLess(report.index("### 指摘1. a\n"), report.index("### 指摘2. b\n"))


class VerificationTriageTests(unittest.TestCase):
    def render(self, records, questions=(), artifacts=()):
        """The triage of findings a, b, ..., which have the numbers 1, 2, ..."""
        entries = [{"recorded_at": "2026-12-21T10:00:00Z", "target_sha": SHA1, "disposition": "wontfix",
                    "actor": "worker", "reason": "理由", "commit_sha": None, "detail": None, **r} for r in records]
        return render_verification_triage(
            REPO, 12, "", entries, [(q, {}) for q in questions],
            lambda fp, _: {"number": ord(fp) - ord("a") + 1, "file": "src/a.py", "line": 1, "summary": f"要約 {fp}"}
            if len(fp) == 1 else {"number": 1, "file": "src/a.py", "line": 1, "summary": "a"}, artifacts)

    def test_findings_come_by_number_and_a_reason_starts_no_block(self):
        triage = self.render([{"fingerprint": "b", "reason": "# x </details>"}, {"fingerprint": "a", "reason": "<?php"}])
        self.assertIn("## 指摘1. 要約 a\n\n- **対応**: **見送り**（AI の判断）。<\u200b?php\n\n## 指摘2. 要約 b\n\n"
                      "- **対応**: **見送り**（AI の判断）。\\# x <\u200b/details>\n", triage)

    def test_the_evidence_of_a_decline_cannot_break_what_is_around_it(self):
        run = {"command": "cat <<'E' | sh\n```\n</details>\nE", "wrong": "| `a` | ```` | <b>x</b> |", "right": "# </details>"}
        triage = self.render([
            {"fingerprint": "a", "grounds": {"step": "leaves_no_trace", "seen": "</details> を見た", "returns": "by_itself",
                                             "run": run}},
            {"fingerprint": "b", "grounds": {
                "step": "not_wrong", "seen": "<b>", "users": "# <table>", "operators": "- </details>", "other_code": "> x",
                "team_rules": ["<b>.md", "b.md"], "fix_places": {"now": 1, "later": 1, "why": "</details>"}}},
        ]).replace("\u200b", "_")
        self.assertIn("- **見送った理由**: 間違いの跡が残らない（放っておいても戻る）。<_/details> を見た\n", triage)
        self.assertIn("""- **動かしたもの**:

  ````
  cat <<'E' | sh
  ```
  <_/details>
  E
  ````

- **間違っていたときの出力**:

  `````
  | `a` | ```` | <_b>x<_/b> |
  `````

- **戻ったときの出力**:

  ```
  # <_/details>
  ```
""", triage)
        self.assertIn("- **利用者**: \\# <_table>\n- **運営**: \\- <_/details>\n- **ほかのコード**: \\> x\n"
                      "- **確かめたチームの決まり**: <_b>.md、b.md\n- **直す場所**: 今 1 か所、後で直すと 1 か所。<_/details>\n", triage)
        self.assertEqual((triage.count("<details>"), triage.count("</details>")), (3, 3))

    def test_what_the_runs_saw_comes_next_to_what_was_decided(self):
        """Everything the verification-report leaves out about a past finding."""
        found = artifact(target_sha=SHA1, created_at="2026-12-19T10:00:00Z", findings=[finding("a")])
        solved = artifact(target_sha=SHA3, created_at="2026-12-20T10:00:00Z", past_findings=[past("a", "resolved", "pr_test")])
        decided = [{"fingerprint": finding_fingerprint(finding("a"))}]

        def seen(*history, records=decided, **fields):
            newest = [artifact(target_sha="4" * 14, created_at="2026-12-22T10:00:00Z", **fields)] if fields else []
            [section] = self.render(records, artifacts=[*newest, *history]).split("## ")[1:]
            _, decision_line, *checked = section.split("<details>")[0].strip().split("\n- ")
            self.assertTrue(decision_line.startswith("**対応**: "), decision_line)
            [checked] = checked
            return checked.removeprefix("**検証で確かめた結果**: ")

        now, before = "4" * 12, f"2026-12-20 の検証（`{SHA3[:12]}`）では、直っていた（PR の自動テストで確かめた）。"
        for entry, history, text in (
            (past("a"), [found], f"**直っている**（動かして確かめた、`{now}`）。aを見た。"),
            (past("a", "remains", "code_read", status_note="見た。"), [solved, found],
             f"**まだ残っている**（コードを読んで確かめただけ、`{now}`）。見た。"),
            (past("a", "not_checked", None), [found], f"**確かめていない**（`{now}`）。aを見た。"),
            (past("a", "not_checked", None), [solved, found], f"**確かめていない**（`{now}`）。aを見た。{before}"),
            # A status of another shape is one nobody checked.
            (past("a", ["resolved"], status_note=None), [found], f"**確かめていない**（`{now}`）。"),
            (past("a", "resolved", None, status_note="# <b>"), [found], f"**確かめていない**（`{now}`）。\\# <\u200bb>。"),
        ):
            for records in (decided, []):  # nobody has to have recorded anything
                self.assertEqual(seen(*history, records=records, past_findings=[entry]), text)
        self.assertEqual(
            seen(solved, found, past_findings=[past("a", "not_checked", None, status_note=None)], skills_run=[]),
            f"**確かめていない**（`{now}`）。base ブランチの取り込みだけなので、検証を流していない。{before}")
        raised = f"2026-12-19 の検証（`{SHA1[:12]}`）が指摘した。"
        self.assertEqual(seen(found), f"{raised}その後の検証はまだない。")
        self.assertEqual(seen(found, findings=[]), f"{raised}その後の検証に、確かめた記録がない。")

    def test_a_finding_that_waits_for_the_owner_shows_what_the_runs_saw_too(self):
        a = finding_fingerprint(finding("a"))
        artifacts = [artifact(past_findings=[past("a")]),
                     artifact(target_sha=SHA1, created_at="2026-12-19T10:00:00Z", findings=[finding("a")])]
        checked = f"- **検証で確かめた結果**: **直っている**（動かして確かめた、`{SHA2[:12]}`）。aを見た。\n"
        self.assertIn(f"### 指摘1. a\n\n古い相談\n\n{checked}", self.render(
            [{"fingerprint": a, "disposition": "needs_human", "reason": "古い相談"}], artifacts=artifacts))
        asked = {"id": "Q1", "ask": "？", "target_sha": SHA1, "state": "answered", "undecided": [a],
                 "owner_answered_at": "2026-12-21T10:00:00Z", "examples": [{"findings": [a]}],
                 "answer": {"recorded_at": "2026-12-21T10:00:00Z", "option": None, "text": "直す", "actor": "owner"}}
        self.assertIn("## 指摘1. a\n\n- **対応**: **答えた後の記録がまだない**。上の「決まったこと」にある。\n" + checked,
                      self.render([], [asked], artifacts))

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
