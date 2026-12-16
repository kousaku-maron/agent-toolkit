#!/usr/bin/env python3
"""The hierophant-green Slack adapter through Codex's Slack connector: it reads and posts as the owner.

    slack_codex.py --home DIR own_user|read_thread|list_files|read_file|post_reply   (JSON in, JSON out)

    own_user     {"link_name", ...} -> {"user"}: the Slack user id of the account link_name names, from its own
                 profile's "User ID" line; "" when the profile names none

    read_thread  {"channel", "thread_ts", "link_name", "cursor", "limit", ...}
                 -> {"messages": [{"ts", "user", "text"}], "next_cursor"}: up to `limit` messages newer than the ts
                    `cursor` ("" from the start), oldest first; next_cursor is the ts to go on from, "" at the end
    list_files   the same input -> {"messages": [{"ts", "files": [{"id", "name", "mime_type", "size"}]}],
                    "next_cursor"}: each message's attachments, from slack_read_thread's structured data, never from
                    a `Files:` line a poster could type
    read_file    {"file_id", "path", "max_bytes", ...} -> {"name", "mime_type", "size"}: writes the file's content to
                 path, from slack_read_file's text, or else from the download_url it gives; kind "too_large" when
                 it is over max_bytes
    post_reply   {"channel", "thread_ts", "link_name", "text", ...}  -> {"ok": true, "ts"}: ts of the reply, "" if Slack's answer
                                                           names none

link_name names Codex's Slack account for the thread's workspace; "" uses Codex's only one.
Exit 0 with the result; exit 1 with {"error": {"kind", "message"}}, kind "rate_limited" when Slack refused for
its rate limit, and "permanent" when retrying cannot help, such as channel_not_found. It calls only
slack.slack_read_user_profile, slack.slack_read_thread, slack.slack_read_file, and slack.slack_send_message, and
post_reply sends only when hierophant.post_refusal allows the thread.
"""
import json
import os
import re
import sys
import urllib.error
import urllib.request

import hierophant
from codex_connector import AppServer, ConnectorError, resolve_link  # hierophant puts orca/lib on sys.path

READ, SEND, PROFILE = "slack.slack_read_thread", "slack.slack_send_message", "slack.slack_read_user_profile"
READ_FILE = "slack.slack_read_file"
OWN_ID = re.compile(r"^User ID: ([UW][A-Z0-9]+)\s*$", re.M)
BLOCK = re.compile(r"\n(?==== THREAD PARENT|--- Reply )")
USER = re.compile(r"From: .*?\(([UWB][A-Z0-9]+)\)")
TS = re.compile(r"Message TS: ([0-9.]+)")


def parse_thread(text):
    """Messages out of the text slack_read_thread returns: blocks that name `From: Name (U...)` and
    `Message TS: ...`, with the message on lines that start with `> `."""
    try:
        text = json.loads(text).get("messages", text)
    except (ValueError, AttributeError):
        pass
    messages = []
    for block in BLOCK.split("\n" + text):
        user, ts = USER.search(block), TS.search(block)
        if user and ts:
            body = "\n".join(line[2:] for line in block.splitlines() if line.startswith("> "))
            messages.append({"ts": ts.group(1), "user": user.group(1), "text": body})
    if not messages and text.strip():
        raise ConnectorError(f"{READ}: no message in its answer: {text[:200]}")
    return messages


def parse_files(structured):
    """[{"ts", "files"}] out of the structuredContent slack_read_thread returns with include_structured_content:
    Slack's own list of each message's attachments, which no text a poster types can add to."""
    rows = ((structured or {}).get("slack_data") or {}).get("messages")
    if not isinstance(rows, list):
        raise ConnectorError(f"{READ}: no slack_data.messages in its structured answer")
    return [{"ts": str(m.get("ts") or ""),
             "files": [{"id": f.get("id"), "name": f.get("name") or f.get("title"), "mime_type": f.get("mimetype"),
                        "size": f.get("size")} for f in m.get("files") or [] if isinstance(f, dict)]}
            for m in rows if isinstance(m, dict) and m.get("ts")]


def page_after(page, cursor, limit):
    """The messages of one slack_read_thread page newer than cursor, and the cursor to go on from ("" at the end)."""
    newer = [m for m in page if float(m["ts"]) > float(cursor or 0)]
    full = len(page) >= limit  # Slack may count the thread's parent, which it always returns
    return newer, max((m["ts"] for m in page), key=float) if full else ""


class FileTooLarge(Exception):
    """The file is larger than the max_bytes read_file was given."""


def download(url, max_bytes):
    if not url.startswith("https://"):
        raise ConnectorError(f"{READ_FILE}: download_url is not https")
    try:
        with urllib.request.urlopen(url, timeout=60) as answer:
            return answer.read(max_bytes + 1)
    except (urllib.error.URLError, OSError) as e:
        raise ConnectorError(f"{READ_FILE}: cannot download the file: {e}") from None


def read_file(server, link, payload):
    """The file's content, from the text slack_read_file returns, or else from the download_url it gives for an
    image or other binary file: a signed URL that needs no token."""
    got = server.call_tool_full(READ_FILE, dict(link, file_id=payload["file_id"]))[1] or {}
    if isinstance(got.get("text_content"), str):
        data = got["text_content"].encode("utf-8")
    elif isinstance((got.get("file_uri") or {}).get("download_url"), str):
        data = download(got["file_uri"]["download_url"], payload["max_bytes"])
    else:
        raise ConnectorError(f"{READ_FILE}: {payload['file_id']}: no content and no download_url")
    if len(data) > payload["max_bytes"]:
        raise FileTooLarge(f"{payload['file_id']} is larger than {payload['max_bytes']} bytes")
    os.makedirs(os.path.dirname(payload["path"]), exist_ok=True)
    with open(payload["path"], "wb") as f:
        f.write(data)
    return {"name": got.get("file_name") or got.get("title") or payload["file_id"],
            "mime_type": got.get("mime_type") or "", "size": len(data)}


def run(server, home, op, payload):
    link, name = {}, payload.get("link_name") or ""
    if name:
        link_id = resolve_link(server, "slack", name)
        if not link_id:
            raise ConnectorError(f"Codex has no Slack account named {name} (link_name in slack.workspaces)")
        link = {"link_id": link_id}
    if op == "own_user":
        text = server.call_tool(PROFILE, dict(link, response_format="detailed"))  # concise leaves the id out
        try:
            text = json.loads(text).get("result", text)
        except (ValueError, AttributeError):
            pass
        found = OWN_ID.search(text)
        return {"user": found.group(1) if found else ""}
    if op in ("read_thread", "list_files"):
        args = dict(link, channel_id=payload["channel"], message_ts=payload["thread_ts"], limit=payload["limit"])
        if payload.get("cursor"):
            args["oldest"] = payload["cursor"]
        if op == "read_thread":
            page = parse_thread(server.call_tool(READ, args))
        else:
            page = parse_files(server.call_tool_full(READ, dict(args, include_structured_content=True))[1])
        newer, next_cursor = page_after(page, payload.get("cursor"), payload["limit"])
        return {"messages": newer, "next_cursor": next_cursor}
    if op == "read_file":
        return read_file(server, link, payload)
    if op == "post_reply":
        refusal = hierophant.post_refusal(home, payload.get("channel"), payload.get("thread_ts"))
        if refusal:
            raise PermissionError(refusal)
        answer = server.call_tool(SEND, dict(link, channel_id=payload["channel"], thread_ts=payload["thread_ts"],
                                             message=payload["text"]))
        return {"ok": True, "ts": hierophant.posted_ts(answer, payload["channel"], payload["thread_ts"])}
    raise KeyError(op)


def main(argv):
    home, rest = hierophant.home_arg(argv)
    if len(rest) != 1 or rest[0] not in ("own_user", "read_thread", "list_files", "read_file", "post_reply"):
        return hierophant.emit_error("usage",
                                     "slack_codex.py --home DIR own_user|read_thread|list_files|read_file|post_reply")
    try:
        cfg = hierophant.load_config(home)
        payload = json.loads(sys.stdin.read() or "{}")
        with AppServer(codex_home=cfg.codex_home or None, client_name="hierophant-green") as server:
            out = run(server, home, rest[0], payload)
    except PermissionError as e:
        return hierophant.emit_error("refused", str(e))
    except FileTooLarge as e:
        return hierophant.emit_error("too_large", str(e))
    except (hierophant.Problem, ValueError, KeyError) as e:
        return hierophant.emit_error("usage", str(e))
    except ConnectorError as e:
        return hierophant.emit_error(hierophant.error_kind(str(e)), str(e))
    except OSError as e:
        return hierophant.emit_error("adapter", f"cannot write the file: {e}")
    print(json.dumps(out, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
