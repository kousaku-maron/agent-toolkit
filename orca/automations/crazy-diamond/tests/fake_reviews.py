"""The part of the fake `gh` that keeps comments, threads, and the viewer's one pending review of PR 1 between calls.

$FAKE_GH_REVIEWS holds:

    pr        {"state"}
    pending   None, or {"id", "body"}: the viewer's pending review
    comments  [{"id", "db", "type", "thread", "author", "bot", "body", "state", "at"}]; a comment of the pending review
              has the state PENDING
    writes    the operations that changed something, in order
    next      the next number for an id
    page      how many comments of the pending review one call returns, 100 unless a test sets it
    thread_page  how many comments of a thread one page has, 100 unless a test sets it

GitHub does not document some of what replies.py meets, so a test picks it: "reply_beside_pending" (joins: a REST reply
lands in the pending review; refused: 422), "empty_review" (stays, or goes with its last comment). "trouble" is a list of
{"op", "how", "times", "skip"}, where skip is how many such operations go well first. how is fail (the write does not
happen), lost (it happens, and the answer does not come back), or what somebody does right before the operation:
owner_starts_review (writes a draft), owner_submits (sends the pending review; the operation then fails), or
bob_writes (adds a comment in the first thread). The operation read_places reads what a permission is checked against.
"""
import json
import os
import re
import sys

REPO = "example-org/example-app"


def handles(argv, query):
    return ("mutation(" in query or ": node(id:" in query or "\n  pr: repository(" in query
            or any(re.match(r"repos/[^/]+/[^/]+/(issues|pulls)/\d+/comments", a) for a in argv))


def load():
    with open(os.environ["FAKE_GH_REVIEWS"], encoding="utf-8") as f:
        return json.load(f)


def save(gh):
    with open(os.environ["FAKE_GH_REVIEWS"], "w", encoding="utf-8") as f:
        json.dump(gh, f)


def url(c):
    return f"https://example.com/pull/1#{c['id']}"


def note(c):
    return {"id": c["id"], "body": c["body"], "url": url(c), "state": c["state"],
            "author": c["author"] and {"__typename": "Bot" if c.get("bot") else "User", "login": c["author"]}}


def pending_reviews(gh=None):
    gh = gh or load()
    if not gh["pending"]:
        return {"nodes": []}
    drafts = [note(c) for c in gh["comments"] if c["state"] == "PENDING"]
    return {"nodes": [{"id": gh["pending"]["id"], "body": gh["pending"]["body"], "author": {"login": "alice"},
                       "comments": {"totalCount": len(drafts), "nodes": drafts[:gh.get("page", 100)]}}]}


def add(gh, kind, body, thread=None, state="SUBMITTED", author="alice"):
    n = gh["next"]
    gh["next"] += 1
    made = {"id": f"NEW{n}", "db": 9000 + n, "type": kind, "thread": thread, "author": author, "body": body,
            "state": state, "at": "2026-12-20T00:00:00Z"}
    gh["comments"].append(made)
    return made


def owner_draft(gh, body="A note of my own"):
    gh["pending"] = gh["pending"] or {"id": "OWNERS", "body": ""}
    thread = next(c["thread"] for c in gh["comments"] if c["thread"])
    add(gh, "PullRequestReviewComment", body, thread, "PENDING")


def submit(gh):
    for c in gh["comments"]:
        c["state"] = "SUBMITTED"
    gh["pending"] = None


def read_places(gh, query):
    """What replies.py checks a permission against. A node that is gone is null, and an error."""
    data, errors = {}, []
    for alias, node, rest in re.findall(r'(\w+): node\(id: "([^"]+)"\) \{ ([^\n]*)', query):
        inside = [c for c in gh["comments"] if node in (c["id"], c["thread"])]
        data[alias] = note(inside[0]) if inside else None
        if not inside:
            errors.append({"type": "NOT_FOUND", "path": [alias], "message": f"Could not resolve to a node {node}"})
        elif "PullRequestReviewThread" in rest:
            after = re.search(r'after: (null|"[^"]+")', rest)[1]
            start = 0 if after == "null" else int(json.loads(after))
            end = start + gh.get("thread_page", 100)
            data[alias] = {"comments": {"pageInfo": {"hasNextPage": end < len(inside), "endCursor": str(end)},
                                        "nodes": list(map(note, inside[start:end]))}}
    return {"data": data, **({"errors": errors} if errors else {})}


def read(gh, query):
    data = {"viewer": {"login": "Alice"}}
    if "\n  pr: repository(" in query:
        data["pr"] = {"pullRequest": {"id": "PR1", "state": gh["pr"]["state"], "url": f"https://github.com/{REPO}/pull/1",
                                      "reviews": pending_reviews(gh)}}
    for alias, node in re.findall(r'(\w+): node\(id: "([^"]+)"\)', query):
        found = next((c for c in gh["comments"] if c["id"] == node), None)
        if found is None:
            inside = [c for c in gh["comments"] if c["thread"] == node]
            inside = inside[:1] if "comments(first: 1)" in query else inside[-100:]
            data[alias] = {"comments": {"nodes": [dict(note(c), fullDatabaseId=str(c["db"])) for c in inside]}}
            continue
        first = next(c for c in gh["comments"] if c["thread"] == found["thread"]) if found["thread"] else found
        data[alias] = {
            "__typename": found["type"], "url": url(found), "updatedAt": found["at"], "fullDatabaseId": str(found["db"]),
            "author": note(found)["author"],
            "repository": {"nameWithOwner": REPO}, "pullRequest": {"number": 1},
            "replyTo": {"fullDatabaseId": str(first["db"])} if first is not found else None}
        if found["type"] != "PullRequestReviewComment":
            del data[alias]["fullDatabaseId"]
    return data


def delete(gh, comment_id):
    gh["comments"] = [c for c in gh["comments"] if c["id"] != comment_id]
    if gh["empty_review"] == "goes" and not any(c["state"] == "PENDING" for c in gh["comments"]):
        gh["pending"] = None


def write(gh, op, f):
    """Does one write, and returns (exit code, answer)."""
    if op == "addPullRequestReview":
        if gh["pending"]:
            return 1, {"errors": [{"message": "User can only have one pending review per pull request"}]}
        gh["next"] += 1
        gh["pending"] = {"id": f"REVIEW{gh['next']}", "body": ""}
        return 0, {"data": {op: {"pullRequestReview": {"id": gh["pending"]["id"]}}}}
    if op == "addPullRequestReviewThreadReply":
        assert gh["pending"] and gh["pending"]["id"] == f["pullRequestReviewId"], "no such pending review"
        made = add(gh, "PullRequestReviewComment", f["body"], f["pullRequestReviewThreadId"], "PENDING")
        return 0, {"data": {op: {"comment": note(made)}}}
    if op == "updatePullRequestReviewComment":
        next(c for c in gh["comments"] if c["id"] == f["pullRequestReviewCommentId"])["body"] = f["body"]
        return 0, {"data": {op: {"pullRequestReviewComment": {"id": "x"}}}}
    if op == "deletePullRequestReviewComment":
        delete(gh, f["id"])
        return 0, {"data": {op: {"pullRequestReviewComment": {"id": "x"}}}}
    if op == "deletePullRequestReview":
        gh["comments"] = [c for c in gh["comments"] if c["state"] != "PENDING"]
        gh["pending"] = None
        return 0, {"data": {op: {"pullRequestReview": {"id": "x"}}}}
    if op == "addReaction":
        return 0, {"data": {op: {"reaction": {"content": "THUMBS_UP"}}}}
    if op == "reply":
        root = next(c for c in gh["comments"] if str(c["db"]) == f["root"])
        first = next(c for c in gh["comments"] if c["thread"] == root["thread"])
        if first is not root:
            return 1, {"message": "Not Found"}
        if gh["pending"] and gh["reply_beside_pending"] == "refused":
            return 1, {"message": "Validation Failed: user_id can only have one pending review per pull request"}
        made = add(gh, "PullRequestReviewComment", f["body"], root["thread"], "PENDING" if gh["pending"] else "SUBMITTED")
        return 0, {"node_id": made["id"], "body": made["body"], "html_url": url(made)}
    made = add(gh, "IssueComment", f["body"])
    return 0, {"node_id": made["id"], "body": made["body"], "html_url": url(made)}


def main(argv, fields):
    gh, query = load(), fields.get("query", "")
    places = "hasNextPage" in query or "... on IssueComment { id body" in query
    endpoint = next((a for a in argv if a.startswith("repos/")), "")
    mutation = re.search(r"mutation\([^)]*\) \{ (\w+)\(", query)
    if mutation:
        op = mutation[1]
    elif endpoint.endswith("/replies"):
        op, fields = "reply", dict(fields, root=endpoint.split("/")[-2])
    elif "POST" in argv:
        op = "comment"
    else:
        op = "read_places" if places else "read"
    how = None
    for t in gh["trouble"]:
        if t["op"] == op and t["times"] > 0:
            if t.get("skip"):
                t["skip"] -= 1
                continue
            t["times"] -= 1
            how = t["how"]
            break
    if how == "owner_starts_review":
        owner_draft(gh)
    if how == "owner_submits":
        submit(gh)
    if how == "bob_writes":
        add(gh, "PullRequestReviewComment", "やっぱり直してください。", next(c["thread"] for c in gh["comments"] if c["thread"]),
            author="bob")
    if how in ("fail", "owner_submits"):
        save(gh)
        print("gh: HTTP 502", file=sys.stderr)
        return 1
    if op in ("read", "read_places"):
        if endpoint:
            # Two pages, as older versions of gh print them
            found = [{"node_id": c["id"], "body": c["body"], "html_url": url(c), "user": {"login": c["author"]}}
                     for c in gh["comments"] if c["type"] == "IssueComment"]
            print(json.dumps(found[:1]) + json.dumps(found[1:]))
        else:
            answer = read_places(gh, query) if places else {"data": read(gh, query)}
            print(json.dumps(answer))
        save(gh)
        return int(not endpoint and "errors" in answer)
    code, out = write(gh, op, fields)
    if code == 0:
        gh["writes"].append(op)
    save(gh)
    if how == "lost":
        print("gh: connection reset", file=sys.stderr)
        return 1
    print(json.dumps(out))
    if code:
        print(f"gh: {out}", file=sys.stderr)
    return code
