#!/usr/bin/env python3
"""The owner's and the agent's links between GitHub items and tickets. The only writer of decisions.json.

    ledger.py [--home DIR] link <item> <ticket>              the owner: this item belongs to this ticket
    ledger.py [--home DIR] none <item>                       the owner: this item has no ticket, on purpose
    ledger.py [--home DIR] unlink <item>                     drop the owner's or AI's record; URLs decide again
    ledger.py [--home DIR] ai-link <item> <ticket> <reason>  the agent: clearly the same work
    ledger.py [--home DIR] reject-ai <item>                  the owner: the AI link is wrong; never offer it again
    ledger.py [--home DIR] show

<item> is OWNER/REPO#N or a GitHub issue or PR URL. <ticket> is a ticket id or URL.
A link by the owner or the AI wins over what the precheck finds from URLs.
"""
import json
import re
import sys

import harvest

USAGE = __doc__.split("\n\n", 1)[1]


def ticket_ref(text):
    """A ticket id from an id or a URL: the last 32-hex run when there is one (Notion), else the text."""
    runs = re.findall(r"[0-9a-f]{32}", text.replace("-", "").lower())
    return runs[-1] if runs else harvest.normalize_ticket_id(text.strip())


def find(links, key):
    """The key decisions.json already uses for this item, compared without case, or key."""
    return next((k for k in links if k.lower() == key.lower()), key)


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
        links[key] = {"ticket": ticket_ref(args[1]), "by": "owner", "at": now}
    elif cmd == "none":
        links[key] = {"ticket": None, "by": "owner", "at": now}
    elif cmd == "unlink":
        if current is None:
            print(f"{key} has no recorded link", file=sys.stderr)
            return 1
        del links[key]
    elif cmd == "ai-link":
        ticket = ticket_ref(args[1])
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
