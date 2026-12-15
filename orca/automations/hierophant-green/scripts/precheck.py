#!/usr/bin/env python3
"""Decides whether the hierophant-green agent wakes. No model.

    precheck.py [--home DIR]

Runs every minute (the Automation's schedule). It reads into each registered thread's mirror only what is
newer, and only when the thread is due:

- A thread with a new message (from anyone) seen in the last poll.quiet_after is read on every run.
- A quieter thread is read once every poll.quiet_every; on other runs it is not read, and Codex never starts.
- A thread waiting on a consult answer, or backing off after Slack's rate limit, is not read.

A rate limit ends this run's reads; the next run goes on, least recently read thread first. A thread whose
first read of a run was refused twice in a row backs off (poll.quiet_every, doubling, at most 30 minutes).

Any other failed read is recorded in progress `error`. A failure that retrying cannot fix (such as
channel_not_found, not_in_channel, or a revoked token), or the MAX_FAILURES-th failed run in a row, stops the
registration: progress `stopped` holds when and why, it is neither read nor posted to again, and it wakes the
agent once to tell the owner, until /emerald-splash registers the thread again.

A thread wakes the agent when its mirror is complete and holds a new message: one posted after the thread was
registered and after the last message the agent handled, from anyone, the owner too, but not a reply the agent
posted (its ts is in progress `posted`), one from config ignore_users, or, unless reply_to_owner holds for the
registration, one from the owner. The owner is the user its Slack link's adapter names with own_user, asked the
first time a thread is read through that link and kept in owners.json; a link that cannot name it fails the read
as above. An expired or stopped registration whose end the agent has not reported wakes it too. Writes
state/hierophant-green/pending.json and exits 0 when there is anything; exits 1 when there is nothing, when
another precheck holds the lock, when a run is still working on pending.json, or on a problem (printed on stderr).
"""
import datetime
import os
import sys
import time

import hierophant
from hierophant import Problem

BUSY_SECONDS = 20 * 60  # a pending.json this young is being answered; an older one is from a run that died
JITTER = datetime.timedelta(seconds=15)  # a minute schedule fires a little early or late
MAX_BACKOFF = datetime.timedelta(minutes=30)
MAX_PAGES = 20  # per thread per run; the rest waits for the next run
OWN_REPLY_SKEW = 5 * 60  # seconds Slack's clock may be ahead of this one when matching a reply posted with no ts


def claim_own_reply(p, messages):
    """Moves a reply posted with no ts into `posted` once a read shows it: the first message from a few minutes
    before the post on whose text matches it."""
    reply = p.get("unmatched_reply")
    if not reply:
        return
    since = hierophant.parse_iso(reply["at"]).timestamp() - OWN_REPLY_SKEW
    for m in messages:
        if float(m["ts"]) >= since and hierophant.same_text(m["text"], reply["text"]):
            p["posted"] = ((p.get("posted") or []) + [m["ts"]])[-hierophant.POSTED_KEPT:]
            del p["unmatched_reply"]
            return


def new_messages(cfg, reg, owner, messages, p):
    """The messages the agent has not answered: after the registration and the last handled message, and
    neither a reply it posted, nor from an ignored user, nor from the owner unless the agent replies to the owner
    in this thread."""
    since = max(hierophant.parse_iso(reg["created_at"]).timestamp(), float(p.get("handled_ts") or 0))
    posted = set(p.get("posted") or ())
    skip = cfg.ignore_users if hierophant.reply_to_owner(cfg, reg) else cfg.ignore_users | {owner}
    return [m for m in messages if float(m["ts"]) > since and m["ts"] not in posted and m.get("user") not in skip]


def after(p, key, at):
    return bool(p.get(key)) and hierophant.parse_iso(p[key]) > at


def due(cfg, p, at):
    """Whether a thread is read on this run."""
    if after(p, "consult_until", at) or after(p, "backoff_until", at):
        return False
    if not p.get("complete") or not p.get("changed_at") or not p.get("read_at"):
        return True
    if at - hierophant.parse_iso(p["changed_at"]) < cfg.quiet_after:
        return True
    return at - hierophant.parse_iso(p["read_at"]) >= cfg.quiet_every - JITTER


def read_due(home, cfg, threads, progress, at):
    """Reads the due threads, least recently read first, until Slack's rate limit stops the run."""
    regs = [r for r in threads if live(r, progress, at) and due(cfg, progress.get(r["id"], {}), at)]
    regs.sort(key=lambda r: progress.get(r["id"], {}).get("read_at", ""))
    first = True
    for reg in regs:
        p = progress.get(reg["id"], {})
        try:
            hierophant.learn_owner(home, cfg, reg)
            pages, added, done, error = hierophant.refresh(home, cfg, reg, MAX_PAGES)
        except hierophant.AdapterError as e:
            pages, added, done, error = 0, 0, False, e
        p.update(hierophant.read_fields(at, pages, added, done))
        p = {k: v for k, v in p.items() if v is not None}
        if error and hierophant.classify(error) == hierophant.RATE_LIMITED:
            if first and not pages:  # this thread's own read was refused, not one after another's
                p["rate_limited"] = p.get("rate_limited", 0) + 1
                if p["rate_limited"] >= 2:
                    wait = min(cfg.quiet_every * 2 ** (p["rate_limited"] - 2), MAX_BACKOFF)
                    p["backoff_until"] = hierophant.iso(at + wait)
            p["error"] = f"{hierophant.iso(at)} {error}"
            progress[reg["id"]] = p
            print(f"{reg['url']}: rate limited; the next run goes on", file=sys.stderr)
            return
        if error:
            p["error"] = f"{hierophant.iso(at)} {error}"
            p["failures"] = p.get("failures", 0) + 1
            if hierophant.classify(error) == hierophant.PERMANENT or p["failures"] >= hierophant.MAX_FAILURES:
                p["stopped"] = {"at": hierophant.iso(at), "reason": str(error)}
                print(f"{reg['url']}: stopped: {error}", file=sys.stderr)
            else:
                print(f"{reg['url']}: read failed: {error}", file=sys.stderr)
        progress[reg["id"]] = p
        first = False


def live(reg, progress, at):
    return hierophant.is_active(reg, at) and not progress.get(reg["id"], {}).get("stopped")


def drop_unregistered_mirrors(home, threads):
    folder = hierophant.state_path(home, "mirror")
    for name in os.listdir(folder) if os.path.isdir(folder) else ():
        if not hierophant.find(threads, name[:-len(".json")]):
            hierophant.remove(os.path.join(folder, name))


def run(home):
    pending_path = hierophant.state_path(home, "pending.json")
    if os.path.exists(pending_path) and time.time() - os.path.getmtime(pending_path) < BUSY_SECONDS:
        print("busy: a run is answering pending.json")
        return 1
    cfg = hierophant.load_config(home)
    at = hierophant.now()
    threads = hierophant.load_threads(home)
    progress_path = hierophant.state_path(home, "progress.json")
    progress = {k: v for k, v in hierophant.load_progress(home).items() if hierophant.find(threads, k)}
    read_due(home, cfg, threads, progress, at)
    expired = [r for r in threads if not hierophant.is_active(r, at) and not progress.get(r["id"], {}).get("stopped")
               and progress.get(r["id"], {}).get("expiry_reported") != r["expires_at"]]
    stopped = [{"id": r["id"], "registration": r, **progress[r["id"]]["stopped"]} for r in threads
               if progress.get(r["id"], {}).get("stopped")
               and progress[r["id"]].get("stop_reported") != progress[r["id"]]["stopped"]["at"]]
    woke = []
    for reg in threads:
        p = progress.get(reg["id"], {})
        owner = hierophant.known_owner(home, cfg, reg)
        if not live(reg, progress, at) or not p.get("complete") or not owner or after(p, "consult_until", at):
            continue
        messages = hierophant.mirrored(home, reg["id"])
        claim_own_reply(p, messages)
        new = new_messages(cfg, reg, owner, messages, p)
        if new:
            woke.append({"id": reg["id"], "registration": reg, "new": new,
                         "reply_to_owner": hierophant.reply_to_owner(cfg, reg)})
            p["woke_ts"] = new[-1]["ts"]
    hierophant.write_json(progress_path, progress)
    drop_unregistered_mirrors(home, threads)
    if not woke and not expired and not stopped:
        print("nothing new")
        return 1
    hierophant.write_json(pending_path, {"created_at": hierophant.iso(at), "threads": woke, "expired": expired,
                                         "stopped": stopped})
    print(f"pending: {len(woke)} thread(s) to answer, {len(expired)} expiry(ies) and {len(stopped)} stop(s) to "
          "report")
    return 0


def main(argv):
    home, rest = hierophant.home_arg(argv)
    if rest:
        return hierophant.usage_exit(__doc__.split("\n\n", 1)[1])
    held = hierophant.lock(home, wait=False)
    if held is None:
        print("busy: another precheck is reading")
        return 1
    try:
        return run(home)
    except Problem as e:
        print(f"problem: {e}", file=sys.stderr)
        return 1
    finally:
        held.close()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
