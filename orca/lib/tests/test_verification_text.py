"""Tests the Japanese text about a verified PR that verification_text renders."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from verification_text import render_verification_report  # noqa: E402

SHA1 = "1111111aaaaaaa"
SHA2 = "2222222bbbbbbb"


def decision(decision_id, topic, kind, **source):
    return {
        "id": decision_id,
        "topic": topic,
        "value": f"{topic} value",
        "reason": f"{topic} reason",
        "source": {"kind": kind, "ref": f"{topic} record", **source},
    }


def artifact(**overrides):
    return {
        "schema_version": 1,
        "repo": "example-org/example-app",
        "pr_number": 12,
        "target_sha": SHA2,
        "created_at": "2026-12-21T10:00:00Z",
        "skills_run": ["interrogate"],
        "verdict": "pass",
        "spec": {"purpose": "Imports no longer stop at an empty line.", "flow": [], "decisions": []},
        "production_impact": "No customer uses the import yet.",
        "checked": [{"by": "verifier", "text": "Imported a file with an empty line"}],
        "unchecked": [],
        "findings": [],
        **overrides,
    }


class VerificationReportTests(unittest.TestCase):
    def test_undecided_decisions_come_before_the_decided_ones(self):
        report = render_verification_report(artifact(spec={
            "purpose": "Imports no longer stop at an empty line.",
            "flow": [],
            "decisions": [
                decision("D1", "Retries", "owner", url="https://example.com/c/1", date="2026-12-01"),
                decision("D2", "Timeout", "ai"),
                decision("D3", "Encoding", "design"),
                decision("D4", "Batch size", "unknown"),
            ],
        }))
        order = ["### オーナーがまだ決めていないこと", "| Timeout |", "| Batch size |",
                 "### 決定済みのこと", "| Retries |", "| Encoding |"]
        positions = [report.index(text) for text in order]
        self.assertEqual(positions, sorted(positions))
        self.assertIn("オーナーの決定（2026-12-01）<br>[Retries record](https://example.com/c/1) |", report)

    def test_a_small_pr_has_no_empty_tables(self):
        report = render_verification_report(artifact())
        self.assertIn("Imports no longer stop at an empty line.", report)
        self.assertIn("- Imported a file with an empty line（検証で確かめた）", report)
        for heading in ("### 全体の流れ", "### オーナーがまだ決めていないこと", "### 決定済みのこと"):
            self.assertNotIn(heading, report)

    def test_history_needs_another_commit_and_past_findings_need_a_finding(self):
        current = artifact()
        for history in ((), [current]):
            with self.subTest(history=history):
                self.assertNotIn("## 過去のコミットの検証", render_verification_report(current, history))
        report = render_verification_report(current, [current, artifact(target_sha=SHA1)])
        self.assertIn("## 過去のコミットの検証", report)
        self.assertNotIn("過去の指摘", report)

    def test_a_past_commit_shows_when_the_current_one_is_not_in_the_history(self):
        report = render_verification_report(artifact(review_mode="incremental", previous_sha=SHA1),
                                            [artifact(target_sha=SHA1)])
        self.assertIn("## 過去のコミットの検証", report)
        self.assertIn("下の「過去のコミットの検証」", report)
        alone = render_verification_report(artifact(review_mode="incremental", previous_sha=SHA1))
        self.assertNotIn("過去のコミットの検証", alone)

    def test_finding_text_cannot_break_the_heading_or_the_fold(self):
        finding = {
            "id": "F1", "skill": "interrogate", "severity": "blocking", "file": "src/a.py", "line": 1,
            "summary": "stops\nhalfway", "situation": "an empty\nline", "impact": "it stops", "decision_ids": [],
            "failure_path": "</details>\n```python\nboom()",
        }
        report = render_verification_report(artifact(findings=[finding]))
        self.assertIn("### F1. stops halfway\n", report)
        self.assertIn("- **いつ起きるか**: an empty line\n", report)
        self.assertEqual(report.count("<details>"), report.count("</details>"))
        self.assertIn("> ```python\n> boom()\n\n</details>", report)

    def test_history_cells_are_escaped(self):
        current = artifact()
        report = render_verification_report(current, [
            current,
            {
                "target_sha": "abc|def\n1234567",
                "created_at": "2026-12-20|10:00\nZ",
                "review_mode": "full",
                "skills_run": ["interrogate|s\n1"],
                "findings": [{
                    "id": "F|1\nx",
                    "severity": "blocking",
                    "file": "src/a|b.py",
                    "line": 7,
                    "summary": "bad | text\nline2",
                    "failure_path": "boom | path\nline3",
                }],
            },
            {"target_sha": SHA1, "created_at": "2026-12-19T10:00:00Z", "findings": "not-a-list"},
        ])
        self.assertIn(r"| 2026-12-20\|10:00<br>Z | `abc\|def<br>1234` | PR 全体 | 1 | 0 | interrogate\|s<br>1 |", report)
        self.assertIn(
            r"| `abc\|def<br>1234` | F\|1<br>x | マージ前に対応を決める | `src/a\|b.py:7` | bad \| text<br>line2 "
            r"| boom \| path<br>line3 |",
            report,
        )
        self.assertIn(f"| 2026-12-19T10:00:00Z | `{SHA1[:12]}` | - | 0 | 0 | なし |", report)


if __name__ == "__main__":
    unittest.main()
