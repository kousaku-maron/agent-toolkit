"""Carries a verification over to a new head whose own diff is the verified one, without a worker.

Taking in the base branch gives a PR a new head, and nothing new to verify. That is certain only when the PR's own diff
at both heads is the same byte for byte. Everything else, also every doubt, goes to a worker. The artifact is the one a
worker writes for a clean base merge: no skills, and every earlier finding as not checked in this run. Python standard
library only.
"""
from __future__ import annotations

import time

import moody_blues
from verification_artifacts import earlier_findings, list_pr_artifacts, standing_findings

PUBLISH_SECONDS = 10


class Differs(Exception):
    """Why a worker has to look."""


class MaybeDecided(Exception):
    """The PR can be carried over if somebody decided on these findings, which nobody can say now."""
    def __init__(self, findings):
        super().__init__(", ".join(findings))
        self.findings = findings


def _undecided(cfg, pr, previous, decided):
    """The ids of the findings that may still be wrong at the previous head, and that nobody declined or asked the owner
    about. Who declined a suggestion did not decline it as a blocking finding."""
    artifacts = list_pr_artifacts(cfg.artifacts_dir, pr.repo, pr.number)
    standing = standing_findings(previous, [a for a in artifacts if a["target_sha"] != previous["target_sha"]])
    return [f"F{e.number}" for e in earlier_findings(artifacts) if e.fingerprint in standing
            and decided.get(e.fingerprint) not in ("blocking", e.finding.get("severity"))]


def _check(pr, previous, stop_at):
    def left():
        return max(1, stop_at - time.monotonic())

    def own_diff(base_sha, head_sha):
        """The diff from the merge base of the two commits to head_sha: what the PR itself changes."""
        return moody_blues.gh_api(f"repos/{pr.repo}/compare/{base_sha}...{head_sha}",
                                  accept="application/vnd.github.diff", timeout=left())

    if not previous.get("base_sha"):
        raise Differs("the previous artifact does not say which base it was verified on")
    compared = moody_blues.gh_api_json(f"repos/{pr.repo}/compare/{previous['target_sha']}...{pr.head_sha}?per_page=1",
                                       timeout=left())
    if not isinstance(compared, dict) or compared.get("status") != "ahead":
        raise Differs("the previous head is not an ancestor of the new one")
    diff = own_diff(pr.base_sha, pr.head_sha)
    files = sum(line.startswith(b"diff --git ") for line in diff.split(b"\n"))
    if files == 0 or files != pr.files_total:
        raise Differs(f"the diff has {files} files and the PR {pr.files_total}")
    if diff != own_diff(previous["base_sha"], previous["target_sha"]):
        raise Differs("the PR's own diff changed")


def carry_over(cfg, pr, decided, stop_at):
    """Saves and publishes the artifact for the PR's head, and returns None. Returns why not when a worker must look.
    decided is {fingerprint: severity} of the findings somebody declined or asked the owner about, or None when nobody can
    say now: then MaybeDecided is raised when only that is left to know. stop_at is the time.monotonic() at which GitHub no
    longer gets time to answer."""
    previous = moody_blues.resolve_previous_artifact(cfg.artifacts_dir, pr.repo, pr.number, pr.head_sha)
    if previous is None:
        return "no earlier artifact"
    undecided = _undecided(cfg, pr, previous, decided or {})
    # Also when the PR needs a worker for another reason: only this one makes the worker look at those findings again.
    nobody = undecided and f"nobody has decided on findings of earlier runs: {', '.join(undecided)}"
    if undecided and decided is not None:
        return nobody
    try:
        _check(pr, previous, stop_at)
        if undecided:
            raise MaybeDecided(undecided)
        moody_blues.save_artifact(cfg.artifacts_dir, {
            "schema_version": moody_blues.SCHEMA_VERSION, "repo": pr.repo, "pr_number": pr.number,
            "pr_title": " ".join(pr.title.split()), "target_sha": pr.head_sha, "review_mode": "incremental",
            "previous_sha": previous["target_sha"].lower(), "skills_run": [], "findings": [],
        }, base_sha=pr.base_sha, publish=cfg.publish_pr_artifact, publish_seconds=PUBLISH_SECONDS)
    except (Differs, moody_blues.ArtifactError) as e:
        return nobody or str(e)
    except moody_blues.GhError as e:
        return nobody or f"cannot compare: {e.message}"
    return None
