"""What the owner reads about replies to review comments on the Orca item, and what their answer there decided.

A reply that the setting keeps a draft is posted only when the owner picked the option that says so, under a question
that showed the text. read_answers() takes that from the item's events, so no agent has to judge whether an answer
allows a post. The owner reads Japanese. Python standard library only, no I/O.
"""
from __future__ import annotations

import reply_ledger
import reply_permission
from crazy_diamond import ALLOWED, WONT_FIX
from reply_ledger import ANSWER_POST, DECLINE, FIX, KEEP, POST

MAX_ASKS = 5        # one orca bot item set
MAX_COMMENT = 8000  # its --comment-file, when it has an --ask

DEFAULT_CHANGE = "直す"
DECLINE_AND_POST = "直さない。下の返信を投稿する"
DECLINE_KEEP = "直さない。返信は下書きのまま残す"
JUST_DECLINE = "直さない"
POST_IT = "この返信を投稿する"
KEEP_IT = "投稿せず、下書きのまま残す"
FIX_IT = "やっぱり直す"
APPROVE = "直さない理由を、下の文面で返信してよいですか？"
# Why a permission of the person who raised the finding did not post the reply, by the code of reply_permission.refusal()
NOT_BY_ITSELF = {
    reply_permission.REASON: "すぐ直す指摘ではないと worker が確かめた記録がないため",
    reply_permission.QUOTE: "直さなくてよいという文を、指摘した人の言葉として確かめられなかったため",
    reply_permission.CHANGED: "worker が読んだ後に、指摘した人が何かを書いたか、直したか、消したため",
    reply_permission.ITEM: "ほかの PR に回す作業を持つ Orca の item を、確かめられなかったため",
}
ASKED_BEFORE = "この指摘か、同じスレッドのほかの指摘を前にもあなたに聞いたか、あなたが返信の下書きを消したため"
POSTED_WITHOUT_YOU = "**聞かずに投稿した「直さない」の返信**"
RESERVED = (DECLINE_AND_POST, DECLINE_KEEP, JUST_DECLINE, POST_IT, KEEP_IT, FIX_IT)
CHOSEN = " → "  # Orca writes an answer to several questions as "<question> → <option>", one per line


def prompt(number, finding):
    """The question line. The PR and the id keep it apart from every other question on the item."""
    asked = finding["question"] if finding["kind"] == "needs_owner" else APPROVE
    return f"{_about(number, finding)}{asked}"


def _about(number, finding):
    return f"#{number} {finding['id']}. "


def line_of(finding):
    """The line of the reply when the owner decides against a change."""
    return finding["declined"] if finding["kind"] == "needs_owner" else finding["text"]


def options(record, finding):
    """[(label, decision)] of the finding's question."""
    if finding["kind"] != "needs_owner":
        return [(POST_IT, ANSWER_POST), (KEEP_IT, KEEP), (FIX_IT, FIX)]
    changes = [(label, FIX) for label in finding["changes"]]
    if _posts(record, finding):
        return [*changes, (DECLINE_AND_POST, ANSWER_POST), (DECLINE_KEEP, KEEP)]
    return [*changes, (JUST_DECLINE, DECLINE)]


def _posts(record, finding):
    """True when the refusal of this finding may reach GitHub once the owner approves it."""
    kind = ALLOWED if finding["kind"] == ALLOWED else WONT_FIX
    return (record["policy"][kind] in (POST, reply_ledger.DRAFT) and reply_ledger.may_post(record)
            and not reply_ledger.is_posted(record))


def _after(setting):
    return {POST: "投稿します", reply_ledger.DRAFT: "下書きに残します"}.get(setting, "書きません")


def _section(record, finding):
    lines = [f"**{finding['id']}** [元のコメント]({record['comment']['url']})", ""]
    if _posts(record, finding):
        picked = DECLINE_AND_POST if finding["kind"] == "needs_owner" else POST_IT
        lines += [f"「{picked}」を選ぶと、次の文を、あなたの返信として GitHub に投稿します。", "", quoted(line_of(finding))]
    elif not reply_ledger.is_posted(record):
        lines += ["直さないときの返信は次の文です。設定により、投稿しません。", "", quoted(line_of(finding))]
    if finding["kind"] == ALLOWED:
        lines += ["", *_permission(finding), f"- **そのまま投稿しなかった理由**: {_why_asked(finding, record['policy'])}"]
    others = [f for f in record["findings"] if f is not finding and f["text"]]
    if others:
        lines += ["", "同じ返信に入る、ほかの指摘への文です。全部が決まるまで、返信は投稿しません。", ""]
        lines += [quoted(f["text"]) for f in others]
        if _posts(record, finding) and record["policy"]["fixed"] != POST and any(f["kind"] == "needs_owner" for f in others):
            lines += ["", f"ほかの指摘を直したときは、設定どおり、返信の全体を{_after(record['policy']['fixed'])}。"]
    if finding["kind"] == "needs_owner" and not reply_ledger.is_posted(record):
        lines += ["", f"直すほうを選ぶと、直した後の返信は、設定どおり{_after(record['policy']['fixed'])}。"]
    return "\n".join(lines) + "\n"


def _permission(finding):
    """What the worker found for a permission, as far as it gave it."""
    allowed, link = finding.get("allowed", {}), (finding.get("proof") or {}).get("quote_url")
    lines = []
    if allowed.get("quote"):
        lines.append(f"- **指摘した人の言葉**: 「{' '.join(allowed['quote'].split())}」" + (f"（[元の文]({link})）" if link else ""))
    if allowed.get("why_not_act"):
        lines.append(f"- **すぐ直す指摘にしなかった理由**: {allowed['why_not_act']}")
    if allowed.get("follow_up"):
        lines.append(f"- **作業を持つ item**: {allowed['follow_up']}")
    return lines


def _why_asked(finding, policy):
    if reply_ledger.owner_spoke(finding):
        return "この指摘に、あなたがもう答えているため"
    if policy[ALLOWED] != POST:
        return "投稿の前に聞く設定になっているため"
    refused = (finding.get("proof") or {}).get("refused")
    first = NOT_BY_ITSELF[refused["code"]] if refused else ""
    if finding.get("asked"):
        return ASKED_BEFORE + (f"。はじめに投稿しなかったのは、{first}" if first else "")
    return first


def note(records, events, room):
    """What the item still has to say about the replies that a permission posted without the owner, as far as it fits, or
    "". Each block starts with a line that no other has, so an event that holds the line holds the block."""
    said = {line.strip() for e in events for line in ((e.get("data") or {}).get("text") or "").splitlines()}
    out = ""
    for record in records:
        allowed = reply_ledger.let_go(record)
        if not allowed:
            continue
        first = f"{POSTED_WITHOUT_YOU}: {record['written']['url']}"
        lines = [first, "", f"指摘した人が、この PR では直さなくてよいと書いていました。[元のコメント]({record['comment']['url']})", ""]
        for finding in allowed:
            lines += [f"返信した文: {finding['text']}", "", *_permission(finding), ""]
        block = "\n".join(lines)
        if first not in said and (not out or len(out) + len(block) < room):
            out += block + "\n"
    return out


def quoted(line):
    return f"> {line}"


def ask(number, records, most, room):
    """(comment, [finding ids], orca arguments, how many questions are left out) for the open questions that fit."""
    sections, ids, args, left_out = [], [], [], 0
    for record in records:
        for finding in reply_ledger.open_questions(record):
            section = _section(record, finding)
            if len(ids) >= most or len("\n".join([*sections, section])) > room:
                left_out += 1
                continue
            sections.append(section)
            ids.append(finding["id"])
            args += ["--ask", prompt(number, finding)]
            for label, _ in options(record, finding):
                args += ["--option", label]
    return "\n".join(sections), ids, args, left_out


def read_answers(number, record, finding, events):
    """The owner's latest answer to the question about this finding, out of the item's events: {"decision", "label",
    "words", "text", "event", "asked_in", "at"}, or None when there is none since the last one that was recorded.
    decision is None when their words are no option of the question. It is None too when they wrote something else on the
    item after they picked an option: that may take the pick back."""
    asked = _asked(events)
    question, line = prompt(number, finding), line_of(finding)
    if not any(q.get("prompt") == question for questions in asked.values() for q in questions):
        return None
    for event in reversed(_unheard(finding, events)):
        if not _by_owner(event):
            continue
        questions = asked.get(event["data"].get("answers")) or []
        said = _said(questions, event)
        if question not in said:
            if _only_picks(questions, said):
                continue
            return own_words(event)
        label = said[question]
        decision = dict(options(record, finding)).get(label) if label in _labels(questions, question) else None
        if decision is None:
            return own_words(event)
        if decision == ANSWER_POST and not _showed(events, event["data"]["answers"], line):
            decision = DECLINE  # the text changed after they were asked, so this answer allows no post
        return {**own_words(event), "decision": decision, "label": label, "words": label,
                "text": line if decision == ANSWER_POST else None}
    return None


def words_since_approval(number, finding, events):
    """What the owner wrote on the item after the approval that was recorded, when it may be about this finding, or None."""
    asked = _asked(events)
    for event in filter(_by_owner, reversed(_unheard(finding, events))):
        questions = asked.get(event["data"].get("answers")) or []
        said = _said(questions, event)
        if not _only_picks(questions, said) or any(q.startswith(_about(number, finding)) for q in said):
            return own_words(event)
    return None


def _asked(events):
    """{event id: the questions it asked}"""
    return {e.get("id"): e["data"]["ask"].get("questions") or [] for e in events if (e.get("data") or {}).get("ask")}


def own_words(event):
    """An answer that nobody has read yet."""
    data = event["data"]
    return {"decision": None, "label": None, "words": (data.get("text") or "").strip(), "text": None,
            "event": event["id"], "asked_in": data.get("answers"), "at": event.get("at")}


def last_words(finding, events):
    """The owner's newest comment on the item since the last answer that was recorded, or None."""
    return next((own_words(e) for e in reversed(_unheard(finding, events)) if _by_owner(e)), None)


def _by_owner(event):
    return event.get("kind") == "commented" and (event.get("actor") or {}).get("kind") == "owner"


def _said(questions, event):
    """{question: what they answered}, and None as a key for words that belong to no question."""
    text = (event["data"].get("text") or "").strip()
    if len(questions) == 1:
        return {questions[0].get("prompt"): text}
    said = {}
    for line in filter(None, map(str.strip, text.splitlines())):
        question = next((q["prompt"] for q in questions if line.startswith(q["prompt"] + CHOSEN)), None)
        said[question] = line[len(question + CHOSEN):].strip() if question else line
    return said


def _labels(questions, question):
    return {o.get("label") for q in questions if q.get("prompt") == question for o in q.get("options") or []}


def _only_picks(questions, said):
    return bool(said) and all(words in _labels(questions, question) for question, words in said.items())


def _showed(events, asked_in, line):
    ask = next(e["data"]["ask"] for e in events if e.get("id") == asked_in)
    return quoted(line) in (ask.get("context") or "").splitlines()


def _unheard(finding, events):
    """The events after the one of the answer recorded last for this finding, so that no answer counts twice."""
    ids = [e.get("id") for e in events]
    heard = finding.get("heard")
    return events[ids.index(heard) + 1:] if heard in ids else events
