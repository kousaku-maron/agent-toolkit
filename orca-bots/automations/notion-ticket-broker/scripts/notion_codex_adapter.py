#!/usr/bin/env python3
"""The notion-ticket-broker adapter, implemented with Codex's Notion connector.

    notion_codex_adapter.py --home DIR accounts|schema|query|get|fetch|history|comment   (JSON in, JSON out)
    notion_codex_adapter.py --home DIR raw links|tools|call ...                          (codex_connector CLI)

Exit 0 with the result; exit 1 with {"error": {"kind", "message"}}; exit 3 when a guard refuses.
Only the four tools in ALLOWED_TOOLS are ever called, and a comment goes only to the ticket being
processed, once (comment_refusal).
"""
import json
import os
import re
import sys

import ntb

sys.path.insert(0, ntb.LIB_DIR)
import codex_connector  # noqa: E402
from codex_connector import AppServer, ConnectorError, ToolError, resolve_link  # noqa: E402

FETCH = "notion.fetch"
QUERY = "notion.query-data-sources"
HISTORY = "notion.notion-get-version-changes"
COMMENT = "notion.notion-create-comment"
ALLOWED_TOOLS = frozenset({FETCH, QUERY, HISTORY, COMMENT})
# A top-level comment on the page only: no replies into other discussions, no inline anchors.
COMMENT_ARGS = frozenset({"page_id", "markdown", "link_id"})


class Refused(Exception):
    pass


class Failure(Exception):
    def __init__(self, kind, message):
        super().__init__(message)
        self.kind = kind


def tagged_json(text, tag):
    m = re.search(rf"<{tag}>\s*(.*?)\s*</{tag}>", text, re.S)
    if not m:
        return None
    try:
        return json.loads(m.group(1))
    except ValueError:
        return None


def person_list(value):
    """A person value is a JSON string of a list of "user://<uuid>" (or already a list)."""
    if isinstance(value, str):
        try:
            value = json.loads(value) if value.strip().startswith("[") else [value]
        except ValueError:
            value = [value]
    return tuple(sorted(ntb.normalize_user(v) for v in (value or []) if v))


def page_url(page_id):
    return f"https://app.notion.com/p/{page_id}"


class Notion:
    """One Codex app-server session bound to the configured link."""

    def __init__(self, home, cfg, server):
        self.home, self.cfg, self.server = home, cfg, server
        self._link = None

    def link_id(self):
        if self._link is None:
            self._link = resolve_link(self.server, "notion", self.cfg.link_name)
            if not self._link:
                raise Failure("account", f"no Notion link named {self.cfg.link_name!r} in Codex")
        return self._link

    def call(self, tool, args):
        return self.server.call_tool(tool, dict(args, link_id=self.link_id()))

    def fetch_json(self, ref):
        text = self.call(FETCH, {"id": ref})
        try:
            return json.loads(text)
        except ValueError:
            return {"text": text}

    def accounts(self):
        return {"accounts": [{"name": link.get("link_name"), "workspace": link.get("profile_workspace_name")}
                             for link in self.server.links("notion")]}

    def schema(self):
        page = self.fetch_json(f"collection://{self.cfg.data_source_id}")
        state = tagged_json(page.get("text", ""), "data-source-state") or {}
        props = state.get("schema") or {}
        return {"properties": {p.get("name", name): p.get("type") for name, p in props.items()}}

    def filter_values(self, props):
        return {name: ntb.property_values(props.get(name)) for name in ntb.filter_properties(self.cfg)}

    def row_ticket(self, row):
        c = self.cfg
        return ntb.Ticket(id=ntb.normalize_id(row.get("url", "")), url=row.get("url", ""),
                          title=str(row.get(c.title_property, "")), status=str(row.get(c.status_property, "")),
                          assignees=person_list(row.get(c.assignee_property)), properties=self.filter_values(row))

    def query(self):
        c = self.cfg
        filters = [{"type": "property", "property": c.assignee_property, "propertyType": "person",
                    "operator": "person_contains",
                    "value": {"type": "exact", "value": f"user://{c.assignee_user_id}"}}]
        for status in c.exclude_statuses:
            filters.append({"type": "property", "property": c.status_property, "propertyType": "status",
                            "operator": "status_is_not", "value": {"type": "is_option", "value": status}})
        data = {"mode": "rows", "data_source_url": f"collection://{c.data_source_id}", "limit": 100,
                "filter_properties": [c.title_property, c.status_property, c.assignee_property]
                + ntb.filter_properties(c),
                "filter": {"type": "group", "operator": "and", "filters": filters}}
        tickets = []
        while True:
            result = json.loads(self.call(QUERY, {"data": data}))
            tickets += [self.row_ticket(r).to_dict() for r in result.get("results", []) if r.get("url")]
            if not (result.get("has_more") and result.get("next_cursor")):
                return {"tickets": tickets}
            data = dict(data, start_cursor=result["next_cursor"])

    def page(self, page_id):
        """(Ticket, in_data_source) for a page, or None when it does not exist."""
        try:
            page = self.fetch_json(page_id)
        except ToolError:
            return None
        text = page.get("text", "")
        ancestors = re.search(r"<ancestor-path>(.*?)</ancestor-path>", text, re.S)
        inside = bool(ancestors) and self.cfg.data_source_id.replace("-", "") in ancestors.group(1).replace("-", "")
        props = tagged_json(text, "properties") or {}
        c = self.cfg
        ticket = ntb.Ticket(id=page_id, url=page_url(page_id), title=str(props.get(c.title_property, page.get("title", ""))),
                            status=str(props.get(c.status_property, "")),
                            assignees=person_list(props.get(c.assignee_property)),
                            properties=self.filter_values(props))
        return ticket, inside

    def get(self, ids):
        out = []
        for raw in ids:
            page_id = ntb.normalize_id(raw)
            found = self.page(page_id) if page_id else None
            if found is None:
                out.append({"id": page_id or raw, "missing": True})
            else:
                out.append(dict(found[0].to_dict(), in_data_source=found[1]))
        return {"tickets": out}

    def require_in_data_source(self, raw):
        page_id = ntb.normalize_id(raw)
        found = self.page(page_id) if page_id else None
        if found is None:
            raise Refused(f"{raw}: no such page")
        if not found[1]:
            raise Refused(f"{page_id} is not a row of the configured data source")
        return page_id

    def fetch(self, raw):
        page_id = self.require_in_data_source(raw)
        return {"text": self.fetch_json(page_id).get("text", "")}

    def history(self, raw, since=None):
        page_id = self.require_in_data_source(raw)
        args = {"page": page_id}
        if since:
            args["start_time"] = since
        return {"text": self.call(HISTORY, args)}

    def comment(self, raw, text):
        refusal = comment_refusal(self, raw) if text.strip() else "the comment text is empty"
        if refusal:
            raise Refused(refusal)
        page_id = ntb.normalize_id(raw)
        self.call(COMMENT, {"page_id": page_id, "markdown": text})
        mark_commented(self.cfg, page_id)
        return {"ok": True}


def comment_refusal(notion, raw_page):
    """Why a comment on this page is refused, or None. Both the comment op and `raw call` use it."""
    page_id = ntb.normalize_id(raw_page or "")
    if not page_id:
        return "the comment names no page_id"
    record = (ntb.read_json(ntb.State(notion.cfg.state_dir).processed, {}) or {}).get(page_id)
    if not record or record.get("outcome") != ntb.IN_PROGRESS:
        return f"{page_id} is not the ticket being processed (state.py mark <id> in_progress first)"
    if record.get("commented"):
        return f"{page_id} already has its one comment"
    try:
        notion.require_in_data_source(page_id)
    except Refused as e:
        return str(e)
    return None


def mark_commented(cfg, page_id):
    path = ntb.State(cfg.state_dir).processed
    processed = ntb.read_json(path, {}) or {}
    processed[page_id] = dict(processed[page_id], commented=True, updated=ntb.now_iso())
    ntb.write_json(path, processed)


def raw(home, cfg, argv):
    """The codex_connector CLI with this adapter's allowlist and comment guard."""
    argv = list(argv)
    if cfg.codex_home and "--codex-home" not in argv:
        argv += ["--codex-home", cfg.codex_home]
    if argv[:1] == ["call"] and "--link" not in argv:
        argv += ["--link", cfg.link_name]
    commented = []

    def guard(server, tool, args):
        if tool != COMMENT:
            return None
        extra = sorted(set(args) - COMMENT_ARGS)
        if extra:
            return f"a comment takes only page_id and markdown (not {', '.join(extra)})"
        refusal = comment_refusal(Notion(home, cfg, server), args.get("page_id"))
        if refusal is None:
            commented.append(ntb.normalize_id(args["page_id"]))
        return refusal

    code = codex_connector.main(argv, allowed_tools=ALLOWED_TOOLS, guard=guard,
                                prog="notion_codex_adapter.py raw")
    if code == 0 and commented:
        mark_commented(cfg, commented[0])
    return code


def emit_error(kind, message, code):
    print(json.dumps({"error": {"kind": kind, "message": message}}, ensure_ascii=False))
    return code


def main(argv):
    home, rest = ntb.home_arg(argv)
    ops = ("accounts", "schema", "query", "get", "fetch", "history", "comment", "raw")
    if not rest or rest[0] not in ops:
        return ntb.usage_exit(f"usage: notion_codex_adapter.py --home DIR {'|'.join(ops)}")
    try:
        cfg = ntb.load_config(home)
    except ntb.ConfigError as e:
        return emit_error("config", str(e), 1)
    op = rest[0]
    if op == "raw":
        return raw(home, cfg, rest[1:])
    try:
        payload = json.loads(sys.stdin.read() or "{}") if op in ("get", "fetch", "history", "comment") else {}
    except ValueError as e:
        return emit_error("usage", f"stdin is not JSON: {e}", 2)
    try:
        with AppServer(codex_home=cfg.codex_home or None, client_name="notion-ticket-broker") as server:
            n = Notion(home, cfg, server)
            if op == "accounts":
                result = n.accounts()
            elif op == "schema":
                result = n.schema()
            elif op == "query":
                result = n.query()
            elif op == "get":
                result = n.get(payload.get("ids", []))
            elif op == "fetch":
                result = n.fetch(payload.get("id", ""))
            elif op == "history":
                result = n.history(payload.get("id", ""), payload.get("since"))
            else:
                result = n.comment(payload.get("id", ""), payload.get("text", ""))
    except Refused as e:
        return emit_error("refused", str(e), 3)
    except Failure as e:
        return emit_error(e.kind, str(e), 1)
    except (ConnectorError, ValueError) as e:
        return emit_error("connector", str(e), 1)
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
