"""The Orca item that holds the work of a finding the owner sent to another PR.

It is read when a command records the decision, never when a report is made. Call it outside state.lock.
Python standard library only.
"""
from __future__ import annotations

import json
import shutil
import subprocess

from crazy_diamond import TriageError
from record_fields import as_count, as_line, as_object

TIMEOUT_SECONDS = 30


def parse_saved(raw):
    as_object(raw, "item", ("number", "title"))
    return {"number": as_count(raw["number"], "item.number"), "title": as_line(raw["title"], "item.title")}


def _show(number, after=None):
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


def read_open_item(number, repo, pr_number, fingerprints):
    """{"number", "title"} of the item when it can hold the work of these findings of the PR, or raises TriageError."""
    result = _show(number)
    item = result["item"]
    if item["closedAt"] is not None:
        raise TriageError(f"item {number} is closed; the work needs an open item")
    pr_ref = f"{repo}#{pr_number}"
    if any(isinstance(link, dict) and link.get("kind") == "pr" and str(link.get("ref")).lower() == pr_ref.lower()
           for link in item["links"]):
        raise TriageError(f"item {number} links {pr_ref}, so it is the PR's own item and closes with the PR; the work "
                          "needs an item of its own")
    said = json.dumps(result)
    while result.get("nextCursor"):
        result = _show(number, result["nextCursor"])
        said += json.dumps(result)
    said = said.lower()
    missing = [fp for fp in fingerprints if fp.strip().lower() not in said]
    if missing:
        raise TriageError(f"item {number} does not name {', '.join(missing)}; add the finding and its fingerprint with "
                          "orca bot item comment")
    return {"number": number, "title": " ".join(item["title"].split())}
