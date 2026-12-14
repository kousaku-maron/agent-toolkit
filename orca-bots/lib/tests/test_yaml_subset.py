"""Tests for orca-bots/lib/yaml_subset.py."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from yaml_subset import YamlError, parse_yaml  # noqa: E402


class BlockStyleTest(unittest.TestCase):
    def test_nested_mappings_lists_and_scalars(self):
        text = (
            "# comment\n"
            "a:\n"
            "  b: \"x # not a comment\"\n"
            "  c: 'it''s'\n"
            "  d:\n"
            "    - one\n"
            "    - \"two\"\n"
            "e: bare value # comment\n"
            "f:\n"
        )
        self.assertEqual(parse_yaml(text), {
            "a": {"b": "x # not a comment", "c": "it's", "d": ["one", "two"]},
            "e": "bare value",
            "f": None,
        })

    def test_errors_name_the_line(self):
        for text, line in [("a: 1\n  b: 2\n", 2), ("a:\n  - x\n  - k: v\n", 3), ("a: 1\na: 2\n", 2)]:
            with self.subTest(text=text), self.assertRaisesRegex(YamlError, f"line {line}:"):
                parse_yaml(text)


class FlowListTest(unittest.TestCase):
    def parse(self, value):
        return parse_yaml(f"key: {value}\n")["key"]

    def test_unquoted_items(self):
        self.assertEqual(self.parse("[a, b c,d]"), ["a", "b c", "d"])

    def test_quoted_items_keep_commas_brackets_and_escapes(self):
        self.assertEqual(self.parse("[\"In review\", 'a, b', \"[x]\", \"q\\\"\", 'it''s', \"\"]"),
                         ["In review", "a, b", "[x]", 'q"', "it's", ""])

    def test_a_hash_inside_a_quoted_item_is_not_a_comment(self):
        self.assertEqual(self.parse("[\"a #b\",'c #d'] # comment"), ["a #b", "c #d"])

    def test_empty_list(self):
        self.assertEqual(self.parse("[]"), [])
        self.assertEqual(self.parse("[  ]"), [])

    def test_trailing_comma_and_comment(self):
        self.assertEqual(self.parse("[a, b,] # comment"), ["a", "b"])

    def test_nested_under_mappings(self):
        text = "repositories:\n  example-org/example-app:\n    exclude_prs: [\"12\", 34]\n"
        self.assertEqual(parse_yaml(text), {"repositories": {"example-org/example-app": {"exclude_prs": ["12", "34"]}}})

    def test_a_list_that_does_not_close_on_its_line_asks_for_block_style(self):
        with self.assertRaisesRegex(YamlError, r"line 1: .*block style"):
            parse_yaml("key: [a,\n  b]\n")

    def test_items_that_are_not_scalars_are_rejected(self):
        for value in ["[a, [b]]", "[a, {b: c}]", "[a: b]", "[a,, b]", "[,]", "[\"a\" b]", "[a] b"]:
            with self.subTest(value=value), self.assertRaisesRegex(YamlError, r"line 1: .*block style"):
                self.parse(value)

    def test_a_flow_list_inside_a_block_list_is_rejected(self):
        with self.assertRaisesRegex(YamlError, "line 2: list items must be scalars"):
            parse_yaml("key:\n  - [a, b]\n")

    def test_brackets_inside_a_scalar_stay_text(self):
        self.assertEqual(self.parse("\"[a, b]\""), "[a, b]")
        self.assertEqual(self.parse("^release/[0-9]+$"), "^release/[0-9]+$")


if __name__ == "__main__":
    unittest.main()
