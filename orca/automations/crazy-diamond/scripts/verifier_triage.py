"""The triage log of crazy-diamond, verifier-triage.jsonl: one line per decision about a verifier finding.

Python standard library only.
"""
from __future__ import annotations

import decline_grounds
import follow_up_item
from crazy_diamond import (
    BLOCKING,
    FINGERPRINT_RE,
    FOLLOW_UP,
    NEEDS_HUMAN,
    NOT_TRIAGED,
    PRECHECK,
    SUGGESTION,
    SUPPRESSING_DISPOSITIONS,
    TriageError,
    append_jsonl,
    check_log_head,
    check_log_source,
    read_jsonl,
    safe_path_part,
)

FIXED = "fixed"
DISPOSITIONS = (FIXED, NEEDS_HUMAN, "wontfix", "false_positive", FOLLOW_UP, NOT_TRIAGED)
ACTORS = ("worker", "owner", PRECHECK)
REQUIRED_KEYS = (
    "schema_version",
    "recorded_at",
    "repo",
    "pr_number",
    "target_sha",
    "artifact",
    "fingerprint",
    "disposition",
    "actor",
    "reason",
    "commit_sha",
)


def validate_entry(raw):
    """Validates and normalizes one verifier triage JSONL entry, or raises TriageError."""
    if not isinstance(raw, dict):
        raise TriageError("entry must be a JSON object")
    missing = [key for key in REQUIRED_KEYS if key not in raw]
    if missing:
        raise TriageError(f"missing required key(s): {', '.join(missing)}")
    check_log_head(raw)
    check_log_source(raw)

    raw_fp = raw["fingerprint"]
    if not isinstance(raw_fp, str):
        raise TriageError(f"fingerprint must be a hex string, got {raw_fp!r}")
    fingerprint = raw_fp.strip().lower()
    if not FINGERPRINT_RE.fullmatch(fingerprint):
        raise TriageError(f"fingerprint must be 16-64 lowercase hex characters, got {raw_fp!r}")

    disposition = raw["disposition"]
    if not isinstance(disposition, str) or disposition not in DISPOSITIONS:
        raise TriageError(
            f"disposition must be one of {', '.join(DISPOSITIONS)}, got {disposition!r}"
        )

    actor = raw["actor"]
    if not isinstance(actor, str) or actor not in ACTORS:
        raise TriageError(f"actor must be one of {', '.join(ACTORS)}, got {actor!r}")

    if (disposition == NOT_TRIAGED) != (actor == PRECHECK):
        raise TriageError(f"disposition {NOT_TRIAGED!r} and actor {PRECHECK!r} only go together, "
                          f"got {disposition!r} and {actor!r}")

    severity = raw.get("severity")
    if severity not in (BLOCKING, SUGGESTION, None):
        raise TriageError(f"severity must be {BLOCKING}, {SUGGESTION}, or null, got {severity!r}")

    if disposition == FOLLOW_UP and actor != "owner":
        raise TriageError(f"disposition {FOLLOW_UP!r} requires actor 'owner', got {actor!r}: only the owner can send a "
                          "finding to another PR, so ask with a question that has it as an option")
    item = raw.get("item")
    if (disposition == FOLLOW_UP) != (item is not None):
        raise TriageError(f"disposition {FOLLOW_UP!r} and an item only go together, got {disposition!r} and {item!r}")

    if disposition in SUPPRESSING_DISPOSITIONS and actor != "owner" and severity != SUGGESTION:
        raise TriageError(f"disposition {disposition!r} requires actor 'owner' unless the verifier artifact of "
                          f"target_sha has the finding as a suggestion, got {actor!r}")

    reason = raw["reason"]
    if not isinstance(reason, str) or not reason.strip():
        raise TriageError("reason must be a non-empty string")
    if any(ch in reason for ch in ("\n", "\r", "\x00")):
        raise TriageError("reason must be a single line without NUL bytes")

    detail = raw.get("detail")
    if detail is not None and (not isinstance(detail, str) or not detail.strip()):
        raise TriageError("detail must be a non-empty string when it is given")

    commit_sha = raw["commit_sha"]
    if disposition == "fixed":
        if not safe_path_part(commit_sha):
            raise TriageError(f"commit_sha is required and must be safe when disposition is 'fixed', got {commit_sha!r}")
    elif commit_sha is not None and not safe_path_part(commit_sha):
        raise TriageError(f"commit_sha must be null or a safe identifier, got {commit_sha!r}")

    grounds = decline_grounds.parse_saved(raw.get("grounds"), disposition, actor)

    return {
        **{key: raw[key] for key in ("schema_version", "recorded_at", "repo", "pr_number", "target_sha", "artifact")},
        "fingerprint": fingerprint,
        "severity": severity,
        "disposition": disposition,
        "actor": actor,
        "reason": reason.strip(),
        "commit_sha": commit_sha,
        **({"detail": detail.strip()} if detail is not None else {}),
        **({"grounds": grounds} if grounds else {}),
        **({"item": follow_up_item.parse_saved(item)} if item is not None else {}),
    }


def read_log(path):
    return read_jsonl(path, "verifier triage entry", validate_entry)


def append_entry(path, entry):
    """Validates and appends one triage entry."""
    validated = validate_entry(entry)
    append_jsonl(path, [validated])
    return validated
