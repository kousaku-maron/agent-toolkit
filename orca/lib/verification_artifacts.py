"""The verifier artifacts of one PR as every bot reads them: which files count, and what number a finding has.

moody-blues writes the artifacts and crazy-diamond triages their findings. Both reports call a finding by the same
number, so both take the artifacts, the fingerprints, and the numbers from here. An artifact may be older than any
field, so readers touch only the fields they use. Python standard library only.
"""
from __future__ import annotations

import dataclasses
import datetime
import hashlib
import json
import os
import posixpath
import re
import sys

SCHEMA_VERSION = 1
SHA_RE = re.compile(r"^[0-9a-fA-F]{7,64}$")
CHECKED_BY = ("verifier", "pr_test", "code_read")
PAST_STATUSES = ("resolved", "remains", "not_checked")
# What an artifact writes about a finding for the owner, besides its summary.
FINDING_TEXTS = ("title", "situation", "impact", "cause", "proposed_fix")


def parse_iso_timestamp(value):
    """The time in UTC, or None when value is not an ISO 8601 time. A time without an offset is UTC."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.datetime.fromisoformat(text)
    except ValueError:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=datetime.timezone.utc)
    return dt.astimezone(datetime.timezone.utc)


# ---------------------------------------------------------------- the artifacts of a PR

def list_artifact_files(artifacts_dir):
    if not os.path.isdir(artifacts_dir):
        return []
    base_real = os.path.realpath(artifacts_dir)
    names = []
    for entry in sorted(os.listdir(artifacts_dir)):
        if not entry.endswith(".json") or entry.startswith(".tmp-"):
            continue
        full = os.path.join(artifacts_dir, entry)
        if os.path.islink(full) or not os.path.isfile(full):
            continue
        target_real = os.path.realpath(full)
        if os.path.commonpath([base_real, target_real]) != base_real or os.path.dirname(target_real) != base_real:
            continue
        names.append(entry)
    return names


def list_pr_artifacts(artifacts_dir, repo, pr_number):
    """Returns the valid artifacts of schema_version 1 for (repo, pr_number), newest UTC first."""
    entries = []
    for name in list_artifact_files(artifacts_dir):
        path = os.path.join(artifacts_dir, name)
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError, UnicodeDecodeError) as e:
            print(f"warning: ignoring artifact {name}: {e}", file=sys.stderr)
            continue
        if not isinstance(data, dict):
            print(f"warning: ignoring artifact {name}: root must be a JSON object", file=sys.stderr)
            continue
        schema_version = data.get("schema_version")
        if isinstance(schema_version, bool) or not isinstance(schema_version, int) or schema_version != SCHEMA_VERSION:
            print(f"warning: ignoring artifact {name}: unsupported schema_version {schema_version!r}", file=sys.stderr)
            continue
        art_pr = data.get("pr_number")
        if data.get("repo") != repo or isinstance(art_pr, bool) or not isinstance(art_pr, int) or art_pr != pr_number:
            continue
        raw_sha = data.get("target_sha")
        if not isinstance(raw_sha, str) or not SHA_RE.fullmatch(raw_sha):
            print(f"warning: ignoring artifact {name}: invalid target_sha {raw_sha!r}", file=sys.stderr)
            continue
        created_at = parse_iso_timestamp(data.get("created_at"))
        if created_at is None:
            print(f"warning: ignoring artifact {name}: invalid created_at {data.get('created_at')!r}", file=sys.stderr)
            continue
        entries.append(((created_at, name), data))
    entries.sort(key=lambda entry: entry[0], reverse=True)
    return [data for _, data in entries]


# ---------------------------------------------------------------- findings

def artifact_findings(artifact):
    findings = artifact.get("findings")
    return [f for f in findings if isinstance(f, dict)] if isinstance(findings, list) else []


def past_findings(artifact):
    """What the artifact says about findings of earlier artifacts that it does not raise again."""
    entries = artifact.get("past_findings")
    return [e for e in entries if isinstance(e, dict)] if isinstance(entries, list) else []


def _first_non_empty(mapping, keys):
    for key in keys:
        value = mapping.get(key)
        if isinstance(value, str) and value.strip():
            return value
    return ""


def _normalize_text(text):
    return re.sub(r"\s+", " ", text.strip().lower())


def _normalize_file(text):
    if not text:
        return ""
    value = text.strip().replace("\\", "/")
    value = re.sub(r"/+", "/", value)
    while value.startswith("./"):
        value = value[2:]
    if not value:
        return ""
    norm = posixpath.normpath(value)
    return "" if norm == "." else norm


def finding_fingerprint(finding):
    """Returns a stable 24-hex SHA-256 fingerprint for a verifier finding."""
    canonical = json.dumps(
        {
            "file": _normalize_file(_first_non_empty(finding, ("file", "path"))),
            "skill": _normalize_text(_first_non_empty(finding, ("skill", "source", "rule"))),
            "summary": _normalize_text(_first_non_empty(finding, ("summary", "title"))),
        },
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:24]


def finding_label(finding):
    """The file, line, and summary the reports show for a finding."""
    line = finding.get("line")
    return {
        "file": _first_non_empty(finding, ("file", "path")).strip(),
        "line": line if isinstance(line, int) and not isinstance(line, bool) and line >= 1 else None,
        "summary": _first_non_empty(finding, ("summary", "title")).strip(),
    }


def finding_numbers(artifacts):
    """Returns {fingerprint: number} for the findings of artifacts, which are all of one PR, in any order.

    From the oldest artifact on, each fingerprint not seen before takes the next number from 1, so a later artifact
    never changes a number. The ids inside the artifacts play no part: older runs each started again at F1.
    """
    return {e.fingerprint: e.number for e in earlier_findings(artifacts)}


@dataclasses.dataclass(frozen=True)
class EarlierFinding:
    """A finding some artifact of a PR raised."""
    number: int
    fingerprint: str
    finding: dict   # as the newest artifact that raised it has it
    first: dict     # as the oldest artifact that raised it has it
    found_in: dict  # that oldest artifact


def _oldest_first(artifacts):
    return sorted(artifacts, key=lambda a: (parse_iso_timestamp(a["created_at"]), a["target_sha"].lower()))


def earlier_findings(artifacts):
    """Every finding the artifacts of one PR raised, once each, by number."""
    found = {}
    for artifact in _oldest_first(artifacts):
        for finding in artifact_findings(artifact):
            fingerprint = finding_fingerprint(finding)
            known = found.get(fingerprint)
            found[fingerprint] = (dataclasses.replace(known, finding=finding) if known else
                                  EarlierFinding(len(found) + 1, fingerprint, finding, finding, artifact))
    return list(found.values())


def said_about(artifacts):
    """{fingerprint: [(artifact, entry)]}, newest first: each time an artifact raised the finding or had it in
    past_findings."""
    said = {}
    for artifact in reversed(_oldest_first(artifacts)):
        for finding in artifact_findings(artifact):
            said.setdefault(finding_fingerprint(finding), []).append((artifact, finding))
        for entry in past_findings(artifact):
            if isinstance(entry.get("fingerprint"), str):
                said.setdefault(entry["fingerprint"], []).append((artifact, entry))
    return said


def last_status(said):
    """(artifact, entry) of the newest time a run checked the finding after it was last raised, or None. said is what
    said_about has for the finding, here and below."""
    for artifact, entry in said:
        if "status" not in entry:
            return None
        if entry["status"] in ("resolved", "remains") and entry.get("checked_by") in CHECKED_BY:
            return artifact, entry
    return None


def finding_texts(said):
    """{each of FINDING_TEXTS: the oldest one saved, or None}. A finding keeps the words it was raised with, and a text
    its first artifact lacks can be written once: whatever a later artifact says about it is never the oldest."""
    return {key: next((e[key].strip() for _, e in reversed(said) if isinstance(e.get(key), str) and e[key].strip()), None)
            for key in FINDING_TEXTS}


def finding_decisions(said):
    """The spec decisions the finding comes from, out of the oldest artifact that names any or says there are none, or
    None when no artifact does. A later run may give an id to another decision, or change the decision."""
    for artifact, entry in reversed(said):
        if isinstance(entry.get("decision_ids"), list):
            by_id = {d["id"]: d for d in (artifact.get("spec") or {}).get("decisions") or []}
            return [by_id[i] for i in entry["decision_ids"] if isinstance(i, str) and i in by_id]
    return None


def standing_findings(artifact, earlier):
    """The fingerprints of what may still be wrong at the commit of artifact: its findings, and each past one no run
    has seen solved since it was last raised. earlier are the older artifacts of the PR."""
    said = said_about(earlier)

    def solved(entry):
        last = last_status(said.get(entry["fingerprint"], []))
        return entry.get("status") == "resolved" or (
            entry.get("status") == "not_checked" and last is not None and last[1]["status"] == "resolved")

    return [*map(finding_fingerprint, artifact_findings(artifact)),
            *(e["fingerprint"] for e in past_findings(artifact)
              if isinstance(e.get("fingerprint"), str) and not solved(e))]
