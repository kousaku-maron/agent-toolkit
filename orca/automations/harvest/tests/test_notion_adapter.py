"""scripts/notion_adapter.py against an in-memory stand-in for Codex's app-server, never the real Notion."""
import json
import os
import re
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
import harvest  # noqa: E402
import notion_adapter  # noqa: E402
from notion_codex import Refused  # noqa: E402

REPO = "example-org/example-app"
SOURCE = "1234abcd-0000-0000-0000-000000000000"
P1, P2, P3 = "a" * 32, "b" * 32, "c" * 32
USER = "0000000000000000000000000000000a"
SCOPE = {"property": "Assignee", "user_id": USER}
CFG = harvest.parse_config({
    "repositories": {REPO: {}},
    "tracker": {"codex": {"link_name": "Example"}, "data_source_id": SOURCE, "title_property": "Name",
                "status_property": "Status", "url_properties": ["PR URL"],
                "scope": {"assignee_property": "Assignee", "assignee_user_id": USER}},
}, "/bot")
PR_URL = f"https://github.com/{REPO}/pull/7"


def page(title, status, body, inside=True, pr_url=""):
    parent = SOURCE if inside else "99999999-9999-9999-9999-999999999999"
    props = {"Name": title, "Status": status, "PR URL": pr_url, "Edited": "2026-12-01T00:00:00Z"}
    text = (f"<ancestor-path>collection://{parent}</ancestor-path>\n<properties>\n{json.dumps(props)}\n</properties>\n"
            f"<content>\n{body}\n</content>")
    return json.dumps({"text": text})


class FakeServer:
    def __init__(self):
        schema = {"Name": {"name": "Name", "type": "title"},
                  "Status": {"name": "Status", "type": "status", "options": [{"name": "Not started"}, {"name": "Done"}]},
                  "PR URL": {"name": "PR URL", "type": "url"},
                  "Assignee": {"name": "Assignee", "type": "person"},
                  "Created": {"name": "Created", "type": "created_time"},
                  "Edited": {"name": "Edited", "type": "last_edited_time"}}
        self.pages = {
            P1: page("Login fix", "Not started", f"See {PR_URL}"),
            P2: page("Elsewhere", "Done", f"Also {PR_URL}", inside=False),
            P3: page("Unrelated", "Done", "nothing here"),
        }
        self.rows = [{"url": f"https://app.notion.com/p/{P1}", "Name": "Login fix", "Status": "Not started",
                      "PR URL": PR_URL, "Edited": "2026-12-01T00:00:00Z"}]
        self.calls = []
        self.next_cursor = True
        self.set_schema(schema)

    def set_schema(self, schema):
        self.schema = schema
        self.pages[f"collection://{SOURCE}"] = json.dumps(
            {"text": f"<data-source-state>{json.dumps({'schema': schema})}</data-source-state>"})

    def links(self, app):
        return [{"link_name": "Example", "link_id": "L1", "profile_workspace_name": "Example Inc."}]

    def call_tool(self, tool, args):
        self.calls.append((tool, args))
        if tool == notion_adapter.FETCH:
            if args["id"] == "e" * 32:
                raise notion_adapter.ToolError("rate limited")
            if args["id"] not in self.pages:
                raise notion_adapter.ToolError("Could not find page")
            return self.pages[args["id"]]
        if tool == notion_adapter.QUERY:
            start = int(args["data"].get("start_cursor") or 0)
            end = start + args["data"]["limit"]
            out = {"results": self.rows[start:end], "has_more": end < len(self.rows)}
            if out["has_more"] and self.next_cursor:
                out["next_cursor"] = str(end)
            return json.dumps(out)
        if tool == notion_adapter.SEARCH:
            return json.dumps({"results": [{"id": f"{P2[:8]}-{P2[8:12]}-{P2[12:16]}-{P2[16:20]}-{P2[20:]}"},
                                           {"url": f"https://app.notion.com/p/{P3}"},
                                           {"url": f"https://app.notion.com/p/{P1}"}]})
        raise AssertionError(f"{tool} is not allowed")


class AdapterTest(unittest.TestCase):
    def setUp(self):
        self.server = FakeServer()
        self.n = notion_adapter.Notion(CFG, self.server)

    def test_schema_lists_types_status_options_and_a_url_pattern(self):
        schema = self.n.schema()
        self.assertEqual(schema["properties"]["PR URL"], "url")
        self.assertEqual(schema["status_options"], ["Not started", "Done"])
        pattern = re.compile(schema["url_pattern"])
        for url in (f"https://www.notion.so/example/Login-fix-{P1}", f"https://app.notion.com/p/{P1}?pvs=4",
                    "https://www.notion.so/" + "-".join([P1[:8], P1[8:12], P1[12:16], P1[16:20], P1[20:]])):
            self.assertEqual(harvest.normalize_ticket_id(pattern.search(url).group("id")), P1, url)

    def test_list_reads_rows_with_url_properties_and_updated_at(self):
        tickets = self.n.list(["Not started"], SCOPE)["tickets"]
        self.assertEqual(tickets, [{"id": P1, "url": f"https://app.notion.com/p/{P1}", "title": "Login fix",
                                    "status": "Not started", "urls": [PR_URL], "updated_at": "2026-12-01T00:00:00Z",
                                    "in_data_source": True}])
        query = next(a for t, a in self.server.calls if t == notion_adapter.QUERY)["data"]
        self.assertIn("Edited", query["filter_properties"])

    def test_list_queries_each_status_for_the_assignee_newest_first(self):
        self.n.list(["Not started", "In review"], SCOPE)
        queries = [a["data"] for t, a in self.server.calls if t == notion_adapter.QUERY]
        self.assertEqual([q["filter"] for q in queries], [
            {"type": "group", "operator": "and", "filters": [
                {"type": "property", "property": "Assignee", "propertyType": "person", "operator": "person_contains",
                 "value": {"type": "exact", "value": f"user://{USER}"}},
                {"type": "property", "property": "Status", "propertyType": "status", "operator": "status_is",
                 "value": {"type": "is_option", "value": status}}]} for status in ("Not started", "In review")])
        self.assertEqual({json.dumps(q["sort"]) for q in queries},
                         {json.dumps([{"property": "Created", "direction": "descending"}])})

    def test_list_reads_every_page_with_the_same_query(self):
        self.server.rows = [{"url": f"https://app.notion.com/p/{i:032x}", "Name": f"T{i}", "Status": "Not started"}
                            for i in range(1, 151)]
        tickets = self.n.list(["Not started"], SCOPE)["tickets"]
        self.assertEqual([t["id"] for t in tickets], [f"{i:032x}" for i in range(1, 151)])
        first, second = [a["data"] for t, a in self.server.calls if t == notion_adapter.QUERY]
        self.assertEqual(second, dict(first, start_cursor="100"))

    def test_a_status_codex_cannot_page_keeps_the_newest_rows_read(self):
        self.server.rows = [{"url": f"https://app.notion.com/p/{i:032x}"} for i in range(1, 102)]
        self.server.next_cursor = False
        listed = self.n.list(["Not started"], SCOPE)
        self.assertEqual([t["id"] for t in listed["tickets"]], [f"{i:032x}" for i in range(1, 101)])
        self.assertEqual(listed["truncated"], [{"status": "Not started", "read": 100}])

    def test_a_status_codex_cannot_page_fails_without_a_created_time_property(self):
        self.server.set_schema({k: v for k, v in self.server.schema.items() if k != "Created"})
        self.server.rows = [{"url": f"https://app.notion.com/p/{i:032x}"} for i in range(1, 102)]
        self.server.next_cursor = False
        with self.assertRaises(notion_adapter.Failure) as e:
            self.n.list(["Not started"], SCOPE)
        self.assertIn(f"status 'Not started': notion.query-data-sources says data source {SOURCE} has more rows "
                      "after the 100 read", str(e.exception))
        self.assertIn("no created_time property", str(e.exception))
        self.assertNotIn("sort", next(a for t, a in self.server.calls if t == notion_adapter.QUERY)["data"])

    def test_get_marks_missing_pages_and_pages_outside_the_data_source(self):
        got = {t["id"]: t for t in self.n.get([P1, P2, "d" * 32])["tickets"]}
        self.assertTrue(got[P1]["in_data_source"])
        self.assertFalse(got[P2]["in_data_source"])
        self.assertTrue(got["d" * 32]["missing"])

    def test_a_fetch_error_other_than_not_found_fails_instead_of_reporting_a_deleted_ticket(self):
        with self.assertRaises(notion_adapter.Failure) as e:
            self.n.get(["e" * 32])
        self.assertEqual(e.exception.kind, "adapter")

    def test_find_by_url_confirms_the_url_on_a_row_of_the_data_source(self):
        self.assertEqual(self.n.find_by_url([PR_URL]), {"ids": {PR_URL: [P1]}})

    def test_body_returns_github_urls(self):
        self.assertEqual(self.n.body([P1, P2])["bodies"], {P1: {"text": f"See {PR_URL}", "urls": [PR_URL]}})

    def test_only_read_tools_are_allowed(self):
        self.assertEqual(notion_adapter.ALLOWED_TOOLS,
                         {notion_adapter.FETCH, notion_adapter.QUERY, notion_adapter.SEARCH})
        with self.assertRaises(Refused):
            self.n.call("notion.notion-update-page", {"page_id": P1})
        self.assertFalse(any(t == "notion.notion-update-page" for t, _ in self.server.calls))


if __name__ == "__main__":
    unittest.main()
