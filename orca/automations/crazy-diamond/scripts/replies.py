#!/usr/bin/env python3
"""Writes crazy-diamond's replies to review comments. Nobody else posts, drafts, or deletes one.

    replies.py [--home DIR] write --repo <OWNER/REPO> --pr <N> --input-file <json>
                                                  (a worker) records what it found for each comment, and writes each reply
                                                  as the replies setting and the owner's answers allow. A
                                                  wont_fix_allowed finding is posted without the owner only when
                                                  reply_permission.py refuses nothing, and no flag skips that
    replies.py [--home DIR] thread --repo <OWNER/REPO> --pr <N> --comment <id> [--thread <thread id>]
                                                  prints the comment's author, everything written there in order, and
                                                  `read`, which changes when that author writes, edits, or deletes
                                                  something there
    replies.py [--home DIR] ask --repo <OWNER/REPO> --pr <N> --comment-file <path> [--append] [--max <n>]
                                                  writes the open questions about replies to the path, records that
                                                  the owner was asked them, and prints the arguments of their orca bot
                                                  item set; --append adds them to a comment that is there; exit 1 when
                                                  none is open or fits
    replies.py [--home DIR] answer --repo <OWNER/REPO> --pr <N> --item <n> --spec-file <path>
                                   [--read <id>=<fix|decline|keep_draft>]... [--restart]
                                                  reads the owner's answers from the item, records them, writes the
                                                  replies that are decided, and writes the spec of the worker for the
                                                  changes they want. --read says what words that match no option mean;
                                                  it never allows a post. --restart also puts the changes of earlier
                                                  answers in the spec, for when their worker is gone
    replies.py [--home DIR] note --repo <OWNER/REPO> --pr <N> --item <n> --comment-file <path>
                                                  writes to the path what the item does not say yet about the replies
                                                  that were posted by a permission, and prints the arguments of its orca
                                                  bot item comment; exit 1 when there is nothing left to note
    replies.py [--home DIR] settle --repo <OWNER/REPO> --pr <N> [--owner-approved]
                                                  tries again what is decided and not on GitHub yet; safe to run again.
                                                  --owner-approved also posts on a merged or closed PR
    replies.py [--home DIR] list [--repo <OWNER/REPO>] [--pr <N>]
                                                  prints every reply and where it is; asks GitHub nothing

A reply to a thread cannot be posted while its author has a pending review. So when the pending review holds nothing
but this script's own unedited drafts, and all of them are decided, it deletes them, and then posts. It leaves
everything where it is when the owner wrote anything there. The text is in replies.json before a draft is deleted, and each
reply ends with a mark, so a run after a crash neither loses nor repeats one.

Exit codes: 0 done; 1 a reply could not be written as it should be, or nothing to ask; 2 usage or refused input;
10 config; 11 gh auth; 12 GitHub.
"""
from __future__ import annotations

import contextlib
import dataclasses
import fcntl
import json
import os
import re
import sys

import crazy_diamond
import follow_up_item
import orca_item
import reply_github
import reply_ledger
import reply_permission
import reply_questions
from crazy_diamond import ALLOWED, WONT_FIX, GhError, TriageError
from record_fields import as_count, as_line, as_list, as_object, as_text
from reply_ledger import (ANSWER_POST, ANSWERED, DECLINE, DRAFT, DROPPED, FIX, KEEP, LEAVING, NONE, POST, REACT, SENT,
                          TEXT, THREAD_TYPE, body, goal, has_marker, is_final, matches, same_text, step)
from verifier_questions import MAX_ASK, MAX_OPTION_LABEL

USAGE = __doc__.split("\n\n", 1)[1]
SKILL = os.path.join(crazy_diamond.SCRIPTS_DIR, "..", "skills", "crazy-diamond", "SKILL.md")
MAX_CHANGES = 5
STOP_CODES = {"config": 10, "auth": 11, "api": 12}


@contextlib.contextmanager
def writing(state):
    """Holds <state>/replies.lock and yields the ledger. A worker waits here while another one writes to GitHub, and the
    precheck does not, because it only reads the file."""
    os.makedirs(state.dir, exist_ok=True)
    with open(os.path.join(state.dir, "replies.lock"), "a", encoding="utf-8") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield reply_ledger.load(state)


def policies_now(cfg, state, key, facts=()):
    """{comment id: policy} by today's config for the PR's replies that are not on GitHub for good, and for the comments
    in facts. Asks GitHub only when an override names a team."""
    records = (reply_ledger.load(state)["prs"].get(key) or {"comments": {}})["comments"].values()
    known = {r["comment"]["id"]: r["comment"] for r in records if not is_final(r)}
    return crazy_diamond.reply_policies(cfg.replies, [*{**known, **{f["id"]: f for f in facts}}.values()])


def renew_policies(pr, policies):
    for cid in policies.keys() & pr["comments"].keys():
        pr["comments"][cid]["policy"] = policies[cid]


# ---------------------------------------------------------------- GitHub

class Settler:
    """Makes GitHub match the records of one PR. It saves the ledger after each write and reads the state again after
    each group of them, so that it may be killed anywhere and run again."""

    def __init__(self, state, ledger, repo, number, closed_ok=False, held=()):
        """held has the ids of comments whose replies stay as they are in this run."""
        self.state, self.ledger, self.repo, self.number, self.closed_ok = state, ledger, repo, number, closed_ok
        self.pr = ledger["prs"][f"{repo}#{number}"]
        self.todo = [r for r in self.pr["comments"].values()
                     if not is_final(r) and (not matches(r) or (r["written"] or {}).get("as") == DRAFT
                                             or reply_ledger.to_prove(r))
                     and r["comment"]["id"] not in held]
        self.view = None
        self.edited = set()  # comment ids whose draft the owner changed

    def save(self):
        crazy_diamond.write_json(self.state.replies, self.ledger)

    def run(self):
        for record in self.todo:
            record["why"] = None
        try:
            if self.todo:
                self.settle()
        except GhError as e:
            for record in self.todo:
                if not matches(record):
                    record["why"] = f"GitHub: {e.message}"
        for record in self.todo:
            refused = [f["proof"]["refused"]["why"] for f in reply_ledger.to_prove(record)
                       if "proof" in f and f["proof"]["refused"]]
            if refused and not is_final(record):
                record["why"] = record["why"] or f"not posted, because {'; '.join(refused)}"
        self.save()

    def settle(self):
        self.look()
        if self.view.state != "OPEN" and not self.closed_ok:
            for record in self.todo:
                if not matches(record):
                    record["why"] = f"the PR is {self.view.state.lower()}, so nothing was written without the owner's word"
            return
        blocked = self.make_room([r for r in self.todo if in_thread(r) and self.to_post(r)])
        threads = [r for r in self.todo if in_thread(r) and self.to_post(r)]  # as they are after another look
        if not blocked and threads:
            for record in threads:
                self.attempt(record, self.post_in_thread)
            self.look()
            blocked = self.blocker([]) and "a pending review was started while the replies were being posted"
        for record in self.todo:
            if is_final(record) or (record["written"] or {}).get("as") == SENT:
                continue
            wanted = goal(record)
            if wanted == POST and in_thread(record) and blocked:
                self.attempt(record, self.draft)
                record["why"] = record["why"] or f"not posted, because {blocked}"
            elif wanted == DRAFT and in_thread(record):
                self.attempt(record, self.draft)
            elif wanted == DRAFT:
                self.wrote(record, TEXT)
            elif wanted in (REACT, NONE) and (record["written"] or {}).get("as") != DRAFT:
                self.attempt(record, self.react if wanted == REACT else lambda r: self.wrote(r, NONE))
            elif wanted == POST and not in_thread(record):
                self.attempt(record, self.post_conversation)

    @staticmethod
    def to_post(record):
        return goal(record) == POST and not is_final(record) and (record["written"] or {}).get("as") != SENT

    def attempt(self, record, write):
        try:
            write(record)
        except GhError as e:
            record["why"] = f"GitHub: {e.message}"
            self.save()

    def wrote(self, record, how, **facts):
        record["written"] = {"as": how, "at": crazy_diamond.now_iso(), **facts}
        self.save()

    # What is there

    def look(self):
        """Reads GitHub, checks each permission again, and corrects each record's `written`."""
        self.view = reply_github.look(self.repo, self.number, [r["comment"]["thread"] for r in self.todo if in_thread(r)])
        self.pr["url"] = self.view.url
        posted = list(self.view.posted)
        if any(not in_thread(r) and (goal(r) == POST or reply_ledger.to_prove(r)) and not is_final(r) for r in self.todo):
            posted += reply_github.conversation(self.repo, self.number, self.view.viewer)
        self.edited = set()
        for record in self.todo:
            self.reconcile(record, posted)  # by the proof of the last run: whether a draft that is gone was to be posted
        self.prove()
        self.save()
        if self.sweep():
            self.prove()
            self.save()

    def prove(self):
        """Checks the permission of each finding that may be posted by it, against GitHub and Orca as they are now. A reply
        that GitHub took keeps the proof it was posted with. Once the owner was asked about a finding, no permission in another
        comment of its thread posts anything, because it may be about the same thing. In the same comment that holds until
        their answer is recorded, because it may be about all of it."""
        asked = [r["comment"] for r in self.pr["comments"].values()
                 if in_thread(r) and any(map(reply_ledger.with_owner, r["findings"]))]
        records = [r for r in self.todo if reply_ledger.to_prove(r) and not is_final(r)
                   and (r["written"] or {}).get("as") != SENT]
        for record in records:
            here = record["comment"]
            if any(c["thread"] == here["thread"] and c["id"] != here["id"] for c in asked) or any(
                    f.get("asked") and not f.get("owner") for f in record["findings"]):
                for finding in reply_ledger.to_prove(record):
                    finding["asked"] = True
        if not records:
            return
        places = reply_github.read_places({r["comment"]["id"]: r["comment"]["thread"] for r in records})
        for record in records:
            place = places[record["comment"]["id"]]
            for finding in reply_ledger.to_prove(record):
                said = reply_permission.quoted_in(finding, place)
                finding["proof"] = {
                    "at": crazy_diamond.now_iso(), "quote_url": said.url if said else None,
                    "refused": reply_permission.refusal(finding, place, lambda item: follow_up_item.read_open_item(
                        item, self.repo, self.number, [record["comment"]["url"]]))}

    def reconcile(self, record, posted):
        cid, text, written = record["comment"]["id"], body(record), record["written"] or {}
        draft = self.draft_of(cid)
        there = next((n for n in posted if has_marker(n.body, cid)), None)
        if there:
            record["written"] = {"as": POST, "at": crazy_diamond.now_iso(), "id": there.id, "url": there.url}
            record["why"] = None if same_text(there.body, text) else "GitHub has this reply with another text"
        elif draft:
            ours = [t for t in (text, written.get("text"), record.pop("sending", None)) if t and same_text(t, draft.body)]
            if not ours:
                self.edited.add(cid)
                record["why"] = "the owner edited the draft on GitHub, so it stays as they wrote it"
            record["written"] = {"as": DRAFT, "at": written.get("at") or crazy_diamond.now_iso(), "id": draft.id,
                                 "url": draft.url, "text": ours[0] if ours else written.get("text") or text,
                                 "review": self.view.pending.id}
        elif written.get("as") == DRAFT and self.view.pending and not self.view.pending.complete:
            record["why"] = "the pending review has more comments than can be read, so its draft was not found"
        elif written.get("as") == DRAFT:
            picked = any(reply_ledger.decision(f) == ANSWER_POST for f in record["findings"])
            rejected = goal(record) != POST or (reply_ledger.to_prove(record) and not picked)
            if rejected:
                for finding in record["findings"]:
                    finding["asked"] = True  # they saw the reply and took it away
            if rejected and same_text(written["text"], text):
                record["written"] = {"as": DROPPED, "at": crazy_diamond.now_iso()}
                record["why"] = "the draft was deleted on GitHub, so it was not written again"
            else:
                record["written"] = None  # it is to be posted, or that text is out of date
        elif written.get("as") == SENT:
            record["why"] = "GitHub took this reply and did not show it when it was read back"

    def draft_of(self, cid):
        return next((d for d in (self.view.pending.drafts if self.view.pending else ()) if has_marker(d.body, cid)), None)

    def sweep(self):
        """Deletes the pending review that deleting our own drafts left empty: it would swallow the next reply. Returns
        whether it did."""
        pending = self.view.pending
        if not (pending and pending.complete and not pending.drafts and not pending.body.strip()
                and any((r["written"] or {}).get("as") == LEAVING and r["written"]["review"] == pending.id
                        for r in self.todo)):
            return False
        reply_github.delete_review(pending.id)
        self.view = reply_github.look(self.repo, self.number, [r["comment"]["thread"] for r in self.todo if in_thread(r)])
        return True

    def blocker(self, leaving):
        """Why no reply can be posted in a thread when the drafts of these records are gone, or None."""
        pending = self.view.pending
        if pending is None:
            return None
        if pending.body.strip() or not pending.complete or not pending.drafts:
            return "the owner has a pending review of their own"
        gone = {r["comment"]["id"] for r in leaving} - self.edited
        rest = [d for d in pending.drafts if not any(has_marker(d.body, cid) for cid in gone)]
        if not rest:
            return None
        known = {cid for cid in self.pr["comments"] if cid not in self.edited}
        if all(any(has_marker(d.body, cid) for cid in known) for d in rest):
            return "another drafted reply in the same pending review still has to stay a draft"
        return "the owner's pending review has comments they wrote or edited"

    # Writes

    def make_room(self, threads):
        """Deletes our drafts that must go. Returns why the replies cannot be posted now, or None."""
        unwanted = [r for r in self.todo if in_thread(r) and goal(r) in (REACT, NONE)]
        blocked = self.blocker([*threads, *unwanted])
        leaving = [r for r in (unwanted if blocked else [*unwanted, *threads])
                   if self.draft_of(r["comment"]["id"]) and r["comment"]["id"] not in self.edited]
        if not leaving:
            return blocked
        for record in leaving:
            record["written"] = {**record["written"], "as": LEAVING}
        self.save()  # before the first delete, so that the text and the reason a draft is gone survive a crash
        for record in leaving:
            self.attempt(record, lambda r: reply_github.delete_draft(r["written"]["id"]))
        self.look()
        return self.blocker([])

    def post_in_thread(self, record):
        note = reply_github.post_in_thread(self.repo, self.number, record["comment"]["root"], body(record))
        self.wrote(record, SENT, id=note.id, url=note.url)

    def post_conversation(self, record):
        note = reply_github.post_conversation(self.repo, self.number, body(record))
        self.wrote(record, POST, id=note.id, url=note.url)

    def react(self, record):
        reply_github.react(record["comment"]["id"])
        self.wrote(record, REACT)

    def draft(self, record):
        cid, text = record["comment"]["id"], body(record)
        there = self.draft_of(cid)
        if cid in self.edited or self.view.state != "OPEN":
            return
        if there is None:
            if self.view.pending and not self.view.pending.complete:
                record["why"] = record["why"] or "the pending review has more comments than can be read"
                return
            if self.view.pending is None:
                self.view = dataclasses.replace(self.view, pending=reply_github.start_review(self.view.pr_id))
            self.sending(record, text)
            there = reply_github.add_draft(self.view.pending.id, record["comment"]["thread"], text)
        elif not same_text(there.body, text):
            self.sending(record, text)
            reply_github.update_draft(there.id, text)
        record.pop("sending", None)
        self.wrote(record, DRAFT, id=there.id, url=there.url, text=text, review=self.view.pending.id)

    def sending(self, record, text):
        """Saves the text first: when the answer is lost, the draft on GitHub is still known as ours."""
        record["sending"] = text
        self.save()


def in_thread(record):
    return record["comment"]["type"] == THREAD_TYPE


# ---------------------------------------------------------------- what a worker found

def parse_input(raw):
    entries = []
    for i, entry in enumerate(as_list(as_object(raw, "input", ("replies",))["replies"], "replies", 1)):
        where = f"replies[{i}]"
        as_object(entry, where, ("comment", "findings"), ("thread",))
        findings = []
        for j, f in enumerate(as_list(entry["findings"], f"{where}.findings", 1)):
            at = f"{where}.findings[{j}]"
            as_object(f, at, ("kind",), ("id", "text", "question", "changes", "declined", "allowed"))
            if f["kind"] not in crazy_diamond.REPLY_KINDS:
                raise TriageError(f"{at}.kind: {f['kind']!r} is not one of {', '.join(crazy_diamond.REPLY_KINDS)}")
            silent = f["kind"] == "agree" and not f.get("text")
            out = {"kind": f["kind"], "text": "" if silent else as_line(f.get("text"), f"{at}.text")}
            if "id" in f:
                out["id"] = as_line(f["id"], f"{at}.id")
            out.update({k: f[k] for k in ("question", "changes", "declined") if k in f})
            if f["kind"] != "needs_owner" and any(k in f for k in ("question", "changes", "declined")):
                raise TriageError(f"{at}: question, changes, and declined belong to needs_owner")
            if "allowed" in f:
                if f["kind"] != ALLOWED:
                    raise TriageError(f"{at}: allowed belongs to {ALLOWED}")
                out["allowed"] = parse_allowed(f["allowed"], f"{at}.allowed")
            if any("<!-- crazy-diamond" in str(v) for v in f.values()):
                raise TriageError(f"{at}: leave the hidden mark to this command")
            findings.append(out)
        entries.append({"comment": as_line(entry["comment"], f"{where}.comment"), "findings": findings,
                        "thread": as_line(entry["thread"], f"{where}.thread") if entry.get("thread") else None})
    ids = [e["comment"] for e in entries]
    if len(set(ids)) != len(ids):
        raise TriageError("replies: each comment gets one reply, so name it once")
    return entries


def parse_allowed(raw, where):
    """What the worker gave for a permission. A field it left out is no error: the reply is then not posted by itself."""
    as_object(raw, where, (), ("sorted", "why_not_act", "quote", "read", "follow_up"))
    out = dict(raw)
    if "sorted" in raw and raw["sorted"] not in ("act", reply_permission.WAIT):
        raise TriageError(f"{where}.sorted: must be act or {reply_permission.WAIT}, got {raw['sorted']!r}")
    if raw.get("sorted") == "act":
        raise TriageError(f"{where}.sorted: fix an act finding and report it as fixed; the permission changes nothing")
    for key, check in (("why_not_act", as_line), ("quote", as_text), ("read", as_line)):
        if key in raw:
            out[key] = check(raw[key], f"{where}.{key}")
    if raw.get("follow_up") is not None:
        as_count(raw["follow_up"], f"{where}.follow_up")
    return out


def check_question(number, finding, where):
    """Raises TriageError unless the owner can be asked about this finding."""
    for key in ("question", "declined"):
        finding[key] = as_line(finding.get(key), f"{where}.{key}")
    line = reply_questions.prompt(number, finding)
    if len(line) > MAX_ASK or not line.endswith(("?", "？")):
        raise TriageError(f"{where}.question: must end with ? and be at most {MAX_ASK} characters with its id: {line!r}")
    finding["changes"] = [as_line(c, f"{where}.changes") for c in as_list(
        finding.get("changes") or [reply_questions.DEFAULT_CHANGE], f"{where}.changes", 1, MAX_CHANGES)]
    bad = [c for c in finding["changes"] if "|" in c or len(c) > MAX_OPTION_LABEL or c in reply_questions.RESERVED]
    if bad or len(set(finding["changes"])) != len(finding["changes"]):
        raise TriageError(f"{where}.changes: each must differ, hold no |, and have at most {MAX_OPTION_LABEL} "
                          f"characters: {finding['changes']}")


def merged(number, pr, old, entry, edited):
    """The findings of a record after a worker's entry. An answer of the owner stays with the finding it was about, and so
    does that they were asked. When the entry leaves out a finding they were asked about, one of its findings may be the
    same, so they count as asked too, and so does a new one beside a finding they were asked about. The proof stays only
    when the reply is posted, because it says how that came about."""
    before = {f["id"]: f for f in (old["findings"] if old else [])}
    named = [f["id"] for f in entry["findings"] if "id" in f]
    unknown = [i for i in named if i not in before]
    if unknown or len(set(named)) != len(named):
        raise TriageError(f"{entry['comment']}: findings have the id(s) {', '.join(before) or 'none yet'}, each once")
    left_out = {i: f for i, f in before.items() if i not in named}
    any_asked = any(map(reply_ledger.with_owner, before.values()))
    lost = [i for i, f in left_out.items() if reply_ledger.owner_spoke(f) or f["kind"] == "needs_owner"
            or (f["kind"] == ALLOWED and any_asked)]
    if lost and not edited:
        raise TriageError(f"{entry['comment']}: name the finding(s) {', '.join(lost)} by id, because the owner was asked "
                          "about them; replies.py list prints them")
    unnamed = any(map(reply_ledger.with_owner, left_out.values()))
    maybe_asked = any_asked and not (old and reply_ledger.is_posted(old))
    out = []
    for given in entry["findings"]:
        prev = before.get(given.get("id"), {})
        finding = {**given, "id": given.get("id") or f"R{pr['next']}"}
        if not prev:
            pr["next"] += 1
        if finding["kind"] == "needs_owner":
            finding = {**{k: prev[k] for k in ("question", "changes", "declined") if k in prev}, **finding}
            check_question(number, finding, f"{entry['comment']} {finding['id']}")
        if finding["kind"] == ALLOWED and "allowed" in prev:
            finding.setdefault("allowed", prev["allowed"])
        if finding["kind"] == ALLOWED and "proof" in prev and reply_ledger.is_posted(old):
            finding["proof"] = prev["proof"]
        if "heard" in prev:
            finding["heard"] = prev["heard"]
        if prev.get("asked") or unnamed or (maybe_asked and not prev):  # it may be the one they were asked about
            finding["asked"] = True
        decided = reply_ledger.decision(prev)
        if decided and finding["kind"] in (ALLOWED, "fixed" if decided == FIX else WONT_FIX):
            finding["owner"] = prev["owner"]
        out.append(finding)
    return out


def read_facts(state, repo, number, threads):
    """read_comments() of {comment id: its thread id, or None for the one an earlier write named}, and the threads"""
    known = (reply_ledger.load(state)["prs"].get(f"{repo}#{number}") or {}).get("comments", {})
    threads = {cid: thread or (known.get(cid) or {"comment": {}})["comment"].get("thread") for cid, thread in threads.items()}
    return reply_github.read_comments(repo, number, threads), threads


def read_thread(state, repo, number, comment, thread):
    facts, threads = read_facts(state, repo, number, {comment: thread})
    place = reply_github.read_places(threads)[comment]
    return {"comment": comment, "url": facts[comment]["url"], "author": facts[comment]["author"],
            "read": reply_permission.read_mark(place),
            "said": [{"author": s.author, "url": s.url, "body": s.body, "by_commenter": s in place.own} for s in place.said]}


def write(cfg, state, repo, number, raw):
    entries = parse_input(raw)
    facts, _ = read_facts(state, repo, number, {e["comment"]: e["thread"] for e in entries})
    policies = policies_now(cfg, state, f"{repo}#{number}", facts.values())
    with writing(state) as ledger:
        pr = ledger["prs"].setdefault(f"{repo}#{number}", {"url": "", "next": 1, "comments": {}})
        renew_policies(pr, policies)
        for entry in entries:
            cid = entry["comment"]
            fact, old = facts[cid], pr["comments"].get(cid)
            thread = entry["thread"] or (old["comment"]["thread"] if old else None)
            edited = bool(old) and fact["updated_at"] > old["comment"]["updated_at"]
            findings = merged(number, pr, old, entry, edited)
            record = {"comment": {k: fact[k] for k in ("id", "type", "url", "updated_at", "root", "author", "class")}
                      | {"thread": thread},
                      "policy": policies[cid], "changed_at": crazy_diamond.now_iso(), "findings": findings,
                      "written": old["written"] if old else None, "why": old["why"] if old and is_final(old) else None}
            if (record["written"] or {}).get("as") == DROPPED and not same_text(body(record), body(old)):
                record["written"] = None
            if goal(record) in (POST, DRAFT) and not any(f["text"] for f in findings):
                raise TriageError(f"{cid}: its reply is a {goal(record)}, so a finding needs text")
            if old and "sending" in old:
                record["sending"] = old["sending"]
            if reply_ledger.is_posted(record) and not same_text(body(record), body(old)):
                record["why"] = "this reply was posted before, so the new text is not on GitHub"
            pr["comments"][cid] = record
        settler = Settler(state, ledger, repo, number)
        settler.save()
        settler.run()
        return [reply_ledger.summary(pr["comments"][e["comment"]]) for e in entries]


# ---------------------------------------------------------------- what the owner answered

def answer(cfg, state, repo, number, item, readings, bot_home, restart):
    """(what was decided, the answers nobody can act on yet, the replies, the spec of the worker or None)"""
    events = orca_item.events(item)
    key = f"{repo}#{number}"
    policies = policies_now(cfg, state, key)
    with writing(state) as ledger:
        pr = ledger["prs"].get(key) or {"comments": {}}
        renew_policies(pr, policies)
        by_id = {f["id"]: (r, f) for r in pr["comments"].values() for f in r["findings"]}
        by_owner = ("needs_owner", WONT_FIX, ALLOWED)
        unknown = [fid for fid in readings if fid not in by_id or by_id[fid][1]["kind"] not in by_owner]
        if unknown:
            raise TriageError(f"{key} has no finding {', '.join(unknown)} that the owner decides")
        decided, unclear, held = [], [], set()
        still_open = {f["id"] for r in pr["comments"].values() for f in r["findings"] if not f.get("owner")}
        still_open |= {f["id"] for r in pr["comments"].values() for f in reply_ledger.open_questions(r)}
        for fid, (record, finding) in by_id.items():
            found = None
            if finding["kind"] in by_owner and not reply_ledger.is_posted(record):
                found = reply_questions.read_answers(number, record, finding, events)
                if not found and reply_ledger.decision(finding) == ANSWER_POST:
                    found = reply_questions.words_since_approval(number, finding, events)
            if fid in readings:
                found = found or reply_questions.last_words(finding, events)
                if found is None:
                    raise TriageError(f"item {item} has no new comment of the owner that --read {fid} could be about")
                if found["decision"]:
                    raise TriageError(f"the owner answered {fid} with the option {found['label']!r}; leave out --read {fid}")
                found["decision"] = readings[fid]
            if found is None:
                continue
            if found["decision"] is None:
                if goal(record) == POST and not is_final(record):
                    record["why"] = "the owner wrote on the item after they approved this reply, so it was not posted yet"
                    held.add(record["comment"]["id"])
                elif fid not in still_open:
                    continue
                unclear.append({"finding": fid, "words": found["words"], "event": found["event"]})
                continue
            old_text = body(record)
            if found["decision"] != FIX:
                finding.update(kind=ALLOWED if finding["kind"] == ALLOWED else WONT_FIX, text=reply_questions.line_of(finding))
                for key_ in ("question", "changes", "declined"):
                    finding.pop(key_, None)
            finding.update(owner={**found, "item": item}, heard=found["event"])
            record["changed_at"] = crazy_diamond.now_iso()
            if (record["written"] or {}).get("as") == DROPPED and (
                    found["decision"] == ANSWER_POST or not same_text(old_text, body(record))):
                record["written"] = None
            decided.append({"finding": fid, **{k: found[k] for k in ("decision", "label", "words", "event")}})
        if not pr["comments"]:
            return decided, unclear, [], None
        touched = {d["finding"] for d in decided}
        settler = Settler(state, ledger, repo, number, held=held)
        settler.save()
        settler.run()
        shown = [r for r in pr["comments"].values()
                 if r["comment"]["id"] in held or any(f["id"] in touched for f in r["findings"])]
        # The worker of an earlier answer may still be at its changes.
        to_fix = [r for r in (pr["comments"].values() if restart else shown) if step(r) == ANSWERED]
        return (decided, unclear, [reply_ledger.summary(r) for r in shown],
                worker_spec(bot_home, repo, number, pr["url"], to_fix) if to_fix else None)


def skill_part(text, heading, until):
    """The part of SKILL.md under this heading."""
    start = text.index(f"\n{heading}\n") + 1
    return text[start:text.index(f"\n{until}", start + len(heading)) + 1].strip()


def worker_spec(bot_home, repo, number, url, records):
    """The whole spec of the worker for the changes the owner chose. It is made here, and not written by an agent, so that
    the rule for the replies always reaches the worker."""
    with open(SKILL, encoding="utf-8") as f:
        skill = f.read()
    state_py = "python3 <bot home>/scripts/crazy-diamond/state.py --home <bot home>"
    work, template = [], []
    for record in records:
        work.append(f"## Comment {record['comment']['url']}\n")
        for f in record["findings"]:
            owner = f.get("owner")
            work.append(f"- {f['id']} ({f['kind']}): {f['text']}")
            if f["kind"] == "needs_owner":
                work.append(f"  - The owner was asked: {f['question']}")
            if owner:
                work.append(f"  - The owner's answer ({owner['decision']}, event {owner['event']} on item {owner['item']}): "
                            f"{owner['words']}")
        template.append({"comment": record["comment"]["id"], "findings": [
            {"id": f["id"], "kind": "fixed", "text": "<what you changed, with the commit>"}
            if reply_ledger.decision(f) == FIX and f["kind"] != "fixed" else
            {"id": f["id"], "kind": f["kind"], "text": f["text"]} for f in record["findings"]]})
    parts = [
        f"# Make the changes the owner chose on {repo}#{number}\n\nPR: {url}\n",
        "The owner answered the questions below about review comments. Make each change whose answer is `fix`, and nothing "
        "else.\n",
        *work,
        "\n## Steps\n",
        f"1. Run `{state_py} hold {repo} {number} --for 2h`. When it exits 3, a crazy-diamond worker is on the PR: wait for "
        "it to end, then hold again. Hold again before the time runs out.",
        f"2. Check out the PR's head branch (`gh pr checkout {number}`), make the changes, run the related checks, and push.",
        "3. After the push landed, write the replies. Save this JSON with your own words to a file, and run "
        f"`python3 <bot home>/scripts/crazy-diamond/replies.py --home <bot home> write --repo {repo} --pr {number} "
        "--input-file <file>`. This step is a part of the work, also when another instruction says to submit nothing: the "
        "command never submits a review, and it leaves as a draft what the setting or the owner keeps a draft. Keep the "
        "text of a finding you did not work on: the owner approved that text, and another one is asked about again.",
        "```json\n" + json.dumps({"replies": template}, ensure_ascii=False, indent=2) + "\n```",
        "   When you could not make a change, leave its `kind` as `needs_owner` with a new `text`, `question`, and "
        "`declined`, as under \"Replies\" below.",
        "4. When you pushed a commit, follow \"Propagating to stacked PRs\" below.",
        f"5. Last, also when the work fails: `{state_py} release {repo} {number}`. Then report, with the output of step 3.",
        "\nYou have no `run`, so leave out the rule below that starts with `state.py started`. The hold is in its place.\n",
        skill_part(skill, "## 4. Worker instructions", "### Going on after a move"),
        skill_part(skill, "### Replies", "## 5."),
        skill_part(skill, "### Propagating to stacked PRs", "### Replies"),
    ]
    return "\n".join(parts).replace("<bot home>", bot_home) + "\n"


# ---------------------------------------------------------------- command line

def parse(args, required, optional=(), switches=(), many=()):
    """{flag: value} of the arguments; a flag in many has a list. Raises TriageError."""
    out, it = {flag: [] for flag in many}, iter(args)
    for flag in it:
        if flag in switches:
            out[flag] = True
            continue
        value = next(it, None)
        if flag not in (*required, *optional, *many) or value is None or (flag in out and flag not in many):
            raise TriageError(f"unexpected argument {flag}\n\n{USAGE}")
        if flag in many:
            out[flag].append(value)
        else:
            out[flag] = value
    missing = [flag for flag in required if flag not in out]
    if missing:
        raise TriageError(f"missing {', '.join(missing)}\n\n{USAGE}")
    if "--repo" in out and not re.fullmatch(crazy_diamond.REPO_RE, out["--repo"]):
        raise TriageError(f"--repo must be OWNER/REPO, got {out['--repo']!r}")
    for flag in ("--pr", "--item", "--max"):
        if flag in out:
            if not re.fullmatch(r"[1-9][0-9]*", out[flag]):
                raise TriageError(f"{flag} must be a whole number of 1 or more, got {out[flag]!r}")
            out[flag] = int(out[flag])
    return out


def parse_readings(pairs):
    readings = {}
    for pair in pairs:
        fid, _, meaning = pair.partition("=")
        if meaning not in (FIX, DECLINE, KEEP) or fid in readings:
            raise TriageError(f"--read takes <finding id>=<{FIX}|{DECLINE}|{KEEP}>, each finding once, got {pair!r}")
        readings[fid] = meaning
    return readings


def emit(data):
    print(json.dumps(data, ensure_ascii=False, indent=2))


def undone(replies):
    return int(any(r["step"] == reply_ledger.UNWRITTEN or r["result"] == "not_written" for r in replies))


def main(argv):
    home, rest = crazy_diamond.home_arg(argv)
    if not rest:
        return crazy_diamond.usage_exit(USAGE)
    cmd, args = rest[0], rest[1:]
    pr_flags = ("--repo", "--pr")
    try:
        cfg = crazy_diamond.load_config(home)
        state = crazy_diamond.State(cfg.state_dir)
        if cmd == "write":
            opts = parse(args, (*pr_flags, "--input-file"))
            with open(opts["--input-file"], encoding="utf-8") as f:
                raw = json.load(f)
            replies = write(cfg, state, opts["--repo"], opts["--pr"], raw)
            emit({"replies": replies})
            return undone(replies)
        if cmd == "thread":
            opts = parse(args, (*pr_flags, "--comment"), ("--thread",))
            emit(read_thread(state, opts["--repo"], opts["--pr"], opts["--comment"], opts.get("--thread")))
            return 0
        if cmd == "ask":
            opts = parse(args, (*pr_flags, "--comment-file"), ("--max",), ("--append",))
            return ask(state, opts)
        if cmd == "note":
            return note(state, parse(args, (*pr_flags, "--item", "--comment-file")))
        if cmd == "answer":
            opts = parse(args, (*pr_flags, "--item", "--spec-file"), switches=("--restart",), many=("--read",))
            decided, unclear, replies, spec = answer(cfg, state, opts["--repo"], opts["--pr"], opts["--item"],
                                                     parse_readings(opts["--read"]), home, "--restart" in opts)
            if spec:
                with open(opts["--spec-file"], "w", encoding="utf-8") as f:
                    f.write(spec)
            emit({"decided": decided, "unclear": unclear, "replies": replies,
                  "worker_spec": opts["--spec-file"] if spec else None})
            return undone(replies)
        if cmd == "settle":
            opts = parse(args, pr_flags, switches=("--owner-approved",))
            key = f"{opts['--repo']}#{opts['--pr']}"
            policies = policies_now(cfg, state, key)
            with writing(state) as ledger:
                if key not in ledger["prs"]:
                    raise TriageError(f"{key} has no replies")
                renew_policies(ledger["prs"][key], policies)
                Settler(state, ledger, opts["--repo"], opts["--pr"], "--owner-approved" in opts).run()
                replies = [reply_ledger.summary(r) for r in ledger["prs"][key]["comments"].values()
                           if step(r) != reply_ledger.SETTLED or (r["written"] or {}).get("as") != POST]
            emit({"replies": replies})
            return undone(replies)
        if cmd == "list":
            opts = parse(args, (), pr_flags)
            emit([{"pr": key, **reply_ledger.summary(r)} for key, pr in sorted(reply_ledger.load(state)["prs"].items())
                  for r in pr["comments"].values()
                  if opts.get("--repo") in (None, key.rpartition("#")[0])
                  and opts.get("--pr") in (None, int(key.rpartition("#")[2]))])
            return 0
    except crazy_diamond.ConfigError as e:
        print(e, file=sys.stderr)
        return STOP_CODES["config"]
    except GhError as e:
        print(e.message, file=sys.stderr)
        return STOP_CODES[e.kind]
    except (OSError, ValueError, TriageError) as e:
        return crazy_diamond.usage_exit(str(e))
    return crazy_diamond.usage_exit(USAGE)


def note(state, opts):
    pr = reply_ledger.load(state)["prs"].get(f"{opts['--repo']}#{opts['--pr']}") or {"comments": {}}
    text = reply_questions.note(pr["comments"].values(), orca_item.events(opts["--item"]), reply_questions.MAX_COMMENT)
    if not text:
        print("the item says it all already", file=sys.stderr)
        return 1
    with open(opts["--comment-file"], "w", encoding="utf-8") as f:
        f.write(text)
    emit({"orca_args": ["--text-file", opts["--comment-file"]]})
    return 0


def ask(state, opts):
    path = opts["--comment-file"]
    before = ""
    if "--append" in opts:
        with open(path, encoding="utf-8") as f:
            before = f.read().rstrip("\n") + "\n\n"
    with writing(state) as ledger:
        pr = ledger["prs"].get(f"{opts['--repo']}#{opts['--pr']}") or {"comments": {}}
        comment, ids, orca_args, left_out = reply_questions.ask(
            opts["--pr"], pr["comments"].values(), min(opts.get("--max", reply_questions.MAX_ASKS), reply_questions.MAX_ASKS),
            reply_questions.MAX_COMMENT - len(before))
        for finding in (f for r in pr["comments"].values() for f in r["findings"] if f["id"] in ids):
            finding["asked"] = True
        if ids:
            crazy_diamond.write_json(state.replies, ledger)
    if not ids:
        print(f"no question fits; {left_out} left out" if left_out else "no question about a reply is open", file=sys.stderr)
        return 1
    with open(path, "w", encoding="utf-8") as f:
        f.write(before + comment)
    emit({"findings": ids, "left_out": left_out,
          "orca_args": [*([] if before else ["--comment-file", path]), *orca_args]})
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
