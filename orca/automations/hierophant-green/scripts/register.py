#!/usr/bin/env python3
"""The registrations behind /emerald-splash. The only writer of state/hierophant-green/threads.json.

    register.py [--home DIR] add <thread link> [--for 5h | --until ISO-8601] [--note TEXT] [--consult bot:<id>]
                                               [--reply-to-owner yes|no] [--adapter codex|orca|<path>]
                                               [--link-name NAME]
    register.py [--home DIR] stop <thread link>
    register.py [--home DIR] list

add registers a thread, or replaces its registration, until --for from now (default 5h, at most 14d) or
--until. The agent answers the messages posted after the thread was registered; replacing a registration that
is still active keeps that time, and registering again starts a stopped registration again. It refuses a new
thread when max_active registrations are active. --reply-to-owner overrides config reply_to_owner for this thread.
--adapter and --link-name override, for this thread, the Slack link config slack.workspaces names for its
workspace; add refuses a thread whose workspace neither names.
Registrations that expired more than a day ago are dropped when this writes. Exit 0 done; 1 refused; 2 usage.
"""
import datetime
import sys

import hierophant
from hierophant import Problem

USAGE = __doc__.split("\n\n", 1)[1]
KEEP_EXPIRED = datetime.timedelta(days=1)  # the precheck reports an expiry within minutes


def options(args, names):
    opts, rest, it = {}, [], iter(args)
    for a in it:
        if a in names:
            value = next(it, None)
            if value is None:
                raise Problem(f"{a} needs a value")
            opts[a] = value
        elif a.startswith("--"):
            raise Problem(f"unknown option {a}")
        else:
            rest.append(a)
    return opts, rest


def deadline(opts, at):
    if "--for" in opts and "--until" in opts:
        raise Problem("give --for or --until, not both")
    if "--until" in opts:
        try:
            until = hierophant.parse_iso(opts["--until"])
        except ValueError:
            raise Problem(f"--until {opts['--until']}: an ISO 8601 time with its zone, such as "
                          "2026-12-16T18:00+09:00") from None
    else:
        until = at + (hierophant.parse_duration(opts["--for"]) if "--for" in opts else hierophant.DEFAULT_FOR)
    if until <= at:
        raise Problem("the deadline has already passed")
    if until - at > hierophant.MAX_FOR:
        raise Problem(f"the deadline is more than {hierophant.MAX_FOR.days} days away")
    return until


def kept(threads, at):
    return [r for r in threads if hierophant.parse_iso(r["expires_at"]) + KEEP_EXPIRED > at]


def add(home, args, at):
    cfg = hierophant.load_config(home)
    opts, rest = options(args, ("--for", "--until", "--note", "--consult", "--reply-to-owner", "--adapter",
                                "--link-name"))
    if len(rest) != 1:
        raise Problem("add takes one thread link")
    workspace, channel, thread_ts = hierophant.parse_thread_link(rest[0])
    reg_id = hierophant.thread_id(channel, thread_ts)
    consult = opts.get("--consult", "")
    if consult and not consult.startswith("bot:"):
        raise Problem("--consult: a bot id as Orca prints it, bot:<id>")
    threads = kept(hierophant.load_threads(home), at)
    old = hierophant.find(threads, reg_id)
    reg = {"id": reg_id, "workspace": workspace, "channel": channel, "thread_ts": thread_ts,
           "url": f"https://{workspace}.slack.com/archives/{channel}/p{thread_ts.replace('.', '')}",
           "expires_at": hierophant.iso(deadline(opts, at)), "note": opts.get("--note", ""), "consult": consult,
           "reply_to_owner": (hierophant.parse_yes_no(opts["--reply-to-owner"], "--reply-to-owner")
                              if "--reply-to-owner" in opts else None),
           "slack": {k[2:].replace("-", "_"): opts[k] for k in ("--adapter", "--link-name") if k in opts},
           "created_at": old["created_at"] if old and hierophant.is_active(old, at) else hierophant.iso(at)}
    chosen = hierophant.slack_link(cfg, reg)
    progress = hierophant.load_progress(home)
    threads = [r for r in threads if r["id"] != reg_id]
    active = [r for r in threads if hierophant.is_active(r, at) and not progress.get(r["id"], {}).get("stopped")]
    if len(active) >= cfg.max_active:
        raise Problem(f"{len(active)} threads are registered, the most max_active allows; stop one first")
    held = hierophant.lock(home, wait=True)
    try:
        hierophant.write_json(hierophant.state_path(home, "threads.json"), {"threads": threads + [reg]})
        if reg_id in progress:
            hierophant.update_progress(home, reg_id, stopped=None, stop_reported=None, failures=None, error=None)
    finally:
        held.close()
    print(f"registered {reg['url']} until {reg['expires_at']} ({hierophant.remaining(reg['expires_at'], at)} left)"
          f" through {describe(chosen)}")
    return 0


def stop(home, args, at):
    if len(args) != 1:
        raise Problem("stop takes one thread link")
    _, channel, thread_ts = hierophant.parse_thread_link(args[0])
    reg_id = hierophant.thread_id(channel, thread_ts)
    threads = hierophant.load_threads(home)
    if hierophant.find(threads, reg_id) is None:
        print(f"not registered: {args[0]}")
        return 0
    hierophant.write_json(hierophant.state_path(home, "threads.json"),
                       {"threads": [r for r in kept(threads, at) if r["id"] != reg_id]})
    print(f"stopped {args[0]}")
    return 0


def describe(chosen):
    return chosen.adapter + (f" ({chosen.link_name})" if chosen.link_name else "")


def show(home, at):
    cfg = hierophant.load_config(home)
    threads = hierophant.load_threads(home)
    progress = hierophant.load_progress(home)
    if not threads:
        print("no thread is registered")
    for r in threads:
        left = hierophant.remaining(r["expires_at"], at)
        owner = "yes" if hierophant.reply_to_owner(cfg, r) else "no"
        stopped = progress.get(r["id"], {}).get("stopped")
        try:
            through = describe(hierophant.slack_link(cfg, r))
        except Problem:
            through = "none"
        status = f"STOPPED at {stopped['at']}: {stopped['reason']}" if stopped else \
            left if left == "expired" else left + " left"
        print(f"{r['url']}  {status} (until {r['expires_at']})  slack: {through}"
              + f"  replies to the owner: {owner}{'' if r.get('reply_to_owner') is not None else ' (config)'}"
              + (f"  consult: {r['consult']}" if r.get("consult") else "")
              + (f"  note: {r['note']}" if r.get("note") else ""))
    return 0


def main(argv):
    home, rest = hierophant.home_arg(argv)
    at = hierophant.now()
    try:
        if rest[:1] == ["add"]:
            return add(home, rest[1:], at)
        if rest[:1] == ["stop"]:
            return stop(home, rest[1:], at)
        if rest == ["list"]:
            return show(home, at)
    except Problem as e:
        print(f"refused: {e}", file=sys.stderr)
        return 1
    return hierophant.usage_exit(USAGE)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
