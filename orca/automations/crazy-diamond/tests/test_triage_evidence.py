"""Behavior of what a decided finding needs before crazy-diamond settles it: the grounds of a worker's decline, and the
Orca item of a finding the owner sends to another PR. All of it goes through state.py and the precheck.
"""
import copy
import json
import os
import re

import test_crazy_diamond as base
from test_crazy_diamond import NOT_WRONG, REPO
from test_verifier_questions import CRASH, PUSHED, RENAME, SHA1, SHA2, SPLIT, QuestionHome, fp, record

SKILL = os.path.join(base.AUTOMATION, "skills", "crazy-diamond", "SKILL.md")
OUTPUT = "10:00 合計 1,000 円\n  10:01 合計 900 円  \n10:02 合計 1,000 円\n10:03 合計 900 円\n"
GONE = {
    "step": "leaves_no_trace",
    "seen": "一覧を開いたまま値段を変えると、1 分後に正しい合計に戻った。",
    "returns": "by_itself",
    "run": {"command": "python3 watch.py --minutes 3", "output_file": "run.log", "wrong": "10:01 合計 900 円",
            "right": "10:02 合計 1,000 円"},
}
DROP = object()


def changed(grounds, **changes):
    """grounds with other values. A key a__b is b in a, and DROP takes the key out."""
    grounds = copy.deepcopy(grounds)
    for path, value in changes.items():
        *parents, key = path.split("__")
        target = grounds
        for parent in parents:
            target = target[parent]
        if value is DROP:
            del target[key]
        else:
            target[key] = value
    return grounds


class EvidenceHome(QuestionHome):
    def setUp(self):
        super().setUp()
        self.write_output("run.log", OUTPUT)

    def write_output(self, name, text):
        path = os.path.join(self.home, name)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        return path

    def state_py(self, *args, code=0, **options):
        """A command run in the bot home, where a relative output_file is found."""
        r = self.run_script("state.py", *args, **{"cwd": self.home, **options})
        self.assertEqual(r.returncode, code, r.stdout + r.stderr)
        return r

    def record_triage(self, summary, disposition, *args, actor="worker", reason="why", sha=SHA1, code=0, **options):
        return self.state_py("record-triage", "--repo", REPO, "--pr", "1", "--target-sha", sha, "--artifact", "a.json",
                             "--fingerprint", fp(summary), "--disposition", disposition, "--actor", actor,
                             "--reason", reason, *args, code=code, **options)

    def grounds_file(self, grounds):
        return "--grounds-file", self.write_json("grounds.json", grounds)

    def body(self):
        return self.reports()[-1]["body"]


class GroundsTests(EvidenceHome):
    """The grounds of a worker's wontfix."""

    def assert_refused(self, grounds, *messages, reason="why"):
        """Both commands refuse the decline, say every message, and write nothing."""
        before = self.logs()
        one_round = self.round(records=[record(SPLIT, "wontfix", grounds=grounds, reason=reason)], code=2)
        alone = self.record_triage(SPLIT, "wontfix", *self.grounds_file(grounds), reason=reason, code=2)
        for message in messages:
            self.assertIn(f"records[0].grounds{message}", one_round.stderr)
            self.assertIn(f"--grounds-file{message}", alone.stderr)
        self.assertEqual(self.logs(), before)
        self.assertEqual(self.reports(), [])

    def test_a_decline_without_its_step_and_evidence_is_refused(self):
        self.verify(SHA1, (SPLIT, "suggestion"))
        without = record(SPLIT, "wontfix")
        del without["grounds"]
        for r, where in ((self.round(records=[without], code=2), "records[0].grounds"),
                         (self.round(records=[without], extra=["--dry-run"], code=2), "records[0].grounds"),
                         (self.record_triage(SPLIT, "wontfix", code=2), "--grounds-file")):
            self.assertIn(f"{where}: a worker's wontfix needs the step that allows it and its evidence", r.stderr)
            for name in ("not_wrong", "leaves_no_trace", "team_rules", "fix_places", "returns", "ask the owner"):
                self.assertIn(name, r.stderr)
        self.assertEqual(self.logs(), [None, None])
        cases = (
            ("rare", ": must be an object"),
            ({}, ".step: must be one of not_wrong, leaves_no_trace, got None"),
            (changed(NOT_WRONG, step="rare"), ".step: must be one of not_wrong, leaves_no_trace, got 'rare'"),
            (changed(NOT_WRONG, step=["not_wrong"]), ".step: must be one of"),
            (changed(NOT_WRONG, cost="big"), ": unknown key(s): cost"),
            (changed(NOT_WRONG, users=DROP, other_code=DROP), ": missing key(s): users, other_code"),
            (changed(NOT_WRONG, operators=" "), ".operators: must be a non-empty string"),
            (changed(NOT_WRONG, seen="画面を開いた。\n同じだった。"), ".seen: must be one line"),
            (changed(NOT_WRONG, team_rules=[]), ".team_rules: must have 1 or more items, got 0"),
            (changed(NOT_WRONG, team_rules=["AGENTS.md", ""]), ".team_rules[1]: must be a non-empty string"),
            (changed(NOT_WRONG, fix_places=2), ".fix_places: must be an object"),
            (changed(NOT_WRONG, fix_places__why=DROP), ".fix_places: missing key(s): why"),
            (changed(NOT_WRONG, fix_places__now=0), ".fix_places.now: must be a whole number of 1 or more, got 0"),
            (changed(NOT_WRONG, fix_places__later="2"), ".fix_places.later: must be a whole number of 1 or more"),
            (changed(NOT_WRONG, fix_places__now=True), ".fix_places.now: must be a whole number of 1 or more"),
            (changed(GONE, returns="by_hand"), ".returns: must be one of by_itself, by_release, got 'by_hand'"),
            (changed(GONE, users="利用者には見えない。"), ": unknown key(s): users"),
            (changed(GONE, run="ran it"), ".run: must be an object"),
            (changed(GONE, run__output_file=DROP), ".run: missing key(s): output_file"),
            (changed(GONE, run__command=""), ".run.command: must be a non-empty string"),
            (changed(GONE, run__right="a\nb"), ".run.right: must be one line"),
        )
        for grounds, message in cases:
            with self.subTest(message=message, grounds=grounds):
                self.assert_refused(grounds, message)

    def test_grounds_that_prove_nothing_are_refused_with_every_problem(self):
        self.verify(SHA1, (SPLIT, "suggestion"))
        cases = (
            (changed(NOT_WRONG, fix_places__later=3), [
                ".fix_places: a later fix touches more places (3) than one now (2), so step 1 does not allow the "
                "decline; go to step 3"]),
            (changed(NOT_WRONG, seen="あ" * 111, users="同じ。", fix_places__why="なし。", operators=" 呼び出し元は  2 つ、変わらない。",
                     other_code="呼び出し元は 2 つ、変わらない。"), [
                ".seen: at most 110 characters, got 111", ".users: at least 10 characters, got 3; say what you read or saw",
                ".fix_places.why: at least 10 characters, got 3", ".other_code: says the same as operators"]),
            (changed(NOT_WRONG, seen="画面の合計は 同じだった。"), [".seen: says the same as the reason"]),
            (changed(GONE, run__command=GONE["seen"]), [".run.command: says the same as seen"]),
        )
        for grounds, messages in cases:
            with self.subTest(messages=messages):
                self.assert_refused(grounds, *messages, reason="画面の合計は  同じだった。")

        # One round names the problems of all its records, a long reason with them.
        self.verify(SHA1, (SPLIT, "suggestion"), (RENAME, "suggestion"))
        r = self.round(records=[record(SPLIT, "wontfix", reason="a" * 111, grounds={}),
                                record(RENAME, "wontfix", grounds=changed(NOT_WRONG, users="同じ。"))], code=2)
        for message in ("records[0].reason: at most 110", "records[0].grounds.step: ", "records[1].grounds.users: "):
            self.assertIn(message, r.stderr)

    def test_the_quotes_of_a_run_must_be_in_its_saved_output(self):
        self.verify(SHA1, (SPLIT, "suggestion"))
        self.write_output("empty.log", " \n\n")
        self.write_output("one.log", "10:02 合計 1,000 円\n10:03 合計 900 円\n")
        cases = (
            (changed(GONE, run__output_file="missing.log"), ".run.output_file: cannot read 'missing.log'"),
            (changed(GONE, run__output_file="."), ".run.output_file: cannot read '.'"),
            (changed(GONE, run__output_file="empty.log"), ".run.output_file: 'empty.log' is empty"),
            (changed(GONE, run__wrong="合計 900 円"), ".run.wrong: must be a whole line of output_file, copied"),
            (changed(GONE, run__right="10:09 合計 1,000 円"), ".run.right: must be a whole line of output_file"),
            (changed(GONE, run__right="10:01 合計 900 円"), ".run: wrong and right are the same line"),
            (changed(GONE, run__right="10:00 合計 1,000 円"), ".run.right: must come after wrong in output_file"),
            (changed(GONE, run__output_file="one.log", run__wrong="10:03 合計 900 円"),
             ".run.right: must come after wrong in output_file"),
        )
        for grounds, message in cases:
            with self.subTest(message=message):
                self.assert_refused(grounds, message)

    def test_a_decline_with_its_evidence_is_saved_without_the_path_of_the_output(self):
        self.verify(SHA1, (SPLIT, "suggestion"), (RENAME, "suggestion"))
        saved = changed(GONE, run__output_file=DROP)
        records = [record(SPLIT, "wontfix", grounds=changed(GONE, seen=f" {GONE['seen']} "))]
        r = self.round(records=records, not_landed=[fp(RENAME)], extra=["--dry-run"])
        self.assertIn("the round is valid", r.stderr)
        self.assertEqual(self.logs(), [None, None])

        out = json.loads(self.round(records=records, not_landed=[fp(RENAME)]).stdout)
        self.assertEqual(out["records"][0]["grounds"], saved)
        absolute = changed(GONE, returns="by_release", run__output_file=os.path.join(self.home, "run.log"))
        self.record_triage(RENAME, "wontfix", *self.grounds_file(absolute), cwd="/")
        self.assertEqual([e["grounds"] for e in self.triage()], [saved, {**saved, "returns": "by_release"}])
        self.verify(SHA2, (SPLIT, "suggestion"), (RENAME, "suggestion"))
        self.assertEqual(self.assert_quiet().stderr, "")

    def test_the_examples_of_the_skill_are_accepted(self):
        with open(SKILL, encoding="utf-8") as f:
            section = f.read().split("### The grounds of a decline\n")[1].split("\n### ")[0]
        not_wrong, gone = map(json.loads, re.findall(r"```json\n(.*?)```", section, re.S))
        self.assertEqual(set(gone["run"]), set(GONE["run"]))
        self.verify(SHA1, (SPLIT, "suggestion"), (RENAME, "suggestion"))
        self.round(records=[record(SPLIT, "wontfix", grounds=not_wrong),
                            record(RENAME, "wontfix", grounds={**gone, "run": GONE["run"]})])

    def test_only_a_workers_decline_takes_grounds(self):
        self.verify(SHA1, (CRASH, "blocking"), (SPLIT, "suggestion"), (RENAME, "suggestion"))
        for disposition, more in (("fixed", {"commit_sha": PUSHED}), ("false_positive", {})):
            r = self.round(records=[record(SPLIT, disposition, grounds=NOT_WRONG, **more)], code=2)
            self.assertIn(f"records[0].grounds: only for a worker's wontfix, got '{disposition}' by 'worker'", r.stderr)
        for disposition in ("wontfix", "false_positive"):
            r = self.record_triage(SPLIT, disposition, *self.grounds_file(NOT_WRONG), actor="owner", code=2)
            self.assertIn(f"--grounds-file: only for a worker's wontfix, got '{disposition}' by 'owner'", r.stderr)
        with open(os.path.join(self.home, "grounds.json"), "w") as f:
            f.write("{broken")
        self.record_triage(SPLIT, "wontfix", "--grounds-file", os.path.join(self.home, "grounds.json"), code=2)
        self.record_triage(SPLIT, "wontfix", "--grounds-file", os.path.join(self.home, "none.json"), code=2)
        # The best evidence does not let a worker decline a blocking finding.
        r = self.record_triage(CRASH, "wontfix", *self.grounds_file(NOT_WRONG), code=2)
        self.assertIn("requires actor 'owner'", r.stderr)
        self.assertEqual(self.logs(), [None, None])

        self.record_triage(CRASH, "wontfix", actor="owner", reason="この画面はもう使わない。")
        self.assertIn(f"## 指摘1. {CRASH}\n\n- **対応**: **見送り**（オーナーの判断）。この画面はもう使わない。\n", self.body())
        self.assertNotIn("見送った理由", self.body())
        self.assertNotIn("見送りの証拠", self.body())
        self.assertNotIn("grounds", self.triage()[0])

    def test_the_report_says_which_step_allowed_the_decline_and_shows_the_evidence(self):
        self.verify(SHA1, (SPLIT, "suggestion"), (RENAME, "suggestion"), (CRASH, "suggestion"))
        self.round(records=[record(SPLIT, "wontfix", reason="計算をまとめる話。"),
                            record(RENAME, "wontfix", reason="古い合計が 1 分残る。", grounds=GONE),
                            record(CRASH, "wontfix", grounds=changed(GONE, returns="by_release"))])
        body = self.body()
        self.assertIn(f"""## 指摘1. {SPLIT}

- **対応**: **見送り**（AI の判断）。計算をまとめる話。
- **見送った理由**: 動きは間違わない。{NOT_WRONG['seen']}
- **検証で確かめた結果**: """, body)
        self.assertIn("""<details>
<summary>見送りの証拠</summary>

- **利用者**: 注文の画面に出る合計も文言も変わらない。
- **運営**: 管理画面の一覧と書き出しの行が変わらない。
- **ほかのコード**: 呼び出し元は 2 つで、どちらも合計しか読まない。
- **確かめたチームの決まり**: AGENTS.md、docs/naming.md
- **直す場所**: 今 2 か所、後で直すと 2 か所。この名前を使うのはこの 2 ファイルだけ。

</details>
""", body)
        self.assertIn(f"""**見送り**（AI の判断）。古い合計が 1 分残る。
- **見送った理由**: 間違いの跡が残らない（放っておいても戻る）。{GONE['seen']}
""", body)
        self.assertIn("間違いの跡が残らない（直したコードを出すだけで戻る）。", body)
        self.assertIn("""- **動かしたもの**:

  ```
  python3 watch.py --minutes 3
  ```

- **間違っていたときの出力**:

  ```
  10:01 合計 900 円
  ```

- **戻ったときの出力**:

  ```
  10:02 合計 1,000 円
  ```
""", body)

    def test_a_decline_saved_before_grounds_existed_still_works(self):
        self.verify(SHA1, (SPLIT, "suggestion"))
        self.round(records=[record(SPLIT, "wontfix", reason="前の見送り。")])
        self.edit_log("verifier-triage.jsonl", lambda e: e.pop("grounds"))
        self.verify(SHA2, (SPLIT, "suggestion"))
        self.assertEqual(self.assert_quiet().stderr, "")
        r = self.state_py("publish-triage", "--repo", REPO, "--pr", "1")
        self.assertEqual(r.stderr, "")
        self.assertIn(f"## 指摘1. {SPLIT}\n\n- **対応**: **見送り**（AI の判断）。前の見送り。\n- **検証で", self.body())

    def test_saved_grounds_of_another_shape_skip_the_line(self):
        self.verify(SHA1, (SPLIT, "suggestion"))
        self.round(records=[record(SPLIT, "wontfix")])
        for change in (lambda e: e.update(grounds={"step": "rare"}), lambda e: e.update(grounds=NOT_WRONG, actor="owner"),
                       lambda e: e.update(grounds=GONE)):
            self.edit_log("verifier-triage.jsonl", change)
            r = self.state_py("list-triage")
            self.assertEqual(json.loads(r.stdout), [])
            self.assertIn("skipping invalid verifier triage entry at line 1: grounds", r.stderr)


if __name__ == "__main__":
    base.unittest.main()
