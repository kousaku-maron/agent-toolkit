import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from closing_refs import closing_refs  # noqa: E402


class ClosingRefs(unittest.TestCase):
    def test_closing_keywords_in_a_body(self):
        body = "Closes #3, fixes other/repo#4 and resolves https://github.com/o/r/issues/5. Mentions #6."
        self.assertEqual(closing_refs("o/r", body), ["o/r#3", "other/repo#4", "o/r#5"])

    def test_no_body_closes_nothing(self):
        self.assertEqual((closing_refs("o/r", None), closing_refs("o/r", "Part of #3")), ([], []))

    def test_a_keyword_in_code_or_an_html_comment_does_not_count(self):
        for hidden in ("```\nCloses #3\n```", "~~~ text\r\nCloses #3\r\n~~~", "````\n```\nCloses #3\n````",
                       "say `Closes #3`", "say ``a ` Closes #3``", "<!-- Closes #3 -->", "<!--\nCloses #3\n-->",
                       "```\nCloses #3", "<!-- Closes #3"):
            with self.subTest(hidden):
                self.assertEqual(closing_refs("o/r", f"Closes #1\n\n{hidden}"), ["o/r#1"])

    def test_a_keyword_after_code_or_an_html_comment_counts(self):
        for before in ("```\ncode\n```\n", "a `b` c\n", "<!-- note -->\n", "```\r\ncode\r\n```\r\n",
                       "Press the ` key.\n\n"):
            with self.subTest(before):
                self.assertEqual(closing_refs("o/r", f"{before}Closes #1\n\nSee `x`."), ["o/r#1"])

    def test_code_between_a_keyword_and_a_number_keeps_them_apart(self):
        self.assertEqual(closing_refs("o/r", "Closes `the dialog` #3"), [])


if __name__ == "__main__":
    unittest.main()
