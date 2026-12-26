"""Reads an Orca item with `orca bot item show`. Call it outside state.lock. Python standard library only."""
from __future__ import annotations

import json
import shutil
import subprocess

from crazy_diamond import TriageError

TIMEOUT_SECONDS = 30


def show(number, after=None):
    """What `orca bot item show` prints as its result: {"item", "events"}, and "nextCursor" when newer events are left."""
    def unchecked(why):
        return TriageError(f"item {number} could not be checked in Orca: {why}")

    orca = shutil.which("orca")
    if orca is None:
        raise unchecked("the orca command is not on PATH")
    try:
        r = subprocess.run([orca, "bot", "item", "show", str(number), "--json", *(("--after", after) if after else ())], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=TIMEOUT_SECONDS)
    except subprocess.TimeoutExpired:
        raise unchecked(f"no answer in {TIMEOUT_SECONDS} seconds") from None
    except OSError as e:
        raise unchecked(e) from None
    try:
        answer = json.loads(r.stdout)
    except ValueError:
        answer = None
    if not isinstance(answer, dict):
        raise unchecked(f"exit {r.returncode} and no JSON. {r.stderr.strip()[-300:]}".strip())
    if answer.get("ok") is not True:
        error = answer.get("error") if isinstance(answer.get("error"), dict) else {}
        if error.get("code") == "not_found":
            raise TriageError(f"item {number} does not exist in Orca; add one with orca bot item add")
        raise unchecked(error.get("message") or f"exit {r.returncode}")
    result = answer.get("result")
    item = result.get("item") if isinstance(result, dict) else None
    if (not isinstance(item, dict) or item.get("number") != number
            or not isinstance(item.get("title"), str) or not item["title"].strip()
            or "closedAt" not in item or not isinstance(item.get("links"), list)):
        raise unchecked("its JSON has another shape than this command knows")
    return result


def events(number):
    """Every event of the item, oldest first."""
    result = show(number)
    found = list(result.get("events") or [])
    while result.get("nextCursor"):
        result = show(number, result["nextCursor"])
        found += result.get("events") or []
    return found
