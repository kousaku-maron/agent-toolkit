"""The Orca item that holds the work of a finding that goes to another PR.

It is read when a command records the decision, never when a report is made. Call it outside state.lock.
Python standard library only.
"""
from __future__ import annotations

import json
import re

import orca_item
from crazy_diamond import TriageError
from record_fields import as_count, as_line, as_object


def parse_saved(raw):
    as_object(raw, "item", ("number", "title"))
    return {"number": as_count(raw["number"], "item.number"), "title": as_line(raw["title"], "item.title")}


def read_open_item(number, repo, pr_number, names):
    """{"number", "title"} of the item when it can hold the work of some findings of the PR, or raises TriageError. names
    are what it must name of them: their fingerprints, or the URL of the comment."""
    result = orca_item.show(number)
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
        result = orca_item.show(number, result["nextCursor"])
        said += json.dumps(result)
    said = said.lower()
    # A longer id that starts with the same characters names something else.
    missing = [name for name in names if not re.search(re.escape(name.strip().lower()) + "(?![0-9a-z])", said)]
    if missing:
        raise TriageError(f"item {number} does not name {', '.join(missing)}; add the finding and what is missing with "
                          "orca bot item comment")
    return {"number": number, "title": " ".join(item["title"].split())}
