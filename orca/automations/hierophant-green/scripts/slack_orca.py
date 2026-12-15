#!/usr/bin/env python3
"""The hierophant-green Slack adapter through `orca slack`: it reads and posts as the bot, in threads the bot is in.

    slack_orca.py --home DIR read_thread|post_reply   (JSON in, JSON out)

    read_thread  {"url", "cursor", ...} -> {"messages": [{"ts", "user", "text"}], "next_cursor": ""}
                 the thread's latest 100 messages newer than the ts `cursor`, in one `orca slack read --json`
    post_reply   {"url", "channel", "thread_ts", "text", ...} -> {"ok": true, "ts"}   (`orca slack post <url> --json`)
                 ts of the reply when the answer names it, else ""

Exit 0 with the result; exit 1 with {"error": {"kind", "message"}}, kind "rate_limited" when orca says so.
post_reply sends only when hierophant.post_refusal allows the thread. `orca slack post` may send after it
answers, before the reply has a ts, so put the bot's user id in config ignore_users: its replies then never wake the agent.
"""
import json
import os
import re
import subprocess
import sys

import hierophant

LIMIT = "100"  # the most `orca slack read` returns at once


def orca(*args, text=None):
    p = subprocess.run([os.environ.get("ORCA_BIN") or "orca", "slack", *args], input=text, capture_output=True,
                       text=True, timeout=90)
    if p.returncode != 0:
        detail = (p.stderr or p.stdout).strip().splitlines()
        raise RuntimeError(f"orca slack {args[0]} exited {p.returncode}: {detail[-1] if detail else 'no output'}")
    return p.stdout


def field(message, *names):
    for name in names:
        value = message
        for part in name.split("."):
            value = value.get(part) if isinstance(value, dict) else None
        if isinstance(value, str) and value:
            return value
    return ""


def parse_read(out):
    """Messages out of `orca slack read --json`: a list, or an object with "messages", whose entries carry a
    ts (or a ref that ends in it), a user id, and text."""
    data = json.loads(out)
    rows = data.get("messages") if isinstance(data, dict) else data
    if not isinstance(rows, list):
        raise RuntimeError("orca slack read --json: no list of messages")
    messages = []
    for row in rows:
        ts = field(row, "ts") or field(row, "ref").rsplit(":", 1)[-1]
        user = field(row, "user", "userId", "user.id", "author.id")
        if not re.fullmatch(r"\d+\.\d+", ts):
            raise RuntimeError(f"orca slack read --json: a message with no ts: {json.dumps(row)[:200]}")
        messages.append({"ts": ts, "user": user, "text": field(row, "text")})
    return messages


def main(argv):
    home, rest = hierophant.home_arg(argv)
    if len(rest) != 1 or rest[0] not in ("read_thread", "post_reply"):
        return hierophant.emit_error("usage", "slack_orca.py --home DIR read_thread|post_reply")
    try:
        payload = json.loads(sys.stdin.read() or "{}")
        if rest[0] == "read_thread":
            page = parse_read(orca("read", payload["url"], "--limit", LIMIT, "--json"))
            newer = [m for m in page if float(m["ts"]) > float(payload.get("cursor") or 0)]
            out = {"messages": newer, "next_cursor": ""}
        else:
            _, channel, thread_ts = hierophant.parse_thread_link(payload["url"])  # where orca posts
            refusal = hierophant.post_refusal(home, channel, thread_ts)
            if refusal:
                return hierophant.emit_error("refused", refusal)
            answer = orca("post", payload["url"], "--text-file", "-", "--json", text=payload["text"])
            out = {"ok": True, "ts": hierophant.posted_ts(answer, channel, thread_ts)}
    except (ValueError, KeyError, hierophant.Problem) as e:
        return hierophant.emit_error("usage", str(e))
    except (RuntimeError, OSError, subprocess.TimeoutExpired) as e:
        return hierophant.emit_error(hierophant.error_kind(str(e)), str(e))
    print(json.dumps(out, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
