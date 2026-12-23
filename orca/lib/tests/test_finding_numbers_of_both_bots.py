"""Tests that moody-blues' verification-report and crazy-diamond's verification-triage call a finding by one number."""
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest

ORCA = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
REPO = "example-org/example-app"
LONG = "gamma " * 9 + "end"
SHA1, SHA2, SHA3 = "1" * 40, "2" * 40, "3" * 40
GH = """#!{python}
import json, os, sys
with open(os.environ["GH_LOG"], "a", encoding="utf-8") as f:
    f.write(json.dumps({{"argv": sys.argv[1:], "stdin": sys.stdin.read()}}) + "\\n")
print("{{}}")
"""


def finding(summary, **fields):
    return {"skill": "thermos", "severity": "suggestion", "file": "src/app.py", "line": 1, "summary": summary,
            "failure_path": "", **fields}


class FindingNumbersOfBothBotsTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="numbers.")
        self.addCleanup(tmp.cleanup)
        self.home = tmp.name
        self.gh_log = os.path.join(self.home, "gh.jsonl")
        os.makedirs(os.path.join(self.home, "bin"))
        gh = os.path.join(self.home, "bin", "gh")
        with open(gh, "w", encoding="utf-8") as f:
            f.write(GH.format(python=sys.executable))
        os.chmod(gh, 0o755)
        config = os.path.join(self.home, "config", "automations")
        os.makedirs(config)
        for bot, extra in (("moody-blues", ""), ("crazy-diamond", "verifier_artifacts_dir: state/verifications\n")):
            with open(os.path.join(config, f"{bot}.yaml"), "w", encoding="utf-8") as f:
                f.write(f"repositories:\n  - {REPO}\npublish_pr_artifact: true\n{extra}")

    def save_json(self, path, data):
        path = os.path.join(self.home, path)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f)
        return path

    def published(self, bot, *args):
        """Runs state.py of the bot and returns {summary: number} of the finding headings of its report."""
        env = dict(os.environ, HOME=self.home, GH_LOG=self.gh_log,
                   PATH=os.path.join(self.home, "bin") + os.pathsep + os.environ["PATH"])
        script = os.path.join(ORCA, "automations", bot, "scripts", "state.py")
        r = subprocess.run([sys.executable, script, "--home", self.home, *args], capture_output=True, text=True, env=env,
                           timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        with open(self.gh_log, encoding="utf-8") as f:
            self.body = body = json.loads(json.loads(f.read().splitlines()[-1])["stdin"])["body"]
        return {summary: int(number) for number, summary in re.findall(r"#+ 指摘(\d+)\. (\w+)", body)}

    def test_the_numbers_are_equal_when_the_saved_ids_collide(self):
        for sha, day, summaries in ((SHA1, 19, ("alpha", "beta")), (SHA2, 20, (LONG, "beta"))):
            self.save_json(f"state/verifications/example-org__example-app__7__{sha}.json", {
                "schema_version": 1, "repo": REPO, "pr_number": 7, "target_sha": sha, "verdict": "pass",
                "created_at": f"2026-12-{day}T10:00:00Z",
                "findings": [finding(s, id=f"F{n}") for n, s in enumerate(summaries, 1)]})
        report = self.published("moody-blues", "write-artifact", "--input-file", self.save_json("in.json", {
            "repo": REPO, "pr_number": 7, "pr_title": "T", "target_sha": SHA3, "skills_run": ["thermos"],
            "spec": {"purpose": "p", "example": None, "note": None, "exceptions": [], "decisions": []},
            "production_impact": "n", "before_release": None, "checked": [{"by": "code_read", "text": "c"}],
            "unchecked": [], "findings": [finding(s, situation="s", impact="i", cause="c", proposed_fix="f",
                                                  decision_ids=[]) for s in ("delta", "alpha")],
            "past_findings": [{"id": i, "status": "not_checked", "status_note": "n", "situation": "s", "impact": "i",
                               "cause": "c", "proposed_fix": "f", **title}
                              for i, title in (("F2", {}), ("F3", {"title": "epsilon"}))]}))
        # The title a later run gave gamma, whose summary is too long for one, is its heading in both reports.
        self.assertEqual(report, {"alpha": 1, "beta": 2, "epsilon": 3, "delta": 4})

        triage = {}
        for sha, summaries in ((SHA1, ("alpha", "beta")), (SHA2, (LONG,)), (SHA3, ("delta",))):
            for summary in summaries:
                triage = self.published(
                    "crazy-diamond", "record-triage", "--repo", REPO, "--pr", "7", "--target-sha", sha,
                    "--artifact", "a.json", "--skill", "thermos", "--file", "src/app.py", "--summary", summary,
                    "--disposition", "wontfix", "--actor", "owner", "--reason", "later")
        self.assertEqual(triage, report)
        self.assertIn(f"もとの要約: {LONG}\n", self.body)


if __name__ == "__main__":
    unittest.main()
