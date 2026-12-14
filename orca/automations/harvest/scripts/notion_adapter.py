#!/usr/bin/env python3
"""The harvest tracker adapter for Notion, through Codex's Notion connector. Reads only.

    notion_adapter.py --home DIR accounts|schema|list|get|body|find_by_url|search   (JSON in, JSON out)

Exit 0 with the result; exit 1 with {"error": {"kind", "message"}}. Only notion.fetch,
notion.query-data-sources, and notion.search are ever called, so nothing in Notion changes.

    accounts      {}                              -> {"accounts": [{"name", "workspace"}]}
    schema        {}                              -> {"properties": {name: type}, "status_options": [...],
                                                      "url_pattern": regex with an (?P<id>) group}
    list          {"statuses": [...],             -> {"tickets": [Ticket], "truncated": [{"status", "read"}]}: the
                   "assignee": {"property", "user_id"}}   user's tickets, one query per status; a status Notion
                                                     cannot page keeps its newest rows and is named in truncated
    get           {"ids": [...]}                  -> {"tickets": [Ticket | {"id", "missing": true}]}
    body          {"ids": [...]}                  -> {"bodies": {id: {"text", "urls"}}}
    find_by_url   {"urls": [...]}                 -> {"ids": {url: [ticket ids whose page has that URL]}}
    search        {"query", "limit"}              -> {"tickets": [Ticket]}

Ticket = {"id": 32 hex, "url", "title", "status", "urls", "updated_at", "in_data_source"}.
"""
import json
import re
import sys

import harvest
from codex_connector import AppServer, ConnectorError, ToolError  # harvest puts orca/lib on sys.path
from notion_codex import (FETCH, QUERY, Failure, NotionSession, Truncated, emit_error, normalize_id, page_content,
                          page_url, property_values, tagged_json)

SEARCH = "notion.search"
ALLOWED_TOOLS = frozenset({FETCH, QUERY, SEARCH})
ID = r"[0-9a-fA-F]{8}-?[0-9a-fA-F]{4}-?[0-9a-fA-F]{4}-?[0-9a-fA-F]{4}-?[0-9a-fA-F]{12}"
URL_PATTERN = rf"https?://(?:[\w-]+\.)?notion\.(?:so|site|com)/[^\s)\]>\"'|]*?(?P<id>{ID})"
MAX_CANDIDATES = 5  # pages read to confirm one search
NOT_FOUND = re.compile(r"could not find|not found|does not exist|object_not_found", re.I)


def option_names(prop):
    """The option names of a status or select property in a data-source-state schema entry."""
    names = [o.get("name") if isinstance(o, dict) else o for o in prop.get("options") or []]
    return list(dict.fromkeys(n for n in names if isinstance(n, str) and n))


class Notion(NotionSession):
    def __init__(self, cfg, server):
        super().__init__(server, cfg.link_name, cfg.data_source_id, ALLOWED_TOOLS)
        self.cfg = cfg
        self._pages = {}
        self._schema = None

    def raw_schema(self):
        if self._schema is None:
            page = self.fetch_json(f"collection://{self.data_source_id}")
            state = tagged_json(page.get("text", ""), "data-source-state") or {}
            self._schema = {p.get("name", name): p for name, p in (state.get("schema") or {}).items()}
        return self._schema

    def schema(self):
        props = self.raw_schema()
        status = props.get(self.cfg.status_property) or {}
        return {"properties": {name: p.get("type") for name, p in props.items()},
                "status_options": option_names(status), "url_pattern": URL_PATTERN}

    def property_of_type(self, kind):
        """The name of the data source's first property of this type, or ""."""
        return next((n for n, p in self.raw_schema().items() if p.get("type") == kind), "")

    def edited_property(self):
        """The last_edited_time property, read as updated_at, or ""."""
        return self.property_of_type("last_edited_time")

    def ticket(self, page_id, props, in_data_source, extra_urls=()):
        c = self.cfg
        urls = [u for name in c.url_properties for u in property_values(props.get(name))]
        return {"id": page_id, "url": page_url(page_id), "title": str(props.get(c.title_property, "")),
                "status": str(props.get(c.status_property, "")), "urls": list(dict.fromkeys(urls + list(extra_urls))),
                "updated_at": str(props.get(self.edited_property(), "") if self.edited_property() else ""),
                "in_data_source": in_data_source}

    def list(self, statuses, assignee):
        """The tickets assigned to the user, one rows query per status, newest first when the data source has a
        created_time property. A status Notion cannot page keeps the newest rows read, named in "truncated";
        without a created_time property to sort by, "newest" is undefined and it fails instead."""
        c = self.cfg
        created = self.property_of_type("created_time")
        wanted = [c.title_property, c.status_property] + list(c.url_properties)
        if self.edited_property():
            wanted.append(self.edited_property())
        person = {"type": "property", "property": assignee["property"], "propertyType": "person",
                  "operator": "person_contains", "value": {"type": "exact", "value": f"user://{assignee['user_id']}"}}
        tickets, truncated = [], []
        for status in statuses:
            data = {"mode": "rows", "data_source_url": f"collection://{c.data_source_id}", "limit": 100,
                    "filter_properties": wanted,
                    "filter": {"type": "group", "operator": "and", "filters": [person, {
                        "type": "property", "property": c.status_property, "propertyType": "status",
                        "operator": "status_is", "value": {"type": "is_option", "value": status}}]}}
            if created:
                data["sort"] = [{"property": created, "direction": "descending"}]
            try:
                rows = self.query_rows(data)
            except Truncated as e:
                if not created:
                    raise Failure(e.kind, f"status {status!r}: {e}; the data source has no created_time property, "
                                          "so the newest rows cannot be chosen") from None
                rows = e.rows
                truncated.append({"status": status, "read": len(rows)})
            except Failure as e:
                raise Failure(e.kind, f"status {status!r}: {e}") from None
            tickets += [self.ticket(normalize_id(r["url"]), r, True)
                        for r in rows if r.get("url") and normalize_id(r["url"])]
        return {"tickets": tickets, "truncated": truncated}

    def page(self, page_id):
        """The fetched text of a page, or None when Notion says it does not exist. Cached for this process.
        Any other fetch error fails the op, so a passing error never looks like a deleted ticket."""
        if page_id not in self._pages:
            try:
                self._pages[page_id] = self.fetch_json(page_id).get("text", "")
            except ToolError as e:
                if not NOT_FOUND.search(str(e)):
                    raise Failure("adapter", f"fetching {page_id} failed: {e}") from None
                self._pages[page_id] = None
        return self._pages[page_id]

    def page_ticket(self, page_id):
        text = self.page(page_id)
        if text is None:
            return None
        props = tagged_json(text, "properties") or {}
        return self.ticket(page_id, props, self.in_data_source(text), harvest_urls(page_content(text)))

    def get(self, ids):
        out = []
        for raw in ids:
            page_id = normalize_id(raw)
            t = self.page_ticket(page_id) if page_id else None
            out.append(t or {"id": page_id or raw, "missing": True})
        return {"tickets": out}

    def body(self, ids):
        out = {}
        for raw in ids:
            page_id = normalize_id(raw)
            text = self.page(page_id) if page_id else None
            if text is None or not self.in_data_source(text):
                continue
            content = page_content(text)
            props = tagged_json(text, "properties") or {}
            urls = [u for name in self.cfg.url_properties for u in property_values(props.get(name))]
            out[page_id] = {"text": content, "urls": list(dict.fromkeys(urls + harvest_urls(content)))}
        return {"bodies": out}

    def candidates(self, query, limit):
        """Ids of the data source's pages a Notion search returns, best first."""
        text = self.call(SEARCH, {"query": query, "data_source_url": f"collection://{self.data_source_id}",
                                  "page_size": max(1, min(limit, 25))})
        own = self.data_source_id.replace("-", "")
        ids = [i.replace("-", "").lower() for i in re.findall(ID, text)]
        return [i for i in dict.fromkeys(ids) if i != own]

    def find_by_url(self, urls):
        out = {}
        for url in urls:
            keys = harvest.github_keys([url])
            hits = []
            for page_id in self.candidates(url, MAX_CANDIDATES)[:MAX_CANDIDATES]:
                text = self.page(page_id)
                if text and self.in_data_source(text) and keys & harvest.github_keys([text]):
                    hits.append(page_id)
            out[url] = hits
        return {"ids": out}

    def search(self, query, limit):
        tickets = []
        for page_id in self.candidates(query, limit * 2):
            t = self.page_ticket(page_id)
            if t and t["in_data_source"]:
                tickets.append(t)
            if len(tickets) >= limit:
                break
        return {"tickets": tickets}


def harvest_urls(text):
    return [m.group(0) for m in harvest.GITHUB_URL.finditer(text or "")]


OPS = ("accounts", "schema", "list", "get", "body", "find_by_url", "search")


def dispatch(n, op, payload):
    if op == "accounts":
        return n.accounts()
    if op == "schema":
        try:
            return n.schema()
        except ToolError as e:
            raise Failure("schema", f"cannot read data source {n.data_source_id}: {e}") from None
    if op == "list":
        return n.list(payload.get("statuses") or [], payload["assignee"])
    if op == "get":
        return n.get(payload.get("ids") or [])
    if op == "body":
        return n.body(payload.get("ids") or [])
    if op == "find_by_url":
        return n.find_by_url(payload.get("urls") or [])
    return n.search(str(payload.get("query", "")), int(payload.get("limit") or 5))


def main(argv):
    home, rest = harvest.home_arg(argv)
    if len(rest) != 1 or rest[0] not in OPS:
        return harvest.usage_exit(f"usage: notion_adapter.py --home DIR {'|'.join(OPS)}")
    try:
        cfg = harvest.load_config(home)
    except harvest.ConfigError as e:
        return emit_error("config", str(e), 1)
    try:
        payload = json.loads(sys.stdin.read() or "{}")
    except ValueError as e:
        return emit_error("usage", f"stdin is not JSON: {e}", 2)
    try:
        with AppServer(codex_home=cfg.codex_home or None, client_name="harvest") as server:
            result = dispatch(Notion(cfg, server), rest[0], payload)
    except Failure as e:
        return emit_error(e.kind, str(e), 1)
    except (ConnectorError, ValueError) as e:
        return emit_error("connector", str(e), 1)
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
