"""Finds replies that are decided and still not on GitHub, also after their PR was merged or closed, for the precheck.

It looks for them in replies.json, so a run with none asks GitHub nothing. Only a reply that seems left is looked up, once,
in the call that asks what became of a PR the search no longer returns. reply-notices.json holds {"<pr key>":
{"checked": {<note>: whether GitHub still lacks the reply}, "told": [<note>]}}. A note names one reply, its last change,
and whether the PR was closed, so the owner hears of it once while the PR is open and once after. Only the precheck and
`state.py route` write the file, under state.lock. Python standard library only.
"""
from __future__ import annotations

import hashlib

import crazy_diamond
import reply_ledger
from reply_ledger import DRAFT, POST, UNWRITTEN, WAITING

KIND = "replies_left"
OPEN_STATE, UNREADABLE = "OPEN", "UNREADABLE"
FIELDS = "reviews(states: PENDING, first: 5) { nodes { comments(first: 100) { nodes { body } } } }"


def _drafted(record):
    return (record["written"] or {}).get("as") == DRAFT


def candidates(pr, closed, now):
    """{note: record} of the replies that seem left."""
    records = pr["comments"].values()
    # A reply cannot be posted beside a draft that waits for the owner, who already has the question about that one.
    waits = not closed and any(_drafted(r) and reply_ledger.step(r) == WAITING for r in records)
    return {f"{'closed' if closed else 'open'}:{r['comment']['id']}@{r['changed_at']}": r for r in records
            if reply_ledger.is_left(r, closed, now)
            and not (waits and reply_ledger.step(r) == UNWRITTEN and _drafted(r))}


def to_check(ledger, notices, open_keys, quiet, now):
    """The keys of the PRs to look up on GitHub: those with a reply that seems left and was not looked up yet. open_keys
    are the PRs the search returned, and quiet those of them that must wake nobody now."""
    return {key for key, pr in ledger["prs"].items() if key not in quiet
            and set(candidates(pr, key not in open_keys, now)) - set((notices.get(key) or {}).get("checked", {}))}


def check(ledger, notices, found, now):
    """Notes in notices what GitHub says. found is {pr key: its pullRequest node, or None when it cannot be read}."""
    for key, pull in found.items():
        state = pull["state"] if pull else UNREADABLE
        bodies = [c["body"] for review in crazy_diamond.nodes((pull or {}).get("reviews"))
                  for c in crazy_diamond.nodes(review["comments"])]
        entry = notices.setdefault(key, {"checked": {}, "told": []})
        for note, record in candidates(ledger["prs"][key], state != OPEN_STATE, now).items():
            # A draft that is gone was sent or deleted by the owner. When it was to be posted, that is not known to be
            # done, and `replies.py settle` finds out.
            sent = _drafted(record) and pull and reply_ledger.goal(record) != POST and not any(
                reply_ledger.has_marker(body, record["comment"]["id"]) for body in bodies)
            entry["checked"].setdefault(note, not sent)
        if state != OPEN_STATE:
            entry["state"] = state


def events(ledger, notices, open_keys, quiet, now):
    """One event for each PR with replies the owner was not told about."""
    out = []
    for key, entry in sorted(notices.items()):
        pr = ledger["prs"].get(key)
        if pr is None or key in quiet:
            continue
        closed = key not in open_keys and any(note.startswith("closed:") for note in entry["checked"])
        left = {note: r for note, r in candidates(pr, closed, now).items()
                if entry["checked"].get(note) and note not in entry["told"]}
        if left:
            repo, number = key.rsplit("#", 1)
            digest = hashlib.sha1(",".join(sorted(left)).encode()).hexdigest()[:12]
            out.append({"key": f"{key}:{KIND}:{digest}", "kind": KIND, "action": crazy_diamond.NOTIFY,
                        "pr": {"key": key, "repo": repo, "number": int(number), "url": pr["url"]},
                        "detail": {"state": entry["state"] if closed else OPEN_STATE,
                                   "replies": [{"note": note, "comment": r["comment"]["id"], "url": r["comment"]["url"],
                                                "step": reply_ledger.step(r), "to_post": reply_ledger.goal(r) == POST}
                                               for note, r in sorted(left.items())]}})
    return out


def tell(notices, event):
    """Marks the event's replies as told. Returns the event with those that were not told before, or None."""
    entry = notices.setdefault(event["pr"]["key"], {"checked": {}, "told": []})
    new = [r for r in event["detail"]["replies"] if r["note"] not in entry["told"]]
    entry["told"] += [r["note"] for r in new]
    return dict(event, detail=dict(event["detail"], replies=new)) if new else None
