"""Tests which artifacts of a PR count, and which number each of their findings has."""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from verification_artifacts import finding_fingerprint, finding_numbers, list_pr_artifacts  # noqa: E402

REPO = "example-org/example-app"


def artifact(sha, created_at, *summaries, **overrides):
    return {
        "schema_version": 1, "repo": REPO, "pr_number": 7, "target_sha": sha, "created_at": created_at,
        "findings": [{"id": f"F{n}", "skill": "thermos", "file": "src/app.py", "summary": s}
                     for n, s in enumerate(summaries, 1)],
        **overrides,
    }


class ReaderTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="va.")
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name

    def save(self, name, data):
        with open(os.path.join(self.dir, name), "w", encoding="utf-8") as f:
            f.write(data if isinstance(data, str) else json.dumps(data))

    def shas(self, warnings=""):
        with contextlib.redirect_stderr(io.StringIO()) as err:
            found = [a["target_sha"] for a in list_pr_artifacts(self.dir, REPO, 7)]
        for name in warnings.split():
            self.assertIn(f"warning: ignoring artifact {name}:", err.getvalue())
        return found

    def test_newest_first_whatever_the_offset_and_the_file_name(self):
        self.save("z.json", artifact("1111111", "2026-12-20T19:00:00+09:00"))
        self.save("m.json", artifact("2222222", "2026-12-20T10:05:00Z"))
        self.save("a-tie.json", artifact("3333333", "2026-12-20T10:10:00+00:00"))
        self.save("b-tie.json", artifact("4444444", "2026-12-20T10:10:00Z"))
        self.assertEqual(self.shas(), ["4444444", "3333333", "2222222", "1111111"])

    def test_what_is_not_an_artifact_of_the_pr_is_left_out(self):
        at = "2026-12-20T10:00:00Z"
        self.save("ok.json", artifact("1111111", at))
        self.save("other-pr.json", artifact("2222222", at, pr_number=8))
        self.save("other-repo.json", artifact("2222222", at, repo="example-org/other"))
        self.save(".tmp-half.json", artifact("2222222", at))
        self.save("corrupt.json", "{broken")
        self.save("schema.json", artifact("2222222", at, schema_version=2))
        self.save("sha.json", artifact("not-a-sha", at))
        self.save("time.json", artifact("2222222", "yesterday"))
        with tempfile.TemporaryDirectory(prefix="va-out.") as outside:
            target = os.path.join(outside, "x.json")
            with open(target, "w", encoding="utf-8") as f:
                json.dump(artifact("2222222", at), f)
            os.symlink(target, os.path.join(self.dir, "link.json"))
            self.assertEqual(self.shas("corrupt.json schema.json sha.json time.json"), ["1111111"])
        self.assertEqual(list_pr_artifacts(os.path.join(self.dir, "missing"), REPO, 7), [])


class NumberTests(unittest.TestCase):
    def numbers(self, *artifacts):
        """{summary: number}"""
        found = finding_numbers(artifacts)
        return {f["summary"]: found[finding_fingerprint(f)] for a in artifacts for f in a["findings"]}

    def test_numbers_grow_from_the_oldest_artifact_and_never_change(self):
        first = artifact("1111111", "2026-12-20T10:00:00Z", "a", "b")
        second = artifact("2222222", "2026-12-21T10:00:00Z", "c", "b")
        third = artifact("3333333", "2026-12-22T10:00:00Z", "d", "a")
        self.assertEqual(self.numbers(first), {"a": 1, "b": 2})
        self.assertEqual(self.numbers(first, second), {"a": 1, "b": 2, "c": 3})
        self.assertEqual(self.numbers(first, second, third), {"a": 1, "b": 2, "c": 3, "d": 4})
        self.assertEqual(self.numbers(third, first, second), {"a": 1, "b": 2, "c": 3, "d": 4})

    def test_the_oldest_artifact_is_the_earliest_moment_not_the_smallest_text(self):
        self.assertEqual(self.numbers(artifact("2222222", "2026-12-20T18:00:00+09:00", "first"),
                                      artifact("1111111", "2026-12-20T10:00:00Z", "second")), {"first": 1, "second": 2})

    def test_case_spaces_and_path_spelling_do_not_change_the_number(self):
        moved = artifact("2222222", "2026-12-21T10:00:00Z")
        moved["findings"] = [{"skill": "Thermos", "file": "./src//app.py", "line": 9, "summary": " A  B"}]
        self.assertEqual(self.numbers(artifact("1111111", "2026-12-20T10:00:00Z", "a b"), moved),
                         {"a b": 1, " A  B": 1})

    def test_an_artifact_without_readable_findings_has_no_numbers(self):
        at = "2026-12-20T10:00:00Z"
        self.assertEqual(finding_numbers([artifact("1111111", at, findings="none"), artifact("2222222", at, findings=[1])]),
                         {})


if __name__ == "__main__":
    unittest.main()
