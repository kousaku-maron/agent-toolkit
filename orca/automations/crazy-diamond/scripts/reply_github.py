"""What replies.py reads and writes on GitHub: the viewer's pending review on one PR, the threads it answers in, and the
replies themselves. Python standard library only.

GitHub's documentation does not say what a reply does while the author has a pending review: it may join that review
or be refused. It also does not say whether a pending review goes away with its last comment. Callers must not rely on
either: look() again after a write.
"""
from __future__ import annotations

import dataclasses
import json
import shutil
import subprocess

import crazy_diamond
from crazy_diamond import GhError, TriageError, nodes
from reply_permission import Place, Said

TIMEOUT_SECONDS = 60


@dataclasses.dataclass(frozen=True)
class Note:
    """A comment of the viewer."""
    id: str
    body: str
    url: str = ""


@dataclasses.dataclass(frozen=True)
class Pending:
    """The viewer's one pending review."""
    id: str
    body: str
    drafts: tuple      # Note
    complete: bool     # drafts has all of its comments


@dataclasses.dataclass(frozen=True)
class Look:
    viewer: str        # normalized login
    state: str         # OPEN | CLOSED | MERGED
    pr_id: str
    url: str
    pending: Pending | None
    posted: tuple      # Note, the viewer's published comments in the threads asked for


def look(repo, number, threads=()):
    owner, name = repo.split("/", 1)
    asked = {f"t{i}": thread for i, thread in enumerate(sorted(set(threads)))}
    fields = "".join(f"\n  {alias}: node(id: {json.dumps(thread)}) {{ ... on PullRequestReviewThread {{ "
                     "comments(last: 100) { nodes { id state body url author { login } } } } }"
                     for alias, thread in asked.items())
    data = crazy_diamond.graphql(
        f"query {{\n  viewer {{ login }}\n  pr: repository(owner: {json.dumps(owner)}, name: {json.dumps(name)}) "
        f"{{ pullRequest(number: {int(number)}) {{ id state url reviews(states: PENDING, first: 5) {{ nodes {{ id body "
        f"author {{ login }} comments(first: 100) {{ totalCount nodes {{ id body url }} }} }} }} }} }}{fields}\n}}")
    me = crazy_diamond.norm_login(data["viewer"]["login"])

    def mine(node):
        return crazy_diamond.norm_login((node.get("author") or {}).get("login")) == me

    pull = (data.get("pr") or {}).get("pullRequest")
    if not pull:
        raise GhError("api", f"{repo}#{number} cannot be read")
    pending = None
    for review in filter(mine, nodes(pull["reviews"])):
        found = tuple(Note(c["id"], c["body"], c.get("url") or "") for c in nodes(review["comments"]))
        pending = Pending(review["id"], review.get("body") or "", found,
                          len(found) == review["comments"]["totalCount"])
    posted = tuple(Note(c["id"], c["body"], c.get("url") or "") for alias in asked
                   for c in nodes((data.get(alias) or {}).get("comments")) if mine(c) and c["state"] == "SUBMITTED")
    return Look(me, pull["state"], pull["id"], pull["url"], pending, posted)


def read_comments(repo, number, threads):
    """{id: facts} of the comments in threads, {comment id: its thread id or None}. root is the database id of the first
    comment of the thread, which a REST reply has to name."""
    fields = "".join(
        f"\n  c{i}: node(id: {json.dumps(cid)}) {{ __typename ... on Comment {{ author {{ __typename login }} updatedAt }}"
        " ... on RepositoryNode { repository { nameWithOwner } }"
        " ... on PullRequestReviewComment { url pullRequest { number } fullDatabaseId replyTo { fullDatabaseId } }"
        " ... on PullRequestReview { url pullRequest { number } } ... on IssueComment { url pullRequest { number } } }"
        for i, cid in enumerate(threads))
    fields += "".join(f"\n  t{i}: node(id: {json.dumps(thread)}) {{ ... on PullRequestReviewThread "
                      "{ comments(first: 1) { nodes { fullDatabaseId } } } }"
                      for i, thread in enumerate(threads.values()) if thread)
    data = crazy_diamond.graphql(f"query {{{fields}\n}}")
    types = {"PullRequestReviewComment": "review_comment", "PullRequestReview": "review", "IssueComment": "issue_comment"}
    out = {}
    for i, (cid, thread) in enumerate(threads.items()):
        node = data.get(f"c{i}") or {}
        where = (node.get("repository") or {}).get("nameWithOwner"), (node.get("pullRequest") or {}).get("number")
        if node.get("__typename") not in types or where != (repo, number):
            raise TriageError(f"{cid} is no comment on {repo}#{number}")
        kind = types[node["__typename"]]
        root = (node.get("replyTo") or {}).get("fullDatabaseId") or node.get("fullDatabaseId")
        first = [c["fullDatabaseId"] for c in nodes((data.get(f"t{i}") or {}).get("comments"))]
        if first != ([root] if kind == "review_comment" else []):
            raise TriageError(f"{cid} is a {kind}, so its thread is "
                              + ("the thread_id its event has" if kind == "review_comment" else "left out"))
        author = node.get("author") or {}
        out[cid] = {"id": cid, "type": kind, "url": node["url"], "updated_at": node["updatedAt"], "root": root,
                    "author": author.get("login") or "ghost",
                    "class": crazy_diamond.MACHINE if author.get("__typename") == "Bot" else crazy_diamond.HUMAN}
    return out


def read_places(threads):
    """{comment id: Place} for {comment id: its thread id or None}, as GitHub has it now. Nothing is written in a place that
    is gone."""
    said = "id body url author { __typename login }"

    def in_thread(alias, thread, after):
        return (f"\n  {alias}: node(id: {json.dumps(thread)}) {{ ... on PullRequestReviewThread {{ comments(first: 100, "
                f"after: {json.dumps(after)}) {{ pageInfo {{ hasNextPage endCursor }} nodes {{ state {said} }} }} }} }}")

    def parsed(node):
        author = node.get("author") or {}
        login = author.get("login") or "ghost"
        return Said(node["id"], (author["__typename"], login.lower()) if author else None, login, node["body"], node["url"])

    alone = "".join(f"\n  c{i}: node(id: {json.dumps(cid)}) {{ ... on IssueComment {{ {said} }} "
                    f"... on PullRequestReview {{ {said} }} }}"
                    for i, (cid, thread) in enumerate(threads.items()) if not thread)
    found, cursors = {}, {thread: None for thread in threads.values() if thread}
    while alone or cursors:
        asked = {f"t{i}": thread for i, thread in enumerate(cursors)}
        data = crazy_diamond.graphql("query {" + alone + "".join(
            in_thread(alias, thread, cursors[thread]) for alias, thread in asked.items()) + "\n}", missing_ok=True)
        found.update({cid: [data[f"c{i}"]] for i, cid in enumerate(threads) if data.get(f"c{i}")})
        alone, cursors = "", {}
        for alias, thread in asked.items():
            comments = (data.get(alias) or {}).get("comments") or {}
            found.setdefault(thread, []).extend(c for c in nodes(comments) if c["state"] == "SUBMITTED")
            if (comments.get("pageInfo") or {}).get("hasNextPage"):
                cursors[thread] = comments["pageInfo"]["endCursor"]
    return {cid: Place(cid, tuple(map(parsed, found.get(thread or cid, [])))) for cid, thread in threads.items()}


def _mutate(name, answer, **values):
    declared = ", ".join(f"${key}: {'String!' if key == 'body' else 'ID!'}" for key in values)
    given = ", ".join(f"{key}: ${key}" for key in values)
    data = crazy_diamond.graphql(f"mutation({declared}) {{ {name}(input: {{{given}}}) {{ {answer} }} }}", values)
    return data.get(name) or {}


def start_review(pr_id):
    """A new pending review: without an event, GitHub submits nothing."""
    made = _mutate("addPullRequestReview", "pullRequestReview { id }", pullRequestId=pr_id)
    return Pending(made["pullRequestReview"]["id"], "", (), True)


def add_draft(review_id, thread, body):
    made = _mutate("addPullRequestReviewThreadReply", "comment { id body url }", pullRequestReviewId=review_id,
                   pullRequestReviewThreadId=thread, body=body)["comment"]
    return Note(made["id"], made["body"], made.get("url") or "")


def update_draft(comment_id, body):
    _mutate("updatePullRequestReviewComment", "pullRequestReviewComment { id }", pullRequestReviewCommentId=comment_id,
            body=body)


def delete_draft(comment_id):
    _mutate("deletePullRequestReviewComment", "pullRequestReviewComment { id }", id=comment_id)


def delete_review(review_id):
    _mutate("deletePullRequestReview", "pullRequestReview { id }", pullRequestReviewId=review_id)


def react(comment_id):
    crazy_diamond.graphql("mutation($id: ID!) { addReaction(input: {subjectId: $id, content: THUMBS_UP}) "
                          "{ reaction { content } } }", {"id": comment_id})


def _rest(*args):
    gh = shutil.which("gh")
    if not gh:
        raise GhError("api", "gh is not on PATH; install the GitHub CLI")
    try:
        p = subprocess.run([gh, "api", *args], capture_output=True, text=True, timeout=TIMEOUT_SECONDS)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise GhError("api", f"cannot run gh: {e}") from None
    if p.returncode != 0:
        lines = (p.stderr or p.stdout or "").strip().splitlines()
        raise GhError("api", f"gh exited {p.returncode}: {lines[-1] if lines else 'no output'}")
    values, text, at = [], p.stdout, 0  # gh --paginate may print one JSON value per page
    try:
        while text[at:].strip():
            at += len(text[at:]) - len(text[at:].lstrip())
            value, at = json.JSONDecoder().raw_decode(text, at)
            values.append(value)
    except ValueError:
        raise GhError("api", "gh printed no JSON") from None
    return values


def _post(endpoint, body):
    made = _rest("--method", "POST", endpoint, "-f", f"body={body}")[0]
    return Note(made["node_id"], made["body"], made["html_url"])


def post_in_thread(repo, number, root, body):
    return _post(f"repos/{repo}/pulls/{number}/comments/{root}/replies", body)


def post_conversation(repo, number, body):
    return _post(f"repos/{repo}/issues/{number}/comments", body)


def conversation(repo, number, viewer):
    """The viewer's conversation comments on the PR, all pages."""
    pages = _rest("--paginate", f"repos/{repo}/issues/{number}/comments?per_page=100")
    return tuple(Note(c["node_id"], c.get("body") or "", c["html_url"]) for page in pages for c in page
                 if crazy_diamond.norm_login((c.get("user") or {}).get("login")) == viewer)
