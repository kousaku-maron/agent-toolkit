"""Which open PRs a PR is stacked on. crazy-diamond and moody-blues both take the bottom of a stack first.

PR B is stacked on PR A when A's head branch is B's base branch. Python standard library only.
"""
from __future__ import annotations

import datetime

# A PR waits for one below it at most this long while nothing about that one changes. Every state that ends by itself
# ends sooner, so this only keeps a state nobody thought of from holding a stack forever.
WAIT_LIMIT = datetime.timedelta(hours=6)


def below(refs):
    """{key: the keys of every PR under it, at any depth}.

    refs is {"owner/repo#12": (head branch, base branch)} of the open PRs, with None as the head branch of a PR from a
    fork: the branch of the same name in the repository is another one. PRs that are stacked on each other in a circle
    are not under one another, so no two PRs ever wait for each other.
    """
    by_head = {}
    for key, (head_ref, _) in refs.items():
        if head_ref:
            by_head.setdefault((_repo(key), head_ref), []).append(key)

    def reach(key):
        found, todo = set(), [key]
        while todo:
            current = todo.pop()
            for lower in by_head.get((_repo(current), refs[current][1]), ()):
                if lower not in found:
                    found.add(lower)
                    todo.append(lower)
        return found

    under = {key: reach(key) for key in refs}
    return {key: frozenset(low for low in lows if key not in under[low]) for key, lows in under.items()}


def _repo(key):
    return key.rsplit("#", 1)[0]
