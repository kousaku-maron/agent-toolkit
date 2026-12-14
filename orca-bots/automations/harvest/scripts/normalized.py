"""The normalized JSONL format: links, drifts, and API counts of one run, from harvest or from another bot.

One JSON object per line. Blank lines are skipped and unknown fields are ignored.

    {"type": "link",  "item": "OWNER/REPO#N", "ticket": "<ticket id>" | null, "by": "owner" | "ai" | "url"}
    {"type": "drift", "kind": "<harvest drift kind>", "subject": "<ticket id>" | "OWNER/REPO#N"}
    {"type": "run",   "at": "<ISO 8601>", "github_calls": N, "tracker_calls": N}

- item: OWNER/REPO#N or a GitHub issue or PR URL.
- ticket: an id or a URL; null only with by owner, for an item that has no ticket on purpose. A link may carry
  "reason". An item has at most one link line.
- by: owner (a person decided), ai (an agent decided), url (found from URLs on every run).
- subject: the ticket id (or URL) for the kinds in TICKET_SUBJECT, else the item key.
- run: at most one line.

precheck.py --shadow writes it, compare.py compares two, and ledger.py import reads its links.
"""
import dataclasses
import json

import harvest

BY = ("owner", "ai", "url")
TICKET_SUBJECT = ("issue_missing", "ticket_gone", "status_mismatch", "all_prs_closed", "pr_link_missing")


class FormatError(Exception):
    pass


@dataclasses.dataclass(frozen=True)
class Link:
    item: str      # OWNER/REPO#N as written
    ticket: str    # normalized ticket id, or None
    by: str
    reason: str = ""


@dataclasses.dataclass
class Snapshot:
    links: list
    drifts: list   # (kind, subject); a ticket subject normalized, an item key as written
    run: dict      # {} when there is no run line


def subject(drift):
    """The subject of a model.Drift: its ticket or its first item."""
    return drift.ticket if drift.kind in TICKET_SUBJECT else drift.items[0]


def write(path, links, drifts, run):
    """links: {item key: model.Link}; drifts: [model.Drift]; run: last-run.json. Writes atomically."""
    lines = [{"type": "run", "at": run["at"], "github_calls": run["github_calls"],
              "tracker_calls": run["tracker_calls"]}]
    lines += [{"type": "link", "item": k, "ticket": link.ticket, "by": link.by} for k, link in sorted(links.items())]
    lines += sorted(({"type": "drift", "kind": d.kind, "subject": subject(d)} for d in drifts),
                    key=lambda r: (r["kind"], r["subject"]))
    harvest.write_text(path, "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in lines))


def read(path):
    """Parses a normalized JSONL file; raises FormatError naming the line."""
    snap = Snapshot([], [], {})
    try:
        with open(path, encoding="utf-8-sig", newline="") as f:
            text = f.read()
    except OSError as e:
        raise FormatError(f"{path}: {e.strerror}") from None
    except UnicodeDecodeError as e:
        raise FormatError(f"{path}: not UTF-8 ({e.reason} at byte {e.start})") from None
    for n, line in enumerate(text.split("\n"), 1):
        if not line.strip():
            continue
        try:
            parse_line(snap, json.loads(line))
        except (ValueError, TypeError, KeyError) as e:
            raise FormatError(f"{path}:{n}: {e}") from None
    return snap


def ticket_id(value, name):
    if not isinstance(value, str) or not harvest.ticket_ref(value):
        raise ValueError(f"{name} {value!r} is not a ticket id")
    return harvest.ticket_ref(value)


def parse_line(snap, rec):
    if not isinstance(rec, dict):
        raise ValueError("not a JSON object")
    kind = rec.get("type")
    if kind == "link":
        item = harvest.parse_item_ref(str(rec["item"]))
        if not item:
            raise ValueError(f"item {rec['item']!r} is not OWNER/REPO#N or a GitHub issue or PR URL")
        if rec["by"] not in BY:
            raise ValueError(f"by {rec['by']!r} is not one of {', '.join(BY)}")
        ticket = rec["ticket"]
        if ticket is None and rec["by"] != "owner":
            raise ValueError("ticket is null but by is not owner")
        if any(link.item.lower() == item.lower() for link in snap.links):
            raise ValueError(f"a second link line for {item}")
        snap.links.append(Link(item, ticket_id(ticket, "ticket") if ticket is not None else None, rec["by"],
                               str(rec.get("reason") or "")))
    elif kind == "drift":
        if rec["kind"] not in harvest.KINDS:
            raise ValueError(f"kind {rec['kind']!r} is not one of {', '.join(harvest.KINDS)}")
        if rec["kind"] in TICKET_SUBJECT:
            snap.drifts.append((rec["kind"], ticket_id(rec["subject"], "subject")))
        else:
            item = harvest.parse_item_ref(str(rec["subject"]))
            if not item:
                raise ValueError(f"subject {rec['subject']!r} of {rec['kind']} is not OWNER/REPO#N")
            snap.drifts.append((rec["kind"], item))
    elif kind == "run":
        if snap.run:
            raise ValueError("a second run line")
        snap.run = {"at": str(rec.get("at", "")), "github_calls": int(rec["github_calls"]),
                    "tracker_calls": int(rec["tracker_calls"])}
    else:
        raise ValueError(f"type {kind!r} is not link, drift, or run")
