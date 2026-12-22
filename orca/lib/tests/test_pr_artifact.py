"""Tests for orca/lib/pr_artifact.py against a fake gh executable."""
import json
import os
import stat
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from pr_artifact import (  # noqa: E402
    PrArtifactError,
    escape_md_cell,
    publish_pr_artifact,
    read_pr_artifact,
)

REPO = "example-org/example-app"
SHA40 = "ABCDEF0123456789ABCDEF0123456789ABCDEF01"


def write_fake_gh(directory, script_body):
    path = os.path.join(directory, "fake_gh")
    with open(path, "w", encoding="utf-8") as f:
        f.write("#!/usr/bin/env python3\n" + script_body)
    os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR)
    return path


class PrArtifactValidationTest(unittest.TestCase):
    def test_invalid_inputs_raise_pr_artifact_error(self):
        cases = [
            ("bad repo no slash", dict(repo="example-app", pr_number=1, identifier="report", body="ok")),
            ("bad repo dot", dict(repo="./example-app", pr_number=1, identifier="report", body="ok")),
            ("bad repo dotdot", dict(repo="example-org/..", pr_number=1, identifier="report", body="ok")),
            ("bad repo slash", dict(repo="a/b/c", pr_number=1, identifier="report", body="ok")),
            ("bad repo type", dict(repo=None, pr_number=1, identifier="report", body="ok")),
            ("bad pr zero", dict(repo=REPO, pr_number=0, identifier="report", body="ok")),
            ("bad pr neg", dict(repo=REPO, pr_number=-3, identifier="report", body="ok")),
            ("bad pr bool", dict(repo=REPO, pr_number=True, identifier="report", body="ok")),
            ("bad pr str", dict(repo=REPO, pr_number="1", identifier="report", body="ok")),
            ("bad id digits", dict(repo=REPO, pr_number=1, identifier="12345", body="ok")),
            ("bad id dot", dict(repo=REPO, pr_number=1, identifier=".", body="ok")),
            ("bad id dotdot", dict(repo=REPO, pr_number=1, identifier="..", body="ok")),
            ("bad id slash", dict(repo=REPO, pr_number=1, identifier="a/b", body="ok")),
            ("bad id space", dict(repo=REPO, pr_number=1, identifier="a b", body="ok")),
            ("bad id empty", dict(repo=REPO, pr_number=1, identifier="", body="ok")),
            ("bad body empty", dict(repo=REPO, pr_number=1, identifier="report", body="")),
            ("bad body whitespace", dict(repo=REPO, pr_number=1, identifier="report", body="   \n\t ")),
            ("bad body type", dict(repo=REPO, pr_number=1, identifier="report", body=123)),
            ("bad oid short", dict(repo=REPO, pr_number=1, identifier="report", body="ok", commit_oid="abc123")),
            ("bad oid nonhex", dict(repo=REPO, pr_number=1, identifier="report", body="ok", commit_oid="zzzzzzz")),
            ("bad oid type", dict(repo=REPO, pr_number=1, identifier="report", body="ok", commit_oid=1234567)),
            ("bad type empty", dict(repo=REPO, pr_number=1, identifier="report", body="ok", artifact_type="  ")),
            ("bad gh_bin empty", dict(repo=REPO, pr_number=1, identifier="report", body="ok", gh_bin="  ")),
            ("bad gh_bin nul", dict(repo=REPO, pr_number=1, identifier="report", body="ok", gh_bin="gh\x00bad")),
            ("bad timeout str", dict(repo=REPO, pr_number=1, identifier="report", body="ok", timeout="5")),
            ("bad timeout bool", dict(repo=REPO, pr_number=1, identifier="report", body="ok", timeout=True)),
            ("bad timeout zero", dict(repo=REPO, pr_number=1, identifier="report", body="ok", timeout=0)),
            ("bad timeout neg", dict(repo=REPO, pr_number=1, identifier="report", body="ok", timeout=-1)),
            ("bad timeout nan", dict(repo=REPO, pr_number=1, identifier="report", body="ok", timeout=float("nan"))),
            ("bad timeout inf", dict(repo=REPO, pr_number=1, identifier="report", body="ok", timeout=float("inf"))),
        ]
        for label, kwargs in cases:
            with self.subTest(label=label):
                with self.assertRaises(PrArtifactError):
                    publish_pr_artifact(gh_bin="/nonexistent/gh", **kwargs) if "gh_bin" not in kwargs else publish_pr_artifact(**kwargs)


class PrArtifactPublishTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="pr-art.")
        self.addCleanup(self.tmp.cleanup)

    def test_put_endpoint_and_stdin_json_with_and_without_commit_oid(self):
        capture_path = os.path.join(self.tmp.name, "capture.jsonl")
        fake_gh = write_fake_gh(
            self.tmp.name,
            (
                "import json, sys\n"
                f"log = {capture_path!r}\n"
                "with open(log, 'a', encoding='utf-8') as f:\n"
                "    f.write(json.dumps({'argv': sys.argv[1:], 'stdin': sys.stdin.read()}) + '\\n')\n"
                "print(json.dumps({'ok': True, 'id': 7}))\n"
            ),
        )

        res1 = publish_pr_artifact(
            REPO,
            42,
            "verification-report",
            "# Report\n\nAll good.\n",
            commit_oid=SHA40,
            gh_bin=fake_gh,
        )
        self.assertEqual(res1, {"ok": True, "id": 7})

        res2 = publish_pr_artifact(
            REPO,
            42,
            "verification-triage",
            "# Triage\n",
            artifact_type="generic",
            gh_bin=fake_gh,
        )
        self.assertEqual(res2, {"ok": True, "id": 7})

        with open(capture_path, encoding="utf-8") as f:
            calls = [json.loads(line) for line in f]
        self.assertEqual(len(calls), 2)

        self.assertEqual(
            calls[0]["argv"],
            ["api", "--method", "PUT", f"/repos/{REPO}/pulls/42/artifacts/verification-report", "--input", "-"],
        )
        self.assertEqual(
            json.loads(calls[0]["stdin"]),
            {"type": "generic", "body": "# Report\n\nAll good.\n", "commit_oid": SHA40.lower()},
        )

        self.assertEqual(
            calls[1]["argv"],
            ["api", "--method", "PUT", f"/repos/{REPO}/pulls/42/artifacts/verification-triage", "--input", "-"],
        )
        payload2 = json.loads(calls[1]["stdin"])
        self.assertEqual(payload2, {"type": "generic", "body": "# Triage\n"})
        self.assertNotIn("commit_oid", payload2)

    def test_nonzero_exit_timeout_and_missing_binary_raise_pr_artifact_error(self):
        fail_gh = write_fake_gh(
            self.tmp.name,
            "import sys\nsys.stderr.write('HTTP 404: Not Found\\n')\nsys.exit(1)\n",
        )
        with self.assertRaisesRegex(PrArtifactError, "HTTP 404: Not Found"):
            publish_pr_artifact(REPO, 1, "verification-report", "body", gh_bin=fail_gh)

        slow_gh = write_fake_gh(
            self.tmp.name,
            "import time\ntime.sleep(5)\n",
        )
        with self.assertRaisesRegex(PrArtifactError, "timed out"):
            publish_pr_artifact(REPO, 1, "verification-report", "body", gh_bin=slow_gh, timeout=0.1)

        with self.assertRaisesRegex(PrArtifactError, "not found"):
            publish_pr_artifact(
                REPO, 1, "verification-report", "body", gh_bin=os.path.join(self.tmp.name, "missing-gh")
            )

        ws_stderr_gh = write_fake_gh(
            self.tmp.name,
            "import sys\nsys.stderr.write('   \\n')\nsys.stdout.write('stdout error detail\\n')\nsys.exit(1)\n",
        )
        with self.assertRaisesRegex(PrArtifactError, "stdout error detail"):
            publish_pr_artifact(REPO, 1, "verification-report", "body", gh_bin=ws_stderr_gh)

    def test_non_json_success_stdout_is_wrapped(self):
        plain_gh = write_fake_gh(
            self.tmp.name,
            "print('updated')\n",
        )
        self.assertEqual(
            publish_pr_artifact(REPO, 1, "v1.report_a-b", "body", gh_bin=plain_gh),
            {"stdout": "updated"},
        )

    def test_escape_md_cell(self):
        self.assertEqual(escape_md_cell(None), "")
        self.assertEqual(escape_md_cell("a|b\r\nc\nd"), r"a\|b<br>c<br>d")
        self.assertEqual(escape_md_cell(r"a\|b"), r"a\\\|b")


class PrArtifactReadTest(unittest.TestCase):
    def read(self, script, commit_oid="A" * 40):
        with tempfile.TemporaryDirectory(prefix="pr-art.") as tmp:
            gh = os.path.join(tmp, "gh")
            with open(gh, "w", encoding="utf-8") as f:
                f.write("#!/bin/sh\n" + script)
            os.chmod(gh, 0o755)
            return read_pr_artifact(REPO, 7, "report", commit_oid, gh_bin=gh)

    def listing(self, *artifacts):
        return "cat <<'END'\n" + json.dumps(list(artifacts)) + "\nEND\n"

    def test_the_body_of_that_name_on_that_commit(self):
        other = {"name": "other", "commit_oid": "a" * 40, "body": "no"}
        older = {"name": "report", "commit_oid": "b" * 40, "body": "no"}
        this = {"name": "report", "commit_oid": "a" * 40, "body": "yes"}
        endpoint = f"/repos/{REPO}/pulls/7/artifacts?commit_oid={'a' * 40}&per_page=100"
        check = f'[ "$1 $2" = "api {endpoint}" ] || exit 3\n'
        self.assertEqual(self.read(check + self.listing(other, older, this)), "yes")
        self.assertIsNone(self.read(self.listing(other, older)))
        self.assertIsNone(self.read(self.listing()))

    def test_what_is_no_list_is_an_error_and_not_a_missing_report(self):
        for script in ("exit 1\n", "echo not json\n", "echo '{\"message\": \"x\"}'\n", self.listing({"id": 1})):
            with self.subTest(script=script), self.assertRaises(PrArtifactError):
                self.read(script)
        with self.assertRaises(PrArtifactError):
            self.read(self.listing(), commit_oid="abc")


if __name__ == "__main__":
    unittest.main()
