"""What crazy-diamond will still do on each PR by itself, out of its state files.

It decides which queued PR may start: the bottom of a stack first, and nothing that waits for a person holds the PRs
above it. moody-blues reads the same from outlook.json, so both bots wait for the same reasons.

outlook.json is gone while the records change. Only a precheck that read GitHub through to its end creates it, and
a command writes it again only when it was there. So a process that is killed at any point leaves either no file or one that
is true, never a file that says "no work" after work came. Python standard library only.
"""
from __future__ import annotations

import contextlib
import dataclasses
import datetime

import crazy_diamond
import pr_stack
import verifier_questions
import verifier_triage


# heads.json entry["due"]: checks run and a failure would start a worker, or one already failed and waits.
CI, CI_FAILED = "ci", "ci_failed"
MAX_LOST_WORKERS = 3
MAX_MOVED_STOPS = 3  # workers in a row that stopped because someone else pushed to the PR


def round_limit(cfg, rounds_entry, bucket="total"):
    """Why the PR gets no more rounds, or None."""
    count = crazy_diamond.bucket_count((rounds_entry or {}).get("rounds") or {}, bucket)
    limit = cfg.round_limits.limit_for(bucket)
    return f"limited: {bucket} {count}/{limit}" if count >= limit else None


def given_up(cfg, record, rounds_entry):
    """Why no further worker takes over from the lost ones of this record, or None. The owner has to hear of it: what
    the last one pushed may not be in the PRs above yet."""
    if record["state"] != crazy_diamond.QUEUED or not record.get("lost"):
        return None
    if len(record["lost"]) >= MAX_LOST_WORKERS:
        return f"lost: {MAX_LOST_WORKERS} workers in a row ended without a report"
    return round_limit(cfg, rounds_entry)


def starts_worker(event):
    return "pr" in event and event["action"] != crazy_diamond.NOTIFY


def unrouted_events(state):
    """The events a precheck wrote that no agent has routed yet."""
    pending = (crazy_diamond.read_json(state.pending) or {}).get("events", [])
    claimed = (crazy_diamond.read_json(state.processing) or {}).get("events", [])
    return [*pending, *(e for e in claimed if not e.get("routed"))]


@dataclasses.dataclass(frozen=True)
class Outlook:
    """workers, heads, seen, and rounds are the PR entries of their files, and holds is holds.json's {id: hold}.
    events are those no worker record has yet."""
    cfg: crazy_diamond.Config
    workers: dict
    heads: dict
    seen: dict
    holds: dict
    rounds: dict
    events: list
    triage: list
    now: datetime.datetime

    def __post_init__(self):
        refs = {key: (h.get("head_ref"), h["base_ref"]) for key, h in self.heads.items()}
        object.__setattr__(self, "below", pr_stack.below(refs))
        object.__setattr__(self, "with_events", {e["pr"]["key"] for e in self.events if starts_worker(e)})

    def _recent(self, since):
        return self.now < crazy_diamond.parse_iso(since) + pr_stack.WAIT_LIMIT

    def _worker_on(self, key):
        """True while a worker runs on the PR, unless it has run for so long that nobody should wait for it."""
        record = self.workers.get(key) or {}
        return record.get("state") == crazy_diamond.RUNNING and self._recent(record["started_at"])

    def _blocked(self, key, head_ref):
        return crazy_diamond.blocked(key, head_ref, self.holds, self.now)

    def _limited(self, key, bucket="total"):
        return round_limit(self.cfg, self.rounds.get(key), bucket)

    def _verifier_waits(self, key, head):
        """True when the verifier artifact of the head has findings for a worker and no precheck has seen it yet."""
        cfg, repo, number = self.cfg, *key.rsplit("#", 1)
        if (not cfg.verifier_artifacts_dir or head.get("excluded") or self._limited(key, "verifier")
                or cfg.actions["verifier"] in (crazy_diamond.NOTIFY, crazy_diamond.IGNORE)
                or ((self.seen.get(key) or {}).get("verifier") or {}).get("sha") == head["head_sha"]):
            return False
        found = crazy_diamond.read_verifier_artifact(cfg.verifier_artifacts_dir, repo, int(number), head["head_sha"])
        return found is not None and any(
            crazy_diamond.left_to_handle(repo, int(number), found[2], found[3], self.triage))

    def coming_work(self, key):
        """Why crazy-diamond will work on this PR without anyone doing anything, or None. A PR someone holds or one at
        its round limit waits for a person, and so does a finding the owner was asked about."""
        record, head = self.workers.get(key), self.heads.get(key) or {}
        if record and record["state"] == crazy_diamond.RUNNING:
            return "a worker runs on it" if self._worker_on(key) else None
        head_ref = record["head_ref"] if record else head.get("head_ref") or ""
        if self._blocked(key, head_ref) or self._limited(key):
            return None
        if record:
            if given_up(self.cfg, record, self.rounds.get(key)):
                return None
            return "it is queued for a worker" if self._recent(record["queued_at"]) else None
        if key in self.with_events:
            return "it has a change no agent has taken up yet"
        if head.get("due") == CI_FAILED:
            return "a check failed, and no agent has taken it up yet"
        if head.get("may_conflict"):
            return "GitHub still works out whether it has a conflict"
        if head and self._verifier_waits(key, head):
            return "the verifier has findings no agent has taken up yet"
        return None

    def work_left(self, key):
        """coming_work, or a change that a hold kept from being recorded, once the hold is over. The next precheck
        records it, and until then no worker can start on it."""
        why, head = self.coming_work(key), self.heads.get(key) or {}
        if why or not head.get("held_change") or self._blocked(key, head["head_ref"] or "") or self._limited(key):
            return why
        return "it has a change from the time of a hold"

    def work_from(self, key):
        """When the PR has work left although it has none now and no record changes until then, or None. Only the end of
        a hold does that. Every other answer that depends on the time turns from work to none."""
        head_ref = (self.workers.get(key) or self.heads.get(key) or {}).get("head_ref") or ""
        ends = [crazy_diamond.parse_iso(hold["until"]) for hold in self.holds.values()
                if crazy_diamond.hold_matches(hold, *key.rsplit("#", 1), head_ref)]
        if not ends or self.now >= max(ends) or self.work_left(key):
            return None
        return max(ends) if dataclasses.replace(self, now=max(ends)).work_left(key) else None

    def ci_may_start_work(self, key):
        """True when checks run on the head and crazy-diamond would start a worker if one fails."""
        head = self.heads.get(key) or {}
        return head.get("due") in (CI, CI_FAILED) and head.get("checks_since") is not None

    def _same_branch(self, key, other):
        """True for two PRs from one branch into different bases."""
        branches = [(k.rsplit("#", 1)[0], (self.heads.get(k) or {}).get("head_ref")) for k in (key, other)]
        return branches[0][1] is not None and branches[0] == branches[1]

    def start_blocker(self, key):
        """Why no worker may start on this queued PR now, or None. How many workers may run at once is no part of it."""
        record = self.workers[key]
        reason = (given_up(self.cfg, record, self.rounds.get(key)) or self._blocked(key, record["head_ref"])
                  or self._limited(key))
        if reason:
            return reason
        for lower in sorted(self.below.get(key, ())):
            work = self.coming_work(lower)
            if work:
                return f"stacked: waits for {lower} below it: {work}"
        for upper in sorted(self.workers):
            if self._worker_on(upper) and key in self.below.get(upper, ()):
                return f"stacked: waits for the worker on {upper} above it, so that its fix can go up"
            if self.workers[upper]["state"] == crazy_diamond.RUNNING and self._same_branch(key, upper):
                return f"same branch: waits for the worker on {upper}"
        return None

    def queue(self):
        """[(key, why it may not start or None)] of the queued PRs, oldest first."""
        queued = [k for k, r in self.workers.items() if r["state"] == crazy_diamond.QUEUED]
        return [(k, self.start_blocker(k)) for k in sorted(queued, key=lambda k: self.workers[k]["seq"])]

    def running(self):
        return sum(1 for r in self.workers.values() if r["state"] == crazy_diamond.RUNNING)

    def waiting(self):
        """{key: why} of the queued PRs: what each waits for, or that only the limit on workers keeps it."""
        running, limit = self.running(), self.cfg.max_parallel_workers
        slot = (f"ready: waits for a free slot, {running} of {limit} workers run" if running >= limit
                else "ready: starts with the next `state.py next`")
        return {key: blocker or slot for key, blocker in self.queue()}


def load(cfg, state, now):
    """The Outlook of the state files as they are."""
    def prs(path):
        return (crazy_diamond.read_json(path) or {}).get("prs") or {}

    seen = prs(state.seen)
    return Outlook(
        cfg=cfg, workers=crazy_diamond.live_workers(crazy_diamond.read_json(state.workers, {}) or {}, seen),
        heads=prs(state.heads), seen=seen, holds=(crazy_diamond.read_json(state.holds) or {}).get("holds") or {},
        rounds=prs(state.rounds), events=unrouted_events(state),
        triage=verifier_triage.read_log(state.verifier_triage), now=now)


def report(cfg, state, now):
    """What moody-blues asks: {"prs": {key: {"head_sha", "work", "ci"}}, "decided": {key: {fingerprint: severity}}}.
    A PR has "work_from" too when it will have work at that time with no record changing. decided names the findings
    somebody declined or asked the owner about, with the severity they had then. A finding said to be fixed is not among
    them, because only a verification can tell, and neither is one whose question the owner answered with a change."""
    board = load(cfg, state, now)
    newest = {(f"{e['repo']}#{e['pr_number']}", e["fingerprint"]): e for e in board.triage}
    questions = verifier_questions.fold(verifier_questions.read_log(state.verifier_questions), board.triage)
    to_change = {(f"{q['repo']}#{q['pr_number']}", fingerprint) for q in questions
                 if q["state"] == verifier_questions.ANSWERED for fingerprint in q["undecided"]}
    decided = {}
    for (key, fingerprint), entry in newest.items():
        if entry["disposition"] not in (verifier_triage.FIXED, verifier_triage.NOT_TRIAGED) and (
                key, fingerprint) not in to_change:
            decided.setdefault(key, {})[fingerprint] = entry.get("severity")
    prs = {}
    for key, head in board.heads.items():
        prs[key] = {"head_sha": head["head_sha"], "work": board.work_left(key), "ci": board.ci_may_start_work(key)}
        work_from = board.work_from(key)
        if work_from:
            prs[key]["work_from"] = work_from.isoformat()
    return {"prs": prs, "decided": decided}


def _write(cfg, state, written_at):
    """Writes outlook.json from the state files as they are. Call it under state.lock."""
    crazy_diamond.write_json(state.outlook, {"written_at": written_at, **report(cfg, state, crazy_diamond.utcnow())})


def create(cfg, state, began):
    """For a precheck that read GitHub and wrote all its files. began is from before it read anything, so that whatever
    it did not see yet is newer than written_at."""
    with crazy_diamond.locked(state):
        _write(cfg, state, began.isoformat())


def withdraw(state):
    """For a precheck that is about to write its first file."""
    with crazy_diamond.locked(state):
        crazy_diamond.remove(state.outlook)


@contextlib.contextmanager
def recording(home, state):
    """Holds state.lock, as crazy_diamond.locked does, while a command changes a record that outlook.json is made from. A
    file that was there comes back at the end, also after an exception, but not when the config cannot be read. It keeps
    its written_at: a command says nothing about whether the precheck still runs."""
    with crazy_diamond.locked(state):
        try:
            written_at = (crazy_diamond.read_json(state.outlook) or {}).get("written_at")
        except ValueError:
            written_at = None
        crazy_diamond.remove(state.outlook)
        try:
            yield
        finally:
            if written_at:
                with contextlib.suppress(crazy_diamond.ConfigError):
                    _write(crazy_diamond.load_config(home), state, written_at)
