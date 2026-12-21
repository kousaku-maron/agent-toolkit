"""Shared helper for publishing Markdown reports to GitHub Pull Request Artifacts.

Uses the GitHub CLI (`gh api --method PUT /repos/{owner}/{repo}/pulls/{pull_number}/artifacts/{identifier} --input -`).
Python standard library only.
"""
from __future__ import annotations

import json
import math
import os
import re
import shutil
import subprocess

REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
IDENTIFIER_RE = re.compile(r"^[A-Za-z0-9._-]+$")
DIGITS_RE = re.compile(r"^[0-9]+$")
SHA_RE = re.compile(r"^[0-9a-fA-F]{7,64}$")
BACKTICK_RUN_RE = re.compile(r"`+")
PIPE_RUN_RE = re.compile(r"(\\*)\|")


class PrArtifactError(Exception):
    """Raised when validating or publishing a GitHub Pull Request Artifact fails."""


def _validate_repo(repo):
    if not isinstance(repo, str) or not REPO_RE.fullmatch(repo):
        raise PrArtifactError(f"repo must be OWNER/REPO, got {repo!r}")
    owner, name = repo.split("/", 1)
    if owner in (".", "..") or name in (".", ".."):
        raise PrArtifactError(f"repo segments must not be '.' or '..', got {repo!r}")
    return repo


def _validate_pr_number(pr_number):
    if isinstance(pr_number, bool) or not isinstance(pr_number, int) or pr_number < 1:
        raise PrArtifactError(f"pr_number must be a positive integer, got {pr_number!r}")
    return pr_number


def _validate_identifier(identifier):
    if (
        not isinstance(identifier, str)
        or not IDENTIFIER_RE.fullmatch(identifier)
        or identifier in (".", "..")
        or DIGITS_RE.fullmatch(identifier)
    ):
        raise PrArtifactError(
            f"identifier must match ^[A-Za-z0-9._-]+$, not be '.'/'..', and not be digits only, got {identifier!r}"
        )
    return identifier


def _validate_body(body):
    if not isinstance(body, str) or not body.strip():
        raise PrArtifactError("body must be a non-empty string")
    return body


def _normalize_commit_oid(commit_oid):
    if commit_oid is None:
        return None
    if not isinstance(commit_oid, str) or not SHA_RE.fullmatch(commit_oid):
        raise PrArtifactError(f"commit_oid must be 7-64 hex characters, got {commit_oid!r}")
    return commit_oid.lower()


def _validate_artifact_type(artifact_type):
    if not isinstance(artifact_type, str) or not artifact_type.strip():
        raise PrArtifactError(f"artifact_type must be a non-empty string, got {artifact_type!r}")
    return artifact_type


def escape_md_cell(value):
    """Escapes newlines and pipe characters so a value cannot break a Markdown table cell."""
    if value is None:
        return ""
    text = str(value).replace("\r\n", "\n").replace("\r", "\n").replace("\n", "<br>")
    return PIPE_RUN_RE.sub(lambda m: m.group(1) * 2 + r"\|", text)


def markdown_code_fence(text, language=""):
    """Wraps text in a backtick fence longer than any backtick run inside text."""
    longest = max((len(m.group(0)) for m in BACKTICK_RUN_RE.finditer(text)), default=0)
    fence = "`" * max(3, longest + 1)
    return f"{fence}{language}\n{text}\n{fence}"


def publish_pr_artifact(
    repo,
    pr_number,
    identifier,
    body,
    *,
    commit_oid=None,
    artifact_type="generic",
    gh_bin="gh",
    timeout=30,
):
    """Publishes or updates a Markdown artifact on a GitHub pull request via `gh api`."""
    repo = _validate_repo(repo)
    pr_number = _validate_pr_number(pr_number)
    identifier = _validate_identifier(identifier)
    body = _validate_body(body)
    normalized_oid = _normalize_commit_oid(commit_oid)
    artifact_type = _validate_artifact_type(artifact_type)
    if not isinstance(gh_bin, str) or not gh_bin.strip() or "\x00" in gh_bin:
        raise PrArtifactError(f"gh_bin must be a non-empty string without NUL bytes, got {gh_bin!r}")
    if (
        isinstance(timeout, bool)
        or not isinstance(timeout, (int, float))
        or not math.isfinite(timeout)
        or timeout <= 0
    ):
        raise PrArtifactError(f"timeout must be a positive finite number, got {timeout!r}")

    payload = {
        "type": artifact_type,
        "body": body,
    }
    if normalized_oid is not None:
        payload["commit_oid"] = normalized_oid

    executable = gh_bin if os.sep in gh_bin else (shutil.which(gh_bin) or gh_bin)
    endpoint = f"/repos/{repo}/pulls/{pr_number}/artifacts/{identifier}"
    cmd = [executable, "api", "--method", "PUT", endpoint, "--input", "-"]

    try:
        proc = subprocess.run(
            cmd,
            input=json.dumps(payload, ensure_ascii=False),
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        raise PrArtifactError(f"gh api timed out after {timeout}s for {endpoint}") from None
    except FileNotFoundError:
        raise PrArtifactError(f"gh binary not found: {gh_bin!r}") from None
    except OSError as e:
        raise PrArtifactError(f"failed to run gh api for {endpoint}: {e}") from None

    if proc.returncode != 0:
        lines = ((proc.stderr or "").strip() or (proc.stdout or "").strip()).splitlines()
        detail = lines[-1] if lines else "no error output"
        raise PrArtifactError(f"gh api exited {proc.returncode} for {endpoint}: {detail}")

    out = proc.stdout.strip()
    if not out:
        return {}
    try:
        return json.loads(out)
    except ValueError:
        return {"stdout": out}
