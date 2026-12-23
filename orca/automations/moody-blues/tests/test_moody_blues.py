"""Behavior tests for moody-blues against tests/fake_gh.py, never the real GitHub.

Every test runs in an isolated TemporaryDirectory.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
AUTOMATION = os.path.dirname(HERE)
SCRIPTS = os.path.join(AUTOMATION, "scripts")
sys.path.insert(0, SCRIPTS)

import moody_blues  # noqa: E402

REPO = "example-org/example-app"
OTHER_REPO = "example-org/example-lib"
SHA1 = "1111111aaaaaaa"
SHA2 = "2222222bbbbbbb"
SHA3 = "3333333ccccccc"


def check_run(name, conclusion="SUCCESS", status="COMPLETED"):
    return {
        "__typename": "CheckRun",
        "name": name,
        "status": status,
        "conclusion": conclusion,
        "detailsUrl": f"https://example.com/runs/{name}",
    }


def status_ctx(context, state="SUCCESS"):
    return {
        "__typename": "StatusContext",
        "context": context,
        "state": state,
        "targetUrl": f"https://example.com/status/{context}",
    }


def pr_node(
    number,
    repo=REPO,
    sha=SHA1,
    draft=False,
    head=None,
    labels=(),
    contexts=None,
    rollup_state=None,
    has_commits=True,
    has_rollup=True,
    files=(),
    files_total=None,
):
    if contexts is None:
        contexts = [check_run("ci", "SUCCESS")]
    if rollup_state is None and has_rollup and contexts:
        rollup_state = "SUCCESS"
    if not has_commits:
        commits = {"nodes": []}
    elif not has_rollup:
        commits = {"nodes": [{"commit": {"oid": sha, "statusCheckRollup": None}}]}
    else:
        commits = {
            "nodes": [
                {
                    "commit": {
                        "oid": sha,
                        "statusCheckRollup": {
                            "state": rollup_state,
                            "contexts": {"totalCount": len(contexts), "nodes": list(contexts)},
                        },
                    }
                }
            ]
        }
    return {
        "number": number,
        "url": f"https://github.com/{repo}/pull/{number}",
        "title": f"PR {number}",
        "isDraft": draft,
        "headRefName": head or f"feature/{number}",
        "headRefOid": sha,
        "baseRefName": "main",
        "baseRef": {"target": {"oid": "base1111111"}},
        "repository": {"nameWithOwner": repo},
        "labels": {"nodes": [{"name": lab} for lab in labels]},
        "commits": commits,
        "files": {
            "totalCount": len(files) if files_total is None else files_total,
            "nodes": [{"path": p} for p in files],
        },
    }


def make_decision(**overrides):
    base = {
        "id": "D1",
        "topic": "Retry count",
        "summary": "Retry a failed call up to 3 times",
        "value": "3 times",
        "reason": "The upstream recovers within seconds",
        "source": {"kind": "owner", "ref": "Review comment"},
    }
    base.update(overrides)
    return base


def make_spec(**overrides):
    base = {"purpose": "Imports no longer stop at an empty line.", "example": None, "note": None, "exceptions": [],
            "decisions": []}
    base.update(overrides)
    return base


def make_artifact(**overrides):
    base = {
        "schema_version": 1,
        "repo": REPO,
        "pr_number": 12,
        "pr_title": "Accept empty lines",
        "target_sha": SHA1,
        "skills_run": ["interrogate"],
        "verdict": "pass",
        "spec": make_spec(),
        "production_impact": "No customer uses the import yet.",
        "before_release": None,
        "checked": [{"by": "verifier", "text": "Imported a file with an empty line"}],
        "unchecked": [],
        "findings": [],
    }
    base.update(overrides)
    return base


def without(data, *keys):
    return {key: value for key, value in data.items() if key not in keys}


def with_ids(findings):
    """The findings with the ids each older run gave them, from F1 on."""
    return [{"id": f"F{n}", **f} for n, f in enumerate(findings, 1)]


def make_old_artifact(**overrides):
    """An artifact saved before the report fields existed."""
    old = without(make_artifact(**overrides), "pr_title", "spec", "production_impact", "before_release", "checked",
                  "unchecked")
    old["findings"] = with_ids(without(f, "situation", "impact", "cause", "proposed_fix", "decision_ids")
                               for f in old["findings"])
    return old


def make_flow_artifact(**overrides):
    """An artifact saved with the first report fields: the spec had a flow, and no text had a limit."""
    old = without(make_artifact(**overrides), "pr_title", "before_release")
    old["spec"] = {"purpose": "Imports no longer stop at an empty line. " * 9,
                   "flow": [{"when": "A file is uploaded", "what": "Each line becomes a record"}],
                   "decisions": [without(make_decision(), "summary")]}
    old["findings"] = with_ids(without(f, "cause", "proposed_fix") for f in old["findings"])
    return old


def make_finding(**overrides):
    base = {
        "skill": "interrogate",
        "severity": "blocking",
        "file": "src/app.py",
        "line": 42,
        "summary": "Unhandled empty input",
        "situation": "The imported file has an empty line",
        "impact": "The import stops halfway",
        "cause": "An empty line is read as a record",
        "proposed_fix": "Skip empty lines",
        "failure_path": "Passing '' raises ValueError in parse_item()",
        "decision_ids": [],
    }
    base.update(overrides)
    return base


def make_past(finding_id, **overrides):
    """An entry of past_findings with only what every run writes."""
    return {"id": finding_id, "status": "not_checked", "status_note": "This run changed no import", **overrides}


class ConfigTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="mb-cfg.")
        self.addCleanup(self.tmp.cleanup)

    def parse(self, data):
        return moody_blues.parse_config(data, self.tmp.name)

    def test_defaults(self):
        cfg = self.parse({"repositories": [REPO]})
        self.assertEqual(cfg.repositories, (REPO,))
        self.assertEqual(cfg.path_globs, ())
        self.assertEqual(cfg.exclude_labels, ())
        self.assertEqual(cfg.exclude_branches, ())
        self.assertFalse(cfg.exclude_drafts)
        self.assertEqual(cfg.checks, {"interrogate": True, "blast_radius": False, "thermos": False})
        self.assertEqual(cfg.enabled_skills(), ("interrogate",))
        self.assertTrue(cfg.require_ci_green)
        self.assertEqual(cfg.max_parallel_workers, 1)
        self.assertEqual(cfg.state_dir, os.path.join(self.tmp.name, "state/moody-blues"))
        self.assertEqual(cfg.artifacts_dir, os.path.join(self.tmp.name, "state/verifications"))
        self.assertFalse(cfg.publish_pr_artifact)
        self.assertEqual(cfg.worker_models, {})

    def test_repositories_required_and_validated(self):
        for bad in ({}, {"repositories": []}, {"repositories": ["invalid"]}, {"repositories": ["../app"]}, {"repositories": ["org/.."]}):
            with self.subTest(bad=bad):
                with self.assertRaises(moody_blues.ConfigError):
                    self.parse(bad)

    def test_unknown_top_level_key_rejected(self):
        with self.assertRaises(moody_blues.ConfigError) as ctx:
            self.parse({"repositories": [REPO], "bogus": "1"})
        self.assertIn("bogus: unknown key", str(ctx.exception))

    def test_checks_validation(self):
        # Partial checks fills omitted keys with False
        cfg = self.parse({"repositories": [REPO], "checks": {"thermos": "true"}})
        self.assertEqual(cfg.checks, {"interrogate": False, "blast_radius": False, "thermos": True})
        self.assertEqual(cfg.enabled_skills(), ("thermos",))

        # Invalid forms
        bad_cases = [
            None,
            {},
            "interrogate",
            {"interrogate": "false"},
            {"interrogate": False, "blast_radius": False, "thermos": False},
            {"interrogate": "true", "unknown": "true"},
            {"interrogate": "yes"},
            {"interrogate": 1},
        ]
        for bad in bad_cases:
            with self.subTest(checks=bad):
                with self.assertRaises(moody_blues.ConfigError):
                    self.parse({"repositories": [REPO], "checks": bad})

    def test_require_ci_green_and_max_parallel_workers(self):
        cfg = self.parse({"repositories": [REPO], "require_ci_green": "false", "max_parallel_workers": "3"})
        self.assertFalse(cfg.require_ci_green)
        self.assertEqual(cfg.max_parallel_workers, 3)

        cfg2 = self.parse({"repositories": [REPO], "require_ci_green": False, "max_parallel_workers": 2})
        self.assertFalse(cfg2.require_ci_green)
        self.assertEqual(cfg2.max_parallel_workers, 2)

        for bad in ("yes", "", None, 1):
            with self.subTest(require_ci_green=bad):
                with self.assertRaises(moody_blues.ConfigError):
                    self.parse({"repositories": [REPO], "require_ci_green": bad})

        for bad in (0, -1, True, "0", "abc", ""):
            with self.subTest(max_parallel_workers=bad):
                with self.assertRaises(moody_blues.ConfigError):
                    self.parse({"repositories": [REPO], "max_parallel_workers": bad})

    def test_publish_pr_artifact_validation(self):
        cfg_str = self.parse({"repositories": [REPO], "publish_pr_artifact": "true"})
        self.assertTrue(cfg_str.publish_pr_artifact)
        cfg_bool = self.parse({"repositories": [REPO], "publish_pr_artifact": True})
        self.assertTrue(cfg_bool.publish_pr_artifact)
        cfg_false = self.parse({"repositories": [REPO], "publish_pr_artifact": "false"})
        self.assertFalse(cfg_false.publish_pr_artifact)
        for bad in ("yes", "", None, 1, 0, []):
            with self.subTest(publish_pr_artifact=bad):
                with self.assertRaises(moody_blues.ConfigError):
                    self.parse({"repositories": [REPO], "publish_pr_artifact": bad})

    def test_path_globs_and_dirs(self):
        cfg = self.parse({"repositories": [REPO], "path_globs": None})
        self.assertEqual(cfg.path_globs, ())
        with self.assertRaises(moody_blues.ConfigError):
            self.parse({"repositories": [REPO], "path_globs": []})
        with self.assertRaises(moody_blues.ConfigError):
            self.parse({"repositories": [REPO], "path_globs": [""]})
        with self.assertRaises(moody_blues.ConfigError):
            self.parse({"repositories": [REPO], "state_dir": "   "})
        with self.assertRaises(moody_blues.ConfigError):
            self.parse({"repositories": [REPO], "artifacts_dir": ""})

    def test_exclude_validation(self):
        cfg = self.parse(
            {
                "repositories": [REPO],
                "exclude": {"labels": ["skip"], "branches": ["release/*"], "drafts": "true"},
            }
        )
        self.assertEqual(cfg.exclude_labels, ("skip",))
        self.assertEqual(cfg.exclude_branches, ("release/*",))
        self.assertTrue(cfg.exclude_drafts)
        with self.assertRaises(moody_blues.ConfigError):
            self.parse({"repositories": [REPO], "exclude": {"drafts": "maybe"}})

    def test_worker_models_default_only_and_fallbacks(self):
        cfg = self.parse(
            {
                "repositories": [REPO],
                "worker_models": {
                    "default": {
                        "claude": {"model": "claude-opus-5-6", "effort": "high"},
                        "antigravity": {
                            "model": "gemini-helium-high",
                            "fallbacks": ["claude-opus-5-5-high"],
                            "min_remaining_percent": "10",
                        },
                    }
                },
            }
        )
        self.assertEqual(cfg.worker_models["claude"].model, "claude-opus-5-6")
        self.assertEqual(cfg.worker_models["claude"].effort, "high")
        self.assertEqual(cfg.worker_models["antigravity"].fallbacks, ("claude-opus-5-5-high",))
        self.assertEqual(cfg.worker_models["antigravity"].min_remaining_percent, 10)

        with self.assertRaises(moody_blues.ConfigError) as ctx:
            self.parse(
                {
                    "repositories": [REPO],
                    "worker_models": {"by_event": {"interrogate": {"claude": {"model": "m"}}}},
                }
            )
        self.assertIn("worker_models.by_event", str(ctx.exception))


class GlobTests(unittest.TestCase):
    def test_migrations_glob(self):
        pat = "**/migrations/**"
        self.assertTrue(moody_blues.path_matches_glob("migrations/001.sql", pat))
        self.assertTrue(moody_blues.path_matches_glob("migrations/sub/001.sql", pat))
        self.assertTrue(moody_blues.path_matches_glob("apps/api/migrations/sub/001.sql", pat))
        self.assertFalse(moody_blues.path_matches_glob("apps/api/notmigrations/001.sql", pat))
        self.assertFalse(moody_blues.path_matches_glob("apps/api/migrations.sql", pat))
        self.assertFalse(moody_blues.path_matches_glob("apps/api/migrations_v2/001.sql", pat))

    def test_other_glob_features(self):
        self.assertTrue(moody_blues.path_matches_glob("apps/api/foo.ts", "apps/api/**"))
        self.assertTrue(moody_blues.path_matches_glob("apps/api/sub/foo.ts", "apps/api/**"))
        self.assertFalse(moody_blues.path_matches_glob("apps/api2/foo.ts", "apps/api/**"))
        self.assertTrue(moody_blues.path_matches_glob("a/b/c.py", "a/**/c.py"))
        self.assertTrue(moody_blues.path_matches_glob("a/c.py", "a/**/c.py"))
        self.assertTrue(moody_blues.path_matches_glob("src/a1.py", "src/a[0-9].py"))
        self.assertFalse(moody_blues.path_matches_glob("src/ab.py", "src/a[0-9].py"))
        self.assertTrue(moody_blues.path_matches_glob("src/ab.py", "src/a[!0-9].py"))
        self.assertTrue(moody_blues.path_matches_glob("src/ax.py", "src/a?.py"))
        self.assertFalse(moody_blues.path_matches_glob("src/a/x.py", "src/a?.py"))


class PrecheckAndStateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="mb-home.")
        self.addCleanup(self.tmp.cleanup)
        self.home = self.tmp.name
        self.skills_home = tempfile.TemporaryDirectory(prefix="mb-skills.")
        self.addCleanup(self.skills_home.cleanup)
        self.bots_root = tempfile.TemporaryDirectory(prefix="mb-bots.")
        self.addCleanup(self.bots_root.cleanup)
        self.bin = os.path.join(self.home, "bin")
        os.makedirs(self.bin)
        os.symlink(os.path.join(HERE, "fake_gh.py"), os.path.join(self.bin, "gh"))
        self.fixture = os.path.join(self.home, "fixture.json")
        self.log = os.path.join(self.home, "calls.jsonl")
        self.write_config(f"repositories:\n  - {REPO}\n")

    def install_skill(self, rel_path):
        full = os.path.join(self.skills_home.name, rel_path)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w", encoding="utf-8") as f:
            f.write("---\nname: test\ndescription: test\n---\n")
        return full

    def write_config(self, text):
        path = os.path.join(self.home, "config", "automations", "moody-blues.yaml")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)

    def write_fixture(self, fx):
        with open(self.fixture, "w", encoding="utf-8") as f:
            json.dump(fx, f)

    def seed_seen(self, prs=None, baseline_at="2026-01-01T00:00:00+00:00"):
        path = os.path.join(self.home, "state", "moody-blues", "seen.json")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"baseline_at": baseline_at, "prs": dict(prs or {})}, f)
        return path

    def read_seen(self):
        path = os.path.join(self.home, "state", "moody-blues", "seen.json")
        if not os.path.exists(path):
            return None
        with open(path, encoding="utf-8") as f:
            return json.load(f)

    def seen_path(self):
        return os.path.join(self.home, "state", "moody-blues", "seen.json")

    def read_calls(self):
        if not os.path.exists(self.log):
            return []
        with open(self.log, encoding="utf-8") as f:
            return [json.loads(line)["argv"] for line in f]

    def run_script(self, name, *args, stdin_text=None, extra_env=None):
        env = dict(
            os.environ,
            PATH=self.bin + os.pathsep + os.environ["PATH"],
            FAKE_GH_FIXTURE=self.fixture,
            FAKE_GH_LOG=self.log,
            ORCA_BOTS_ROOT=self.bots_root.name,
        )
        if extra_env:
            env.update(extra_env)
        if name.endswith(".sh"):
            cmd = [os.path.join(SCRIPTS, name), self.home, *args]
        else:
            cmd = [sys.executable, os.path.join(SCRIPTS, name), "--home", self.home, *args]
        return subprocess.run(cmd, input=stdin_text, capture_output=True, text=True, env=env, timeout=60)

    def test_filters_exclude_and_ci_green(self):
        self.seed_seen()
        prs = [
            pr_node(1, contexts=[check_run("ci", "SUCCESS"), check_run("lint", "NEUTRAL"), check_run("opt", "SKIPPED")]),
            pr_node(2, labels=["no-moody-blues"]),
            pr_node(3, head="release/1.0"),
            pr_node(4, draft=True),
            pr_node(5, contexts=[check_run("ci", "CANCELLED")]),
            pr_node(6, contexts=[check_run("ci", None, status="IN_PROGRESS")], rollup_state="PENDING"),
            pr_node(7, contexts=[], has_rollup=False),
            pr_node(8, has_commits=False),
            pr_node(9, contexts=[status_ctx("build", "SUCCESS")]),
            pr_node(10, contexts=[status_ctx("build", "EXPECTED")], rollup_state="EXPECTED"),
            pr_node(11, contexts=[status_ctx("build", "FAILURE")], rollup_state="FAILURE"),
        ]
        self.write_config(
            f"repositories:\n  - {REPO}\n"
            "exclude:\n"
            "  labels:\n    - no-moody-blues\n"
            "  branches:\n    - release/*\n"
            '  drafts: "true"\n'
            "require_ci_green: true\n"
        )
        self.write_fixture({"viewer": "alice", "repos": [REPO], "prs": prs})
        r = self.run_script("precheck.py")
        self.assertEqual(r.returncode, 0, r.stderr)
        payload = json.loads(r.stdout)
        self.assertEqual([p["number"] for p in payload["prs"]], [1, 9])
        self.assertEqual(payload["skills"], ["interrogate"])
        self.assertNotIn("worker_model", payload)
        self.assertNotIn("worker_start_args", payload)

        # With require_ci_green: false, pending/failed/none PRs are included too
        os.remove(os.path.join(self.home, "state", "moody-blues", "pending.json"))
        self.write_config(
            f"repositories:\n  - {REPO}\n"
            "exclude:\n"
            "  labels:\n    - no-moody-blues\n"
            "  branches:\n    - release/*\n"
            '  drafts: "true"\n'
            "require_ci_green: false\n"
        )
        r = self.run_script("precheck.py")
        self.assertEqual(r.returncode, 0, r.stderr)
        payload = json.loads(r.stdout)
        self.assertEqual([p["number"] for p in payload["prs"]], [1, 5, 6, 7, 8, 9, 10, 11])

    def test_path_globs_and_pagination(self):
        self.seed_seen()
        small_match = pr_node(1, files=["apps/api/migrations/001.sql"])
        small_miss = pr_node(2, files=["apps/api/notmigrations/001.sql"])
        big_files = [f"docs/page-{i}.md" for i in range(105)] + ["migrations/999.sql"]
        big_match = pr_node(3, files=big_files[:100], files_total=len(big_files))
        self.write_config(
            f"repositories:\n  - {REPO}\n"
            "path_globs:\n"
            '  - "**/migrations/**"\n'
        )
        self.write_fixture(
            {
                "viewer": "alice",
                "repos": [REPO],
                "prs": [small_match, small_miss, big_match],
                "pr_files": {f"{REPO}#3": big_files},
            }
        )
        r = self.run_script("precheck.py")
        self.assertEqual(r.returncode, 0, r.stderr)
        payload = json.loads(r.stdout)
        self.assertEqual([p["number"] for p in payload["prs"]], [1, 3])
        rest_calls = [c for c in self.read_calls() if c[:1] == ["api"] and c[1] != "graphql"]
        self.assertEqual(len(rest_calls), 1)
        self.assertIn("--paginate", rest_calls[0])
        self.assertIn("--slurp", rest_calls[0])
        self.assertEqual(rest_calls[0][-1], f"repos/{REPO}/pulls/3/files")

    def test_skips_existing_artifact_and_refires_on_new_sha(self):
        self.seed_seen()
        self.write_fixture({"viewer": "alice", "repos": [REPO], "prs": [pr_node(12, sha=SHA1)]})
        art = make_artifact(pr_number=12, target_sha=SHA1)
        wr = self.run_script("state.py", "write-artifact", stdin_text=json.dumps(art))
        self.assertEqual(wr.returncode, 0, wr.stderr)

        r = self.run_script("precheck.py")
        self.assertEqual(r.returncode, 1)
        self.assertIn("nothing to do", r.stdout)

        # New head_sha fires again
        self.write_fixture({"viewer": "alice", "repos": [REPO], "prs": [pr_node(12, sha=SHA2)]})
        r = self.run_script("precheck.py")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout)["prs"][0]["head_sha"], SHA2)

    def test_worker_model_resolution(self):
        self.seed_seen()
        self.write_config(
            f"repositories:\n  - {REPO}\n"
            "worker_models:\n"
            "  default:\n"
            "    claude:\n"
            "      model: claude-opus-5-6\n"
            "      effort: high\n"
        )
        with open(os.path.join(self.home, "bot.json"), "w", encoding="utf-8") as f:
            json.dump({"agent": "claude"}, f)
        self.install_skill(".claude/skills/interrogate/SKILL.md")
        self.write_fixture({"viewer": "alice", "repos": [REPO], "prs": [pr_node(1)]})
        r = self.run_script("precheck.py", "--skills-home", self.skills_home.name)
        self.assertEqual(r.returncode, 0, r.stderr)
        payload = json.loads(r.stdout)
        self.assertEqual(payload["worker_model"]["agent"], "claude")
        self.assertEqual(payload["worker_model"]["model"], "claude-opus-5-6")
        self.assertEqual(payload["worker_model"]["effort"], "high")
        self.assertEqual(payload["worker_model"]["source"], "override")
        self.assertEqual(
            payload["worker_start_args"],
            ["--agent", "claude", "--model", "claude-opus-5-6", "--effort", "high"],
        )

    def test_reads_the_antigravity_quota_once_and_only_when_a_pr_waits(self):
        self.seed_seen()
        self.write_config(
            f"repositories:\n  - {REPO}\n"
            "worker_models:\n"
            "  default:\n"
            "    antigravity:\n"
            "      model: gemini-helium-high\n"
            "      fallbacks: [claude-opus-5-5-high]\n"
        )
        with open(os.path.join(self.home, "bot.json"), "w", encoding="utf-8") as f:
            json.dump({"agent": "antigravity"}, f)
        for skill in ("interrogate", "blast-radius", "thermos"):
            self.install_skill(f".gemini/skills/{skill}/SKILL.md")
        env = {"MOODY_BLUES_SKILLS_HOME": self.skills_home.name}
        agy, agy_log = os.path.join(self.bin, "agy"), os.path.join(self.home, "agy-calls")
        groups = [{"name": "Gemini Models", "buckets": [{"remaining_fraction": 0.02}]},
                  {"name": "Claude and GPT models", "buckets": [{"remaining_fraction": 0.8}]}]
        answer = json.dumps({"status": "SUCCESS", "command": {"name": "usage", "data": {"groups": groups}}})
        with open(agy, "w", encoding="utf-8") as f:
            f.write(f"#!/bin/sh\necho called >>'{agy_log}'\ncat <<'EOF'\n{answer}\nEOF\n")
        os.chmod(agy, 0o755)

        self.write_fixture({"viewer": "alice", "repos": [REPO], "prs": []})
        r = self.run_script("precheck.py", extra_env=env)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertFalse(os.path.exists(agy_log), "an idle precheck runs every minute and starts no worker")

        self.write_fixture({"viewer": "alice", "repos": [REPO], "prs": [pr_node(1), pr_node(2)]})
        r = self.run_script("precheck.py", extra_env=env)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(json.loads(r.stdout)["worker_model"]["model"], "claude-opus-5-5-high")
        with open(agy_log, encoding="utf-8") as f:
            self.assertEqual(f.read(), "called\n")

    def test_missing_skills_precheck_dedupe_and_recovery(self):
        self.write_config(
            f"repositories:\n  - {REPO}\n"
            "checks:\n"
            "  interrogate: true\n"
            "  blast_radius: true\n"
            "  thermos: false\n"
        )
        with open(os.path.join(self.home, "bot.json"), "w", encoding="utf-8") as f:
            json.dump({"agent": "claude"}, f)
        # A non-pstack plugin directory must not satisfy the Claude pstack check.
        self.install_skill(".claude/plugins/other-plugin/skills/interrogate/SKILL.md")
        self.write_fixture({"viewer": "alice", "repos": [REPO], "prs": [pr_node(1)]})

        # First run: missing both skills -> exit 0, prs empty, no gh call.
        r = self.run_script("precheck.py", "--skills-home", self.skills_home.name)
        self.assertEqual(r.returncode, 0, r.stderr)
        payload = json.loads(r.stdout)
        self.assertEqual(payload["prs"], [])
        self.assertEqual(payload["missing_skills"]["agent"], "claude")
        self.assertEqual(payload["missing_skills"]["skills"], ["interrogate", "blast-radius"])
        self.assertEqual(self.read_calls(), [])

        # Claim, acknowledge, finish -> next run suppresses duplicate notification.
        self.assertEqual(self.run_script("state.py", "claim").returncode, 0)
        self.assertEqual(self.run_script("state.py", "ack-missing-skills").returncode, 0)
        self.assertEqual(self.run_script("state.py", "finish").returncode, 0)
        r2 = self.run_script("precheck.py", "--skills-home", self.skills_home.name)
        self.assertEqual(r2.returncode, 1)
        self.assertIn("missing skills already reported", r2.stdout)

        # Installing one skill changes the missing set -> wakes once with updated list.
        self.install_skill(".claude/plugins/cache/mkt/pstack-claude/1.0.0/skills/interrogate/SKILL.md")
        r3 = self.run_script("precheck.py", "--skills-home", self.skills_home.name)
        self.assertEqual(r3.returncode, 0, r3.stderr)
        self.assertEqual(json.loads(r3.stdout)["missing_skills"]["skills"], ["blast-radius"])
        self.assertEqual(self.run_script("state.py", "claim").returncode, 0)
        self.assertEqual(self.run_script("state.py", "finish").returncode, 0)

        # Installing the remaining skill clears missing_skills.json and proceeds via env override.
        self.install_skill(".claude/skills/blast-radius/SKILL.md")
        self.assertIsNone(self.read_seen())
        self.seed_seen()
        r4 = self.run_script("precheck.py", extra_env={"MOODY_BLUES_SKILLS_HOME": self.skills_home.name})
        self.assertEqual(r4.returncode, 0, r4.stderr)
        payload4 = json.loads(r4.stdout)
        self.assertNotIn("missing_skills", payload4)
        self.assertEqual([p["number"] for p in payload4["prs"]], [1])
        self.assertIsNone(json.loads(self.run_script("state.py", "show").stdout)["missing_skills"])

    def test_skill_paths_for_antigravity_and_codex(self):
        # antigravity: plugin path and direct skills path
        self.assertEqual(
            moody_blues.find_missing_skills("antigravity", ("interrogate", "thermos"), self.skills_home.name)[0],
            ["interrogate", "thermos"],
        )
        self.install_skill(".gemini/config/plugins/pstack/skills/interrogate/SKILL.md")
        self.install_skill(".gemini/skills/thermos/SKILL.md")
        self.assertEqual(
            moody_blues.find_missing_skills("antigravity", ("interrogate", "thermos"), self.skills_home.name)[0],
            [],
        )

        # codex: .codex/skills and .agents/skills
        self.assertEqual(
            moody_blues.find_missing_skills("codex", ("interrogate", "blast-radius"), self.skills_home.name)[0],
            ["interrogate", "blast-radius"],
        )
        self.install_skill(".codex/skills/interrogate/SKILL.md")
        self.install_skill(".agents/skills/blast-radius/SKILL.md")
        self.assertEqual(
            moody_blues.find_missing_skills("codex", ("interrogate", "blast-radius"), self.skills_home.name)[0],
            [],
        )

        # Unsupported agent skips the check
        self.assertEqual(
            moody_blues.find_missing_skills("custom-agent", ("interrogate",), self.skills_home.name),
            ([], []),
        )

    def test_busy_processing_and_pending_timeouts(self):
        self.seed_seen()
        state_dir = os.path.join(self.home, "state", "moody-blues")
        os.makedirs(state_dir, exist_ok=True)
        proc_path = os.path.join(state_dir, "processing.json")
        with open(proc_path, "w", encoding="utf-8") as f:
            json.dump({"prs": []}, f)
        self.write_fixture({"viewer": "alice", "repos": [REPO], "prs": [pr_node(1)]})
        r = self.run_script("precheck.py")
        self.assertEqual(r.returncode, 1)
        self.assertIn("busy", r.stdout)

        # Stale processing.json (> 60m) is cleared
        old = time.time() - (61 * 60)
        os.utime(proc_path, (old, old))
        r = self.run_script("precheck.py")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(os.path.exists(proc_path))

    def test_exit_codes_and_stop_wrapper(self):
        # 10: repo not found
        self.write_fixture({"viewer": "alice", "repos": [OTHER_REPO], "prs": []})
        r = self.run_script("precheck.py")
        self.assertEqual(r.returncode, 10)
        w = self.run_script("automation-precheck.sh")
        self.assertEqual(w.returncode, 0)  # wakes once for unreported stop
        self.assertEqual(self.run_script("state.py", "unreported-stop").returncode, 0)
        self.assertEqual(self.run_script("state.py", "ack-stop").returncode, 0)
        self.assertEqual(self.run_script("state.py", "unreported-stop").returncode, 1)
        w2 = self.run_script("automation-precheck.sh")
        self.assertEqual(w2.returncode, 1)  # already reported

        # 11: auth error
        self.write_fixture({"fail": {"exit": 4, "stderr": "gh auth login"}})
        self.assertEqual(self.run_script("precheck.py").returncode, 11)

        # 12: api error
        self.write_fixture({"fail": {"exit": 1, "stderr": "server boom"}})
        self.assertEqual(self.run_script("precheck.py").returncode, 12)

        # 2: usage error
        self.assertEqual(self.run_script("precheck.py", "--bad-flag").returncode, 2)

    def test_write_list_show_artifact_and_demotion(self):
        # Blocking without failure_path is demoted to suggestion; verdict recomputed to pass
        raw = make_artifact(
            verdict="fail",
            target_sha=SHA1.upper(),
            findings=[
                make_finding(failure_path="   "),
                make_finding(summary="Unhandled long input", failure_path=None),
            ],
        )
        r = self.run_script("state.py", "write-artifact", stdin_text=json.dumps(raw))
        self.assertEqual(r.returncode, 0, r.stderr)
        written = json.loads(r.stdout)
        self.assertEqual(written["target_sha"], SHA1.lower())
        self.assertEqual(written["verdict"], "pass")
        self.assertEqual([f["severity"] for f in written["findings"]], ["suggestion", "suggestion"])

        # Writing again for the same (repo, pr_number, target_sha) exits 3
        dup = self.run_script("state.py", "write-artifact", stdin_text=json.dumps(raw))
        self.assertEqual(dup.returncode, 3)

        # --input-file with a proven blocking finding produces verdict=fail even if input claimed pass
        in_file = os.path.join(self.home, "input.json")
        raw2 = make_artifact(pr_number=12, target_sha=SHA2, verdict="pass",
                             findings=[make_finding()], past_findings=[make_past("F2")])
        with open(in_file, "w", encoding="utf-8") as f:
            json.dump(raw2, f)
        r2 = self.run_script("state.py", "write-artifact", "--input-file", in_file)
        self.assertEqual(r2.returncode, 0, r2.stderr)
        self.assertEqual(json.loads(r2.stdout)["verdict"], "fail")

        # list-artifacts with filters
        all_items = json.loads(self.run_script("state.py", "list-artifacts").stdout)
        self.assertEqual(len(all_items), 2)
        filtered = json.loads(self.run_script("state.py", "list-artifacts", "--repo", REPO, "--pr", "12").stdout)
        self.assertEqual(len(filtered), 2)
        empty = json.loads(self.run_script("state.py", "list-artifacts", "--repo", OTHER_REPO).stdout)
        self.assertEqual(empty, [])

        # show-artifact
        shown = self.run_script("state.py", "show-artifact", REPO, "12", SHA2.upper())
        self.assertEqual(shown.returncode, 0, shown.stderr)
        self.assertEqual(json.loads(shown.stdout)["verdict"], "fail")
        self.assertEqual(self.run_script("state.py", "show-artifact", REPO, "99", SHA2).returncode, 1)

    def test_artifact_security_and_validation(self):
        # Traversal / invalid repo / bad sha
        for bad in (
            make_artifact(repo="../escape"),
            make_artifact(repo="a/.."),
            make_artifact(target_sha="not-a-sha"),
            make_artifact(target_sha="abc12"),
            make_artifact(pr_number=0),
            make_artifact(schema_version=2),
            make_artifact(skills_run=[]),
            make_artifact(skills_run=["interrogate", "interrogate"]),
            make_artifact(skills_run=["unknown"]),
            make_artifact(extra="nope"),
            make_artifact(findings=[make_finding(line=0)]),
            make_artifact(findings=[make_finding(line=True)]),
            make_artifact(findings=[make_finding(severity="critical")]),
        ):
            with self.subTest(bad=bad):
                r = self.run_script("state.py", "write-artifact", stdin_text=json.dumps(bad))
                self.assertEqual(r.returncode, 1, r.stdout)

        # Symlink escape rejected for write and show
        art_dir = os.path.join(self.home, "state", "verifications")
        os.makedirs(art_dir, exist_ok=True)
        outside = os.path.join(self.home, "outside.json")
        with open(outside, "w", encoding="utf-8") as f:
            f.write("{}")
        link_name = moody_blues.artifact_filename(REPO, 77, SHA1)
        os.symlink(outside, os.path.join(art_dir, link_name))
        self.assertEqual(
            self.run_script("state.py", "write-artifact", stdin_text=json.dumps(make_artifact(pr_number=77))).returncode,
            1,
        )
        self.assertEqual(self.run_script("state.py", "show-artifact", REPO, "77", SHA1).returncode, 1)
        self._write_raw_artifact("corrupt.json", "{broken")
        r = self.run_script("state.py", "list-artifacts")
        self.assertEqual((r.returncode, json.loads(r.stdout)), (0, []))
        self.assertIn("warning: ignoring artifact corrupt.json:", r.stderr)

    def test_claim_finish_show(self):
        self.seed_seen()
        self.write_fixture({"viewer": "alice", "repos": [REPO], "prs": [pr_node(1)]})
        self.assertEqual(self.run_script("precheck.py").returncode, 0)
        claimed = self.run_script("state.py", "claim")
        self.assertEqual(claimed.returncode, 0)
        self.assertEqual(json.loads(claimed.stdout)["prs"][0]["number"], 1)
        shown = json.loads(self.run_script("state.py", "show").stdout)
        self.assertIsNone(shown["pending"])
        self.assertIsNotNone(shown["processing"])
        self.assertIsNotNone(shown["seen"])
        self.assertEqual(shown["artifacts"], [])
        self.assertEqual(self.run_script("state.py", "finish").returncode, 0)
        self.assertIsNone(json.loads(self.run_script("state.py", "show").stdout)["processing"])

    def test_first_run_records_baseline_for_all_open_prs_and_exits_1(self):
        prs = [
            pr_node(1, sha=SHA1, files=["src/app.py"]),
            pr_node(2, sha=SHA1, labels=["skip"], files=["docs/a.md"]),
            pr_node(3, sha=SHA1, draft=True, contexts=[check_run("ci", "FAILURE")], rollup_state="FAILURE"),
            pr_node(4, sha=SHA1, contexts=[], has_rollup=False, files=["other/file.txt"]),
        ]
        self.write_config(
            f"repositories:\n  - {REPO}\n"
            "exclude:\n"
            "  labels:\n    - skip\n"
            '  drafts: "true"\n'
            "path_globs:\n"
            '  - "src/**"\n'
            "require_ci_green: true\n"
        )
        self.write_fixture({"viewer": "alice", "repos": [REPO], "prs": prs})

        # --dry-run does not create seen.json
        dry = self.run_script("precheck.py", "--dry-run")
        self.assertEqual(dry.returncode, 1, dry.stderr)
        self.assertIn("baseline (dry-run): would record 4 PRs", dry.stdout)
        self.assertIsNone(self.read_seen())
        self.assertFalse(os.path.exists(os.path.join(self.home, "state", "moody-blues", "pending.json")))

        # First real run records all 4 open PRs regardless of filters, exits 1
        r = self.run_script("precheck.py")
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertIn("baseline: recorded 4 PRs", r.stdout)
        self.assertFalse(os.path.exists(os.path.join(self.home, "state", "moody-blues", "pending.json")))

        seen = self.read_seen()
        self.assertIsNotNone(seen)
        self.assertIn("T", seen["baseline_at"])
        self.assertTrue(seen["baseline_at"].endswith("+00:00"))
        self.assertEqual(
            seen["prs"],
            {f"{REPO}#1": SHA1, f"{REPO}#2": SHA1, f"{REPO}#3": SHA1, f"{REPO}#4": SHA1},
        )

    def test_missing_skills_does_not_write_baseline_until_installed(self):
        self.write_config(f"repositories:\n  - {REPO}\n")
        with open(os.path.join(self.home, "bot.json"), "w", encoding="utf-8") as f:
            json.dump({"agent": "claude"}, f)
        self.write_fixture({"viewer": "alice", "repos": [REPO], "prs": [pr_node(1, sha=SHA1)]})

        r1 = self.run_script("precheck.py", "--skills-home", self.skills_home.name)
        self.assertEqual(r1.returncode, 0, r1.stderr)
        self.assertEqual(json.loads(r1.stdout)["missing_skills"]["skills"], ["interrogate"])
        self.assertIsNone(self.read_seen())

        self.assertEqual(self.run_script("state.py", "claim").returncode, 0)
        self.assertEqual(self.run_script("state.py", "ack-missing-skills").returncode, 0)
        self.assertEqual(self.run_script("state.py", "finish").returncode, 0)
        r2 = self.run_script("precheck.py", "--skills-home", self.skills_home.name)
        self.assertEqual(r2.returncode, 1)
        self.assertIsNone(self.read_seen())

        # Installing the skill lets the first baseline run proceed cleanly
        self.install_skill(".claude/skills/interrogate/SKILL.md")
        r3 = self.run_script("precheck.py", "--skills-home", self.skills_home.name)
        self.assertEqual(r3.returncode, 1, r3.stderr)
        self.assertIn("baseline: recorded 1 PRs", r3.stdout)
        self.assertEqual(self.read_seen()["prs"], {f"{REPO}#1": SHA1})

    def test_subsequent_run_skips_same_sha_even_when_filters_change(self):
        prs = [
            pr_node(1, sha=SHA1, labels=["skip"], contexts=[check_run("ci", "FAILURE")], rollup_state="FAILURE"),
            pr_node(2, sha=SHA1, files=["other/a.txt"]),
        ]
        self.write_config(
            f"repositories:\n  - {REPO}\n"
            "exclude:\n"
            "  labels:\n    - skip\n"
            "path_globs:\n"
            '  - "src/**"\n'
            "require_ci_green: true\n"
        )
        self.write_fixture({"viewer": "alice", "repos": [REPO], "prs": prs})
        self.assertEqual(self.run_script("precheck.py").returncode, 1)

        # Remove exclude/path_globs and turn require_ci_green off; same SHA must still be skipped
        self.write_config(f"repositories:\n  - {REPO}\nrequire_ci_green: false\n")
        prs_now = [
            pr_node(1, sha=SHA1, labels=[], contexts=[check_run("ci", "SUCCESS")]),
            pr_node(2, sha=SHA1, files=["src/a.txt"]),
        ]
        self.write_fixture({"viewer": "alice", "repos": [REPO], "prs": prs_now})
        r2 = self.run_script("precheck.py")
        self.assertEqual(r2.returncode, 1, r2.stderr)
        self.assertIn("nothing to do", r2.stdout)

    def test_subsequent_run_detects_new_sha_and_new_pr_and_prunes_seen(self):
        self.write_fixture(
            {
                "viewer": "alice",
                "repos": [REPO],
                "prs": [pr_node(1, sha=SHA1), pr_node(2, sha=SHA1), pr_node(3, sha=SHA1)],
            }
        )
        self.assertEqual(self.run_script("precheck.py").returncode, 1)
        baseline_at = self.read_seen()["baseline_at"]

        # PR 1 unchanged (skipped), PR 2 pushed SHA2 (detected & pruned), PR 3 closed (pruned), PR 4 new (detected)
        self.write_fixture(
            {
                "viewer": "alice",
                "repos": [REPO],
                "prs": [pr_node(1, sha=SHA1), pr_node(2, sha=SHA2), pr_node(4, sha=SHA1)],
            }
        )
        r2 = self.run_script("precheck.py")
        self.assertEqual(r2.returncode, 0, r2.stderr)
        payload = json.loads(r2.stdout)
        self.assertEqual([p["number"] for p in payload["prs"]], [2, 4])

        seen_after = self.read_seen()
        self.assertEqual(seen_after["baseline_at"], baseline_at)
        self.assertEqual(seen_after["prs"], {f"{REPO}#1": SHA1})

        # Closing PR 1 leaves prs empty while keeping seen.json so it does not re-baseline on PR 5
        os.remove(os.path.join(self.home, "state", "moody-blues", "pending.json"))
        self.write_fixture({"viewer": "alice", "repos": [REPO], "prs": []})
        self.assertEqual(self.run_script("precheck.py").returncode, 1)
        seen_empty = self.read_seen()
        self.assertEqual(seen_empty["baseline_at"], baseline_at)
        self.assertEqual(seen_empty["prs"], {})

        self.write_fixture({"viewer": "alice", "repos": [REPO], "prs": [pr_node(5, sha=SHA1)]})
        r3 = self.run_script("precheck.py")
        self.assertEqual(r3.returncode, 0, r3.stderr)
        self.assertEqual([p["number"] for p in json.loads(r3.stdout)["prs"]], [5])

    def test_first_run_with_zero_prs_still_writes_baseline(self):
        self.write_fixture({"viewer": "alice", "repos": [REPO], "prs": []})
        r1 = self.run_script("precheck.py")
        self.assertEqual(r1.returncode, 1, r1.stderr)
        self.assertIn("baseline: recorded 0 PRs", r1.stdout)
        self.assertEqual(self.read_seen()["prs"], {})

        self.write_fixture({"viewer": "alice", "repos": [REPO], "prs": [pr_node(1, sha=SHA1)]})
        r2 = self.run_script("precheck.py")
        self.assertEqual(r2.returncode, 0, r2.stderr)
        self.assertEqual([p["number"] for p in json.loads(r2.stdout)["prs"]], [1])

    def test_prune_keeps_missing_prs_when_search_truncated(self):
        extra_key = f"{REPO}#99"
        self.seed_seen({f"{REPO}#1": SHA1, extra_key: SHA1})
        self.write_fixture(
            {
                "viewer": "alice",
                "repos": [REPO],
                "issue_count": moody_blues.MAX_PRS + 5,
                "prs": [pr_node(1, sha=SHA1)],
            }
        )
        r1 = self.run_script("precheck.py")
        self.assertEqual(r1.returncode, 1, r1.stderr)
        self.assertIn(f"warning: {moody_blues.MAX_PRS + 5} open PRs", r1.stderr)
        self.assertEqual(self.read_seen()["prs"], {f"{REPO}#1": SHA1, extra_key: SHA1})

        # Once the search returns all open PRs, the missing PR is pruned
        self.write_fixture(
            {
                "viewer": "alice",
                "repos": [REPO],
                "issue_count": 1,
                "prs": [pr_node(1, sha=SHA1)],
            }
        )
        r2 = self.run_script("precheck.py")
        self.assertEqual(r2.returncode, 1, r2.stderr)
        self.assertEqual(self.read_seen()["prs"], {f"{REPO}#1": SHA1})

    def test_corrupt_seen_json_stops_with_exit_10(self):
        os.makedirs(os.path.dirname(self.seen_path()), exist_ok=True)
        with open(self.seen_path(), "w", encoding="utf-8") as f:
            f.write("{not valid json")
        self.write_fixture({"viewer": "alice", "repos": [REPO], "prs": [pr_node(1, sha=SHA1)]})
        r = self.run_script("precheck.py")
        self.assertEqual(r.returncode, 10)
        self.assertIn("invalid JSON", r.stderr)

        # Literal JSON null must fail with exit 10 instead of silently re-baselining
        with open(self.seen_path(), "w", encoding="utf-8") as f:
            f.write("null\n")
        r_null = self.run_script("precheck.py")
        self.assertEqual(r_null.returncode, 10)
        self.assertIn("seen.json must be an object", r_null.stderr)
        with open(self.seen_path(), encoding="utf-8") as f:
            self.assertEqual(f.read().strip(), "null")

    def test_missing_issue_count_does_not_prune_seen(self):
        extra_key = f"{REPO}#99"
        self.seed_seen({f"{REPO}#1": SHA1, extra_key: SHA1})
        self.write_fixture(
            {
                "viewer": "alice",
                "repos": [REPO],
                "issue_count": None,
                "prs": [pr_node(1, sha=SHA1)],
            }
        )
        r = self.run_script("precheck.py")
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertEqual(self.read_seen()["prs"], {f"{REPO}#1": SHA1, extra_key: SHA1})

    def test_automation_precheck_wrapper_does_not_wake_on_first_baseline(self):
        self.write_fixture({"viewer": "alice", "repos": [REPO], "prs": [pr_node(1, sha=SHA1)]})
        w = self.run_script("automation-precheck.sh")
        self.assertEqual(w.returncode, 1, w.stderr)
        self.assertIn("baseline: recorded 1 PRs", w.stdout)
        self.assertEqual(self.read_seen()["prs"], {f"{REPO}#1": SHA1})
        self.assertFalse(os.path.exists(os.path.join(self.home, "state", "moody-blues", "pending.json")))

    def _write_raw_artifact(self, filename, content):
        art_dir = os.path.join(self.home, "state", "verifications")
        os.makedirs(art_dir, exist_ok=True)
        path = os.path.join(art_dir, filename)
        with open(path, "w", encoding="utf-8") as f:
            if isinstance(content, str):
                f.write(content)
            else:
                json.dump(content, f)
        return path

    def test_precheck_review_mode_full_and_incremental_selection(self):
        self.seed_seen()
        sha3 = "3333333ccccccc"
        self.write_fixture({"viewer": "alice", "repos": [REPO], "prs": [pr_node(12, sha=sha3)]})

        # No existing artifact -> full mode
        r1 = self.run_script("precheck.py")
        self.assertEqual(r1.returncode, 0, r1.stderr)
        pr1 = json.loads(r1.stdout)["prs"][0]
        self.assertEqual(pr1["review_mode"], "full")
        self.assertIsNone(pr1["previous_sha"])

        # Single existing artifact for a different SHA -> incremental mode
        os.remove(os.path.join(self.home, "state", "moody-blues", "pending.json"))
        self._write_raw_artifact(
            moody_blues.artifact_filename(REPO, 12, SHA1),
            make_artifact(pr_number=12, target_sha=SHA1, created_at="2026-12-20T10:00:00Z"),
        )
        r2 = self.run_script("precheck.py")
        self.assertEqual(r2.returncode, 0, r2.stderr)
        pr2 = json.loads(r2.stdout)["prs"][0]
        self.assertEqual(pr2["review_mode"], "incremental")
        self.assertEqual(pr2["previous_sha"], SHA1)

        # Multiple artifacts: UTC conversion picks the true newest timestamp (+00:00 beats Z and +09:00)
        os.remove(os.path.join(self.home, "state", "moody-blues", "pending.json"))
        self._write_raw_artifact(
            moody_blues.artifact_filename(REPO, 12, SHA2),
            make_artifact(pr_number=12, target_sha=SHA2, created_at="2026-12-20T10:05:00+00:00"),
        )
        self._write_raw_artifact(
            moody_blues.artifact_filename(REPO, 12, "4444444ddddddd"),
            make_artifact(pr_number=12, target_sha="4444444ddddddd", created_at="2026-12-20T19:00:00+09:00"),
        )
        r3 = self.run_script("precheck.py")
        self.assertEqual(r3.returncode, 0, r3.stderr)
        pr3 = json.loads(r3.stdout)["prs"][0]
        self.assertEqual(pr3["review_mode"], "incremental")
        self.assertEqual(pr3["previous_sha"], SHA2)

    def test_precheck_review_mode_tie_breaks_by_filename_descending(self):
        self.seed_seen()
        same_ts = "2026-12-20T12:00:00Z"
        same_ts_plus = "2026-12-20T12:00:00+00:00"
        sha_a = "aaaaaaa1111111"
        sha_b = "bbbbbbb2222222"
        sha_head = "ccccccc3333333"
        self._write_raw_artifact("a_first.json", make_artifact(pr_number=5, target_sha=sha_a, created_at=same_ts))
        self._write_raw_artifact("z_second.json", make_artifact(pr_number=5, target_sha=sha_b, created_at=same_ts_plus))
        self.write_fixture({"viewer": "alice", "repos": [REPO], "prs": [pr_node(5, sha=sha_head)]})

        r = self.run_script("precheck.py")
        self.assertEqual(r.returncode, 0, r.stderr)
        pr = json.loads(r.stdout)["prs"][0]
        self.assertEqual(pr["review_mode"], "incremental")
        self.assertEqual(pr["previous_sha"], sha_b)

    def test_precheck_ignores_corrupt_invalid_unrelated_and_symlink_artifacts(self):
        self.seed_seen()
        outside = os.path.join(self.home, "outside-prev.json")
        with open(outside, "w", encoding="utf-8") as f:
            json.dump(make_artifact(pr_number=1, target_sha=SHA1, created_at="2026-12-30T00:00:00Z"), f)
        art_dir = os.path.join(self.home, "state", "verifications")
        os.makedirs(art_dir, exist_ok=True)
        os.symlink(outside, os.path.join(art_dir, "linked.json"))

        self._write_raw_artifact("01-corrupt.json", "{broken")
        self._write_raw_artifact("02-array.json", "[]")
        self._write_raw_artifact("03-bad-schema.json", make_artifact(pr_number=1, schema_version=2, created_at="2026-12-30T00:00:00Z"))
        self._write_raw_artifact("04-bool-schema.json", make_artifact(pr_number=1, schema_version=True, created_at="2026-12-30T00:00:00Z"))
        self._write_raw_artifact("05-float-schema.json", make_artifact(pr_number=1, schema_version=1.0, created_at="2026-12-30T00:00:00Z"))
        self._write_raw_artifact("06-bad-sha.json", make_artifact(pr_number=1, target_sha="not-a-sha", created_at="2026-12-30T00:00:00Z"))
        self._write_raw_artifact("07-bad-time.json", make_artifact(pr_number=1, target_sha=SHA1, created_at="not-a-time"))
        self._write_raw_artifact("08-missing-time.json", make_artifact(pr_number=1, target_sha=SHA1))
        self._write_raw_artifact("09-other-repo.json", make_artifact(repo=OTHER_REPO, pr_number=1, target_sha=SHA1, created_at="2026-12-30T00:00:00Z"))
        self._write_raw_artifact("10-other-pr.json", make_artifact(pr_number=2, target_sha=SHA1, created_at="2026-12-30T00:00:00Z"))
        self._write_raw_artifact("11-bool-pr.json", make_artifact(pr_number=True, target_sha=SHA1, created_at="2026-12-30T00:00:00Z"))

        self.write_fixture({"viewer": "alice", "repos": [REPO], "prs": [pr_node(1, sha=SHA2)]})
        r = self.run_script("precheck.py")
        self.assertEqual(r.returncode, 0, r.stderr)
        pr = json.loads(r.stdout)["prs"][0]
        self.assertEqual(pr["review_mode"], "full")
        self.assertIsNone(pr["previous_sha"])

        for name in (
            "01-corrupt.json",
            "02-array.json",
            "03-bad-schema.json",
            "04-bool-schema.json",
            "05-float-schema.json",
            "06-bad-sha.json",
            "07-bad-time.json",
            "08-missing-time.json",
        ):
            self.assertIn(name, r.stderr)
        for silent in ("09-other-repo.json", "10-other-pr.json", "11-bool-pr.json", "linked.json"):
            self.assertNotIn(silent, r.stderr)

    def test_write_artifact_review_metadata_and_clean_merge_skip(self):
        # Omitting review_mode and previous_sha preserves exact backward-compatible schema
        r_legacy = self.run_script(
            "state.py", "write-artifact",
            stdin_text=json.dumps(make_artifact(pr_number=10, target_sha=SHA1)),
        )
        self.assertEqual(r_legacy.returncode, 0, r_legacy.stderr)
        legacy = json.loads(r_legacy.stdout)
        self.assertNotIn("review_mode", legacy)
        self.assertNotIn("previous_sha", legacy)

        # --review-mode full sets review_mode="full" and previous_sha=None
        r_full = self.run_script(
            "state.py", "write-artifact", "--review-mode", "full",
            stdin_text=json.dumps(make_artifact(pr_number=11, target_sha=SHA1)),
        )
        self.assertEqual(r_full.returncode, 0, r_full.stderr)
        full = json.loads(r_full.stdout)
        self.assertEqual(full["review_mode"], "full")
        self.assertIsNone(full["previous_sha"])

        # --review-mode incremental --previous-sha normalizes SHA to lowercase
        r_inc = self.run_script(
            "state.py", "write-artifact", "--review-mode", "incremental", "--previous-sha", SHA1.upper(),
            stdin_text=json.dumps(make_artifact(pr_number=11, target_sha=SHA2)),
        )
        self.assertEqual(r_inc.returncode, 0, r_inc.stderr)
        inc = json.loads(r_inc.stdout)
        self.assertEqual(inc["review_mode"], "incremental")
        self.assertEqual(inc["previous_sha"], SHA1.lower())

        # JSON fields accepted and clean base-branch merge skip allows skills_run: []
        clean_merge = make_artifact(
            pr_number=12,
            target_sha=SHA2,
            review_mode="incremental",
            previous_sha=SHA1.upper(),
            skills_run=[],
            verdict="pass",
            findings=[],
        )
        r_skip = self.run_script("state.py", "write-artifact", stdin_text=json.dumps(clean_merge))
        self.assertEqual(r_skip.returncode, 0, r_skip.stderr)
        skip_out = json.loads(r_skip.stdout)
        self.assertEqual(skip_out["review_mode"], "incremental")
        self.assertEqual(skip_out["previous_sha"], SHA1.lower())
        self.assertEqual(skip_out["skills_run"], [])
        self.assertEqual(skip_out["verdict"], "pass")

        # Omitted review_mode with previous_sha: null is allowed and omits review_mode
        r_null_prev = self.run_script(
            "state.py", "write-artifact",
            stdin_text=json.dumps(make_artifact(pr_number=13, target_sha=SHA1, previous_sha=None)),
        )
        self.assertEqual(r_null_prev.returncode, 0, r_null_prev.stderr)
        null_prev = json.loads(r_null_prev.stdout)
        self.assertNotIn("review_mode", null_prev)
        self.assertIsNone(null_prev["previous_sha"])

    def test_write_artifact_review_metadata_validation_errors(self):
        # CLI validation errors (exit 1)
        cli_bad = [
            (["--review-mode", "partial"], make_artifact(pr_number=20, target_sha=SHA2)),
            (["--review-mode", "incremental"], make_artifact(pr_number=21, target_sha=SHA2)),
            (["--review-mode", "incremental", "--previous-sha", ""], make_artifact(pr_number=22, target_sha=SHA2)),
            (["--review-mode", "incremental", "--previous-sha", "bad"], make_artifact(pr_number=23, target_sha=SHA2)),
            (["--review-mode", "incremental", "--previous-sha", SHA2.upper()], make_artifact(pr_number=24, target_sha=SHA2)),
            (["--review-mode", "full", "--previous-sha", SHA1], make_artifact(pr_number=25, target_sha=SHA2)),
        ]
        for args, art in cli_bad:
            with self.subTest(args=args):
                r = self.run_script("state.py", "write-artifact", *args, stdin_text=json.dumps(art))
                self.assertEqual(r.returncode, 1, r.stdout + r.stderr)

        # JSON validation errors (exit 1)
        json_bad = [
            make_artifact(pr_number=30, target_sha=SHA2, previous_sha=SHA1),
            make_artifact(pr_number=31, target_sha=SHA2, review_mode=None),
            make_artifact(pr_number=32, target_sha=SHA2, review_mode=True),
            make_artifact(pr_number=33, target_sha=SHA2, review_mode="full", skills_run=[]),
            make_artifact(pr_number=34, target_sha=SHA2, skills_run=[]),
            make_artifact(
                pr_number=35, target_sha=SHA2, review_mode="incremental", previous_sha=SHA1,
                skills_run=[], findings=[make_finding()],
            ),
            make_artifact(
                pr_number=36, target_sha=SHA2, review_mode="incremental", previous_sha=SHA1,
                skills_run=[], findings=[make_finding(failure_path="")],
            ),
        ]
        for art in json_bad:
            with self.subTest(art=art):
                r = self.run_script("state.py", "write-artifact", stdin_text=json.dumps(art))
                self.assertEqual(r.returncode, 1, r.stdout + r.stderr)

        # Duplicate / missing / unknown CLI flags exit 2
        in_file = os.path.join(self.home, "dummy.json")
        with open(in_file, "w", encoding="utf-8") as f:
            json.dump(make_artifact(), f)
        for bad_args in (
            ["--input-file", in_file, "--input-file", in_file],
            ["--review-mode", "full", "--review-mode", "full"],
            ["--previous-sha", SHA1, "--previous-sha", SHA2],
            ["--review-mode"],
            ["--previous-sha"],
            ["--input-file"],
            ["--input-file", ""],
            ["--unknown", "1"],
        ):
            with self.subTest(bad_args=bad_args):
                r = self.run_script("state.py", "write-artifact", *bad_args, stdin_text=json.dumps(make_artifact()))
                self.assertEqual(r.returncode, 2, r.stdout + r.stderr)

    def read_call_entries(self):
        if not os.path.exists(self.log):
            return []
        with open(self.log, encoding="utf-8") as f:
            return [json.loads(line) for line in f]

    def test_write_artifact_publish_pr_artifact_disabled_never_calls_gh(self):
        self.write_config(f"repositories:\n  - {REPO}\npublish_pr_artifact: false\n")
        r = self.run_script("state.py", "write-artifact", stdin_text=json.dumps(make_artifact(pr_number=51)))
        self.assertEqual(r.returncode, 0, r.stderr)
        out = json.loads(r.stdout)
        self.assertNotIn("pr_artifact_published", out)
        self.assertEqual(self.read_call_entries(), [])

    def test_write_artifact_warns_on_invalid_config(self):
        self.write_config(f"repositories:\n  - {REPO}\npublish_pr_artifact: yes\n")
        r = self.run_script("state.py", "write-artifact", stdin_text=json.dumps(make_artifact(pr_number=54)))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("warning: disabling PR artifact publish due to config error:", r.stderr)
        self.assertNotIn("pr_artifact_published", json.loads(r.stdout))
        self.assertEqual(self.read_call_entries(), [])

    def test_write_artifact_publish_pr_artifact_success_and_escape(self):
        self.write_config(f"repositories:\n  - {REPO}\npublish_pr_artifact: true\n")
        self.write_fixture({"viewer": "alice", "repos": [REPO], "prs": []})
        art = make_artifact(
            pr_number=52,
            target_sha=SHA2.upper(),
            review_mode="incremental",
            previous_sha=SHA1,
            skills_run=["interrogate", "thermos"],
            spec=make_spec(decisions=[
                make_decision(topic="Retries | backoff\nper call", value="3 | 5", reason="Upstream\nlimit"),
            ]),
            findings=[
                make_finding(
                    skill="interrogate",
                    severity="blocking",
                    file="src/a|b.py",
                    line=12,
                    summary="Bad | summary",
                    failure_path="POST /x -> 500\nboom",
                    decision_ids=["D1"],
                ),
                make_finding(
                    skill="thermos",
                    severity="suggestion",
                    file="src/c.py",
                    line=None,
                    summary="Minor note",
                    failure_path="",
                ),
            ],
        )
        r = self.run_script("state.py", "write-artifact", stdin_text=json.dumps(art))
        self.assertEqual(r.returncode, 0, r.stderr)
        out = json.loads(r.stdout)
        self.assertTrue(out["pr_artifact_published"])
        self.assertNotIn("pr_artifact_error", out)

        entries = self.read_call_entries()
        self.assertEqual(len(entries), 1)
        self.assertEqual(
            entries[0]["argv"],
            ["api", "--method", "PUT", f"/repos/{REPO}/pulls/52/artifacts/verification-report", "--input", "-"],
        )
        payload = json.loads(entries[0]["stdin"])
        self.assertEqual(payload["type"], "generic")
        self.assertEqual(payload["commit_oid"], SHA2.lower())
        body = payload["body"]
        self.assertIn(f"対象: [#52 Accept empty lines](https://github.com/{REPO}/pull/52)", body)
        self.assertIn("**結果: 不合格。** 今回の指摘は、マージを止めるもの 1 件（指摘1）、止めないもの 1 件。", body)
        self.assertIn("**今の本番への影響: No customer uses the import yet.**", body)
        self.assertIn(f"（今回） | `{SHA2.lower()[:12]}` | 前回からの差分 | 不合格 | 1 | 1 |\n", body)
        self.assertIn("場所: `src/a|b.py:12`", body)
        self.assertIn("> POST /x -> 500\n> boom", body)
        self.assertIn("場所: `src/c.py`\n", body)
        self.assertIn("### 指摘1. Bad | summary\n", body)
        self.assertIn("- **もとの決めごと**: Retry a failed call up to 3 times（オーナーが決めた）\n", body)

    def test_write_artifact_publish_pr_artifact_failure_keeps_local_file(self):
        self.write_config(f"repositories:\n  - {REPO}\npublish_pr_artifact: true\n")
        self.write_fixture({"viewer": "alice", "repos": [REPO], "prs": [], "fail": {"exit": 1, "stderr": "HTTP 502"}})
        r = self.run_script("state.py", "write-artifact", stdin_text=json.dumps(make_artifact(pr_number=53)))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("warning: failed to publish PR artifact:", r.stderr)
        self.assertIn("HTTP 502", r.stderr)
        out = json.loads(r.stdout)
        self.assertFalse(out["pr_artifact_published"])
        self.assertIn("HTTP 502", out["pr_artifact_error"])

        shown = self.run_script("state.py", "show-artifact", REPO, "53", SHA1)
        self.assertEqual(shown.returncode, 0, shown.stderr)
        self.assertEqual(json.loads(shown.stdout)["pr_number"], 53)

    def test_write_artifact_history_filters_unrelated_symlink_and_corrupt(self):
        self.write_config(f"repositories:\n  - {REPO}\npublish_pr_artifact: true\n")
        self.write_fixture({"viewer": "alice", "repos": [REPO], "prs": []})

        art1 = make_artifact(
            pr_number=61,
            target_sha=SHA1,
            created_at="2026-12-20T10:00:00Z",
            review_mode="full",
            previous_sha=None,
            skills_run=["interrogate"],
            findings=[],
        )
        r1 = self.run_script("state.py", "write-artifact", stdin_text=json.dumps(art1))
        self.assertEqual(r1.returncode, 0, r1.stderr)

        # Noise: other repo, other PR, symlink, corrupt JSON
        self._write_raw_artifact(
            moody_blues.artifact_filename(OTHER_REPO, 61, SHA1),
            make_artifact(repo=OTHER_REPO, pr_number=61, target_sha=SHA1, created_at="2026-12-25T00:00:00Z"),
        )
        self._write_raw_artifact(
            moody_blues.artifact_filename(REPO, 62, SHA1),
            make_artifact(repo=REPO, pr_number=62, target_sha=SHA1, created_at="2026-12-25T00:00:00Z"),
        )
        outside = os.path.join(self.home, "outside-history.json")
        with open(outside, "w", encoding="utf-8") as f:
            json.dump(make_artifact(pr_number=61, target_sha="aaaaaaa9999999", created_at="2026-12-25T00:00:00Z"), f)
        art_dir = os.path.join(self.home, "state", "verifications")
        os.symlink(outside, os.path.join(art_dir, "linked-history.json"))
        self._write_raw_artifact("corrupt-history.json", "{not valid json")

        art2 = make_artifact(
            pr_number=61,
            target_sha=SHA2,
            created_at="2026-12-21T10:00:00Z",
            review_mode="incremental",
            previous_sha=SHA1,
            skills_run=[],
            verdict="pass",
            findings=[],
        )
        r2 = self.run_script("state.py", "write-artifact", stdin_text=json.dumps(art2))
        self.assertEqual(r2.returncode, 0, r2.stderr)
        self.assertTrue(json.loads(r2.stdout)["pr_artifact_published"])
        self.assertIn("warning: ignoring artifact corrupt-history.json:", r2.stderr)

        body = json.loads(self.read_call_entries()[1]["stdin"])["body"]
        self.assertIn("今回のコミットは base ブランチの取り込みだけなので、検証は何も流していない。", body)
        self.assertIn("## 検証の記録（2回）", body)
        self.assertIn(f"`{SHA1[:12]}` | PR 全体 |", body)
        self.assertNotIn("aaaaaaa99999", body)

    def write_ok(self, artifact, *args):
        r = self.run_script("state.py", "write-artifact", *args, stdin_text=json.dumps(artifact))
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def write_rejected(self, artifact, *args):
        r = self.run_script("state.py", "write-artifact", *args, stdin_text=json.dumps(artifact))
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertNotIn("Traceback", r.stderr)
        return r.stderr.strip()

    def saved_artifact(self, sha, pr_number=12):
        return json.loads(self.run_script("state.py", "show-artifact", REPO, str(pr_number), sha).stdout)

    def test_report_fields_are_saved_as_written(self):
        artifact = make_artifact(
            spec=make_spec(
                example={"situation": "A file has 3 lines", "steps": ["Upload it", "See 2 records"]},
                note="The original file is kept.",
                exceptions=[{"when": "The file is not text", "what": "The upload is refused", "money_loss": None},
                            {"when": "A file is sent twice", "what": "Both are billed", "money_loss": "Billed twice."}],
                decisions=[
                    make_decision(id="D1", source={
                        "kind": "owner", "ref": "Review comment", "url": "https://example.com/c/1", "date": "2026-02-28",
                    }),
                    make_decision(id="D2", source={"kind": "unknown", "ref": "No record found"}),
                ],
            ),
            before_release="Import one real file.",
            checked=[{"by": "verifier", "text": "Ran the import"}, {"by": "pr_test", "text": "Empty file"},
                     {"by": "code_read", "text": "Encoding"}],
            unchecked=["Files over 1 GB"],
            findings=[make_finding(decision_ids=["D2", "D1"])],
        )
        self.write_ok(artifact)
        shown = self.saved_artifact(SHA1)
        for key in ("pr_title", "spec", "production_impact", "before_release", "checked", "unchecked"):
            self.assertEqual(shown[key], artifact[key])
        self.assertEqual(shown["findings"], [
            {"id": "F1", "title": artifact["findings"][0]["summary"], **artifact["findings"][0]}])
        self.assertEqual(shown["past_findings"], [])

    def test_a_small_pr_needs_no_example_note_exceptions_or_decisions(self):
        saved = self.write_ok(make_artifact())
        self.assertEqual(saved["spec"], make_spec())
        self.assertIsNone(saved["before_release"])

    def test_report_fields_rejection_names_the_field(self):
        def decision(**overrides):
            return make_artifact(spec=make_spec(decisions=[make_decision(**overrides)]))

        def source(**overrides):
            return decision(source={"kind": "owner", "ref": "Review comment", **overrides})

        def finding(**overrides):
            return make_artifact(findings=[make_finding(**overrides)])

        source_where = "spec.decisions[0].source"
        cases = [
            *((f"{key}:", without(make_artifact(), key)) for key in (
                "pr_title", "spec", "production_impact", "before_release", "checked", "unchecked")),
            *((f"spec.{key}:", make_artifact(spec=without(make_spec(), key)))
              for key in ("purpose", "example", "note", "exceptions", "decisions")),
            *((f"spec.exceptions[0].{key}:",
               make_artifact(spec=make_spec(exceptions=[without({"when": "a", "what": "b", "money_loss": None}, key)])))
              for key in ("when", "what", "money_loss")),
            *((f"spec.example.{key}:",
               make_artifact(spec=make_spec(example=without({"situation": "a", "steps": ["b"]}, key))))
              for key in ("situation", "steps")),
            *(("spec.example.steps: must have 1 to 5 items",
               make_artifact(spec=make_spec(example={"situation": "a", "steps": ["b"] * n}))) for n in (0, 6)),
            *((f"spec.decisions[0].{key}:", make_artifact(spec=make_spec(decisions=[without(make_decision(), key)])))
              for key in ("id", "topic", "summary", "value", "reason", "source")),
            *((f"checked[0].{key}:", make_artifact(checked=[without({"by": "verifier", "text": "a"}, key)]))
              for key in ("by", "text")),
            *((f"findings[0].{key}:", make_artifact(findings=[without(make_finding(), key)]))
              for key in ("situation", "impact", "cause", "proposed_fix", "decision_ids")),
            ("production_impact:", make_artifact(production_impact="  ")),
            ("pr_title: must be one line", make_artifact(pr_title="a\nb")),
            ("created_at:", make_artifact(created_at="yesterday")),
            ("checked:", make_artifact(checked=[])),
            ("checked[0].by:", make_artifact(checked=[{"by": "author", "text": "a"}])),
            ("unchecked[1]:", make_artifact(unchecked=["a", " "])),
            ("spec.decisions[1].id:", make_artifact(spec=make_spec(decisions=[make_decision(), make_decision()]))),
            (f"{source_where}.kind: must be one of owner, design, external, ai, unknown", source(kind="guess")),
            (f"{source_where}.ref:", source(ref="")),
            (f"{source_where}.url:", source(url="javascript:alert(1)")),
            (f"{source_where}.url:", source(url="https://example.com/a b")),
            (f"{source_where}.date:", source(date="2026-02-30")),
            (f"{source_where}.date:", source(date="20260228")),
            ("findings[0].situation:", finding(situation="")),
            ("findings[0].impact:", finding(impact=None)),
            ("findings[0].decision_ids[0]:", finding(decision_ids=["D9"])),
            ("spec: unknown keys: extra", make_artifact(spec=make_spec(extra=1))),
            ("spec: unknown keys: flow", make_artifact(spec=make_spec(flow=[]))),
            ("spec.example: unknown keys: extra",
             make_artifact(spec=make_spec(example={"situation": "a", "steps": ["b"], "extra": 1}))),
            ("spec.exceptions[0]: unknown keys: extra",
             make_artifact(spec=make_spec(exceptions=[{"when": "a", "what": "b", "extra": 1}]))),
            ("spec.decisions[0]: unknown keys: extra", decision(extra=1)),
            (f"{source_where}: unknown keys: extra", source(extra=1)),
            ("checked[0]: unknown keys: extra", make_artifact(checked=[{"by": "verifier", "text": "a", "extra": 1}])),
            ("findings[0]: unknown keys: extra", finding(extra=1)),
            ("findings[0]: unknown keys: id", finding(id="F1")),
            ("findings[0] and findings[2]: the same skill, file, and summary",
             make_artifact(findings=[make_finding(), make_finding(summary="Other"), make_finding(line=7)])),
        ]
        for expected, artifact in cases:
            with self.subTest(expected=expected):
                error = self.write_rejected(artifact)
                self.assertTrue(error.startswith(expected), error)

    def limited(self, field, text):
        """An artifact whose field of the visible text is text."""
        def spec(**overrides):
            return make_artifact(spec=make_spec(**overrides))

        if field.startswith("findings[0]."):
            return make_artifact(findings=[make_finding(**{field.split(".")[1]: text})])
        return {
            "production_impact": lambda: make_artifact(production_impact=text),
            "before_release": lambda: make_artifact(before_release=text),
            "spec.purpose": lambda: spec(purpose=text),
            "spec.example.situation": lambda: spec(example={"situation": text, "steps": ["a"]}),
            "spec.example.steps[1]": lambda: spec(example={"situation": "a", "steps": ["a", text]}),
            "spec.note": lambda: spec(note=text),
            "spec.exceptions[0].when": lambda: spec(exceptions=[{"when": text, "what": "b", "money_loss": "c"}]),
            "spec.exceptions[0].money_loss": lambda: spec(exceptions=[{"when": "a", "what": "b", "money_loss": text}]),
            "spec.decisions[0].summary": lambda: spec(decisions=[make_decision(summary=text)]),
        }[field]()

    def test_each_visible_text_has_a_limit_that_the_error_names(self):
        for number, (field, limit, rest) in enumerate((
            ("production_impact", 80, "checked"),
            ("before_release", 80, "unchecked"),
            ("spec.purpose", 60, "spec.exceptions or spec.decisions"),
            ("spec.example.situation", 60, "spec.exceptions"),
            ("spec.example.steps[1]", 60, "spec.exceptions"),
            ("spec.note", 80, "spec.exceptions"),
            ("spec.exceptions[0].when", 60, "what"),
            ("spec.exceptions[0].money_loss", 70, "what"),
            ("spec.decisions[0].summary", 60, "value and reason"),
            ("findings[0].summary", 50, "failure_path"),
            ("findings[0].situation", 90, "failure_path"),
            ("findings[0].impact", 70, "failure_path"),
            ("findings[0].cause", 70, "failure_path"),
            ("findings[0].proposed_fix", 70, "failure_path"),
        ), 100):
            with self.subTest(field=field):
                self.assertEqual(
                    self.write_rejected({**self.limited(field, "あ" * (limit + 1)), "pr_number": number}),
                    f"{field}: at most {limit} characters, got {limit + 1}; put the rest in {rest}")
                self.assertEqual(self.write_rejected({**self.limited(field, "a\nb"), "pr_number": number}),
                                 f"{field}: must be one line; put the rest in {rest}")
                self.write_ok({**self.limited(field, "あ" * limit), "pr_number": number})

    def test_what_costs_users_money_says_when(self):
        def row(when, money_loss):
            return make_artifact(spec=make_spec(exceptions=[{"when": when, "what": "b", "money_loss": money_loss}]))

        for when in ("", " \n", None):
            with self.subTest(when=when):
                self.assertEqual(self.write_rejected(row(when, "c")),
                                 "spec.exceptions[0].when: must be a non-empty string")
        self.write_ok(row("a" * 61 + "\nb", None))  # only the folded table shows it

    def test_every_text_that_is_too_long_is_reported_at_once(self):
        error = self.write_rejected(make_artifact(
            production_impact="a" * 81,
            spec=make_spec(purpose="a" * 61, decisions=[make_decision(), make_decision(id="D2", summary="a" * 61)]),
            findings=[make_finding(), make_finding(summary="Other", situation="a" * 143, impact="a\nb")],
        ))
        self.assertEqual([line.split(";")[0] for line in error.splitlines()], [
            "spec.purpose: at most 60 characters, got 61",
            "spec.decisions[1].summary: at most 60 characters, got 61",
            "production_impact: at most 80 characters, got 81",
            "findings[1].situation: at most 90 characters, got 143",
            "findings[1].impact: must be one line",
        ])

    def test_a_long_summary_an_older_artifact_has_is_kept(self):
        long = "The import stops at an empty line " * 5
        self._write_raw_artifact(moody_blues.artifact_filename(REPO, 12, SHA1), make_flow_artifact(
            created_at="2026-12-20T10:00:00Z", findings=[make_finding(), make_finding(summary=long)]))
        again = make_artifact(target_sha=SHA2, findings=[make_finding(summary=long, line=99)])
        again["past_findings"] = [make_past("F1", cause="It is a record", proposed_fix="Skip it")]
        # An older artifact can have line breaks in it, and the copy too.
        copied = {**again, "findings": [make_finding(summary=long.replace("empty line", "empty\nline"))]}
        self.assertEqual(self.write_rejected(copied), "findings[0].title: required, because the summary of the earlier "
                                                      "finding is over its limit or not one line")
        copied["findings"][0]["title"] = "The import stops"
        [finding] = self.write_ok(copied)["findings"]
        self.assertEqual((finding["id"], finding["summary"], finding["title"]), ("F2", long.strip(), "The import stops"))
        # The next one takes the title over, and cannot give another.
        again["past_findings"] = [make_past("F1")]
        renamed = {**again, "target_sha": SHA3, "findings": [make_finding(summary=long, title="Another title")]}
        self.assertEqual(self.write_rejected(renamed), "findings[0].title: leave it out; the finding keeps what was saved "
                                                       "when it was raised")
        for sha, title in (("4444444ddddddd", {}), ("5555555eeeeeee", {"title": "The import stops"})):
            [finding] = self.write_ok({**again, "target_sha": sha, "findings": [make_finding(summary=long, **title)]})["findings"]
            self.assertEqual(finding["title"], "The import stops")
        again["past_findings"] = []
        self.assertIn("findings[0].title: at most 50", self.write_rejected(
            {**again, "pr_number": 14, "findings": [make_finding(title="a" * 51)]}))
        self.assertIn("findings[0].summary: at most 50", self.write_rejected({**again, "pr_number": 13}))
        self.assertIn("findings[0].summary: at most 50", self.write_rejected(
            {**again, "target_sha": SHA3, "findings": [make_finding(summary=long, file="src/other.py")]}))
        self.assertIn("findings[0].impact: at most 70", self.write_rejected(
            {**again, "target_sha": SHA3, "findings": [make_finding(summary=long, impact="a" * 71)]}))

    def test_a_finding_keeps_its_number_across_runs(self):
        def run(sha, day, *summaries, past=()):
            saved = self.write_ok(make_artifact(target_sha=sha, created_at=f"2026-12-{day}T10:00:00Z",
                                                findings=[make_finding(summary=s) for s in summaries],
                                                past_findings=[make_past(i) for i in past]))
            return [(f["id"], f["summary"]) for f in saved["findings"]]

        self.assertEqual(run(SHA1, 20, "First", "Second"), [("F1", "First"), ("F2", "Second")])
        self.assertEqual(run(SHA2, 21, "Third", "Second", past=["F1"]), [("F3", "Third"), ("F2", "Second")])
        self.assertEqual(run(SHA3, 22, "Fourth", "First", past=["F3", "F2"]), [("F4", "Fourth"), ("F1", "First")])

    def test_a_new_artifact_is_always_after_the_saved_ones_so_that_no_number_changes(self):
        self.write_ok(make_artifact(target_sha=SHA1, created_at="2999-12-20T10:00:00Z", findings=[make_finding()]))
        new = make_artifact(target_sha=SHA2, findings=[make_finding(summary="New")], past_findings=[make_past("F1")])
        for not_after in ("2999-12-20T18:59:59+09:00", "2999-12-20T19:00:00+09:00"):
            self.assertIn("created_at: must be after", self.write_rejected({**new, "created_at": not_after}))
        new.pop("created_at", None)
        saved = self.write_ok(new)
        self.assertEqual((saved["created_at"], saved["findings"][0]["id"]), ("2999-12-20T10:00:01Z", "F2"))

    def test_the_report_names_what_an_older_run_found_and_this_one_did_not(self):
        self.write_config(f"repositories:\n  - {REPO}\npublish_pr_artifact: true\n")
        self.write_fixture({"viewer": "alice", "repos": [REPO], "prs": []})
        # Each of the two old runs called its first finding F1.
        for sha, day, summary in ((SHA1, 19, "First"), (SHA2, 20, "Second")):
            self._write_raw_artifact(moody_blues.artifact_filename(REPO, 12, sha), make_flow_artifact(
                target_sha=sha, created_at=f"2026-12-{day}T10:00:00Z", findings=[make_finding(summary=summary)]))
        self.write_ok(make_artifact(target_sha=SHA3, findings=[make_finding(summary="Second", severity="suggestion"),
                                                               make_finding(summary="Third", severity="suggestion")],
                                    past_findings=[make_past("F1", cause="It is a record", proposed_fix="Skip it")]))
        body = json.loads(self.read_call_entries()[0]["stdin"])["body"]
        self.assertIn("過去の指摘は 1 件。", body)
        self.assertIn("### 指摘2. Second\n", body)
        self.assertIn("### 指摘3. Third\n", body)
        past = body[body.index("## 過去の指摘（1件）"):]
        self.assertIn(f"### 指摘1. First\n\n- **見つけた検証**: 2026-12-19 の検証（`{SHA1[:12]}`）。", past)
        self.assertNotIn("This run changed no import", body)
        self.assertIn("\n> Passing '' raises ValueError", past)
        self.assertIn("## 検証の記録（3回）", past)
        self.assertNotIn("Second", past)

    def test_no_earlier_finding_can_be_left_out(self):
        self.write_ok(make_artifact(target_sha=SHA1, findings=[make_finding(summary=s) for s in ("One", "Two", "Three")]))
        for args in ((), ("--review-mode", "full"), ("--review-mode", "incremental", "--previous-sha", SHA1)):
            with self.subTest(args=args):
                self.assertEqual(
                    self.write_rejected(make_artifact(target_sha=SHA2, findings=[make_finding(summary="Two")],
                                                      past_findings=[make_past("F1")]), *args),
                    "past_findings: say what became of every earlier finding that is not in findings; missing:\n  F3 Three")

    def test_past_findings_rejection_names_the_entry(self):
        self.write_ok(make_artifact(target_sha=SHA1, findings=[make_finding(summary="One"), make_finding(summary="Two")]))
        good = make_past("F1", status="resolved", checked_by="verifier")
        for entry, error in (
            ({**good, "id": "F9"}, "past_findings[0].id: must be the number of an earlier finding (F1, F2), got 'F9'"),
            ({**good, "id": "F2"}, "past_findings[0]: F2 is in findings, so leave it out here"),
            ({**good, "status": "fixed"}, "past_findings[0].status: must be one of resolved, remains, not_checked"),
            ({**good, "checked_by": None}, "past_findings[0].checked_by: must be one of verifier, pr_test, code_read"),
            ({**good, "status": "not_checked"}, "past_findings[0].checked_by: must be null when status is not_checked"),
            (without(good, "status_note"), "past_findings[0].status_note: must be a non-empty string"),
            ({**good, "status_note": "a" * 71}, "past_findings[0].status_note: at most 70 characters, got 71"),
            ({**good, "severity": "blocking"}, "past_findings[0]: unknown keys: severity"),
        ):
            with self.subTest(error=error):
                self.assertTrue(self.write_rejected(make_artifact(
                    target_sha=SHA2, findings=[make_finding(summary="Two")], past_findings=[entry])).startswith(error))
        self.assertIn("duplicate id 'F1'", self.write_rejected(make_artifact(
            target_sha=SHA2, findings=[make_finding(summary="Two")], past_findings=[good, good])))

    def test_what_a_finding_was_raised_with_cannot_be_written_over(self):
        self.write_config(f"repositories:\n  - {REPO}\npublish_pr_artifact: true\n")
        self.write_fixture({"viewer": "alice", "repos": [REPO], "prs": []})

        def spec(topic):
            return make_spec(decisions=[make_decision(topic=topic, summary=topic)])

        self.write_ok(make_artifact(target_sha=SHA1, spec=spec("Retry count"), findings=[make_finding(decision_ids=["D1"])]))
        # D1 is another decision now.
        later = make_artifact(target_sha=SHA2, spec=spec("Mail language"))
        texts = {"title": "It works", "situation": "Never", "impact": "None", "cause": "Nothing", "proposed_fix": "Done",
                 "decision_ids": []}
        self.assertEqual(
            self.write_rejected({**later, "past_findings": [make_past("F1", **texts)]}).splitlines(),
            [f"past_findings[0].{key}: leave it out; the finding keeps what was saved when it was raised" for key in texts])
        # The words it has are no other words. They are not saved again.
        same = {**without(make_finding(), "skill", "severity", "file", "line", "summary", "failure_path"),
                "title": make_finding()["summary"], "decision_ids": ["D1"]}
        self.assertEqual(set(same), set(texts))
        sections = []
        for sha, entry in ((SHA2, make_past("F1", status="resolved", checked_by="verifier", **same)),
                           (SHA3, make_past("F1", status="remains", checked_by="code_read", status_note="It is back"))):
            saved = self.write_ok({**later, "target_sha": sha, "past_findings": [entry]})
            [kept] = saved["past_findings"]
            self.assertEqual(kept, {**without(entry, *texts), "fingerprint": kept["fingerprint"]})
            self.assertEqual((saved["verdict"], saved["findings"]), ("pass", []))
            body = json.loads(self.read_call_entries()[-1]["stdin"])["body"]
            sections.append(body[body.index("## 過去の指摘"):body.index("## 検証の記録")])
        self.assertEqual(sections[0], sections[1])
        self.assertIn("- **もとの決めごと**: Retry count（オーナーが決めた）\n", sections[0])
        self.assertIn("- **原因**: An empty line is read as a record\n", sections[0])
        self.assertIn("status: must be one of", self.write_rejected(
            {**later, "target_sha": "4444444ddddddd", "past_findings": [{"id": "F1"}]}))

    def test_what_an_old_finding_lacks_can_be_written_once(self):
        self._write_raw_artifact(moody_blues.artifact_filename(REPO, 12, SHA1), make_old_artifact(
            created_at="2026-12-20T10:00:00Z", findings=[make_finding(summary="a" * 51)]))
        texts = {"title": "It stops", "situation": "A line is empty", "impact": "It stops", "cause": "It is a record",
                 "proposed_fix": "Skip it"}
        spec = make_spec(decisions=[make_decision()])

        def write(sha, **fields):
            return make_artifact(target_sha=sha, spec=spec, past_findings=[make_past("F1", **fields)])

        def printed():
            [found] = json.loads(self.run_script("state.py", "earlier-findings", REPO, "12").stdout)
            return {key: found[key] for key in (*texts, "decisions")}

        for fields, error in (
            ({"title": "a" * 51}, "title: at most 50 characters, got 51"),
            ({"situation": "a" * 91}, "situation: at most 90 characters, got 91"),
            ({"impact": "a" * 71}, "impact: at most 70 characters, got 71"),
            ({"cause": "a" * 71}, "cause: at most 70 characters, got 71"),
            ({"proposed_fix": "a\nb"}, "proposed_fix: must be one line"),
            ({"decision_ids": ["D9"]}, "decision_ids[0]: must be the id of a spec decision"),
        ):
            self.assertTrue(self.write_rejected(write(SHA2, **{**texts, **fields})).startswith(f"past_findings[0].{error}"))
        self.assertEqual(printed(), {**dict.fromkeys(texts), "decisions": None})
        # Nobody has to name a decision, and a later run still may.
        [entry] = self.write_ok(write(SHA2, **texts))["past_findings"]
        self.assertEqual({key: entry[key] for key in texts}, texts)
        self.assertEqual(printed(), {**texts, "decisions": None})
        [entry] = self.write_ok(write(SHA3, decision_ids=["D1"]))["past_findings"]
        self.assertEqual((entry["decision_ids"], "title" in entry), (["D1"], False))
        self.assertEqual(printed(), {**texts, "decisions": {"D1": "Retry count"}})
        self.assertEqual(
            self.write_rejected(write("4444444ddddddd", cause="Another", decision_ids=[])).splitlines(),
            [f"past_findings[0].{key}: leave it out; the finding keeps what was saved when it was raised"
             for key in ("cause", "decision_ids")])

    def test_a_text_saved_when_it_had_no_limit_stays_as_it_is(self):
        self._write_raw_artifact(moody_blues.artifact_filename(REPO, 12, SHA1), make_flow_artifact(
            created_at="2026-12-20T10:00:00Z", findings=[make_finding(situation="a" * 143)]))
        shorter = make_past("F1", situation="Shorter", cause="It is a record", proposed_fix="Skip it")
        self.assertIn("past_findings[0].situation: leave it out", self.write_rejected(
            make_artifact(target_sha=SHA2, past_findings=[shorter])))
        self.write_ok(make_artifact(target_sha=SHA2, past_findings=[without(shorter, "situation")]))

    def test_a_copy_of_the_same_commit_does_not_stop_the_report(self):
        self.write_config(f"repositories:\n  - {REPO}\npublish_pr_artifact: true\n")
        self.write_fixture({"viewer": "alice", "repos": [REPO], "prs": []})
        self._write_raw_artifact("old-copy.json", make_old_artifact(
            target_sha=SHA1, created_at="2026-12-20T10:00:00Z", findings=[make_finding(summary="One\ntwo", severity=["odd"])]))
        artifact = make_artifact(target_sha=SHA1, past_findings=[make_past("F1", situation="S", impact="I", cause="C", proposed_fix="P")])
        # A summary with a line break is no title, and the message is one line for each finding.
        self.assertIn("past_findings[0].title: required", self.write_rejected(artifact))
        self.assertTrue(self.write_rejected({**artifact, "past_findings": []}).endswith("missing:\n  F1 One two"))
        artifact["past_findings"][0]["title"] = "T"
        self.write_ok(artifact)
        self.assertIn("### 指摘1. T\n", json.loads(self.read_call_entries()[0]["stdin"])["body"])

    def test_a_run_without_skills_lists_every_past_finding_and_claims_no_check(self):
        self.write_ok(make_artifact(target_sha=SHA1, findings=[make_finding(summary="One"), make_finding(summary="Two")]))
        clean = make_artifact(target_sha=SHA2, skills_run=[])
        review = ("--review-mode", "incremental", "--previous-sha", SHA1)
        for claim in ({"status": "resolved"}, {"checked_by": "verifier"}, {"status_note": "Looked"}):
            self.assertIn("this run checked nothing", self.write_rejected(
                {**clean, "past_findings": [{"id": "F1", **claim}]}, *review))
        self.assertEqual([(e["id"], e["status"], e["checked_by"], e["status_note"])
                          for e in self.write_ok(clean, *review)["past_findings"]],
                         [("F1", "not_checked", None, None), ("F2", "not_checked", None, None)])

    def test_earlier_findings_prints_what_is_saved_and_what_is_missing(self):
        long = "The import stops at an empty line " * 5
        self._write_raw_artifact(moody_blues.artifact_filename(REPO, 12, SHA1), make_old_artifact(
            created_at="2026-12-20T10:00:00Z", findings=[make_finding(summary=long)]))
        self.write_ok(make_artifact(target_sha=SHA2, created_at="2026-12-21T10:00:00Z", findings=[make_finding()],
                                    past_findings=[make_past("F1", status="remains", checked_by="pr_test", title="T",
                                                             situation="S", impact="I", cause="C", proposed_fix="P")]))
        self._write_raw_artifact(moody_blues.artifact_filename(REPO, 13, SHA1), make_old_artifact(
            pr_number=13, created_at="2026-12-20T10:00:00Z", findings=[make_finding(summary=long)]))

        def printed(number):
            return json.loads(self.run_script("state.py", "earlier-findings", REPO, number).stdout)

        self.assertEqual([f["found_in"]["target_sha"] for f in printed("12")], [SHA1, SHA2])
        keys = ("id", "summary", "title", "situation", "impact", "cause", "proposed_fix", "last_status")
        status = {"target_sha": SHA2, "status": "remains", "checked_by": "pr_test",
                  "status_note": "This run changed no import"}
        new = make_finding()
        self.assertEqual([[f[k] for k in keys] for f in printed("12")], [
            ["F1", long, "T", "S", "I", "C", "P", status],
            ["F2", new["summary"], new["summary"], new["situation"], new["impact"], new["cause"],
             new["proposed_fix"], None]])
        self.assertEqual([[f[k] for k in keys] for f in printed("13")], [["F1", long, *[None] * 6]])
        self.assertEqual(self.run_script("state.py", "earlier-findings", REPO).returncode, 2)
        self.assertEqual(self.run_script("state.py", "earlier-findings", "bad repo", "12").returncode, 2)

    def test_clean_merge_inherits_the_report_fields(self):
        first = make_artifact(
            spec=make_spec(decisions=[make_decision()]),
            before_release="Import one real file.",
            unchecked=["Files over 1 GB"],
            findings=[make_finding(decision_ids=["D1"])],
        )
        self.write_ok(first)
        clean_merge = without(
            make_artifact(target_sha=SHA2, skills_run=[]), "spec", "production_impact", "before_release", "checked",
            "unchecked",
        )
        review = ("--review-mode", "incremental", "--previous-sha", SHA1.upper())
        self.assertTrue(self.write_rejected(without(clean_merge, "pr_title"), *review).startswith("pr_title:"))
        saved = self.write_ok(clean_merge, *review)
        for key in ("spec", "production_impact", "before_release", "checked", "unchecked"):
            self.assertEqual(saved[key], first[key])
        self.assertEqual(saved["findings"], [])

    def test_incremental_run_inherits_only_the_spec_and_the_impact(self):
        first = make_artifact(spec=make_spec(decisions=[make_decision()]))
        self.write_ok(first)
        review = ("--review-mode", "incremental", "--previous-sha", SHA1)
        second = without(
            make_artifact(target_sha=SHA2, findings=[make_finding(decision_ids=["D1"])]), "spec", "production_impact",
        )
        past = [make_past("F1")]
        for key in ("before_release", "checked", "unchecked"):
            self.assertTrue(self.write_rejected(without(second, key), *review).startswith(f"{key}:"))

        saved = self.write_ok(second, *review)
        self.assertEqual(saved["spec"], first["spec"])
        self.assertEqual(saved["production_impact"], first["production_impact"])

        # What the artifact states wins over the previous one, and the next run inherits from its own previous_sha.
        third = without(make_artifact(target_sha="3333333ccccccc", production_impact="Changed.", past_findings=past),
                        "spec")
        self.assertEqual(self.write_ok(third, *review)["production_impact"], "Changed.")
        fourth = without(make_artifact(target_sha="4444444ddddddd", past_findings=past), "production_impact")
        self.assertEqual(self.write_ok(fourth, *review)["production_impact"], first["production_impact"])

    def test_full_run_inherits_nothing(self):
        self.write_ok(make_artifact())
        error = self.write_rejected(without(make_artifact(target_sha=SHA2), "spec"), "--review-mode", "full")
        self.assertTrue(error.startswith("spec:"), error)

    def test_inheritance_error_says_what_the_previous_artifact_lacks(self):
        review = ("--review-mode", "incremental", "--previous-sha", SHA1)
        spec_missing = without(make_artifact(target_sha=SHA2), "spec")
        # Only another PR and another repository have an artifact for previous_sha.
        self.write_ok(make_artifact(pr_number=13))
        self.write_ok(make_artifact(repo=OTHER_REPO))
        self.assertIn(f"spec: required; the previous artifact {SHA1} is not saved",
                      self.write_rejected(spec_missing, *review))

        self._write_raw_artifact(
            moody_blues.artifact_filename(REPO, 12, SHA1), make_old_artifact(created_at="2026-12-20T10:00:00Z"),
        )
        self.assertIn(f"spec: required; the previous artifact {SHA1} has no spec, so write spec in this",
                      self.write_rejected(spec_missing, *review))
        clean_merge = {**make_old_artifact(target_sha=SHA2, skills_run=[]), "pr_title": "Accept empty lines"}
        self.assertIn("has no spec, production_impact, before_release, checked, unchecked, so write spec,",
                      self.write_rejected(clean_merge, *review))
        self.write_ok(make_artifact(target_sha=SHA2), *review)

    def test_a_previous_artifact_in_an_older_shape_gives_nothing_but_keeps_its_history(self):
        self.write_config(f"repositories:\n  - {REPO}\npublish_pr_artifact: true\n")
        self.write_fixture({"viewer": "alice", "repos": [REPO], "prs": []})
        self._write_raw_artifact(moody_blues.artifact_filename(REPO, 12, SHA1), make_flow_artifact(
            created_at="2026-12-20T10:00:00Z", production_impact="a" * 81, findings=[make_finding()]))
        review = ("--review-mode", "incremental", "--previous-sha", SHA1)
        clean_merge = make_artifact(target_sha=SHA2, skills_run=[])
        self.assertEqual(
            self.write_rejected(without(clean_merge, "spec", "production_impact", "before_release", "checked"), *review),
            f"spec, production_impact, before_release: required; the previous artifact {SHA1} has no before_release and "
            "was saved in an older shape (spec: unknown keys: flow; production_impact: at most 80 characters, got 81; "
            "put the rest in checked), so write spec, production_impact, before_release in this artifact")

        # Nothing was checked, but the old finding has no cause and no fix to show yet.
        self.assertEqual(self.write_rejected(without(clean_merge, "checked"), *review).splitlines(), [
            f"past_findings (F1).{key}: required, because no earlier artifact has one" for key in ("cause", "proposed_fix")])
        clean_merge["past_findings"] = [{"id": "F1", "cause": "It is a record", "proposed_fix": "Skip it"}]
        saved = self.write_ok(without(clean_merge, "checked"), *review)
        self.assertEqual(saved["checked"], make_artifact()["checked"])
        body = json.loads(self.read_call_entries()[0]["stdin"])["body"]
        self.assertIn("### 指摘1. Unhandled empty input\n", body)

    def test_old_artifacts_keep_their_history_row_and_findings(self):
        self.write_config(f"repositories:\n  - {REPO}\npublish_pr_artifact: true\n")
        self.write_fixture({"viewer": "alice", "repos": [REPO], "prs": []})
        old = make_old_artifact(created_at="2026-12-20T10:00:00Z", findings=[make_finding()], verdict="fail")
        self._write_raw_artifact(moody_blues.artifact_filename(REPO, 12, SHA1), old)
        review = ("--review-mode", "incremental", "--previous-sha", SHA1)
        new = make_artifact(target_sha=SHA2, created_at="2026-12-21T10:00:00Z", past_findings=[make_past("F1")])
        self.assertEqual(self.write_rejected(new, *review).splitlines(), [
            f"past_findings[0].{key}: required, because no earlier artifact has one"
            for key in ("situation", "impact", "cause", "proposed_fix")])
        new["past_findings"] = [make_past("F1", situation="A line is empty", impact="It stops", cause="It is a record",
                                          proposed_fix="Skip it")]
        self.write_ok(new, *review)
        body = json.loads(self.read_call_entries()[0]["stdin"])["body"]
        self.assertIn(
            f"| 2026-12-20 10:00 UTC | `{SHA1[:12]}` | - | 不合格 | 1 | 0 |\n", body)
        self.assertIn("- **いつ起きるか**: A line is empty\n", body)
        self.assertEqual(json.loads(self.run_script("state.py", "show-artifact", REPO, "12", SHA1).stdout), old)
        self.assertIn(old, json.loads(self.run_script("state.py", "list-artifacts", "--pr", "12").stdout))

    def test_precheck_reads_old_artifacts(self):
        self.seed_seen()
        self._write_raw_artifact(
            moody_blues.artifact_filename(REPO, 12, SHA1), make_old_artifact(created_at="2026-12-20T10:00:00Z"),
        )
        self.write_fixture({"viewer": "alice", "repos": [REPO], "prs": [pr_node(12, sha=SHA1)]})
        r = self.run_script("precheck.py")
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertIn("nothing to do", r.stdout)

        self.write_fixture({"viewer": "alice", "repos": [REPO], "prs": [pr_node(12, sha=SHA2)]})
        r = self.run_script("precheck.py")
        self.assertEqual(r.returncode, 0, r.stderr)
        pr = json.loads(r.stdout)["prs"][0]
        self.assertEqual((pr["review_mode"], pr["previous_sha"]), ("incremental", SHA1))


if __name__ == "__main__":
    unittest.main()
