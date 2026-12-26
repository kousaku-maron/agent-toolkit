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
# written_at is from the last precheck of crazy-diamond that read GitHub. It runs every minute by default, and a run of its
# agent keeps it away for 75 minutes at most: 15 until the run starts, and 60 from then on.
STALE_AFTER = datetime.timedelta(minutes=90)
# A crash or a restart of crazy-diamond heals at its next precheck, or when the run of its agent ends.
TELL_AFTER = datetime.timedelta(minutes=30)
# written_at has whole seconds, and the clock of the file system runs a little behind.
SAVED_MARGIN = datetime.timedelta(seconds=1)
NOT_WATCHED = {"work": None, "ci": False}


@dataclasses.dataclass(frozen=True)
class CrazyDiamond:
    """What crazy-diamond will still do by itself, as its outlook.json said at written_at."""
    written_at: datetime.datetime
    prs: dict  # {key: {"head_sha", "work", "ci"}}, and "work_from" where there is work from that time on
    decided: dict  # {key: {fingerprint: severity}} of the findings somebody declined or asked the owner about


@dataclasses.dataclass(frozen=True)
class Unreadable:
    """Nobody knows what crazy-diamond will do. It has no prs, so that it cannot pass for one with nothing to do."""
    why: str
    since: datetime.datetime

    def is_long(self, now):
        return now >= self.since + TELL_AFTER


def _parse_outlook(text, now):
    """The CrazyDiamond in the text of outlook.json. Raises ValueError saying what is wrong with it."""
    try:
        data = json.loads(text)
    except ValueError as e:
        raise ValueError(f"it is not JSON: {e}") from None

    def refuse_unless(ok, what):
        if not ok:
            raise ValueError(f"it has another shape: {what}")

    def time(value):
        """The value as a time with a zone, or None."""
        try:
            parsed = datetime.datetime.fromisoformat(value)
        except (TypeError, ValueError):
            return None
        return parsed if parsed.tzinfo else None

    refuse_unless(isinstance(data, dict), "it is no object")
    written_at, prs, decided = (data.get(name) for name in ("written_at", "prs", "decided"))
    written_at = time(written_at)
    refuse_unless(written_at, "written_at is no time with a zone")
    refuse_unless(isinstance(prs, dict) and all(
        isinstance(pr, dict) and isinstance(pr.get("head_sha"), str) and isinstance(pr.get("ci"), bool)
        and "work" in pr and isinstance(pr["work"], (str, type(None)))
        and ("work_from" not in pr or time(pr["work_from"])) for pr in prs.values()),
        "prs needs a head_sha, a work, and a ci for each PR, and a time in each work_from")
    refuse_unless(isinstance(decided, dict) and all(
        isinstance(found, dict) and all(isinstance(severity, (str, type(None))) for severity in found.values())
        for found in decided.values()), "decided needs a severity for each finding")
    if abs(now - written_at) > STALE_AFTER:
        raise ValueError(f"the last crazy-diamond precheck that wrote it is from {written_at.isoformat()}, "
                         f"over {STALE_AFTER.seconds // 60} minutes away from now")
    return CrazyDiamond(written_at, prs, decided)


def read_crazy_diamond(path, now):
    """The CrazyDiamond in outlook.json, an Unreadable, or None when path is None: no crazy-diamond works on these PRs."""
    if path is None:
        return None
    try:
        with open(path, encoding="utf-8") as f:
            return _parse_outlook(f.read(), now)
    except FileNotFoundError:
        why = "it is missing"
    except OSError as e:
        why = f"it cannot be opened: {e.strerror}"
    except ValueError as e:
        why = str(e)
    return Unreadable(why, since=now)


def findings_saved_at(artifacts_dir, pr):
    """When the artifact of the PR's head was saved, or None when there is none or it has no finding."""
    path = moody_blues.artifact_path(artifacts_dir, pr.repo, pr.number, pr.head_sha)
    try:
        # ctime is set by the rename that made the file visible, and mtime by the last write before it.
        saved_at = datetime.datetime.fromtimestamp(os.stat(path).st_ctime, datetime.timezone.utc)
        artifact = moody_blues.read_json(path)
    except (OSError, ValueError):
        return None
    return saved_at if isinstance(artifact, dict) and artifact.get("findings") else None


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
    """prs, standings, records (workers.json), heads (heads.json), and findings_saved (findings_saved_at) are by PR
    key. crazy is what read_crazy_diamond returns. An entry of heads has maybe_decided once the PR could be carried over
    but for these findings of earlier runs, and only an unreadable crazy-diamond could say that somebody decided on them."""
    prs: dict
    standings: dict
    records: dict
    heads: dict
    crazy: CrazyDiamond | Unreadable | None
    findings_saved: dict
    now: datetime.datetime

    def __post_init__(self):
        self.below = pr_stack.below({key: (None if pr.is_fork else pr.head_ref, pr.base_ref)
                                     for key, pr in self.prs.items()})

    def _crazy_diamond_moves(self, key):
        """Why crazy-diamond is expected to change the PR without a person, or None."""
        if self.crazy is None:
            return None

        def is_news(at):
            return at > self.crazy.written_at - SAVED_MARGIN

        other = self.crazy.prs.get(key)
        if other is None:
            if is_news(datetime.datetime.fromisoformat(self.heads[key]["seen_at"])):
                return "crazy-diamond has not looked at it yet"
            other = NOT_WATCHED
        elif other["head_sha"] != self.prs[key].head_sha:
            return "crazy-diamond has not looked at its new head yet"
        if other["work"]:
            return f"crazy-diamond is on it: {other['work']}"
        if "work_from" in other and self.now >= datetime.datetime.fromisoformat(other["work_from"]):
            return f"crazy-diamond takes it up from {other['work_from']} on"
        saved_at = self.findings_saved.get(key)
        if saved_at and is_news(saved_at):
            return "crazy-diamond has not looked at its verification yet"
        return "its checks still run, and crazy-diamond fixes a failure" if other["ci"] else None

    def note_moves(self):
        """Puts on each heads.json entry why the PR is expected to change, and since when it has been without a break.
        While crazy-diamond is unreadable, a reason only it can give stays as it was, so that a file that is gone for a
        moment does not start the wait again. After a long time nobody knows whether the reason lasted, so it goes."""
        for key, head in self.heads.items():
            why = MOVES.get(self.standings[key])
            if why is None and isinstance(self.crazy, Unreadable):
                if self.crazy.is_long(self.now):
                    head["moves"] = None
                continue
            why = why or self._crazy_diamond_moves(key)
            since = (head["moves"] or {}).get("since") or self.now.isoformat()
            head["moves"] = why and {"why": why, "since": since}

    def blocker(self, key):
        """Why the PR cannot be verified now although its own state allows it, or None."""
        if isinstance(self.crazy, Unreadable):
            unknown = f"crazy-diamond's outlook.json cannot be read: {self.crazy.why}"
            if self.below[key]:
                return f"stacked: waits for {', '.join(sorted(self.below[key]))} below it: {unknown}"
            if self.heads[key]["needs_worker"] is None and self.heads[key].get("maybe_decided"):
                return (f"carry-over: somebody may have decided on findings of earlier runs, "
                        f"{', '.join(self.heads[key]['maybe_decided'])}, and {unknown}")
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
