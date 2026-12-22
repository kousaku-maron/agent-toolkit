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
        "value": "3 times",
        "reason": "The upstream recovers within seconds",
        "source": {"kind": "owner", "ref": "Review comment"},
    }
    base.update(overrides)
    return base


def make_spec(**overrides):
    base = {"purpose": "Imports no longer stop at an empty line.", "flow": [], "decisions": []}
    base.update(overrides)
    return base


def make_artifact(**overrides):
    base = {
        "schema_version": 1,
        "repo": REPO,
        "pr_number": 12,
        "target_sha": SHA1,
        "skills_run": ["interrogate"],
        "verdict": "pass",
        "spec": make_spec(),
        "production_impact": "No customer uses the import yet.",
        "checked": [{"by": "verifier", "text": "Imported a file with an empty line"}],
        "unchecked": [],
        "findings": [],
    }
    base.update(overrides)
    return base


def without(data, *keys):
    return {key: value for key, value in data.items() if key not in keys}


def make_old_artifact(**overrides):
    """An artifact saved before the report fields existed."""
    old = without(make_artifact(**overrides), "spec", "production_impact", "checked", "unchecked")
    old["findings"] = [without(f, "situation", "impact", "decision_ids") for f in old["findings"]]
    return old


def make_finding(**overrides):
    base = {
        "id": "F1",
        "skill": "interrogate",
        "severity": "blocking",
        "file": "src/app.py",
        "line": 42,
        "summary": "Unhandled empty input",
        "situation": "The imported file has an empty line",
        "impact": "The import stops halfway",
        "failure_path": "Passing '' raises ValueError in parse_item()",
        "decision_ids": [],
    }
    base.update(overrides)
    return base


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
                make_finding(id="F1", failure_path="   "),
                make_finding(id="F2", failure_path=None),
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
        raw2 = make_artifact(pr_number=12, target_sha=SHA2, verdict="pass", findings=[make_finding()])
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
        self.assertEqual(json.loads(self.run_script("state.py", "list-artifacts").stdout), [])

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
                    id="F1",
                    skill="interrogate",
                    severity="blocking",
                    file="src/a|b.py",
                    line=12,
                    summary="Bad | summary",
                    failure_path="POST /x -> 500\nboom",
                    decision_ids=["D1"],
                ),
                make_finding(
                    id="F2",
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
        self.assertIn("**結果: マージ前に対応を決める指摘が 1 件**（提案 1 件）。", body)
        self.assertIn("No customer uses the import yet.", body)
        self.assertIn(f"- 対象のコミット: `{SHA2.lower()}`", body)
        self.assertIn(f"- 範囲: 前回からの差分（前回: `{SHA1.lower()}`）", body)
        self.assertIn("- 使った検証: interrogate（壊れる条件を探す検証）、thermos（コード全体の厳しいレビュー）", body)
        self.assertIn(r"| Retries \| backoff<br>per call | 3 \| 5 | Upstream<br>limit |", body)
        self.assertIn("場所: `src/a|b.py:12`", body)
        self.assertIn("> POST /x -> 500\n> boom", body)
        self.assertIn("場所: `src/c.py`\n", body)
        self.assertIn("### F1. Bad | summary", body)
        self.assertIn("- **関係する決めごと**: Retries | backoff", body)
        self.assertNotIn("Raw JSON", body)
        self.assertNotIn('"id": "F1"', body)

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

    def test_write_artifact_publish_includes_verification_history_table(self):
        self.write_config(f"repositories:\n  - {REPO}\npublish_pr_artifact: true\n")
        self.write_fixture({"viewer": "alice", "repos": [REPO], "prs": []})

        art1 = make_artifact(
            pr_number=60,
            target_sha=SHA1,
            created_at="2026-12-20T10:00:00Z",
            review_mode="full",
            previous_sha=None,
            skills_run=["interrogate"],
            verdict="pass",
            findings=[],
        )
        r1 = self.run_script("state.py", "write-artifact", stdin_text=json.dumps(art1))
        self.assertEqual(r1.returncode, 0, r1.stderr)
        self.assertTrue(json.loads(r1.stdout)["pr_artifact_published"])

        art2 = make_artifact(
            pr_number=60,
            target_sha=SHA2,
            created_at="2026-12-21T12:00:00Z",
            review_mode="incremental",
            previous_sha=SHA1,
            skills_run=["interrogate", "thermos"],
            verdict="fail",
            findings=[
                make_finding(id="F1", severity="blocking", failure_path="POST /x crashes"),
                make_finding(id="F2", severity="suggestion", failure_path=""),
            ],
        )
        r2 = self.run_script("state.py", "write-artifact", stdin_text=json.dumps(art2))
        self.assertEqual(r2.returncode, 0, r2.stderr)
        self.assertTrue(json.loads(r2.stdout)["pr_artifact_published"])

        entries = self.read_call_entries()
        self.assertEqual(len(entries), 2)
        self.assertEqual(
            entries[1]["argv"],
            ["api", "--method", "PUT", f"/repos/{REPO}/pulls/60/artifacts/verification-report", "--input", "-"],
        )
        body = json.loads(entries[1]["stdin"])["body"]

        self.assertLess(body.index("## 指摘"), body.index("## 過去のコミットの検証"))
        expected_table = "\n".join(
            [
                "## 過去のコミットの検証",
                "",
                "| 検証した日時 | コミット | 範囲 | マージ前に対応 | 提案 | 使った検証 |",
                "| --- | --- | --- | --- | --- | --- |",
                f"| 2026-12-21T12:00:00Z | `{SHA2[:12]}`（今回） | 前回からの差分 | 1 | 1 | interrogate, thermos |",
                f"| 2026-12-20T10:00:00Z | `{SHA1[:12]}` | PR 全体 | 0 | 0 | interrogate |",
            ]
        )
        self.assertIn(expected_table, body)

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
        history_section = body[body.index("## 過去のコミットの検証"):]
        rows = [line for line in history_section.splitlines() if line.startswith("| 20")]
        self.assertEqual(len(rows), 2)
        self.assertIn(f"`{SHA2[:12]}`（今回）", rows[0])
        self.assertIn("なし", rows[0])
        self.assertIn(f"`{SHA1[:12]}`", rows[1])
        self.assertNotIn("aaaaaaa99999", history_section)

    def test_list_pr_artifacts_orders_utc_desc_and_filename_desc(self):
        art_dir = os.path.join(self.home, "state", "verifications")
        os.makedirs(art_dir, exist_ok=True)
        sha_z = "11111111111111"
        sha_plus9 = "22222222222222"
        sha_plus0 = "33333333333333"
        sha_tie_a = "44444444444444"
        sha_tie_z = "55555555555555"

        # 2026-12-20T19:00:00+09:00 == 2026-12-20T10:00:00Z (oldest)
        # 2026-12-20T10:05:00Z (middle)
        # 2026-12-20T10:10:00+00:00 (newest, tie broken by filename descending)
        self._write_raw_artifact("file_z.json", make_artifact(pr_number=80, target_sha=sha_plus9, created_at="2026-12-20T19:00:00+09:00"))
        self._write_raw_artifact("file_m.json", make_artifact(pr_number=80, target_sha=sha_z, created_at="2026-12-20T10:05:00Z"))
        self._write_raw_artifact("a_tie.json", make_artifact(pr_number=80, target_sha=sha_tie_a, created_at="2026-12-20T10:10:00+00:00"))
        self._write_raw_artifact("z_tie.json", make_artifact(pr_number=80, target_sha=sha_tie_z, created_at="2026-12-20T10:10:00Z"))
        self._write_raw_artifact("file_b.json", make_artifact(pr_number=80, target_sha=sha_plus0, created_at="2026-12-20T10:06:00+00:00"))

        items = moody_blues.list_pr_artifacts(art_dir, REPO, 80)
        self.assertEqual(
            [item["target_sha"] for item in items],
            [sha_tie_z, sha_tie_a, sha_plus0, sha_z, sha_plus9],
        )

    def test_write_artifact_publish_includes_previous_findings_three_rounds(self):
        self.write_config(f"repositories:\n  - {REPO}\npublish_pr_artifact: true\n")
        self.write_fixture({"viewer": "alice", "repos": [REPO], "prs": []})

        art1 = make_artifact(
            pr_number=90,
            target_sha=SHA1,
            created_at="2026-12-20T10:00:00Z",
            review_mode="full",
            previous_sha=None,
            skills_run=["interrogate"],
            verdict="fail",
            findings=[
                make_finding(
                    id="F1",
                    skill="interrogate",
                    severity="blocking",
                    file="src/a.py",
                    line=42,
                    summary="First bug",
                    failure_path="POST /a fails",
                ),
                make_finding(
                    id="F2",
                    skill="thermos",
                    severity="suggestion",
                    file="src/b.py",
                    line=None,
                    summary="Minor nit",
                    failure_path="",
                ),
            ],
        )
        r1 = self.run_script("state.py", "write-artifact", stdin_text=json.dumps(art1))
        self.assertEqual(r1.returncode, 0, r1.stderr)
        self.assertTrue(json.loads(r1.stdout)["pr_artifact_published"])

        art2 = make_artifact(
            pr_number=90,
            target_sha=SHA2,
            created_at="2026-12-21T11:00:00Z",
            review_mode="incremental",
            previous_sha=SHA1,
            skills_run=["interrogate"],
            verdict="fail",
            findings=[
                make_finding(
                    id="F3",
                    skill="interrogate",
                    severity="blocking",
                    file="src/c.py",
                    line=10,
                    summary="Second bug",
                    failure_path="GET /c crashes",
                ),
            ],
        )
        r2 = self.run_script("state.py", "write-artifact", stdin_text=json.dumps(art2))
        self.assertEqual(r2.returncode, 0, r2.stderr)
        self.assertTrue(json.loads(r2.stdout)["pr_artifact_published"])

        sha3 = "3333333333333333333333333333333333333333"
        art3 = make_artifact(
            pr_number=90,
            target_sha=sha3,
            created_at="2026-12-22T12:00:00Z",
            review_mode="incremental",
            previous_sha=SHA2,
            skills_run=["interrogate"],
            verdict="pass",
            findings=[],
        )
        r3 = self.run_script("state.py", "write-artifact", stdin_text=json.dumps(art3))
        self.assertEqual(r3.returncode, 0, r3.stderr)
        self.assertTrue(json.loads(r3.stdout)["pr_artifact_published"])

        entries = self.read_call_entries()
        self.assertEqual(len(entries), 3)

        body1 = json.loads(entries[0]["stdin"])["body"]
        self.assertNotIn("過去の指摘", body1)

        body3 = json.loads(entries[2]["stdin"])["body"]
        self.assertLess(body3.index("## 過去のコミットの検証"), body3.index("<summary>過去の指摘</summary>"))
        expected_table = "\n".join(
            [
                "<summary>過去の指摘</summary>",
                "",
                "| コミット | ID | 重さ | 場所 | 内容 | 再現の細部 |",
                "| --- | --- | --- | --- | --- | --- |",
                f"| `{SHA2[:12]}` | F3 | マージ前に対応を決める | `src/c.py:10` | Second bug | GET /c crashes |",
                f"| `{SHA1[:12]}` | F1 | マージ前に対応を決める | `src/a.py:42` | First bug | POST /a fails |",
                f"| `{SHA1[:12]}` | F2 | 提案 | `src/b.py` | Minor nit | - |",
            ]
        )
        self.assertIn(expected_table, body3)

    def write_ok(self, artifact, *args):
        r = self.run_script("state.py", "write-artifact", *args, stdin_text=json.dumps(artifact))
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def write_rejected(self, artifact, *args):
        r = self.run_script("state.py", "write-artifact", *args, stdin_text=json.dumps(artifact))
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertNotIn("Traceback", r.stderr)
        return r.stderr.strip()

    def test_report_fields_are_saved_as_written(self):
        spec = make_spec(
            flow=[{"when": "A file is uploaded", "what": "Each line becomes a record"}],
            decisions=[
                make_decision(id="D1", source={
                    "kind": "owner", "ref": "Review comment", "url": "https://example.com/c/1", "date": "2026-02-28",
                }),
                make_decision(id="D2", source={"kind": "unknown", "ref": "No record found"}),
            ],
        )
        artifact = make_artifact(
            spec=spec,
            checked=[{"by": "verifier", "text": "Ran the import"}, {"by": "pr_test", "text": "Empty file"}],
            unchecked=["Files over 1 GB"],
            findings=[make_finding(decision_ids=["D2", "D1"])],
        )
        self.write_ok(artifact)
        shown = json.loads(self.run_script("state.py", "show-artifact", REPO, "12", SHA1).stdout)
        for key in ("spec", "production_impact", "checked", "unchecked", "findings"):
            self.assertEqual(shown[key], artifact[key])

    def test_report_fields_accept_an_empty_flow_decisions_and_unchecked(self):
        saved = self.write_ok(make_artifact())
        self.assertEqual((saved["spec"]["flow"], saved["spec"]["decisions"], saved["unchecked"]), ([], [], []))

    def test_report_fields_rejection_names_the_field(self):
        def decision(**overrides):
            return make_artifact(spec=make_spec(decisions=[make_decision(**overrides)]))

        def source(**overrides):
            return decision(source={"kind": "owner", "ref": "Review comment", **overrides})

        def finding(**overrides):
            return make_artifact(findings=[make_finding(**overrides)])

        source_where = "spec.decisions[0].source"
        cases = [
            *((f"{key}:", without(make_artifact(), key)) for key in ("spec", "production_impact", "checked", "unchecked")),
            *((f"spec.{key}:", make_artifact(spec=without(make_spec(), key))) for key in ("purpose", "flow", "decisions")),
            *((f"spec.flow[0].{key}:", make_artifact(spec=make_spec(flow=[without({"when": "a", "what": "b"}, key)])))
              for key in ("when", "what")),
            *((f"spec.decisions[0].{key}:", make_artifact(spec=make_spec(decisions=[without(make_decision(), key)])))
              for key in ("id", "topic", "value", "reason", "source")),
            *((f"checked[0].{key}:", make_artifact(checked=[without({"by": "verifier", "text": "a"}, key)]))
              for key in ("by", "text")),
            *((f"findings[0].{key}:", make_artifact(findings=[without(make_finding(), key)]))
              for key in ("situation", "impact", "decision_ids")),
            ("production_impact:", make_artifact(production_impact="  ")),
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
            ("spec.flow[0]: unknown keys: extra",
             make_artifact(spec=make_spec(flow=[{"when": "a", "what": "b", "extra": 1}]))),
            ("spec.decisions[0]: unknown keys: extra", decision(extra=1)),
            (f"{source_where}: unknown keys: extra", source(extra=1)),
            ("checked[0]: unknown keys: extra", make_artifact(checked=[{"by": "verifier", "text": "a", "extra": 1}])),
            ("findings[0]: unknown keys: extra", finding(extra=1)),
        ]
        for expected, artifact in cases:
            with self.subTest(expected=expected):
                error = self.write_rejected(artifact)
                self.assertTrue(error.startswith(expected), error)

    def test_clean_merge_inherits_the_report_fields(self):
        first = make_artifact(
            spec=make_spec(decisions=[make_decision()]),
            unchecked=["Files over 1 GB"],
            findings=[make_finding(decision_ids=["D1"])],
        )
        self.write_ok(first)
        clean_merge = without(
            make_artifact(target_sha=SHA2, skills_run=[]), "spec", "production_impact", "checked", "unchecked",
        )
        saved = self.write_ok(clean_merge, "--review-mode", "incremental", "--previous-sha", SHA1.upper())
        for key in ("spec", "production_impact", "checked", "unchecked"):
            self.assertEqual(saved[key], first[key])
        self.assertEqual(saved["findings"], [])

    def test_incremental_run_inherits_only_the_spec_and_the_impact(self):
        first = make_artifact(spec=make_spec(decisions=[make_decision()]))
        self.write_ok(first)
        review = ("--review-mode", "incremental", "--previous-sha", SHA1)
        second = without(
            make_artifact(target_sha=SHA2, findings=[make_finding(decision_ids=["D1"])]), "spec", "production_impact",
        )
        for key in ("checked", "unchecked"):
            self.assertTrue(self.write_rejected(without(second, key), *review).startswith(f"{key}:"))

        saved = self.write_ok(second, *review)
        self.assertEqual(saved["spec"], first["spec"])
        self.assertEqual(saved["production_impact"], first["production_impact"])

        # What the artifact states wins over the previous one, and the next run inherits from its own previous_sha.
        third = without(make_artifact(target_sha="3333333ccccccc", production_impact="Changed."), "spec")
        self.assertEqual(self.write_ok(third, *review)["production_impact"], "Changed.")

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
        self.assertIn(f"spec: required; the previous artifact {SHA1} has no spec, so write it",
                      self.write_rejected(spec_missing, *review))
        clean_merge = make_old_artifact(target_sha=SHA2, skills_run=[])
        self.assertIn("has no spec, production_impact, checked, unchecked, so write it",
                      self.write_rejected(clean_merge, *review))
        self.write_ok(make_artifact(target_sha=SHA2), *review)

    def test_old_artifacts_keep_their_history_row_and_findings(self):
        self.write_config(f"repositories:\n  - {REPO}\npublish_pr_artifact: true\n")
        self.write_fixture({"viewer": "alice", "repos": [REPO], "prs": []})
        old = make_old_artifact(created_at="2026-12-20T10:00:00Z", findings=[make_finding()], verdict="fail")
        self._write_raw_artifact(moody_blues.artifact_filename(REPO, 12, SHA1), old)
        self.write_ok(
            make_artifact(target_sha=SHA2, created_at="2026-12-21T10:00:00Z"),
            "--review-mode", "incremental", "--previous-sha", SHA1,
        )
        body = json.loads(self.read_call_entries()[0]["stdin"])["body"]
        self.assertIn(f"| 2026-12-20T10:00:00Z | `{SHA1[:12]}` | - | 1 | 0 | interrogate |", body)
        self.assertIn(
            f"| `{SHA1[:12]}` | F1 | マージ前に対応を決める | `src/app.py:42` | Unhandled empty input "
            "| Passing '' raises ValueError in parse_item() |",
            body,
        )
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
