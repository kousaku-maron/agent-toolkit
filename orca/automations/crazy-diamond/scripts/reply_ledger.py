"""The reply to each review comment: what it says, who decided it, and what of it is on GitHub.

<state>/replies.json holds {"prs": {"o/r#1": {"url", "next", "comments": {<comment id>: record}}}}. Only replies.py writes
it, under <state>/replies.lock. Everybody else reads it. A record is:

    comment     {"id", "type", "url", "updated_at", "thread", "root", "author", "class"}; type is review_comment,
                issue_comment, or review
    policy      {reply kind: post | draft | react | none}, the replies setting for the comment's author; read again from
                the config before anything is written
    changed_at  when a worker or the owner last changed the findings
    findings    [{"id": "R1", "kind", "text"}], in the order of the reply's lines. A needs_owner one also has "question",
                "changes" (the ways to fix it the owner may pick), and "declined" (its line when the owner declines).
                "owner" is the owner's answer: {"decision", "label", "words", "text", "item", "event", "asked_in", "at"};
                label is None when an agent read it from their own words;
                and "heard" the id of the newest answer that was recorded, which stays when a worker drops "owner"
    written     None, or {"as": ...}: post, draft, react, none, or text (a draft GitHub cannot hold, so the report has it);
                leaving (its draft was deleted to post it, and the post is not confirmed); sent (GitHub took the post,
                and nobody saw yet whether it is public or fell into a pending review); or dropped (somebody deleted the
                draft on GitHub, so nobody writes it again)
    sending     the text of a draft that was about to be written, when no answer came back since
    why         what kept the reply from being written, or None

Python standard library only. No I/O but load().
"""
from __future__ import annotations

import crazy_diamond
import pr_stack

POST, DRAFT, REACT, NONE = "post", "draft", "react", "none"
TEXT, LEAVING, SENT, DROPPED = "text", "leaving", "sent", "dropped"

# What the owner decided about one finding. ANSWER_POST is the only one that lets a drafted refusal be posted, and only
# with the text the owner saw.
FIX, DECLINE, ANSWER_POST, KEEP = "fix", "decline", "decline_and_post", "keep_draft"

# Where a reply is: a question to the owner is open; the owner wants a change that no worker has written up yet; it is
# decided and not on GitHub as decided; nothing is left to do.
WAITING, ANSWERED, UNWRITTEN, SETTLED = "waiting", "answered", "unwritten", "settled"

THREAD_TYPE = "review_comment"
LEFT_AFTER = pr_stack.WAIT_LIMIT  # on an open PR, a worker may still be at it before


def load(state):
    return crazy_diamond.read_json(state.replies) or {"prs": {}}


def marker(comment_id):
    return f"<!-- crazy-diamond reply:{comment_id} -->"


def body(record):
    """The reply as GitHub gets it: one line per finding, and the mark."""
    lines = "\n".join(f["text"] for f in record["findings"] if f["text"])
    return f"{lines}\n\n{marker(record['comment']['id'])}"


def has_marker(text, comment_id):
    """True for a reply of crazy-diamond to this comment, also when the owner wrote more below the mark."""
    return any(line.strip().startswith(marker(comment_id)) for line in text.splitlines())


def same_text(a, b):
    def plain(text):
        return "\n".join(line.rstrip() for line in (text or "").replace("\r\n", "\n").strip().split("\n"))
    return plain(a) == plain(b)


def decision(finding):
    return (finding.get("owner") or {}).get("decision")


def _value(finding, policy):
    """What the setting and the owner's answer let happen to this finding's line. Once the owner decided about a refusal,
    only their pick under this very text posts it, whatever the setting is."""
    setting = policy[finding["kind"]]
    if finding["kind"] != "wont_fix" or not finding.get("owner") or setting not in (POST, DRAFT):
        return setting
    approved = decision(finding) == ANSWER_POST and same_text(finding["owner"]["text"], finding["text"])
    return POST if approved else DRAFT


def goal(record):
    """What becomes of the whole reply. Until the owner answered, the setting of the most cautious finding decides. After
    an answer, a reply is posted only when each of its findings may be."""
    findings, policy = record["findings"], record["policy"]
    by_setting = crazy_diamond.reply_for(policy, [f["kind"] for f in findings])
    if any(f["kind"] == "needs_owner" for f in findings) or not any(f.get("owner") for f in findings):
        return by_setting
    values = [_value(f, policy) for f in findings if f["kind"] != "agree"]
    return next((v for v in (DRAFT, NONE, REACT) if v in values), POST)


def may_post(record):
    """True when nothing but the owner's decisions keeps the reply from being posted."""
    return all(record["policy"]["fixed"] == POST for f in record["findings"] if f["kind"] == "fixed")


def open_questions(record):
    """The findings the owner still has to decide: what to do, or whether a drafted refusal may be posted."""
    how = (record["written"] or {}).get("as")

    def is_open(f):
        if f["kind"] == "needs_owner":
            return decision(f) is None
        return (f["kind"] == "wont_fix" and record["policy"]["wont_fix"] in (POST, DRAFT) and may_post(record)
                and how not in (POST, DROPPED)
                and decision(f) not in (KEEP, FIX) and _value(f, record["policy"]) != POST)
    return [f for f in record["findings"] if is_open(f)]


def is_posted(record):
    return (record["written"] or {}).get("as") == POST


def is_final(record):
    return (record["written"] or {}).get("as") in (POST, DROPPED)


def matches(record):
    """True when GitHub has the reply as decided."""
    written, wanted = record["written"] or {}, goal(record)
    if is_final(record):
        return True
    if wanted == DRAFT:
        wanted = DRAFT if record["comment"]["type"] == THREAD_TYPE else TEXT
    return written.get("as") == wanted and (wanted != DRAFT or same_text(written["text"], body(record)))


def step(record):
    if any(decision(f) == FIX and f["kind"] != "fixed" for f in record["findings"]):
        return ANSWERED
    if open_questions(record):
        return WAITING
    return SETTLED if matches(record) else UNWRITTEN


def is_left(record, closed, now):
    """True when the reply should be on GitHub by now and, as far as this file knows, is not. On a closed PR this counts
    every draft, because nobody will come back to it."""
    here = step(record)
    if closed:
        return ((record["written"] or {}).get("as") == DRAFT or here == ANSWERED
                or (here == UNWRITTEN and goal(record) in (POST, DRAFT)))
    return here in (ANSWERED, UNWRITTEN) and now >= crazy_diamond.parse_iso(record["changed_at"]) + LEFT_AFTER


def summary(record):
    """One reply for the output of a command."""
    written = record["written"] or {}
    return {"comment": record["comment"]["id"], "url": record["comment"]["url"], "step": step(record),
            "goal": goal(record), "result": written.get("as") if matches(record) or written.get("as") == DRAFT
            else "not_written", "reply_url": written.get("url"), "why": record["why"], "text": body(record),
            "questions": [f["id"] for f in open_questions(record)], "findings": record["findings"]}
