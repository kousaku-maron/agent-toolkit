"""Notion through Codex's Notion connector, for bot adapters. Python standard library only.

A NotionSession calls only the tools in the allowlist it is given, binds every call to one Codex
link, and reads one data source. What a bot may write, and when, stays in the bot's adapter.
"""
import json
import mimetypes
import os
import re
import urllib.parse
import urllib.request
import uuid

from codex_connector import ToolError, resolve_link

FETCH = "notion.fetch"
QUERY = "notion.query-data-sources"
HISTORY = "notion.notion-get-version-changes"
UPDATE_PAGE = "notion.notion-update-page"
SELF = "notion.notion-get-self"
FILE_UPLOAD = "notion.notion-create-file-upload"
MAX_UPLOAD_BYTES = 20 * 1024 * 1024  # notion-create-file-upload's single-part limit
# Notion-flavored Markdown tags that name an existing page, database, or data source; placing one in
# the content would move it under the page written to.
OBJECT_TAG = re.compile(r"<\s*(page|database|data-source)\b", re.I)


class Refused(Exception):
    pass


class Failure(Exception):
    def __init__(self, kind, message):
        super().__init__(message)
        self.kind = kind


def emit_error(kind, message, code):
    print(json.dumps({"error": {"kind": kind, "message": message}}, ensure_ascii=False))
    return code


def tagged_json(text, tag):
    m = re.search(rf"<{tag}>\s*(.*?)\s*</{tag}>", text, re.S)
    if not m:
        return None
    try:
        return json.loads(m.group(1))
    except ValueError:
        return None


def page_url(page_id):
    return f"https://app.notion.com/p/{page_id}"


def page_content(text):
    """The body of a fetched page: the <content> block when there is one, else the text without the
    ancestor path and properties."""
    m = re.search(r"<content>\s*(.*?)\s*</content>", text, re.S)
    if m:
        return m.group(1)
    return re.sub(r"<(ancestor-path|properties)>.*?</\1>", "", text, flags=re.S).strip()


def normalize_id(value):
    """The 32-hex page id in a Notion URL or id, lowercased, or None."""
    runs = re.findall(r"[0-9a-f]{32}", str(value).replace("-", "").lower())
    return runs[-1] if runs else None


def normalize_user(value):
    return str(value).replace("user://", "").lower()


def property_values(value):
    """A Notion property value as a list of strings: a multi-value property comes as a list or as a
    JSON string of one; an empty property is []."""
    if isinstance(value, str) and value.strip().startswith("["):
        try:
            value = json.loads(value)
        except ValueError:
            pass
    if not isinstance(value, list):
        value = [value]
    return [str(v) for v in value if v not in (None, "")]


def person_list(value):
    """A person value is a JSON string of a list of "user://<uuid>" (or already a list)."""
    if isinstance(value, str):
        try:
            value = json.loads(value) if value.strip().startswith("[") else [value]
        except ValueError:
            value = [value]
    return tuple(sorted(normalize_user(v) for v in (value or []) if v))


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


class NotionSession:
    """One Codex app-server session bound to one Notion link and one data source."""

    def __init__(self, server, link_name, data_source_id, allowed_tools):
        self.server, self.link_name, self.data_source_id = server, link_name, data_source_id
        self.allowed_tools = frozenset(allowed_tools)
        self._link = None

    def link_id(self):
        if self._link is None:
            self._link = resolve_link(self.server, "notion", self.link_name)
            if not self._link:
                raise Failure("account", f"no Notion link named {self.link_name!r} in Codex")
        return self._link

    def call(self, tool, args):
        if tool not in self.allowed_tools:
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
        page = self.fetch_json(f"collection://{self.data_source_id}")
        state = tagged_json(page.get("text", ""), "data-source-state") or {}
        props = state.get("schema") or {}
        return {"properties": {p.get("name", name): p.get("type") for name, p in props.items()}}

    def query_pages(self, data):
        """Yields (rows, more) for each page of a notion-query-data-sources request, following next_cursor, its only
        way to page; `more` says another page follows. More rows without a cursor raise Failure rather than end."""
        read = 0
        while True:
            result = json.loads(self.call(QUERY, {"data": data}))
            rows = result.get("results", [])
            read += len(rows)
            if not result.get("has_more"):
                yield rows, False
                return
            if not result.get("next_cursor"):
                raise Failure("adapter", f"{QUERY} says data source {self.data_source_id} has more rows after the "
                                         f"{read} read, but gives no next_cursor to read them")
            yield rows, True
            data = dict(data, start_cursor=result["next_cursor"])

    def version_changes(self, page, since):
        """notion-get-version-changes of a page or data source from `since` (exclusive) to now: {"since", "changes"},
        where "since" is the start of what the changes cover. Notion lists each changed record once, with its
        "contributors", "before", and "after". A range longer than one call reads ends at "older_changes_end_time",
        which then is "since". Raises Failure("history") when Notion gives no changes: no edit access, a range older
        than the plan keeps, or any other error."""
        try:
            got = json.loads(self.call(HISTORY, {"page": page, "start_time": since}))
        except ToolError as e:
            raise Failure("history", str(e)) from None
        except ValueError as e:
            raise Failure("history", f"{HISTORY} answered no JSON: {e}") from None
        if not isinstance(got, dict) or got.get("type") != "changes" or not got.get("start_time"):
            got = got if isinstance(got, dict) else {}
            raise Failure("history", f"{HISTORY}: {got.get('message') or got.get('reason') or 'no changes'}")
        return {"since": got.get("older_changes_end_time") or got["start_time"], "changes": got.get("changes") or []}

    def query_rows(self, data):
        """Every row of a notion-query-data-sources request (see query_pages)."""
        return [row for rows, _ in self.query_pages(data) for row in rows]

    def in_data_source(self, text):
        """Whether a fetched page's ancestor path holds the data source."""
        ancestors = re.search(r"<ancestor-path>(.*?)</ancestor-path>", text, re.S)
        return bool(ancestors) and self.data_source_id.replace("-", "") in ancestors.group(1).replace("-", "")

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
