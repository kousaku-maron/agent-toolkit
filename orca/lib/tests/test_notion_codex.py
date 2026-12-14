"""Tests for orca/lib/notion_codex.py against an in-memory stand-in for Codex's app-server."""
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import notion_codex  # noqa: E402
from notion_codex import FETCH, QUERY, UPDATE_PAGE, Failure, NotionSession, Refused  # noqa: E402

SOURCE = "1234abcd-0000-0000-0000-000000000000"


class FakeServer:
    def __init__(self, pages=None, rows=(), page_size=2, next_cursor=True):
        self.pages, self.rows, self.page_size, self.next_cursor = pages or {}, list(rows), page_size, next_cursor
        self.calls = []

    def links(self, app):
        return [{"link_name": "Work", "link_id": "L1", "profile_workspace_name": "Team"}] if app == "notion" else []

    def call_tool(self, tool, args):
        self.calls.append((tool, args))
        if tool == FETCH:
            return self.pages[args["id"]]
        if tool == QUERY:
            start = int(args["data"].get("start_cursor", 0))
            end = start + self.page_size
            out = {"results": self.rows[start:end], "has_more": end < len(self.rows)}
            if out["has_more"] and self.next_cursor:
                out["next_cursor"] = str(end)
            return json.dumps(out)
        return "{}"


def session(server, link="work", tools=(FETCH, QUERY)):
    return NotionSession(server, link, SOURCE, tools)


class NotionSessionTest(unittest.TestCase):
    def test_binds_every_call_to_the_named_link(self):
        server = FakeServer(pages={"p": "plain text"})
        self.assertEqual(session(server).fetch_json("p"), {"text": "plain text"})
        self.assertEqual(server.calls, [(FETCH, {"id": "p", "link_id": "L1"})])

    def test_a_missing_link_is_an_account_failure(self):
        with self.assertRaises(Failure) as e:
            session(FakeServer(), link="Other").fetch_json("p")
        self.assertEqual(e.exception.kind, "account")

    def test_refuses_a_tool_outside_its_allowlist_without_calling_codex(self):
        server = FakeServer()
        with self.assertRaises(Refused):
            session(server).call(UPDATE_PAGE, {"page_id": "p"})
        self.assertEqual(server.calls, [])

    def test_query_rows_follows_the_cursor(self):
        rows = [{"url": f"u{i}"} for i in range(5)]
        server = FakeServer(rows=rows)
        self.assertEqual(session(server).query_rows({"mode": "rows"}), rows)
        self.assertEqual(len(server.calls), 3)

    def test_query_rows_fails_when_there_are_more_rows_and_no_cursor(self):
        server = FakeServer(rows=[{"url": f"u{i}"} for i in range(5)], next_cursor=False)
        with self.assertRaises(Failure) as e:
            session(server).query_rows({"mode": "rows"})
        self.assertEqual(e.exception.kind, "adapter")
        self.assertIn(f"data source {SOURCE} has more rows after the 2 read", str(e.exception))
        self.assertEqual(e.exception.rows, [{"url": "u0"}, {"url": "u1"}])

    def test_in_data_source_ignores_dashes(self):
        s = session(FakeServer())
        self.assertTrue(s.in_data_source(f"<ancestor-path>collection://{SOURCE.replace('-', '')}</ancestor-path>"))
        self.assertFalse(s.in_data_source(f"no ancestors, mentions {SOURCE}"))

    def test_schema_reads_property_types(self):
        state = {"schema": {"a": {"name": "Status", "type": "status"}}}
        server = FakeServer(pages={f"collection://{SOURCE}": f"<data-source-state>{json.dumps(state)}</data-source-state>"})
        self.assertEqual(session(server).schema(), {"properties": {"Status": "status"}})


class ValuesTest(unittest.TestCase):
    def test_normalize_id_takes_the_last_page_id_in_a_url(self):
        url = "https://app.notion.com/team/Title-" + "A" * 32 + "?v=" + "b" * 32
        self.assertEqual(notion_codex.normalize_id(url), "b" * 32)
        self.assertEqual(notion_codex.normalize_id("12345678-1234-1234-1234-1234567890ab"),
                         "123456781234123412341234567890ab")
        self.assertIsNone(notion_codex.normalize_id("not a page"))

    def test_person_list_reads_a_json_string_or_a_list(self):
        self.assertEqual(notion_codex.person_list('["user://B", "user://a"]'), ("a", "b"))
        self.assertEqual(notion_codex.person_list(["user://x"]), ("x",))
        self.assertEqual(notion_codex.person_list(""), ())

    def test_property_values_flattens_to_strings(self):
        self.assertEqual(notion_codex.property_values('["x", "y"]'), ["x", "y"])
        self.assertEqual(notion_codex.property_values(3), ["3"])
        self.assertEqual(notion_codex.property_values(None), [])


class GuardsTest(unittest.TestCase):
    def test_upload_target_is_https_or_this_machine(self):
        self.assertEqual(notion_codex.upload_target("https://x/up"), "https://x/up")
        self.assertEqual(notion_codex.upload_target("http://127.0.0.1:9/up"), "http://127.0.0.1:9/up")
        with self.assertRaises(Refused):
            notion_codex.upload_target("http://example.invalid/up")

    def test_content_naming_a_page_is_refused(self):
        self.assertIsNotNone(notion_codex.content_refusal('see <page url="x">'))
        self.assertIsNone(notion_codex.content_refusal("see https://app.notion.com/p/x"))


if __name__ == "__main__":
    unittest.main()
