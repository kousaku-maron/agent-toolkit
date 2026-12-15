"""The pure part of harvest: GitHub items, tickets, PR and ticket states, links, and drift. No I/O.

An item is a GitHub issue or PR, keyed OWNER/REPO#N. A link goes from an item to at most one ticket;
a ticket has any number of items. Item keys compare without case (link_index), as do ticket ids.
"""
import dataclasses
import datetime
import hashlib
import re

import harvest

DRAFT, OPEN, CLOSED, LANDED, UNKNOWN = "draft", "open", "closed", "landed", "unknown"  # pr_state
OWNER, AI, URL = "owner", "ai", "url"  # Link.by
# URL routes, strongest first: the item's body names the ticket; the ticket's URL properties or body name
# the item; the adapter's find_by_url found the item's URL in the ticket; the issue is closed by a PR
# linked to the ticket; the PR closes an issue linked to the ticket.
ROUTES = ("item_body", "ticket", "find", "closing_pr", "closed_issue")

CLOSING_REF = re.compile(
    r"\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?)\b:?\s+"
    r"(?:https?://github\.com/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)/issues/(\d+)|([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)?#(\d+))",
    re.I)


@dataclasses.dataclass(frozen=True)
class Item:
    key: str              # OWNER/REPO#N as GitHub spells it
    repo: str
    number: int
    url: str
    title: str
    is_pr: bool
    state: str            # OPEN | CLOSED | MERGED
    state_reason: str     # an issue's COMPLETED | NOT_PLANNED, else ""
    draft: bool
    base: str
    head: str
    head_sha: str
    merged_at: str
    closed_at: str
    author: str
    body_hash: str
    ticket_ids: tuple     # tracker ids named in the body
    closes: tuple         # a PR's issue keys: closingIssuesReferences and closing keywords in the body
    open_closers: tuple   # an issue's open PRs that will close it
    closers: tuple        # an issue's PRs that close or closed it
    in_scope: bool = False  # returned by this run's search, not only fetched because something links to it

    @property
    def terminal(self):
        """A closed issue or a merged or closed PR."""
        return self.state in ("CLOSED", "MERGED")

    def to_dict(self):
        d = dataclasses.asdict(self)
        d.pop("in_scope")
        return d

    @classmethod
    def from_dict(cls, d):
        fields = {f.name for f in dataclasses.fields(cls)}
        d = {k: tuple(v) if isinstance(v, list) else v for k, v in d.items() if k in fields}
        return cls(**dict(d, in_scope=False))

    def summary(self, pr_state=None):
        out = {"key": self.key, "url": self.url, "title": self.title, "state": self.state}
        if self.is_pr:
            out.update(pr_state=pr_state, base=self.base)
        return out


@dataclasses.dataclass(frozen=True)
class Ticket:
    id: str
    url: str
    title: str
    status: str
    urls: tuple            # URLs in its URL properties and, once read, its body
    updated_at: str
    listed: bool           # returned by `list` (in scope); False when only fetched with `get`
    in_data_source: bool = True
    missing: bool = False

    def summary(self):
        return {"id": self.id, "url": self.url, "title": self.title, "status": self.status}


@dataclasses.dataclass(frozen=True)
class Link:
    ticket: str            # ticket id, or None for "this item has no ticket" (owner only)
    by: str                # owner | ai | url
    route: str = ""        # url links: one of ROUTES, or "find" (the adapter's find_by_url)


@dataclasses.dataclass(frozen=True)
class Drift:
    key: str
    kind: str
    ticket: str = None     # ticket id
    items: tuple = ()      # item keys
    detail: tuple = ()     # (name, value) pairs for the event

    @property
    def field(self):
        return harvest.KINDS[self.kind][0]


# ---------------------------------------------------------------- GitHub nodes

def _nodes(value):
    return [n for n in ((value or {}).get("nodes") or []) if n]


def _ref_key(node):
    return harvest.item_key(node["repository"]["nameWithOwner"], node["number"])


def closing_refs(repo, body):
    """Issue keys a PR body says it closes (Closes #12, Fixes owner/repo#3, Resolves <issue URL>)."""
    out = []
    for url_repo, url_n, ref_repo, ref_n in CLOSING_REF.findall(body or ""):
        out.append(harvest.item_key(url_repo, int(url_n)) if url_repo else
                   harvest.item_key(ref_repo or repo, int(ref_n)))
    return out


def parse_item(node, ticket_ids, in_scope):
    """An Item from one GraphQL Issue or PullRequest node. ticket_ids are the tracker ids in its body."""
    repo = node["repository"]["nameWithOwner"]
    body = node.get("body") or ""
    is_pr = node.get("__typename") == "PullRequest"
    closes, closers, open_closers = (), (), ()
    if is_pr:
        refs = [_ref_key(n) for n in _nodes(node.get("closingIssuesReferences"))] + closing_refs(repo, body)
        closes = tuple(dict.fromkeys(refs))
    else:
        prs = _nodes(node.get("closedByPullRequestsReferences"))
        closers = tuple(_ref_key(n) for n in prs)
        open_closers = tuple(_ref_key(n) for n in prs if n.get("state") == "OPEN")
    return Item(key=harvest.item_key(repo, node["number"]), repo=repo, number=int(node["number"]),
                url=node.get("url", ""), title=node.get("title", ""), is_pr=is_pr, state=node.get("state", ""),
                state_reason=node.get("stateReason") or "", draft=bool(node.get("isDraft")),
                base=node.get("baseRefName") or "", head=node.get("headRefName") or "",
                head_sha=node.get("headRefOid") or "", merged_at=node.get("mergedAt") or "",
                closed_at=node.get("closedAt") or "", author=((node.get("author") or {}).get("login")) or "",
                body_hash=hashlib.sha1(body.encode()).hexdigest()[:16], ticket_ids=tuple(sorted(set(ticket_ids))),
                closes=closes, open_closers=open_closers, closers=closers, in_scope=in_scope)


# ---------------------------------------------------------------- states

def pick_parent(candidates):
    """The PR whose head branch a merged PR went into: an open one, else the newest merged, else the newest."""
    for state in ("OPEN", "MERGED", "CLOSED"):
        found = sorted((p for p in candidates if p.state == state), key=lambda p: p.merged_at or p.closed_at)
        if found:
            return found[-1]
    return None


def is_landed_base(cfg, base):
    return any(p.search(base) for p in cfg.landed_bases)


def pr_state(cfg, pr, parents, _seen=()):
    """draft | open | closed | landed | unknown. parents maps (repo lowercased, head branch) to the PRs
    with that head. A PR merged into another PR's branch takes that PR's state, unless that PR had
    merged before it (its change never landed): then, and on a cycle or a missing parent, unknown."""
    if pr.state == "OPEN":
        return DRAFT if pr.draft else OPEN
    if pr.state == "CLOSED":
        return CLOSED
    if is_landed_base(cfg, pr.base):
        return LANDED
    if not cfg.follow_parent_pr or pr.key in _seen:
        return UNKNOWN
    parent = pick_parent(parents.get((pr.repo.lower(), pr.base), ()))
    if parent is None:
        return UNKNOWN
    if parent.state == "MERGED" and parent.merged_at and pr.merged_at and parent.merged_at < pr.merged_at:
        return UNKNOWN
    return pr_state(cfg, parent, parents, _seen + (pr.key,))


def ticket_state(items, pr_states):
    """What GitHub says about a ticket from all its items, or None when it decides nothing.
    open_pr > draft > (unknown: None) > landed > all_closed; with no PR, an open issue is no_pr and an
    issue closed as completed is landed."""
    prs = [pr_states[i.key] for i in items if i.is_pr]
    if OPEN in prs:
        return "open_pr"
    if DRAFT in prs:
        return "draft"
    if UNKNOWN in prs:
        return None
    if LANDED in prs:
        return "landed"
    if prs:
        return "all_closed"
    issues = [i for i in items if not i.is_pr]
    if any(i.state == "OPEN" for i in issues):
        return "no_pr"
    if any(i.state_reason == "COMPLETED" for i in issues):
        return "landed"
    return None


# ---------------------------------------------------------------- links

def resolve_links(items, tickets, decisions, found):
    """({item key: Link}, {item key: [ticket ids]} of conflicts).

    items: {key: Item}; tickets: {id: Ticket} known to be rows of the data source; decisions:
    {key: {"ticket", "by"}} from decisions.json; found: {key: [ticket ids]} from find_by_url.
    An owner or AI decision wins over URLs. Among URL routes the strongest wins; a conflict is
    URLs naming two tickets, or a decision that none of the URLs agree with."""
    valid = {tid for tid, t in tickets.items() if t.in_data_source and not t.missing}
    by_item = {}
    for tid, t in tickets.items():
        for key in harvest.github_keys(t.urls):
            by_item.setdefault(key, set()).add(tid)
    index = {k.lower(): k for k in items}
    decided = {k.lower(): d for k, d in decisions.items()}
    candidates = {}  # key -> [(route rank, ticket)]

    def add(key, route, tids):
        candidates.setdefault(key, []).extend((ROUTES.index(route), t) for t in sorted(tids) if t in valid)

    for key, item in items.items():
        add(key, "item_body", set(item.ticket_ids))
        add(key, "ticket", by_item.get(key.lower(), set()))
        add(key, "find", set(found.get(key, ())))

    def best(ref):
        key = index.get(ref.lower())
        if key is None:
            return None
        if key.lower() in decided:
            return decided[key.lower()].get("ticket")
        c = candidates.get(key)
        return min(c)[1] if c else None

    for key, item in items.items():
        if not item.is_pr:
            add(key, "closing_pr", {best(pr) for pr in item.closers} - {None})
    for key, item in items.items():
        if item.is_pr:
            add(key, "closed_issue", {best(i) for i in item.closes} - {None})

    links, conflicts = {}, {}
    for key in items:
        c = candidates.get(key, [])
        tids = sorted({t for _, t in c})
        d = decided.get(key.lower())
        if d:
            links[key] = Link(d.get("ticket"), d.get("by", OWNER))
            if tids and d.get("ticket") not in tids:
                conflicts[key] = sorted(set(tids) | ({d["ticket"]} if d.get("ticket") else set()))
        elif c:
            rank, tid = min(c)
            links[key] = Link(tid, URL, ROUTES[rank])
            if len(tids) > 1:
                conflicts[key] = tids
    return links, conflicts


# ---------------------------------------------------------------- drift

def _after(stamp, day):
    return not day or (stamp or "")[:10] >= day


def detect(cfg, items, pr_states, tickets, links, conflicts):
    """Every drift there is now, sorted by key. tickets holds every listed ticket and every ticket
    fetched with `get`; a linked ticket absent from it was not checked this run."""
    drifts = []
    index = {k.lower(): k for k in items}
    left_open = {}  # open issue key -> landed PRs that say they close it
    by_ticket = {}
    for key, link in links.items():
        if link.ticket:
            by_ticket.setdefault(link.ticket, []).append(items[key])

    for key, item in items.items():
        link = links.get(key)
        if cfg.masters["existence"] == "github" and item.in_scope and link is None:
            # the state and status a ticket made for this item alone would have, for a hook that creates one
            state = ticket_state([item], pr_states)
            rule = cfg.status_map.get(state)
            made = (("ticket_state", state), ("set_to", rule.set_to if rule else ""))
            if (not item.is_pr and item.state == "OPEN") or pr_states.get(key) in (OPEN, DRAFT):
                drifts.append(Drift(f"ticket_missing:{key}", "ticket_missing", items=(key,), detail=made))
            elif pr_states.get(key) == LANDED and _after(item.merged_at, cfg.ask_from):
                drifts.append(Drift(f"merged_without_ticket:{key}", "merged_without_ticket", items=(key,),
                                    detail=made))
        if link and link.ticket and link.ticket in tickets:
            t = tickets[link.ticket]
            if t.missing or not t.in_data_source:
                drifts.append(Drift(f"ticket_gone:{key}:{t.id}", "ticket_gone", t.id, (key,),
                                    (("reason", "missing" if t.missing else "left the data source"),)))
        if link and link.by == AI and link.ticket:
            drifts.append(Drift(f"link_ai_unconfirmed:{key}:{link.ticket}", "link_ai_unconfirmed", link.ticket,
                                (key,)))
        if key in conflicts:
            drifts.append(Drift(f"link_conflict:{key}:{','.join(conflicts[key])}", "link_conflict",
                                link.ticket if link else None, (key,),
                                (("candidates", tuple(conflicts[key])), ("linked_by", link.by if link else None))))
        if item.is_pr and pr_states.get(key) == LANDED and _after(item.merged_at, cfg.ask_from):
            for ref in item.closes:
                issue = items.get(index.get(ref.lower(), ""))
                if issue and not issue.is_pr and issue.state == "OPEN":
                    left_open.setdefault(issue.key, []).append(key)

    for issue_key, landed in sorted(left_open.items()):
        issue = items[issue_key]
        pending = list(issue.open_closers) + [
            p.key for p in items.values()
            if p.is_pr and p.state == "OPEN" and issue_key.lower() in {c.lower() for c in p.closes}]
        if not pending:
            link = links.get(issue_key)
            drifts.append(Drift(f"issue_left_open:{issue_key}", "issue_left_open", link.ticket if link else None,
                                (issue_key, *sorted(landed))))

    for tid, t in tickets.items():
        if not t.listed or t.status in cfg.untracked_statuses:
            continue
        linked = sorted(by_ticket.get(tid, []), key=lambda i: i.key)
        if not linked:
            if cfg.masters["existence"] == "tracker":
                drifts.append(Drift(f"issue_missing:{tid}", "issue_missing", tid))
            continue
        keys = tuple(i.key for i in linked)
        state = ticket_state(linked, pr_states)
        rule = cfg.status_map.get(state)
        if rule and t.status not in rule.allowed:
            drifts.append(Drift(f"status_mismatch:{tid}:{state}:{t.status}", "status_mismatch", tid, keys,
                                (("ticket_state", state), ("allowed", rule.allowed), ("set_to", rule.set_to),
                                 ("by_ai", any(links[k].by == AI for k in keys)))))
        landed_rule = cfg.status_map.get("landed")
        closed_at = max((i.closed_at for i in linked if i.is_pr), default="")
        if (state == "all_closed" and not (landed_rule and t.status in landed_rule.allowed)
                and _after(closed_at, cfg.ask_from)):
            prs = ",".join(i.key for i in linked if i.is_pr)
            digest = hashlib.sha1(prs.encode()).hexdigest()[:12]
            closed_rule = cfg.status_map.get("all_closed")
            drifts.append(Drift(f"all_prs_closed:{tid}:{digest}", "all_prs_closed", tid, keys,
                                (("ticket_state", state), ("set_to", closed_rule.set_to if closed_rule else ""))))
        if cfg.masters["link"] == "github":
            present = harvest.github_keys(t.urls)
            for i in linked:
                if (i.is_pr and links[i.key].by != AI and pr_states.get(i.key) in (OPEN, DRAFT, LANDED)
                        and i.key.lower() not in present):
                    drifts.append(Drift(f"pr_link_missing:{tid}:{i.key}", "pr_link_missing", tid, (i.key,)))
    return sorted(drifts, key=lambda d: d.key)


def needs_body(cfg, items, pr_states, links, ticket_id):
    """Whether pr_link_missing needs the ticket's body to decide."""
    return cfg.masters["link"] == "github" and any(
        link.ticket == ticket_id and link.by != AI and items[key].is_pr
        and pr_states.get(key) in (OPEN, DRAFT, LANDED) for key, link in links.items())


# ---------------------------------------------------------------- fixing status

def parse_time(stamp):
    try:
        return datetime.datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
    except ValueError:
        return None


def changes_since(history, ticket_id, since):
    """(row, why): what the tracker's version history says about a ticket since `since`, or (None, why it cannot).
    `history` is the adapter's `history` answer: {"since", "tickets": {id: {"status", "editors"}}}, read from a
    time at or before `since`, or {"since": "", "reason"} when it could not be read. A ticket it does not list had no
    property edited: {"status": None, "editors": []}."""
    if not history.get("since"):
        return None, f"the version history cannot be read: {history.get('reason') or 'no reason given'}"
    covered, start = parse_time(history["since"]), parse_time(since)
    if not (covered and start and covered <= start):
        return None, "the version history does not reach back to the last run"
    return (history.get("tickets") or {}).get(ticket_id) or {"status": None, "editors": []}, ""


def fix_cause(ticket, previous, owner, history, ignored=frozenset()):
    """(cause, detail): why a ticket's status drifted, from `previous`, the status the last run saw and when
    ({"status", "at"}), `owner`, a function that returns the owner's user_id or "", `history`, a function that
    returns the version history read from a time (changes_since), and `ignored`, the user_ids of the ignored setters
    whose filters match this drift. `owner` and `history` are called only when a person may have changed the status.
    The status the last run saw means GitHub moved on. A changed status was set by someone who edited the ticket
    since then. When every editor in the version history since then is an ignored setter, harvest stays silent;
    when one is and someone else edited too, it cannot tell who set the status. Otherwise, when every editor is the
    owner, the owner changed it, and when none is, someone else did. harvest writes as the owner, so its own write
    counts as the owner's edit.
    Anything this cannot decide is UNKNOWN_CAUSE, with the reason as the detail."""
    if not previous:
        return harvest.UNKNOWN_CAUSE, "no status from an earlier run"
    if previous.get("uncertain"):
        return harvest.UNKNOWN_CAUSE, "the write may not have landed, or someone set it back"
    if ticket.status == previous.get("status"):
        return harvest.GITHUB_MOVED, ""
    row, why = changes_since(history(previous.get("at")), ticket.id, previous.get("at"))
    if row is None:
        return harvest.UNKNOWN_CAUSE, why
    if row["status"] != ticket.status or not row["editors"]:
        return harvest.UNKNOWN_CAUSE, "the version history shows no change to this status since the last run"
    editors = {harvest.user_id(u) for u in row["editors"]}
    if ignored and editors <= ignored:
        return harvest.IGNORED_SETTER, ""
    if editors & ignored:
        return harvest.UNKNOWN_CAUSE, "an ignored setter and someone else both edited the ticket since the last run"
    me = owner()
    if not me:
        return harvest.UNKNOWN_CAUSE, "the owner's Notion user is unknown"
    if editors == {me}:
        return harvest.OWNER_CHANGED, ""
    if me not in editors:
        return harvest.OTHER_CHANGED, ""
    return harvest.UNKNOWN_CAUSE, "the owner and someone else both edited the ticket since the last run"


def fix_mode(cfg, cause):
    """auto | ask | notify | ignore for a cause. An ignored setter's is ignore. An unknown cause takes the safe side:
    ask when any cause is set to fix (auto or ask), else notify."""
    if cause == harvest.IGNORED_SETTER:
        return harvest.IGNORE
    if cause in cfg.fix_status:
        return cfg.fix_status[cause]
    return harvest.ASK if any(m != harvest.NOTIFY for m in cfg.fix_status.values()) else harvest.NOTIFY
