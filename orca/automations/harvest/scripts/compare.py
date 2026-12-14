#!/usr/bin/env python3
"""Compares the links and drifts of two bots that watch the same tickets, from normalized JSONL files.

    compare.py <old.jsonl> <new.jsonl>

normalized.py defines the format; precheck.py --shadow writes it to <state>/snapshot.jsonl. Prints each side's
run time and API counts, then for links and for drifts: agreement = |common| / |union| (1.00 when both are
empty), and each entry only one side has. A link is (item, ticket, by); a drift is (kind, subject).
Item keys compare without case. Exit codes: 0 compared; 2 usage or a malformed file.
"""
import sys

import normalized


def link_set(snap):
    return {(link.item.lower(), link.ticket or "-", link.by) for link in snap.links}


def drift_set(snap):
    return {(kind, subject.lower()) for kind, subject in snap.drifts}


def agreement(old, new):
    union = old | new
    return len(old & new) / len(union) if union else 1.0


def section(name, old, new, only_old, only_new):
    print(f"{name}: agreement {agreement(old, new):.2f} ({len(old & new)} common / {len(old | new)} union; "
          f"old {len(old)}, new {len(new)})")
    for label, entries in ((only_old, old - new), (only_new, new - old)):
        for entry in sorted(entries):
            print(f"  {label}  {' '.join(entry)}")


def run_line(name, run):
    if not run:
        return f"{name}: no run line"
    return f"{name}: at {run['at']}  github_calls {run['github_calls']}  tracker_calls {run['tracker_calls']}"


def main(argv):
    if len(argv) != 2:
        print("usage: compare.py <old.jsonl> <new.jsonl>", file=sys.stderr)
        return 2
    try:
        old, new = normalized.read(argv[0]), normalized.read(argv[1])
    except normalized.FormatError as e:
        print(e, file=sys.stderr)
        return 2
    print(run_line("old", old.run))
    print(run_line("new", new.run))
    section("links", link_set(old), link_set(new), "only old", "only new")
    section("drifts", drift_set(old), drift_set(new), "only old (missed?)", "only new (found or false?)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
