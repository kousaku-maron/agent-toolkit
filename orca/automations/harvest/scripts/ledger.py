#!/usr/bin/env python3
"""The owner's and the agent's links between GitHub items and tickets, and the owner's answers on fixing a
ticket's status. The only writer of decisions.json.

    ledger.py [--home DIR] link <item> <ticket>              the owner: this item belongs to this ticket
    ledger.py [--home DIR] none <item>                       the owner: this item has no ticket, on purpose
    ledger.py [--home DIR] unlink <item>                     drop the owner's or AI's record; URLs decide again
    ledger.py [--home DIR] ai-link <item> <ticket> <reason>  the agent: clearly the same work
    ledger.py [--home DIR] reject-ai <item>                  the owner: the AI link is wrong; never offer it again
    ledger.py [--home DIR] import <normalized.jsonl>        another bot's owner and AI links (normalized.py)
    ledger.py [--home DIR] fix <event key>                   the owner: fix this status drift; the next run writes
                                                             set_to if the status is still the one asked about
    ledger.py [--home DIR] keep <event key>                  the owner: leave the ticket's status as it is
    ledger.py [--home DIR] show

<item> is OWNER/REPO#N or a GitHub issue or PR URL. <ticket> is a ticket id or URL.
A link by the owner or the AI wins over what the precheck finds from URLs.
import adds the owner and ai links of the file and skips url links, which the precheck finds itself. Only an
owner link replaces a recorded AI link; it never adds an AI link the owner rejected. Running it again changes nothing.
"""
import json
import sys

import harvest
import normalized

USAGE = __doc__.split("\n\n", 1)[1]


def find(links, key):
    """The key decisions.json already uses for this item, compared without case, or key."""
    return next((k for k in links if k.lower() == key.lower()), key)


def import_links(state, decisions, path):
    try:
        snap = normalized.read(path)
    except normalized.FormatError as e:
        print(e, file=sys.stderr)
        return 2
    links, rejected = decisions["links"], decisions["rejected"]
    counts = {"imported": 0, "kept": 0, "differs": 0, "rejected": 0, "url": 0}
    now = harvest.now_iso()
    for link in snap.links:
        key = find(links, link.item)
        if link.by == "url":
            counts["url"] += 1
        elif key in links and not (link.by == "owner" and links[key].get("by") == "ai"):
            same = links[key].get("ticket") == link.ticket
            counts["kept" if same else "differs"] += 1
            if not same:
                print(f"kept {key} -> {links[key].get('ticket')} ({links[key].get('by')}); "
                      f"the file says {link.ticket} ({link.by})")
        elif link.by == "ai" and link.ticket in rejected.get(find(rejected, link.item), []):
            counts["rejected"] += 1
        else:
            links[key] = {"ticket": link.ticket, "by": link.by, "at": now}
            if link.by == "ai":
                links[key]["reason"] = link.reason or "imported"
            counts["imported"] += 1
    if counts["imported"]:
        harvest.write_json(state.decisions, decisions)
    print(json.dumps(counts))
    return 0


def answer_fix(state, decisions, answer, key):
    """Records the owner's answer to an ask event with the status and set_to it asked about (from seen.json). The
    precheck writes on its next run only while that drift is there with that status and set_to."""
    asked = (((harvest.read_json(state.seen) or {}).get("drifts") or {}).get(key) or {}).get("fix")
    if not asked:
        print(f"{key} is not an open {' or '.join(harvest.FIXABLE)} drift with a set_to", file=sys.stderr)
        return 2
    record = {"answer": answer, "status": asked["status"], "set_to": asked["set_to"], "at": harvest.now_iso()}
    decisions.setdefault("fixes", {})[key] = record
    harvest.write_json(state.decisions, decisions)
    print(json.dumps(dict(record, key=key), ensure_ascii=False))
    return 0


def main(argv):
    home, rest = harvest.home_arg(argv)
    if not rest:
        return harvest.usage_exit(USAGE)
    cmd, args = rest[0], rest[1:]
    state = harvest.State(harvest.resolve_state_dir(home))
    decisions = harvest.read_json(state.decisions) or {}
    links = decisions.setdefault("links", {})
    rejected = decisions.setdefault("rejected", {})
    if cmd == "show" and not args:
        print(json.dumps(decisions, ensure_ascii=False, indent=2))
        return 0
    if cmd == "import" and len(args) == 1:
        return import_links(state, decisions, args[0])
    if cmd in ("fix", "keep") and len(args) == 1:
        return answer_fix(state, decisions, cmd, args[0])
    arity = {"link": 2, "none": 1, "unlink": 1, "ai-link": 3, "reject-ai": 1}
    if arity.get(cmd) != len(args):
        return harvest.usage_exit(USAGE)
    item = harvest.parse_item_ref(args[0])
    if not item:
        print(f"{args[0]} is not OWNER/REPO#N or a GitHub issue or PR URL", file=sys.stderr)
        return 2
    key = find(links, item)
    current = links.get(key)
    now = harvest.now_iso()

    if cmd == "link":
        links[key] = {"ticket": harvest.ticket_ref(args[1]), "by": "owner", "at": now}
    elif cmd == "none":
        links[key] = {"ticket": None, "by": "owner", "at": now}
    elif cmd == "unlink":
        if current is None:
            print(f"{key} has no recorded link", file=sys.stderr)
            return 1
        del links[key]
    elif cmd == "ai-link":
        ticket = harvest.ticket_ref(args[1])
        if current and current.get("by") == "owner":
            print(f"{key} is linked by the owner; an AI link does not replace it", file=sys.stderr)
            return 1
        if ticket in rejected.get(find(rejected, item), []):
            print(f"the owner rejected linking {key} to {ticket}", file=sys.stderr)
            return 1
        if not args[2].strip():
            print("ai-link needs a reason", file=sys.stderr)
            return 2
        links[key] = {"ticket": ticket, "by": "ai", "at": now, "reason": args[2].strip()}
    else:  # reject-ai
        if not current or current.get("by") != "ai":
            print(f"{key} has no AI link", file=sys.stderr)
            return 1
        del links[key]
        rkey = find(rejected, item)
        rejected[rkey] = sorted(set(rejected.get(rkey, [])) | {current["ticket"]})
    harvest.write_json(state.decisions, decisions)
    print(json.dumps({"item": key, "link": links.get(key)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
