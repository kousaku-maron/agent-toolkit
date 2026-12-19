#!/usr/bin/env python3
"""A fake `codex app-server` for the tests: JSON-RPC over stdio, Notion answers from a JSON fixture.

    FAKE_CODEX_FIXTURE=fixture.json FAKE_CODEX_LOG=calls.jsonl fake_codex.py app-server

The fixture holds "links", "data_source_id", "schema" {name: type}, "rows" [{id, title, status, assignees,
in_data_source, edited?, props?: {name: value}, body?}], "history", and "upload_url" (where
notion-create-file-upload sends the file). A row's "edited" is its last edit time: the value of the schema's
last_edited_time property and fetch's page_last_edited_at. An insert_content append adds its content to the
row's body and moves "edited" one second on, writing the fixture back as Notion would keep the edit. Each
tool call is appended to the log as one JSON line.
"""
import datetime
import json
import os
import sys

PAGE_SIZE = 2
TOOLS = ("notion.fetch", "notion.query-data-sources", "notion.notion-get-version-changes",
         "notion.notion-update-page", "notion.notion-create-file-upload", "notion.search")


def load():
    with open(os.environ["FAKE_CODEX_FIXTURE"], encoding="utf-8") as f:
        return json.load(f)


def save(fx):
    out = {k: v for k, v in fx.items() if k != "schema_names"}
    with open(os.environ["FAKE_CODEX_FIXTURE"], "w", encoding="utf-8") as f:
        json.dump(out, f)


def log(entry):
    path = os.environ.get("FAKE_CODEX_LOG")
    if path:
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry) + "\n")


def tool_list(fx):
    link_doc = "The account to use. One of: " + json.dumps(fx.get("links", []))
    return {name: {"name": name, "inputSchema": {"properties": {"link_id": {"description": link_doc}}}}
            for name in TOOLS} if fx.get("links") else {}


def text_result(text, error=False):
    return {"content": [{"type": "text", "text": text}], "isError": error}


def dashed(hex32):
    h = hex32.replace("-", "")
    return f"{h[:8]}-{h[8:12]}-{h[12:16]}-{h[16:20]}-{h[20:]}"


def props_of(fx, row):
    s = fx["schema_names"]
    props = dict(row.get("props", {}), **{s["title"]: row["title"], s["status"]: row["status"],
                                          s["person"]: json.dumps([f"user://{a}" for a in row["assignees"]])})
    if s["edited"]:
        props[s["edited"]] = row.get("edited", "")
    return props


def later(stamp):
    t = datetime.datetime.fromisoformat((stamp or "2026-01-01T00:00:00.000Z").replace("Z", "+00:00"))
    return (t + datetime.timedelta(seconds=1)).strftime("%Y-%m-%dT%H:%M:%S.") + f"{t.microsecond // 1000:03d}Z"


def call(fx, tool, args):
    link_ids = {link["link_id"] for link in fx.get("links", [])}
    if args.get("link_id") not in link_ids:
        return text_result("unknown link_id", True)
    rows = {r["id"]: r for r in fx.get("rows", [])}
    if tool == "notion.fetch":
        ref = args["id"]
        if ref.startswith("collection://"):
            schema = {name: {"name": name, "type": t} for name, t in fx["schema"].items()}
            text = f"<data-source-state>\n{json.dumps({'schema': schema})}\n</data-source-state>"
            return text_result(json.dumps({"id": ref, "title": "Tickets", "text": text}))
        row = rows.get(ref.replace("-", ""))
        if row is None:
            return text_result("Could not find page", True)
        parent = fx["data_source_id"] if row.get("in_data_source", True) else "99999999-9999-9999-9999-999999999999"
        text = (f"<ancestor-path>collection://{parent}</ancestor-path>\n"
                f"<properties>\n{json.dumps(props_of(fx, row))}\n</properties>\n"
                f"<content>\n{row.get('body', 'body of ' + row['title'])}\n</content>")
        return text_result(json.dumps({"id": dashed(row["id"]), "title": row["title"], "text": text,
                                       "page_last_edited_at": row.get("edited", "")}))
    if tool == "notion.query-data-sources":
        data = args["data"]
        picked = [r for r in fx.get("rows", []) if r.get("in_data_source", True)]
        for flt in data["filter"]["filters"]:
            if flt["property"] not in fx["schema"]:
                return text_result(f"Cannot apply the filter on {flt['property']}", True)
            value = flt["value"]["value"]
            if flt["operator"] == "person_contains":
                picked = [r for r in picked if value.replace("user://", "") in r["assignees"]]
            elif flt["operator"] == "status_is_not":
                picked = [r for r in picked if r["status"] != value]
        start = int(data.get("start_cursor") or 0)
        page = picked[start:start + PAGE_SIZE]
        results = [dict(props_of(fx, r), url=f"https://app.notion.com/p/{r['id']}") for r in page]
        more = start + PAGE_SIZE < len(picked)
        out = {"results": results, "has_more": more}
        if more:
            out["next_cursor"] = str(start + PAGE_SIZE)
        return text_result(json.dumps(out))
    if tool == "notion.notion-get-version-changes":
        return text_result(fx.get("history", "no changes"))
    if tool == "notion.notion-update-page":
        row = rows.get(str(args["page_id"]).replace("-", ""))
        if row is not None and args.get("command") == "insert_content":
            row["body"] = row.get("body", "body of " + row["title"]) + "\n" + args["content"]
            row["edited"] = later(row.get("edited"))
            save(fx)
        return text_result(json.dumps({"page_id": args["page_id"]}))
    if tool == "notion.notion-create-file-upload":
        upload_id = "upload-" + args["filename"]
        return text_result(json.dumps({"file_upload_id": upload_id, "filename": args["filename"],
                                       "content_type": args.get("content_type", "application/octet-stream"),
                                       "upload_url": fx["upload_url"], "upload_method": "POST",
                                       "upload_headers": {"X-Upload": upload_id}, "upload_form_field": "file"}))
    return text_result(f"{tool} is not faked", True)


def main():
    fx = load()
    names = {t: n for n, t in fx["schema"].items()}
    fx["schema_names"] = {"title": names.get("title", "Name"), "status": names.get("status", "Status"),
                          "person": names.get("person", "Assignee"), "edited": names.get("last_edited_time")}
    for line in sys.stdin:
        msg = json.loads(line)
        if "id" not in msg:
            continue
        method, params = msg["method"], msg.get("params", {})
        if method == "initialize":
            result = {"userAgent": "fake"}
        elif method == "mcpServerStatus/list":
            result = {"data": [{"name": "codex_apps", "tools": tool_list(fx)}]}
        elif method == "thread/start":
            result = {"thread": {"id": "thread-1"}}
        elif method == "mcpServer/tool/call":
            log({"tool": params["tool"], "arguments": params["arguments"]})
            result = call(fx, params["tool"], params["arguments"])
        else:
            print(json.dumps({"jsonrpc": "2.0", "id": msg["id"], "error": {"message": f"no {method}"}}), flush=True)
            continue
        print(json.dumps({"jsonrpc": "2.0", "id": msg["id"], "result": result}), flush=True)


if __name__ == "__main__":
    main()
