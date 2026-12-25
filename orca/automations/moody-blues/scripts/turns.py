"""Which open PR is verified next, out of what GitHub, the saved artifacts, and crazy-diamond say about each one.

A stack is verified from the bottom up. A PR waits while a PR under it, at any depth, is expected to change without a
person: a verification of the upper PR would be out of date as soon as it does. A lower PR that waits for a person holds
nobody. How many workers may run at once is no part of this. Python standard library only.
"""
from __future__ import annotations

import dataclasses
import datetime
import json
import os
import subprocess
import sys

import moody_blues
import pr_stack

# Where a PR stands with moody-blues itself.
READY, RUNNING, CI_RUNS = "ready", "running", "ci_runs"
VERIFIED, SKIPPED, CI_STOPS = "verified", "skipped", "ci_stops"

MOVES = {READY: "it is verified first", RUNNING: "it is being verified", CI_RUNS: "its checks still run"}
STOPS = {VERIFIED: "verified at this head", SKIPPED: "never verified at this head (baseline, exclude, or path_globs)",
         CI_STOPS: "its checks are not green"}

# GitHub lists no check on a new commit until the first workflow starts, which takes seconds. Far under the minute
# between two prechecks, so that the second one that sees the head decides, also when it starts a little early.
CHECKS_APPEAR = datetime.timedelta(seconds=10)
# A second and later try of the same head waits this long for each worker that ended without a result.
RETRY_AFTER = datetime.timedelta(minutes=30)

CRAZY_DIAMOND_SECONDS = 10


def read_crazy_diamond(home):
    """What crazy-diamond on this bot will still do by itself ({"prs", "decided"}, from its `state.py outlook`), or None
    when it is not installed or does not answer."""
    script = os.path.join(home, "scripts", "crazy-diamond", "state.py")
    config = os.path.join(home, "config", "automations", "crazy-diamond.yaml")
    if not (os.path.exists(script) and os.path.exists(config)):
        return None
    try:
        r = subprocess.run([sys.executable, script, "--home", home, "outlook"], capture_output=True, text=True,
                           encoding="utf-8", timeout=CRAZY_DIAMOND_SECONDS)
        answer = json.loads(r.stdout)
        if r.returncode == 0 and isinstance(answer.get("prs"), dict) and isinstance(answer.get("decided"), dict):
            return answer
        why = r.stderr.strip()
    except (OSError, ValueError, AttributeError, subprocess.TimeoutExpired) as e:
        why = str(e)
    print(f"warning: going on without crazy-diamond, whose state.py outlook failed: {why}", file=sys.stderr)
    return None


def standing(cfg, pr, *, seen_sha, record, seen_at, now, fetch_files=moody_blues.fetch_pr_files):
    """Where the PR stands. record is its workers.json entry, and seen_at when its head was first seen."""
    if record and record["state"] == moody_blues.RUNNING:
        return RUNNING
    if seen_sha == pr.head_sha or moody_blues.is_excluded(cfg, pr):
        return SKIPPED
    if os.path.lexists(moody_blues.artifact_path(cfg.artifacts_dir, pr.repo, pr.number, pr.head_sha)):
        return VERIFIED
    ci = pr.ci if cfg.require_ci_green else "green"
    if ci == "failed" or (ci == "none" and now >= seen_at + CHECKS_APPEAR):
        return CI_STOPS
    if cfg.path_globs and not moody_blues.matches_path_globs(cfg, pr.files):
        if pr.files_total <= len(pr.files):
            return SKIPPED
        if ci == "green" and not moody_blues.matches_path_globs(cfg, fetch_files(pr.repo, pr.number)):
            return SKIPPED
    return READY if ci == "green" else CI_RUNS


@dataclasses.dataclass
class Turns:
    """prs, standings, records (workers.json), and heads (heads.json) are by PR key. crazy is read_crazy_diamond's prs."""
    prs: dict
    standings: dict
    records: dict
    heads: dict
    crazy: dict
    now: datetime.datetime

    def __post_init__(self):
        self.below = pr_stack.below({key: (None if pr.is_fork else pr.head_ref, pr.base_ref)
                                     for key, pr in self.prs.items()})

    def _moves(self, key):
        """Why the PR is expected to change without a person, or None."""
        if self.standings[key] in MOVES:
            return MOVES[self.standings[key]]
        other = self.crazy.get(key)
        if other is None:
            return None
        if other["head_sha"] != self.prs[key].head_sha:
            return "crazy-diamond has not looked at its new head yet"
        if other["work"]:
            return f"crazy-diamond is on it: {other['work']}"
        return "its checks still run, and crazy-diamond fixes a failure" if other["ci"] else None

    def note_moves(self):
        """Puts on each heads.json entry why the PR is expected to change, and since when it has been without a break."""
        for key, head in self.heads.items():
            why = self._moves(key)
            since = (head["moves"] or {}).get("since") or self.now.isoformat()
            head["moves"] = why and {"why": why, "since": since}

    def blocker(self, key):
        """Why the PR cannot be verified now although its own state allows it, or None."""
        for lower in sorted(self.below[key]):
            moves = self.heads[lower]["moves"]
            if moves and self.now < datetime.datetime.fromisoformat(moves["since"]) + pr_stack.WAIT_LIMIT:
                return f"stacked: waits for {lower} below it: {moves['why']}"
        record = self.records.get(key)
        if record:
            again = (datetime.datetime.fromisoformat(record["failed_at"]) + (record["failures"] - 1) * RETRY_AFTER)
            if self.now < again:
                return (f"failed: {record['failures']} workers ended without a result; "
                        f"the next one starts after {again.isoformat()}")
        return None

    def ready(self):
        """The PRs that may be verified now, the one that has waited longest first. A failed try goes to the back."""
        def waited_since(key):
            record, pr = self.records.get(key), self.prs[key]
            return (record["failed_at"] if record else self.heads[key]["seen_at"], pr.repo, pr.number)
        return sorted((key for key, s in self.standings.items() if s == READY and self.blocker(key) is None),
                      key=waited_since)

    def waiting(self, free_slots):
        """{key: what the PR waits for, or that it waits for nothing}, for state.py show."""
        said, starting = {}, self.ready()[:max(0, free_slots)]
        for key, s in self.standings.items():
            if s != READY:
                said[key] = STOPS.get(s) or MOVES[s]
            elif self.blocker(key):
                said[key] = self.blocker(key)
            elif not self.heads[key]["needs_worker"]:
                said[key] = "ready: not yet compared with its verified head"
            else:
                said[key] = "ready: starts next" if key in starting else "ready: waits for a free slot"
        return said
