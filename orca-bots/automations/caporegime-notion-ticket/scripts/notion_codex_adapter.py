#!/usr/bin/env python3
"""The caporegime-notion-ticket adapter, implemented with Codex's Notion connector.

    notion_codex_adapter.py --home DIR accounts|schema|query|get|fetch|bodies|history|append   (JSON in, out)
    notion_codex_adapter.py --home DIR raw links|tools|call ...                    (codex_connector CLI)

Exit 0 with the result; exit 1 with {"error": {"kind", "message"}}; exit 3 when a guard refuses.
Only the tools in ALLOWED_TOOLS are ever called. The one write is `append`: one heading and what follows
it, added at the end of the body of the ticket being processed while its worker runs, once per worker
run (append_refusal). The ticket's existing content is never edited.
"""
import json
import mimetypes
import os
import re
import sys
import urllib.parse
import urllib.request
import uuid

import caporegime

sys.path.insert(0, caporegime.LIB_DIR)
import codex_connector  # noqa: E402
from codex_connector import AppServer, ConnectorError, ToolError, resolve_link  # noqa: E402

FETCH = "notion.fetch"
QUERY = "notion.query-data-sources"
HISTORY = "notion.notion-get-version-changes"
UPDATE_PAGE = "notion.notion-update-page"
FILE_UPLOAD = "notion.notion-create-file-upload"
ALLOWED_TOOLS = frozenset({FETCH, QUERY, HISTORY, UPDATE_PAGE, FILE_UPLOAD})
# notion-update-page may only insert blocks at the end of the page: no property, title, icon, or
# template change, and no edit or replacement of the content already there.
APPEND_ARGS = frozenset({"page_id", "command", "content", "position", "link_id"})
MAX_UPLOAD_BYTES = 20 * 1024 * 1024  # notion-create-file-upload's single-part limit
# Notion-flavored Markdown tags that name an existing page, database, or data source; placing one in
# the content would move it under the ticket.
OBJECT_TAG = re.compile(r"<\s*(page|database|data-source)\b", re.I)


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
    return tuple(sorted(caporegime.normalize_user(v) for v in (value or []) if v))


def page_url(page_id):
    return f"https://app.notion.com/p/{page_id}"


def page_content(text):
    """The body of a fetched page: the <content> block when there is one, else the text without the
    ancestor path and properties."""
    m = re.search(r"<content>\s*(.*?)\s*</content>", text, re.S)
    if m:
        return m.group(1)
    return re.sub(r"<(ancestor-path|properties)>.*?</\1>", "", text, flags=re.S).strip()


def append_markdown(heading, text, media):
    """One `##` heading, the text under it, then each uploaded file on its own line."""
    heading = " ".join(heading.split())
    return "\n\n".join([f"## {heading}", text.strip()] + media) + "\n"


def media_type(name):
    """image/* or video/* for a picture or a video, so Notion shows it inline (an .mp4 it infers itself
    becomes application/mp4, a plain file block); None for anything else, which Notion infers."""
    ctype = mimetypes.guess_type(name)[0] or ""
    return ctype if ctype.split("/")[0] in ("image", "video") else None


def multipart(path, field, ctype):
    """(body, content type) of a multipart/form-data POST with the file in `field`. `ctype` must be the
    type Notion recorded for the upload; a different one is refused with HTTP 400."""
    boundary = uuid.uuid4().hex
    name = os.path.basename(path)
    with open(path, "rb") as f:
        data = f.read()
    head = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"{field}\"; filename=\"{name}\"\r\n"
            f"Content-Type: {ctype}\r\n\r\n").encode()
    return head + data + f"\r\n--{boundary}--\r\n".encode(), f"multipart/form-data; boundary={boundary}"


def upload_target(url):
    """The upload URL when it is https (or http to this machine, for the tests), else raises Refused."""
    u = urllib.parse.urlparse(url or "")
    if u.scheme == "https" or (u.scheme == "http" and u.hostname in ("127.0.0.1", "localhost")):
        return url
    raise Refused(f"notion-create-file-upload returned an upload URL that is not https: {url!r}")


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
        if tool not in ALLOWED_TOOLS:
            raise Refused(f"{tool} is not allowed")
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
        return {name: caporegime.property_values(props.get(name)) for name in caporegime.filter_properties(self.cfg)}

    def row_ticket(self, row):
        c = self.cfg
        return caporegime.Ticket(id=caporegime.normalize_id(row.get("url", "")), url=row.get("url", ""),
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
                + caporegime.filter_properties(c),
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
        inside = self.in_data_source(text)
        props = tagged_json(text, "properties") or {}
        c = self.cfg
        ticket = caporegime.Ticket(id=page_id, url=page_url(page_id), title=str(props.get(c.title_property, page.get("title", ""))),
                            status=str(props.get(c.status_property, "")),
                            assignees=person_list(props.get(c.assignee_property)),
                            properties=self.filter_values(props))
        return ticket, inside

    def in_data_source(self, text):
        ancestors = re.search(r"<ancestor-path>(.*?)</ancestor-path>", text, re.S)
        return bool(ancestors) and self.cfg.data_source_id.replace("-", "") in ancestors.group(1).replace("-", "")

    def get(self, ids):
        out = []
        for raw in ids:
            page_id = caporegime.normalize_id(raw)
            found = self.page(page_id) if page_id else None
            if found is None:
                out.append({"id": page_id or raw, "missing": True})
            else:
                out.append(dict(found[0].to_dict(), in_data_source=found[1]))
        return {"tickets": out}

    def require_in_data_source(self, raw):
        page_id = caporegime.normalize_id(raw)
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

    def bodies(self, ids):
        out = {}
        for raw_id in ids:
            page_id = caporegime.normalize_id(raw_id)
            text = self.fetch_json(page_id).get("text", "") if page_id else ""
            if not self.in_data_source(text):
                raise Refused(f"{raw_id} is not a row of the configured data source")
            out[page_id] = page_content(text)
        return {"bodies": out}

    def upload(self, path):
        """Uploads a local file to Notion; returns the Markdown that places it on a page."""
        name = os.path.basename(path)
        args = {"filename": name}
        if media_type(name):
            args["content_type"] = media_type(name)
        created = json.loads(self.call(FILE_UPLOAD, args))
        body, ctype = multipart(path, created.get("upload_form_field") or "file",
                                created.get("content_type") or "application/octet-stream")
        req = urllib.request.Request(upload_target(created.get("upload_url")), data=body, method="POST",
                                     headers=dict(created.get("upload_headers") or {}, **{"Content-Type": ctype}))
        try:
            with urllib.request.urlopen(req, timeout=300) as r:
                sent = json.loads(r.read() or b"{}")
        except (OSError, ValueError) as e:
            raise Failure("upload", f"uploading {name} failed: {e}") from None
        if not sent.get("suggested_markdown"):
            raise Failure("upload", f"Notion returned no markdown for {name}")
        return sent["suggested_markdown"]

    def append(self, raw_id, heading, text, files):
        """Adds one heading, the text, and the files at the end of the ticket's body."""
        refusal = append_refusal(self, raw_id) or files_refusal(files) or content_refusal(f"{heading}\n{text}")
        if not heading.strip() or not text.strip():
            refusal = refusal or "append needs a heading and a text"
        if refusal:
            raise Refused(refusal)
        page_id = caporegime.normalize_id(raw_id)
        media = [self.upload(path) for path in files]
        self.call(UPDATE_PAGE, {"page_id": page_id, "command": "insert_content",
                                "content": append_markdown(heading, text, media), "position": {"type": "end"}})
        mark_appended(self.cfg, page_id)
        return {"ok": True, "files": len(media)}


def content_refusal(content):
    if OBJECT_TAG.search(content):
        return "the text names a Notion page, database, or data source tag, which would move it; write a link"
    return None


def files_refusal(files):
    """Only pictures and videos go up, so a path from ticket text cannot send a key or a config to Notion."""
    if not isinstance(files, list):
        return "files must be a list of local paths"
    for path in files:
        if not isinstance(path, str) or not os.path.isfile(path):
            return f"{path}: not a file"
        if not media_type(path):
            return f"{path} is not an image or a video"
        if os.path.getsize(path) > MAX_UPLOAD_BYTES:
            return f"{path} is over 20 MiB; link it from the PR instead"
    return None


def append_refusal(notion, raw_page):
    """Why appending to this page is refused, or None. Both the append op and `raw call` use it."""
    page_id = caporegime.normalize_id(raw_page or "")
    if not page_id:
        return "the append names no page_id"
    record = (caporegime.read_json(caporegime.State(notion.cfg.state_dir).processed, {}) or {}).get(page_id)
    if not record or record.get("outcome") != caporegime.IN_PROGRESS:
        return f"{page_id} is not the ticket being processed (state.py mark <id> in_progress first)"
    worker = record.get("worker") or {}
    if worker.get("state") != caporegime.RUNNING:
        return f"{page_id} has no running worker; only a worker's work is written to the ticket"
    if record.get("appended_for") == worker.get("seq"):
        return f"{page_id} already has this worker's section"
    try:
        notion.require_in_data_source(page_id)
    except Refused as e:
        return str(e)
    return None


def mark_appended(cfg, page_id):
    path = caporegime.State(cfg.state_dir).processed
    processed = caporegime.read_json(path, {}) or {}
    record = processed[page_id]
    processed[page_id] = dict(record, appended_for=record["worker"]["seq"], updated=caporegime.now_iso())
    caporegime.write_json(path, processed)


def raw(home, cfg, argv):
    """The codex_connector CLI with this adapter's allowlist and append guard."""
    argv = list(argv)
    if cfg.codex_home and "--codex-home" not in argv:
        argv += ["--codex-home", cfg.codex_home]
    if argv[:1] == ["call"] and "--link" not in argv:
        argv += ["--link", cfg.link_name]
    appended = []

    def guard(server, tool, args):
        if tool == FILE_UPLOAD:
            return "upload files with the append op, which places them on the ticket"
        if tool != UPDATE_PAGE:
            return None
        extra = sorted(set(args) - APPEND_ARGS)
        if extra:
            return f"an append takes only page_id, command, content, and position (not {', '.join(extra)})"
        if args.get("command") != "insert_content" or args.get("position", {"type": "end"}) != {"type": "end"}:
            return 'only command "insert_content" at position {"type": "end"} is allowed'
        if not str(args.get("content", "")).lstrip().startswith("## "):
            return "an append starts with one ## heading"
        page_id = str(args.get("page_id", ""))
        if not re.fullmatch(r"[0-9a-fA-F]{32}", page_id.replace("-", "")):
            return "page_id must be the ticket's 32-hex page id, not a URL"
        refusal = append_refusal(Notion(home, cfg, server), page_id) or content_refusal(str(args["content"]))
        if refusal is None:
            appended.append(caporegime.normalize_id(page_id))
        return refusal

    code = codex_connector.main(argv, allowed_tools=ALLOWED_TOOLS, guard=guard,
                                prog="notion_codex_adapter.py raw")
    if code == 0 and appended:
        mark_appended(cfg, appended[0])
    return code


def emit_error(kind, message, code):
    print(json.dumps({"error": {"kind": kind, "message": message}}, ensure_ascii=False))
    return code


def main(argv):
    home, rest = caporegime.home_arg(argv)
    ops = ("accounts", "schema", "query", "get", "fetch", "bodies", "history", "append", "raw")
    if not rest or rest[0] not in ops:
        return caporegime.usage_exit(f"usage: notion_codex_adapter.py --home DIR {'|'.join(ops)}")
    try:
        cfg = caporegime.load_config(home)
    except caporegime.ConfigError as e:
        return emit_error("config", str(e), 1)
    op = rest[0]
    if op == "raw":
        return raw(home, cfg, rest[1:])
    try:
        payload = json.loads(sys.stdin.read() or "{}") if op in ("get", "fetch", "bodies", "history", "append") else {}
    except ValueError as e:
        return emit_error("usage", f"stdin is not JSON: {e}", 2)
    try:
        with AppServer(codex_home=cfg.codex_home or None, client_name="caporegime-notion-ticket") as server:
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
            elif op == "bodies":
                result = n.bodies(payload.get("ids", []))
            elif op == "history":
                result = n.history(payload.get("id", ""), payload.get("since"))
            else:
                result = n.append(payload.get("id", ""), str(payload.get("heading", "")), str(payload.get("text", "")),
                                  payload.get("files") or [])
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
