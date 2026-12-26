"""Tests for orca/lib/bot_config_api.py."""
from __future__ import annotations

import base64
import gzip
import hashlib
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest

LIB_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
SCRIPT = os.path.join(LIB_DIR, "bot_config_api.py")
sys.path[:0] = [LIB_DIR, os.path.join(LIB_DIR, "..", "automations", "moody-blues", "scripts")]
import moody_blues  # noqa: E402
from yaml_subset import parse_yaml  # noqa: E402

FRAME_BEGIN = "<<<ORCA_BOT_CONFIG_BEGIN>>>"
FRAME_END = "<<<ORCA_BOT_CONFIG_END>>>"

CRAZY_DIAMOND_SAMPLE = """# top comment
repositories:
  - example-org/example-app

actions:
  conflict: fix
  ci_failed: fix
  comment: triage_fix

max_parallel_workers: 2

# worker_models:
#   default:
#     claude:
#       model: commented-out
"""

AEROSMITH_SAMPLE = """# aerosmith comment
repository: "example-org/example-app"
max_parallel_workers: 2

# trailing comment
"""


def _write(path: str, text: str, mode: int | None = None) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(text)
    if mode is not None:
        os.chmod(path, mode)


def _read(path: str) -> str:
    with open(path, encoding="utf-8", newline="") as f:
        return f.read()


def _sha256_file(path: str) -> str:
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def _decode_framed(stdout: str) -> dict:
    start = stdout.index(FRAME_BEGIN) + len(FRAME_BEGIN)
    end = stdout.index(FRAME_END, start)
    raw = "".join(stdout[start:end].split())
    compressed = base64.b64decode(raw.encode("ascii"), validate=True)
    return json.loads(gzip.decompress(compressed).decode("utf-8"))


class BotConfigApiFixtureTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = self.tmp.name
        self.bots_root = os.path.join(self.root, "bots")
        self.fake_home = os.path.join(self.root, "home")
        self.outside = os.path.join(self.root, "outside")
        os.makedirs(self.bots_root, exist_ok=True)
        os.makedirs(self.fake_home, exist_ok=True)
        os.makedirs(self.outside, exist_ok=True)

    def make_bot(self, dir_name: str, agent: str = "claude", name: str | None = None) -> str:
        bot_dir = os.path.join(self.bots_root, dir_name)
        data: dict[str, str] = {"agent": agent}
        if name is not None:
            data["name"] = name
        _write(os.path.join(bot_dir, "bot.json"), json.dumps(data))
        return bot_dir

    def make_fake_orca(self, responses: dict[str, dict | int]) -> str:
        data_path = os.path.join(self.root, "fake_orca_responses.json")
        _write(data_path, json.dumps(responses))
        script_path = os.path.join(self.root, "fake_orca.py")
        _write(
            script_path,
            "#!/usr/bin/env python3\n"
            "import json, os, sys\n"
            "args = sys.argv[1:]\n"
            "if args[:2] != ['agent', 'models'] or '--agent' not in args or '--json' not in args:\n"
            "    print(f'unexpected args: {args}', file=sys.stderr)\n"
            "    sys.exit(2)\n"
            "agent = args[args.index('--agent') + 1]\n"
            f"with open({data_path!r}, encoding='utf-8') as f:\n"
            "    table = json.load(f)\n"
            "if agent not in table:\n"
            "    print(f'probe failed for {agent}', file=sys.stderr)\n"
            "    sys.exit(1)\n"
            "val = table[agent]\n"
            "if isinstance(val, int):\n"
            "    print(f'boom {agent}', file=sys.stderr)\n"
            "    sys.exit(val)\n"
            "print(json.dumps(val))\n",
            mode=0o755,
        )
        return script_path

    def run_cli(
        self,
        *args: str,
        stdin_text: str | None = None,
        env_extra: dict[str, str] | None = None,
    ) -> subprocess.CompletedProcess[str]:
        env = {k: v for k, v in os.environ.items() if k not in ("ORCA_BOTS_ROOT", "ORCA_CLI_COMMAND", "AGY_CLI_COMMAND")}
        env["HOME"] = self.fake_home
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        if env_extra:
            env.update(env_extra)
        return subprocess.run(
            [sys.executable, SCRIPT, *args],
            input=stdin_text,
            capture_output=True,
            text=True,
            env=env,
            cwd=self.root,
        )

    def run_json(self, *args: str, payload: dict | None = None, framed: bool = False) -> tuple[int, dict]:
        full_args = list(args)
        if framed:
            full_args.append("--framed")
        stdin_text = json.dumps(payload) if payload is not None else None
        res = self.run_cli(*full_args, stdin_text=stdin_text)
        data = _decode_framed(res.stdout) if framed else json.loads(res.stdout)
        return res.returncode, data


class SnapshotTest(BotConfigApiFixtureTest):
    def test_missing_bots_root_returns_empty_snapshot(self) -> None:
        missing = os.path.join(self.root, "does-not-exist")
        code, snap = self.run_json("snapshot", "--bots-root", missing, "--skip-catalog")
        self.assertEqual(code, 0)
        self.assertTrue(snap["ok"])
        self.assertEqual(snap["bots"], [])
        self.assertFalse(snap["globalWorkerModels"]["exists"])
        self.assertIsNone(snap["globalWorkerModels"]["sha256"])
        self.assertEqual(snap["globalWorkerModels"]["agents"], {})
        self.assertEqual(snap["catalog"], {})

    def test_reads_global_bot_automations_and_effective_resolution(self) -> None:
        _write(
            os.path.join(self.bots_root, "_orca", "worker-models.yaml"),
            "claude:\n  model: global-claude\n  effort: medium\n"
            "antigravity:\n  model: gemini-4-neon-high\n",
        )
        alpha = self.make_bot("alpha", agent="claude", name="Alpha Bot")
        _write(
            os.path.join(alpha, "config", "worker-models.yaml"),
            "claude:\n  model: bot-claude\n  effort: high\n",
        )
        _write(
            os.path.join(alpha, "config", "automations", "crazy-diamond.yaml"),
            CRAZY_DIAMOND_SAMPLE
            + "\nworker_models:\n"
            "  default:\n"
            "    claude:\n"
            "      model: cd-default\n"
            "  by_event:\n"
            "    ci_failed:\n"
            "      claude:\n"
            "        model: cd-ci\n"
            "        effort: xhigh\n",
        )
        _write(
            os.path.join(alpha, "config", "automations", "aerosmith.yaml"),
            AEROSMITH_SAMPLE
            + "\nworker_models:\n"
            "  default:\n"
            "    claude:\n"
            "      model: aero-model\n",
        )
        _write(
            os.path.join(alpha, "config", "automations", "harvest.yaml"),
            "repositories: []\n",
        )
        # Non-bot dir should be ignored.
        os.makedirs(os.path.join(self.bots_root, "notes"), exist_ok=True)
        # Escaping symlink bot should be ignored.
        escaped_bot = os.path.join(self.outside, "evil")
        _write(os.path.join(escaped_bot, "bot.json"), '{"agent": "claude"}')
        os.symlink(escaped_bot, os.path.join(self.bots_root, "evil-link"))

        code, snap = self.run_json("snapshot", "--bots-root", self.bots_root, "--skip-catalog", framed=True)
        self.assertEqual(code, 0)
        self.assertTrue(snap["ok"])
        self.assertTrue(snap["globalWorkerModels"]["exists"])
        self.assertEqual(
            snap["globalWorkerModels"]["agents"],
            {
                "claude": {"model": "global-claude", "effort": "medium"},
                "antigravity": {"model": "gemini-4-neon-high", "effort": None},
            },
        )
        self.assertEqual([b["dirName"] for b in snap["bots"]], ["alpha"])
        bot = snap["bots"][0]
        self.assertEqual(bot["name"], "Alpha Bot")
        self.assertEqual(bot["agent"], "claude")
        self.assertEqual(bot["workerModels"]["agents"], {"claude": {"model": "bot-claude", "effort": "high"}})

        autos = {a["name"]: a for a in bot["automations"]}
        self.assertEqual(set(autos), {"aerosmith", "crazy-diamond", "harvest"})
        self.assertTrue(autos["crazy-diamond"]["supportsWorkerModels"])
        self.assertTrue(autos["crazy-diamond"]["supportsByEvent"])
        self.assertEqual(autos["crazy-diamond"]["supportedEvents"], ["conflict", "ci_failed", "comment", "verifier"])
        self.assertTrue(autos["aerosmith"]["supportsWorkerModels"])
        self.assertFalse(autos["aerosmith"]["supportsByEvent"])
        self.assertEqual(autos["aerosmith"]["supportedEvents"], [])
        self.assertFalse(autos["harvest"]["supportsWorkerModels"])
        self.assertIsNone(autos["harvest"]["workerModels"])

        self.assertEqual(
            bot["effective"]["default"],
            {
                "agent": "claude",
                "model": "bot-claude",
                "effort": "high",
                "source": "bot",
                "worker_start_args": ["--agent", "claude", "--model", "bot-claude", "--effort", "high"],
            },
        )
        cd_eff = bot["effective"]["automations"]["crazy-diamond"]
        self.assertEqual(cd_eff["default"]["model"], "cd-default")
        self.assertIsNone(cd_eff["default"]["effort"])
        self.assertEqual(cd_eff["default"]["source"], "override")
        self.assertEqual(cd_eff["by_event"]["ci_failed"]["model"], "cd-ci")
        self.assertEqual(cd_eff["by_event"]["ci_failed"]["effort"], "xhigh")
        self.assertEqual(cd_eff["by_event"]["conflict"]["model"], "cd-default")
        self.assertEqual(
            bot["effective"]["automations"]["aerosmith"]["default"]["worker_start_args"],
            ["--agent", "claude", "--model", "aero-model"],
        )

    def test_surfaces_corrupt_yaml_without_failing_snapshot(self) -> None:
        _write(os.path.join(self.bots_root, "_orca", "worker-models.yaml"), "claude:\n  effort: high\n")
        alpha = self.make_bot("alpha", agent="claude")
        _write(
            os.path.join(alpha, "config", "automations", "crazy-diamond.yaml"),
            "repositories: [unclosed\n",
        )
        code, snap = self.run_json("snapshot", "--bots-root", self.bots_root, "--skip-catalog")
        self.assertEqual(code, 0)
        self.assertIsNotNone(snap["globalWorkerModels"]["error"])
        bot = snap["bots"][0]
        self.assertIn("error", bot["effective"]["default"])
        self.assertIsNotNone(bot["automations"][0]["error"])

    def test_catalog_normalizes_antigravity_and_keeps_errors_per_agent(self) -> None:
        self.make_bot("extra", agent="custom-agent")
        fake_orca = self.make_fake_orca({
            "claude": {
                "ok": True,
                "result": {
                    "agent": "claude",
                    "models": [
                        {
                            "id": "claude-opus-5-6",
                            "label": "Opus 5.6",
                            "isDefault": True,
                            "efforts": [{"value": "low", "label": "Low"}, {"value": "high", "label": "High"}],
                            "defaultEffort": "high",
                        },
                        {
                            "id": "claude-haiku-4-5",
                            "label": "Haiku 4.5",
                            "isDefault": False,
                            "efforts": [],
                        },
                    ],
                },
            },
            "antigravity": {
                "ok": True,
                "result": {
                    "agent": "antigravity",
                    "models": [
                        {
                            "id": "gemini-4-neon",
                            "label": "Gemini Neon",
                            "isDefault": True,
                            "efforts": [{"value": "low", "label": "Low"}, {"value": "high", "label": "High"}],
                            "defaultEffort": "high",
                        },
                        {
                            "id": "gemini-pro-orchestrator-neon",
                            "label": "Orchestrator (Neon)",
                            "isDefault": False,
                            "efforts": [],
                        },
                    ],
                },
            },
            "codex": 1,
            "custom-agent": {"ok": False, "error": "unsupported"},
        })

        code, snap = self.run_json("snapshot", "--bots-root", self.bots_root, "--orca-cmd", fake_orca)
        self.assertEqual(code, 0)
        cat = snap["catalog"]
        self.assertTrue(cat["claude"]["ok"])
        self.assertTrue(cat["claude"]["supportsEffort"])
        self.assertEqual(cat["claude"]["models"][0]["defaultEffort"], "high")
        self.assertEqual(cat["claude"]["models"][1]["efforts"], [])

        self.assertTrue(cat["antigravity"]["ok"])
        self.assertFalse(cat["antigravity"]["supportsEffort"])
        self.assertEqual(
            cat["antigravity"]["models"],
            [
                {"id": "gemini-4-neon-low", "label": "Gemini Neon (Low)", "isDefault": False, "efforts": [], "defaultEffort": None},
                {"id": "gemini-4-neon-high", "label": "Gemini Neon (High)", "isDefault": True, "efforts": [], "defaultEffort": None},
                {"id": "gemini-pro-orchestrator-neon", "label": "Orchestrator (Neon)", "isDefault": False, "efforts": [], "defaultEffort": None},
            ],
        )

        self.assertFalse(cat["codex"]["ok"])
        self.assertIn("boom codex", cat["codex"]["error"])
        self.assertFalse(cat["custom-agent"]["ok"])
        self.assertEqual(cat["custom-agent"]["error"], "unsupported")

    def test_framed_preserves_utf8_bot_name(self) -> None:
        self.make_bot("jp", agent="claude", name="設定テスト")
        code, snap = self.run_json("snapshot", "--bots-root", self.bots_root, "--skip-catalog", framed=True)
        self.assertEqual(code, 0)
        self.assertEqual(snap["bots"][0]["name"], "設定テスト")

    def test_framed_uses_gzip_and_76_char_wrapped_base64(self) -> None:
        alpha = self.make_bot("jp", agent="claude", name="設定テスト")
        _write(
            os.path.join(alpha, "config", "automations", "harvest.yaml"),
            'tracker:\n  scope:\n    view_url: "https://www.notion.so/00000000000000000000000000000000"\n',
        )
        res_plain = self.run_cli("snapshot", "--bots-root", self.bots_root, "--skip-catalog")
        res_framed = self.run_cli("snapshot", "--bots-root", self.bots_root, "--skip-catalog", "--framed")
        self.assertEqual(res_plain.returncode, 0, res_plain.stderr)
        self.assertEqual(res_framed.returncode, 0, res_framed.stderr)
        plain = json.loads(res_plain.stdout)

        lines = res_framed.stdout.splitlines()
        begin_idx = lines.index(FRAME_BEGIN)
        end_idx = lines.index(FRAME_END)
        body_lines = lines[begin_idx + 1:end_idx]
        self.assertGreater(len(body_lines), 1)
        for line in body_lines:
            self.assertGreater(len(line), 0)
            self.assertLessEqual(len(line), 76)
        self.assertEqual(len(body_lines[0]), 76)

        compressed = base64.b64decode("".join(body_lines).encode("ascii"), validate=True)
        self.assertEqual(compressed[:2], b"\x1f\x8b")
        self.assertEqual(compressed[4:8], b"\x00\x00\x00\x00")
        raw_bytes = gzip.decompress(compressed)
        self.assertEqual(
            raw_bytes,
            json.dumps(plain, ensure_ascii=False, separators=(",", ":")).encode("utf-8"),
        )
        self.assertEqual(json.loads(raw_bytes.decode("utf-8")), plain)


class PreviewAndSaveTest(BotConfigApiFixtureTest):
    def test_preview_and_save_global_and_bot_worker_models(self) -> None:
        global_path = os.path.join(self.bots_root, "_orca", "worker-models.yaml")
        payload = {
            "target": {"kind": "global_worker_models"},
            "expectedSha256": None,
            "agents": {
                "claude": {"model": "claude-opus-5-6", "effort": "high"},
                "antigravity": {"model": "gemini-4-neon-high"},
                "codex": {"model": "model with spaces; #1"},
            },
        }
        code, prev = self.run_json("preview", "--bots-root", self.bots_root, "--skip-catalog", payload=payload)
        self.assertEqual(code, 0)
        self.assertEqual(prev["action"], "write")
        self.assertTrue(prev["changed"])
        self.assertIn("--- /dev/null", prev["diff"])
        self.assertFalse(os.path.exists(global_path))

        # Test --payload-b64 input and save.
        b64 = base64.b64encode(json.dumps(payload).encode("utf-8")).decode("ascii")
        code, saved = self.run_json("save", "--bots-root", self.bots_root, "--skip-catalog", "--payload-b64", b64)
        self.assertEqual(code, 0)
        self.assertTrue(saved["ok"])
        self.assertEqual(saved["sha256"], _sha256_file(global_path))
        self.assertEqual(
            saved["snapshot"]["globalWorkerModels"]["agents"]["codex"],
            {"model": "model with spaces; #1", "effort": None},
        )
        # Ensure no temp files remain.
        self.assertEqual(os.listdir(os.path.dirname(global_path)), ["worker-models.yaml"])

        # Re-saving identical payload is a noop.
        payload["expectedSha256"] = saved["sha256"]
        code, noop = self.run_json("save", "--bots-root", self.bots_root, "--skip-catalog", payload=payload)
        self.assertEqual(code, 0)
        self.assertEqual(noop["action"], "noop")
        self.assertFalse(noop["changed"])

        # Bot save preserves existing mode, then deletes when deleteWhenEmpty=true.
        alpha = self.make_bot("alpha", agent="claude")
        bot_cfg = os.path.join(alpha, "config", "worker-models.yaml")
        _write(bot_cfg, "claude:\n  model: old\n", mode=0o600)
        bot_sha = _sha256_file(bot_cfg)
        payload_file = os.path.join(self.root, "payload.json")
        _write(
            payload_file,
            json.dumps({
                "target": {"kind": "bot_worker_models", "botDir": "alpha"},
                "expectedSha256": bot_sha,
                "agents": {"claude": {"model": "new", "effort": "low"}},
            }),
        )
        code, bot_saved = self.run_json(
            "save", "--bots-root", self.bots_root, "--skip-catalog", "--payload-file", payload_file
        )
        self.assertEqual(code, 0)
        self.assertEqual(stat.S_IMODE(os.stat(bot_cfg).st_mode), 0o600)

        code, bot_deleted = self.run_json(
            "save",
            "--bots-root",
            self.bots_root,
            "--skip-catalog",
            payload={
                "target": {"kind": "bot_worker_models", "botDir": "alpha"},
                "expectedSha256": bot_saved["sha256"],
                "agents": {},
                "deleteWhenEmpty": True,
            },
        )
        self.assertEqual(code, 0)
        self.assertTrue(bot_deleted["deleted"])
        self.assertIsNone(bot_deleted["sha256"])
        self.assertFalse(os.path.exists(bot_cfg))

        # Deleting again is an idempotent noop.
        code, del_noop = self.run_json(
            "save",
            "--bots-root",
            self.bots_root,
            "--skip-catalog",
            payload={
                "target": {"kind": "bot_worker_models", "botDir": "alpha"},
                "expectedSha256": None,
                "agents": {},
                "deleteWhenEmpty": True,
            },
        )
        self.assertEqual(code, 0)
        self.assertEqual(del_noop["action"], "noop")
        self.assertFalse(del_noop["deleted"])

    def test_patches_automation_yaml_preserving_comments_and_other_keys(self) -> None:
        alpha = self.make_bot("alpha", agent="claude")
        cd_path = os.path.join(alpha, "config", "automations", "crazy-diamond.yaml")
        _write(cd_path, CRAZY_DIAMOND_SAMPLE)

        # Insert worker_models.
        code, saved1 = self.run_json(
            "save",
            "--bots-root",
            self.bots_root,
            "--skip-catalog",
            payload={
                "target": {"kind": "automation_worker_models", "botDir": "alpha", "automation": "crazy-diamond"},
                "expectedSha256": _sha256_file(cd_path),
                "workerModels": {
                    "default": {"claude": {"model": "cd-default", "effort": "high"}},
                    "by_event": {
                        "ci_failed": {"antigravity": {"model": "gemini-4-neon-xhigh"}},
                        "conflict": {},
                    },
                },
            },
        )
        self.assertEqual(code, 0)
        text1 = _read(cd_path)
        self.assertIn("# top comment\n", text1)
        self.assertIn("# worker_models:\n#   default:\n#     claude:\n#       model: commented-out\n", text1)
        self.assertIn("max_parallel_workers: 2\n", text1)
        self.assertIn("worker_models:\n  default:\n", text1)
        self.assertNotIn("conflict:\n      ", text1)
        self.assertEqual(
            saved1["snapshot"]["bots"][0]["effective"]["automations"]["crazy-diamond"]["default"]["model"],
            "cd-default",
        )

        # Update block located before a trailing column-0 comment and another key.
        mid_text = (
            "repositories:\n  - example-org/example-app\n\n"
            "worker_models:\n  default:\n    claude:\n      model: old\n\n"
            "# keep this comment\nmax_parallel_workers: 5\n"
        )
        _write(cd_path, mid_text)
        code, saved2 = self.run_json(
            "save",
            "--bots-root",
            self.bots_root,
            "--skip-catalog",
            payload={
                "target": {"kind": "automation_worker_models", "botDir": "alpha", "automation": "crazy-diamond"},
                "expectedSha256": _sha256_file(cd_path),
                "workerModels": {"default": {"claude": {"model": "new"}}},
            },
        )
        self.assertEqual(code, 0)
        text2 = _read(cd_path)
        self.assertIn("model: new\n\n# keep this comment\nmax_parallel_workers: 5\n", text2)

        # Remove block when empty.
        code, _ = self.run_json(
            "save",
            "--bots-root",
            self.bots_root,
            "--skip-catalog",
            payload={
                "target": {"kind": "automation_worker_models", "botDir": "alpha", "automation": "crazy-diamond"},
                "expectedSha256": saved2["sha256"],
                "workerModels": {"default": {}, "by_event": {}},
            },
        )
        self.assertEqual(code, 0)
        self.assertEqual(
            _read(cd_path),
            "repositories:\n  - example-org/example-app\n\n# keep this comment\nmax_parallel_workers: 5\n",
        )

        # CRLF preservation on aerosmith.
        aero_path = os.path.join(alpha, "config", "automations", "aerosmith.yaml")
        _write(aero_path, AEROSMITH_SAMPLE.replace("\n", "\r\n"))
        code, _ = self.run_json(
            "save",
            "--bots-root",
            self.bots_root,
            "--skip-catalog",
            payload={
                "target": {"kind": "automation_worker_models", "botDir": "alpha", "automation": "aerosmith"},
                "expectedSha256": _sha256_file(aero_path),
                "workerModels": {"default": {"antigravity": {"model": "gemini-4-neon-high"}}},
            },
        )
        self.assertEqual(code, 0)
        aero_text = _read(aero_path)
        self.assertIn("\r\nworker_models:\r\n  default:\r\n", aero_text)
        self.assertIn("# trailing comment\r\n", aero_text)

    def test_optimistic_lock_conflict_writes_nothing(self) -> None:
        global_path = os.path.join(self.bots_root, "_orca", "worker-models.yaml")
        original = "claude:\n  model: keep-me\n"
        _write(global_path, original)

        code, err = self.run_json(
            "save",
            "--bots-root",
            self.bots_root,
            "--skip-catalog",
            framed=True,
            payload={
                "target": {"kind": "global_worker_models"},
                "expectedSha256": "0" * 64,
                "agents": {"claude": {"model": "overwrite"}},
            },
        )
        self.assertEqual(code, 1)
        self.assertFalse(err["ok"])
        self.assertEqual(err["code"], "conflict")
        self.assertEqual(err["currentSha256"], _sha256_file(global_path))
        self.assertEqual(_read(global_path), original)

        # Missing expectedSha256 is a validation error.
        code, err2 = self.run_json(
            "save",
            "--bots-root",
            self.bots_root,
            "--skip-catalog",
            payload={"target": {"kind": "global_worker_models"}, "agents": {}},
        )
        self.assertEqual(code, 1)
        self.assertEqual(err2["code"], "validation_error")

    def test_validation_guards_and_path_traversal_rejection(self) -> None:
        alpha = self.make_bot("alpha", agent="claude")
        cd_path = os.path.join(alpha, "config", "automations", "crazy-diamond.yaml")
        aero_path = os.path.join(alpha, "config", "automations", "aerosmith.yaml")
        _write(cd_path, CRAZY_DIAMOND_SAMPLE)
        _write(aero_path, AEROSMITH_SAMPLE)
        cd_sha = _sha256_file(cd_path)
        aero_sha = _sha256_file(aero_path)

        # Symlink escaping bots_root.
        evil_bot = os.path.join(self.outside, "evil")
        _write(os.path.join(evil_bot, "bot.json"), '{"agent": "claude"}')
        os.symlink(evil_bot, os.path.join(self.bots_root, "evil-bot"))
        outside_yaml = os.path.join(self.outside, "secret.yaml")
        _write(outside_yaml, "claude:\n  model: secret\n")
        os.makedirs(os.path.join(alpha, "config"), exist_ok=True)
        os.symlink(outside_yaml, os.path.join(alpha, "config", "worker-models.yaml"))

        cases = [
            {"target": {"kind": "bot_worker_models", "botDir": "../outside"}, "expectedSha256": None, "agents": {}},
            {"target": {"kind": "bot_worker_models", "botDir": "a/b"}, "expectedSha256": None, "agents": {}},
            {"target": {"kind": "bot_worker_models", "botDir": "_orca"}, "expectedSha256": None, "agents": {}},
            {"target": {"kind": "bot_worker_models", "botDir": "evil-bot"}, "expectedSha256": None, "agents": {}},
            {"target": {"kind": "bot_worker_models", "botDir": "alpha"}, "expectedSha256": None, "agents": {}},
            {
                "target": {"kind": "global_worker_models"},
                "expectedSha256": None,
                "agents": {"antigravity": {"model": "gemini-4-neon", "effort": "high"}},
            },
            {
                "target": {"kind": "global_worker_models"},
                "expectedSha256": None,
                "agents": {"claude": {"model": "m", "effort": ""}},
            },
            {
                "target": {"kind": "global_worker_models"},
                "expectedSha256": None,
                "agents": {"bad:agent": {"model": "m"}},
            },
            {
                "target": {"kind": "automation_worker_models", "botDir": "alpha", "automation": "harvest"},
                "expectedSha256": None,
                "workerModels": {},
            },
            {
                "target": {"kind": "automation_worker_models", "botDir": "alpha", "automation": "crazy-diamond"},
                "expectedSha256": cd_sha,
                "workerModels": {"by_event": {"unknown_event": {"claude": {"model": "m"}}}},
            },
            {
                "target": {"kind": "automation_worker_models", "botDir": "alpha", "automation": "crazy-diamond"},
                "expectedSha256": cd_sha,
                "workerModels": {"by_event": {"ci_failed": {"antigravity": {"model": "gemini-4-neon", "effort": "low"}}}},
            },
            {
                "target": {"kind": "automation_worker_models", "botDir": "alpha", "automation": "aerosmith"},
                "expectedSha256": aero_sha,
                "workerModels": {"by_event": {"ci_failed": {"claude": {"model": "m"}}}},
            },
        ]
        for payload in cases:
            with self.subTest(payload=payload):
                code, err = self.run_json("save", "--bots-root", self.bots_root, "--skip-catalog", payload=payload)
                self.assertEqual(code, 1)
                self.assertFalse(err["ok"])
                self.assertEqual(err["code"], "validation_error")

        # Verify untouched files.
        self.assertEqual(_read(outside_yaml), "claude:\n  model: secret\n")
        self.assertEqual(_read(cd_path), CRAZY_DIAMOND_SAMPLE)
        self.assertEqual(_read(aero_path), AEROSMITH_SAMPLE)
        self.assertFalse(os.path.exists(os.path.join(self.bots_root, "_orca", "worker-models.yaml")))

    def test_rejects_broken_existing_automation_yaml_without_writing(self) -> None:
        alpha = self.make_bot("alpha", agent="claude")
        cd_path = os.path.join(alpha, "config", "automations", "crazy-diamond.yaml")
        broken = 'repositories: "unclosed\n'
        _write(cd_path, broken)
        code, err = self.run_json(
            "save",
            "--bots-root",
            self.bots_root,
            "--skip-catalog",
            payload={
                "target": {"kind": "automation_worker_models", "botDir": "alpha", "automation": "crazy-diamond"},
                "expectedSha256": _sha256_file(cd_path),
                "workerModels": {"default": {"claude": {"model": "m"}}},
            },
        )
        self.assertEqual(code, 1)
        self.assertEqual(err["code"], "validation_error")
        self.assertEqual(_read(cd_path), broken)


class FallbacksApiTest(BotConfigApiFixtureTest):
    def test_snapshot_never_invokes_agy_and_exposes_effective_fallbacks(self) -> None:
        _write(
            os.path.join(self.bots_root, "_orca", "worker-models.yaml"),
            "antigravity:\n"
            "  model: gemini-helium-high\n"
            "  fallbacks:\n"
            "    - claude-opus-5-5-high\n"
            "    - claude-sonnet-5-5-high\n"
            "  min_remaining_percent: 10\n",
        )
        self.make_bot("ag", agent="antigravity", name="AG Bot")

        marker = os.path.join(self.root, "agy_called")
        fake_agy = os.path.join(self.root, "fake_agy.py")
        _write(
            fake_agy,
            "#!/usr/bin/env python3\n"
            f"open({marker!r}, 'w', encoding='utf-8').write('called')\n"
            "raise SystemExit(1)\n",
            mode=0o755,
        )
        res = self.run_cli(
            "snapshot", "--bots-root", self.bots_root, "--skip-catalog",
            env_extra={"AGY_CLI_COMMAND": fake_agy},
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertFalse(os.path.exists(marker))
        snap = json.loads(res.stdout)
        self.assertEqual(
            snap["globalWorkerModels"]["agents"]["antigravity"],
            {
                "model": "gemini-helium-high",
                "effort": None,
                "fallbacks": ["claude-opus-5-5-high", "claude-sonnet-5-5-high"],
                "minRemainingPercent": 10,
            },
        )
        self.assertEqual(
            snap["bots"][0]["effective"]["default"],
            {
                "agent": "antigravity",
                "model": "gemini-helium-high",
                "effort": None,
                "source": "global",
                "worker_start_args": ["--agent", "antigravity", "--model", "gemini-helium-high"],
                "fallbacks": ["claude-opus-5-5-high", "claude-sonnet-5-5-high"],
                "minRemainingPercent": 10,
            },
        )

    def test_round_trip_global_bot_and_automations_preserve_comments(self) -> None:
        ag = self.make_bot("ag", agent="antigravity")
        cd_path = os.path.join(ag, "config", "automations", "crazy-diamond.yaml")
        aero_path = os.path.join(ag, "config", "automations", "aerosmith.yaml")
        _write(cd_path, CRAZY_DIAMOND_SAMPLE)
        _write(aero_path, AEROSMITH_SAMPLE)

        # Global save renders block-style fallbacks list.
        code, g_saved = self.run_json(
            "save",
            "--bots-root",
            self.bots_root,
            "--skip-catalog",
            payload={
                "target": {"kind": "global_worker_models"},
                "expectedSha256": None,
                "agents": {
                    "antigravity": {
                        "model": "gemini-helium-high",
                        "fallbacks": ["claude-opus-5-5-high", "gpt-oss-120b"],
                        "minRemainingPercent": 15,
                    }
                },
            },
        )
        self.assertEqual(code, 0, g_saved)
        global_text = _read(os.path.join(self.bots_root, "_orca", "worker-models.yaml"))
        self.assertEqual(
            global_text,
            "antigravity:\n"
            "  model: gemini-helium-high\n"
            "  fallbacks:\n"
            "    - claude-opus-5-5-high\n"
            "    - gpt-oss-120b\n"
            "  min_remaining_percent: 15\n",
        )

        # Bot save without fallbacks replaces global set in effective output.
        code, b_saved = self.run_json(
            "save",
            "--bots-root",
            self.bots_root,
            "--skip-catalog",
            payload={
                "target": {"kind": "bot_worker_models", "botDir": "ag"},
                "expectedSha256": None,
                "agents": {
                    "antigravity": {"model": "gemini-helium-low", "fallbacks": None, "minRemainingPercent": None}
                },
            },
        )
        self.assertEqual(code, 0, b_saved)
        bot_eff = b_saved["snapshot"]["bots"][0]["effective"]["default"]
        self.assertEqual(bot_eff["model"], "gemini-helium-low")
        self.assertNotIn("fallbacks", bot_eff)
        self.assertNotIn("minRemainingPercent", bot_eff)

        # crazy-diamond save (default and by_event) preserves comments.
        code, cd_saved = self.run_json(
            "save",
            "--bots-root",
            self.bots_root,
            "--skip-catalog",
            payload={
                "target": {"kind": "automation_worker_models", "botDir": "ag", "automation": "crazy-diamond"},
                "expectedSha256": _sha256_file(cd_path),
                "workerModels": {
                    "default": {
                        "antigravity": {
                            "model": "gemini-helium-high",
                            "fallbacks": ["claude-opus-5-5-high"],
                        }
                    },
                    "by_event": {
                        "ci_failed": {
                            "antigravity": {
                                "model": "gemini-helium-xhigh",
                                "fallbacks": ["claude-opus-5-5-high", "claude-sonnet-5-5-high"],
                                "minRemainingPercent": 20,
                            }
                        }
                    },
                },
            },
        )
        self.assertEqual(code, 0, cd_saved)
        cd_text = _read(cd_path)
        self.assertIn("# top comment\n", cd_text)
        self.assertIn("# worker_models:\n", cd_text)
        self.assertIn("      fallbacks:\n        - claude-opus-5-5-high\n", cd_text)
        cd_eff = cd_saved["snapshot"]["bots"][0]["effective"]["automations"]["crazy-diamond"]
        self.assertEqual(cd_eff["default"]["fallbacks"], ["claude-opus-5-5-high"])
        self.assertNotIn("minRemainingPercent", cd_eff["default"])
        self.assertEqual(cd_eff["by_event"]["ci_failed"]["fallbacks"], ["claude-opus-5-5-high", "claude-sonnet-5-5-high"])
        self.assertEqual(cd_eff["by_event"]["ci_failed"]["minRemainingPercent"], 20)

        # aerosmith save preserves comments and exposes effective fallbacks.
        code, aero_saved = self.run_json(
            "save",
            "--bots-root",
            self.bots_root,
            "--skip-catalog",
            payload={
                "target": {"kind": "automation_worker_models", "botDir": "ag", "automation": "aerosmith"},
                "expectedSha256": _sha256_file(aero_path),
                "workerModels": {
                    "default": {
                        "antigravity": {
                            "model": "gemini-helium-high",
                            "fallbacks": ["claude-opus-5-5-high"],
                            "minRemainingPercent": 0,
                        }
                    }
                },
            },
        )
        self.assertEqual(code, 0, aero_saved)
        aero_text = _read(aero_path)
        self.assertIn("# aerosmith comment\n", aero_text)
        self.assertIn("# trailing comment\n", aero_text)
        aero_eff = aero_saved["snapshot"]["bots"][0]["effective"]["automations"]["aerosmith"]["default"]
        self.assertEqual(aero_eff["fallbacks"], ["claude-opus-5-5-high"])
        self.assertEqual(aero_eff["minRemainingPercent"], 0)

    def test_rejects_invalid_fallback_payloads(self) -> None:
        invalid_agents = [
            {"claude": {"model": "claude-opus-5-6", "fallbacks": ["claude-sonnet-5-6"]}},
            {"claude": {"model": "claude-opus-5-6", "minRemainingPercent": 5}},
            {"antigravity": {"model": "gemini-helium-high", "fallback": "claude-opus-5-5-high"}},
            {"antigravity": {"model": "gemini-helium-high", "fallbacks": "claude-opus-5-5-high"}},
            {"antigravity": {"model": "gemini-helium-high", "fallbacks": []}},
            {"antigravity": {"model": "gemini-helium-high", "fallbacks": [""]}},
            {"antigravity": {"model": "gemini-helium-high", "fallbacks": ["gemini-helium-high"]}},
            {"antigravity": {"model": "gemini-helium-high", "fallbacks": ["claude-opus-5-5-high", "claude-opus-5-5-high"]}},
            {"antigravity": {"model": "gemini-helium-high", "minRemainingPercent": 5}},
            {"antigravity": {"model": "gemini-helium-high", "fallbacks": ["claude-opus-5-5-high"], "minRemainingPercent": True}},
            {"antigravity": {"model": "gemini-helium-high", "fallbacks": ["claude-opus-5-5-high"], "minRemainingPercent": "5"}},
            {"antigravity": {"model": "gemini-helium-high", "fallbacks": ["claude-opus-5-5-high"], "minRemainingPercent": 5.5}},
            {"antigravity": {"model": "gemini-helium-high", "fallbacks": ["claude-opus-5-5-high"], "minRemainingPercent": -1}},
            {"antigravity": {"model": "gemini-helium-high", "fallbacks": ["claude-opus-5-5-high"], "minRemainingPercent": 101}},
        ]
        for agents in invalid_agents:
            with self.subTest(agents=agents):
                code, err = self.run_json(
                    "save",
                    "--bots-root",
                    self.bots_root,
                    "--skip-catalog",
                    payload={"target": {"kind": "global_worker_models"}, "expectedSha256": None, "agents": agents},
                )
                self.assertEqual(code, 1)
                self.assertFalse(err["ok"])
                self.assertEqual(err["code"], "validation_error")


HARVEST_FULL_SAMPLE = """# harvest top comment
repositories:
  example-org/example-app:
    issues: "assignee:@me"
    prs: "author:@me"
    window_days: "14"

landed_bases:
  - "^main$"
follow_parent_pr: "true" # inline bool comment

tracker:
  adapter: "notion-codex"
  codex:
    home: ""
    link_name: "Example"
    workspace_name: "Example Inc."
  title_property: "Name"
  status_property: "Status"
  url_properties:
    - "PR URL"
  scope:
    view_url: "https://www.notion.so/00000000000000000000000000000000?v=11111111111111111111111111111111"
  append_links: "false"

masters:
  existence: "github"
  status: "github_pr"
  link: "github"

status_map:
  no_pr:
    allowed:
      - "Not started"
    set_to: "Not started"
untracked_statuses:
  - "Deprioritized"
  # - "Operating"

actions:
  ticket_missing: "notify"
  merged_without_ticket: "notify"
  issue_missing: "ignore"
  ticket_gone: "notify"
  status_mismatch: "notify"
  all_prs_closed: "notify"
  issue_left_open: "notify"
  pr_link_missing: "notify"
  link_ai_unconfirmed: "notify"
  link_conflict: "notify"

fix_status:
  github_moved: "auto" # keep inline
  owner_changed: "ask"
  other_changed: "ask"

ask_from: "2026-12-01"
state_dir: "state/harvest"
"""

AEROSMITH_FULL_SAMPLE = """# aerosmith top comment
codex:
  home: ""
  link_name: "Example"
  workspace_name: "Example Inc."

notion:
  data_source_id: "00000000-0000-0000-0000-000000000000"
  title_property: "Name"
  status_property: "Status"
  assignee_property: "Assignee"
  assignee_user_id: "11111111-1111-1111-1111-111111111111"
  exclude_statuses:
    - Done
    # - Archived
  url_properties:
    - "PR URL"

repository: "example-org/example-app"
state_dir: "state/aerosmith"
max_parallel_workers: 2

merge:
  draft: "auto"
  review: "ask"
  approved: "ask"

jev:
  enabled: false # toggle comment
  api_key_file: "~/.config/typesafe/api-key"
  timeout_seconds: 15

adapter: ""

worker_models:
  default:
    claude:
      model: claude-opus-5-6
      effort: high
"""

CRAZY_DIAMOND_WITH_WM = """# cd top comment
repositories:
  - example-org/example-app

# exclude:
#   drafts: "true"

actions:
  conflict: fix
  ci_failed: fix
  comment: triage_fix

max_parallel_workers: 2
state_dir: "state/crazy-diamond"

worker_models:
  default:
    claude:
      model: claude-sonnet-5-6
      effort: high
  by_event:
    ci_failed:
      antigravity:
        model: gemini-helium-xhigh
"""

HIEROPHANT_FULL_SAMPLE = """# hg top comment
slack:
  codex:
    home: ""
  workspaces:
    example.slack.com:
      adapter: "codex"
      link_name: "Example"

reply_to_owner: "false"
ignore_users: []
max_active: "5"

poll:
  quiet_after: "5m"
  quiet_every: "5m"
"""


class AutomationSettingsApiTest(BotConfigApiFixtureTest):
    def setUp(self) -> None:
        super().setUp()
        self.bot = self.make_bot("alpha", agent="claude", name="Alpha")
        self.auto_dir = os.path.join(self.bot, "config", "automations")
        self.harvest_path = os.path.join(self.auto_dir, "harvest.yaml")
        self.cd_path = os.path.join(self.auto_dir, "crazy-diamond.yaml")
        self.aero_path = os.path.join(self.auto_dir, "aerosmith.yaml")
        self.hg_path = os.path.join(self.auto_dir, "hierophant-green.yaml")
        self.unknown_path = os.path.join(self.auto_dir, "custom-auto.yaml")
        _write(self.harvest_path, HARVEST_FULL_SAMPLE)
        _write(self.cd_path, CRAZY_DIAMOND_WITH_WM)
        _write(self.aero_path, AEROSMITH_FULL_SAMPLE)
        _write(self.hg_path, HIEROPHANT_FULL_SAMPLE)
        _write(self.unknown_path, "foo: bar\n")

    def test_snapshot_exposes_settings_and_schema_for_known_automations(self) -> None:
        code, snap = self.run_json("snapshot", "--bots-root", self.bots_root, "--skip-catalog")
        self.assertEqual(code, 0, snap)
        autos = {a["name"]: a for a in snap["bots"][0]["automations"]}

        for name in ("harvest", "crazy-diamond", "aerosmith", "hierophant-green"):
            entry = autos[name]
            self.assertTrue(entry["supportsSettings"], name)
            self.assertIsInstance(entry["settings"], dict, name)
            self.assertIsInstance(entry["settingsSchema"], list, name)
            self.assertIsNone(entry["settingsError"], name)

        self.assertFalse(autos["harvest"]["supportsWorkerModels"])
        self.assertEqual(autos["harvest"]["settings"]["fix_status.github_moved"], "auto")
        self.assertEqual(autos["harvest"]["settings"]["actions.issue_missing"], "ignore")
        self.assertTrue(autos["harvest"]["settings"]["follow_parent_pr"])
        self.assertFalse(autos["harvest"]["settings"]["tracker.append_links"])
        self.assertEqual(autos["harvest"]["settings"]["untracked_statuses"], ["Deprioritized"])

        self.assertTrue(autos["crazy-diamond"]["supportsWorkerModels"])
        self.assertTrue(autos["crazy-diamond"]["supportsByEvent"])
        self.assertEqual(autos["crazy-diamond"]["settings"]["repositories"], ["example-org/example-app"])
        self.assertEqual(autos["crazy-diamond"]["settings"]["actions.comment"], "triage_fix")
        self.assertFalse(autos["crazy-diamond"]["settings"]["exclude.drafts"])
        self.assertEqual(autos["crazy-diamond"]["settings"]["max_parallel_workers"], 2)

        self.assertTrue(autos["aerosmith"]["supportsWorkerModels"])
        self.assertFalse(autos["aerosmith"]["supportsByEvent"])
        self.assertFalse(autos["aerosmith"]["settings"]["jev.enabled"])
        self.assertEqual(autos["aerosmith"]["settings"]["jev.timeout_seconds"], 15)
        self.assertEqual(autos["aerosmith"]["settings"]["merge.draft"], "auto")
        self.assertFalse(autos["aerosmith"]["settings"]["post_fix_comments"])
        self.assertEqual(autos["aerosmith"]["settings"]["notion.exclude_statuses"], ["Done"])

        self.assertFalse(autos["hierophant-green"]["supportsWorkerModels"])
        self.assertFalse(autos["hierophant-green"]["settings"]["reply_to_owner"])
        self.assertEqual(autos["hierophant-green"]["settings"]["ignore_users"], [])
        self.assertEqual(autos["hierophant-green"]["settings"]["max_active"], 5)
        self.assertEqual(autos["hierophant-green"]["settings"]["poll.quiet_after"], "5m")

        unknown = autos["custom-auto"]
        self.assertFalse(unknown["supportsSettings"])
        self.assertIsNone(unknown["settings"])
        self.assertIsNone(unknown["settingsSchema"])

    def test_harvest_preview_and_save_preserve_comments_and_other_blocks(self) -> None:
        sha = _sha256_file(self.harvest_path)
        payload = {
            "target": {"kind": "automation_settings", "botDir": "alpha", "automation": "harvest"},
            "expectedSha256": sha,
            "patch": {
                "fix_status.github_moved": "ask",
                "actions.issue_missing": "notify",
                "follow_parent_pr": False,
                "tracker.append_links": True,
                "masters.existence": "tracker",
                "untracked_statuses": ["Deprioritized", "Operating"],
                "ask_from": "",
            },
        }
        code, prev = self.run_json("preview", "--bots-root", self.bots_root, "--skip-catalog", payload=payload)
        self.assertEqual(code, 0, prev)
        self.assertTrue(prev["changed"])
        self.assertEqual(_sha256_file(self.harvest_path), sha)

        code, saved = self.run_json("save", "--bots-root", self.bots_root, "--skip-catalog", payload=payload)
        self.assertEqual(code, 0, saved)
        text = _read(self.harvest_path)
        self.assertIn("# harvest top comment\n", text)
        self.assertIn('follow_parent_pr: "false" # inline bool comment\n', text)
        self.assertIn('github_moved: "ask" # keep inline\n', text)
        self.assertIn('  issue_missing: "notify"\n', text)
        self.assertIn('  append_links: "true"\n', text)
        self.assertIn('  existence: "tracker"\n', text)
        self.assertIn('  # - "Operating"\n', text)
        self.assertIn('ask_from: ""\n', text)
        self.assertIn("status_map:\n", text)
        autos = {a["name"]: a for a in saved["snapshot"]["bots"][0]["automations"]}
        self.assertEqual(autos["harvest"]["settings"]["untracked_statuses"], ["Deprioritized", "Operating"])
        self.assertEqual(autos["harvest"]["settings"]["fix_status.github_moved"], "ask")
        self.assertFalse(autos["harvest"]["settings"]["follow_parent_pr"])

    def test_crazy_diamond_inserts_missing_section_and_keeps_worker_models(self) -> None:
        wm_tail = CRAZY_DIAMOND_WITH_WM[CRAZY_DIAMOND_WITH_WM.index("worker_models:"):]
        sha = _sha256_file(self.cd_path)
        code, saved = self.run_json(
            "save",
            "--bots-root",
            self.bots_root,
            "--skip-catalog",
            payload={
                "target": {"kind": "automation_settings", "botDir": "alpha", "automation": "crazy-diamond"},
                "expectedSha256": sha,
                "patch": {
                    "repositories": ["example-org/example-app", "example-org/example-lib"],
                    "exclude.drafts": True,
                    "exclude.labels": ["no-bot"],
                    "actions.comment": "skill:custom-triage",
                    "max_parallel_workers": 4,
                },
            },
        )
        self.assertEqual(code, 0, saved)
        text = _read(self.cd_path)
        self.assertIn("# cd top comment\n", text)
        self.assertIn("# exclude:\n#   drafts: \"true\"\n", text)
        self.assertTrue(text.endswith(wm_tail))
        self.assertIn('  drafts: "true"\n', text)
        self.assertIn("    - no-bot\n", text)
        self.assertIn('  comment: "skill:custom-triage"\n', text)
        self.assertIn("max_parallel_workers: 4\n", text)
        autos = {a["name"]: a for a in saved["snapshot"]["bots"][0]["automations"]}
        self.assertEqual(autos["crazy-diamond"]["settings"]["actions.comment"], "skill:custom-triage")
        self.assertTrue(autos["crazy-diamond"]["settings"]["exclude.drafts"])

    def test_crazy_diamond_actions_take_only_the_values_of_their_kind(self) -> None:
        def entry() -> dict:
            code, snap = self.run_json("snapshot", "--bots-root", self.bots_root, "--skip-catalog")
            self.assertEqual(code, 0, snap)
            return {a["name"]: a for a in snap["bots"][0]["automations"]}["crazy-diamond"]

        def save(patch: dict) -> tuple[int, dict]:
            return self.run_json(
                "save",
                "--bots-root",
                self.bots_root,
                "--skip-catalog",
                payload={
                    "target": {"kind": "automation_settings", "botDir": "alpha", "automation": "crazy-diamond"},
                    "expectedSha256": _sha256_file(self.cd_path),
                    "patch": patch,
                },
            )

        standard = {"conflict": "fix", "ci_failed": "fix", "comment": "triage_fix", "verifier": "triage_fix"}
        fields = {f["key"]: f for f in entry()["settingsSchema"]}
        for kind, own in standard.items():
            with self.subTest(kind=kind):
                field = fields[f"actions.{kind}"]
                self.assertEqual(field["default"], own)
                self.assertEqual(field["options"], [own, "notify", "ignore"])
                self.assertEqual(field["extraPrefix"], "skill:")
                self.assertRegex("skill:custom-triage", field["extraPattern"])
                self.assertNotRegex("skill:", field["extraPattern"])
            for bad in ("triage_fix" if own == "fix" else "fix", "merge_base", "skill:", "skill:two words"):
                with self.subTest(kind=kind, bad=bad):
                    code, res = save({f"actions.{kind}": bad})
                    self.assertEqual((code, res["code"]), (1, "validation_error"))
                    self.assertEqual(_read(self.cd_path), CRAZY_DIAMOND_WITH_WM)

        on_disk = CRAZY_DIAMOND_WITH_WM.replace("ci_failed: fix\n", "ci_failed: merge_base\n")
        _write(self.cd_path, on_disk)
        cd = entry()
        self.assertEqual(cd["settings"]["actions.ci_failed"], "merge_base")
        self.assertIn(
            "actions.ci_failed: merge_base is not one of fix, notify, ignore, or skill:<name>", cd["settingsError"]
        )
        self.assertEqual(_read(self.cd_path), on_disk)
        code, res = save({"actions.ci_failed": "fix"})
        self.assertEqual(code, 0, res)
        self.assertEqual(_read(self.cd_path), CRAZY_DIAMOND_WITH_WM)

    def test_aerosmith_toggles_jev_and_keeps_worker_models_and_comments(self) -> None:
        wm_tail = AEROSMITH_FULL_SAMPLE[AEROSMITH_FULL_SAMPLE.index("worker_models:"):]
        sha = _sha256_file(self.aero_path)
        code, saved = self.run_json(
            "save",
            "--bots-root",
            self.bots_root,
            "--skip-catalog",
            payload={
                "target": {"kind": "automation_settings", "botDir": "alpha", "automation": "aerosmith"},
                "expectedSha256": sha,
                "patch": {
                    "jev.enabled": True,
                    "jev.timeout_seconds": 30,
                    "merge.draft": "ask",
                    "merge.review": "auto",
                    "post_fix_comments": True,
                    "notion.exclude_statuses": ["Done", "Canceled"],
                },
            },
        )
        self.assertEqual(code, 0, saved)
        text = _read(self.aero_path)
        self.assertIn("# aerosmith top comment\n", text)
        self.assertIn("  enabled: true # toggle comment\n", text)
        self.assertIn("  timeout_seconds: 30\n", text)
        self.assertIn('  draft: "ask"\n', text)
        self.assertIn('  review: "auto"\n', text)
        self.assertIn("\npost_fix_comments: true\n", text)
        self.assertIn("    # - Archived\n", text)
        self.assertTrue(text.endswith(wm_tail))
        autos = {a["name"]: a for a in saved["snapshot"]["bots"][0]["automations"]}
        self.assertTrue(autos["aerosmith"]["settings"]["jev.enabled"])
        self.assertEqual(autos["aerosmith"]["settings"]["merge.review"], "auto")
        self.assertTrue(autos["aerosmith"]["settings"]["post_fix_comments"])

    def test_hierophant_green_round_trip_list_and_bool_and_duration(self) -> None:
        sha = _sha256_file(self.hg_path)
        code, saved = self.run_json(
            "save",
            "--bots-root",
            self.bots_root,
            "--skip-catalog",
            payload={
                "target": {"kind": "automation_settings", "botDir": "alpha", "automation": "hierophant-green"},
                "expectedSha256": sha,
                "patch": {
                    "reply_to_owner": True,
                    "ignore_users": ["U00000001", "U00000002"],
                    "max_active": 8,
                    "poll.quiet_after": "10m",
                    "poll.quiet_every": "15m",
                },
            },
        )
        self.assertEqual(code, 0, saved)
        text = _read(self.hg_path)
        self.assertIn("# hg top comment\n", text)
        self.assertIn("    example.slack.com:\n", text)
        self.assertIn('reply_to_owner: "true"\n', text)
        self.assertIn('  - "U00000001"\n', text)
        self.assertIn('max_active: "8"\n', text)
        self.assertIn('  quiet_after: "10m"\n', text)
        self.assertIn('  quiet_every: "15m"\n', text)

        # Clear list back to []
        code, cleared = self.run_json(
            "save",
            "--bots-root",
            self.bots_root,
            "--skip-catalog",
            payload={
                "target": {"kind": "automation_settings", "botDir": "alpha", "automation": "hierophant-green"},
                "expectedSha256": _sha256_file(self.hg_path),
                "patch": {"ignore_users": []},
            },
        )
        self.assertEqual(code, 0, cleared)
        self.assertIn("ignore_users: []\n", _read(self.hg_path))

    def test_rejects_invalid_settings_conflict_and_unknown_automation(self) -> None:
        h_sha = _sha256_file(self.harvest_path)
        cd_sha = _sha256_file(self.cd_path)
        aero_sha = _sha256_file(self.aero_path)
        hg_sha = _sha256_file(self.hg_path)

        # Conflict check
        code, conflict = self.run_json(
            "save",
            "--bots-root",
            self.bots_root,
            "--skip-catalog",
            payload={
                "target": {"kind": "automation_settings", "botDir": "alpha", "automation": "aerosmith"},
                "expectedSha256": "0" * 64,
                "patch": {"jev.enabled": True},
            },
        )
        self.assertEqual(code, 1)
        self.assertEqual(conflict["code"], "conflict")

        invalid_cases = [
            ("harvest", h_sha, {"fix_status.github_moved": "maybe"}),
            ("harvest", h_sha, {"actions.issue_missing": "auto"}),
            ("harvest", h_sha, {"ask_from": "2026/12/01"}),
            ("harvest", h_sha, {"tracker.scope.view_url": "https://example.com/not-notion"}),
            ("harvest", h_sha, {"unknown.key": "x"}),
            ("harvest", h_sha, {}),
            ("crazy-diamond", cd_sha, {"actions.conflict": "bogus"}),
            ("crazy-diamond", cd_sha, {"repositories": []}),
            ("crazy-diamond", cd_sha, {"repositories": ["not-a-repo"]}),
            ("crazy-diamond", cd_sha, {"max_parallel_workers": 0}),
            ("aerosmith", aero_sha, {"jev.enabled": "true"}),
            ("aerosmith", aero_sha, {"merge.draft": "ignore"}),
            ("aerosmith", aero_sha, {"notion.data_source_id": "not-a-uuid"}),
            ("hierophant-green", hg_sha, {"poll.quiet_after": "5s"}),
            ("hierophant-green", hg_sha, {"max_active": 0}),
            ("custom-auto", _sha256_file(self.unknown_path), {"foo": "baz"}),
        ]
        for auto_name, sha, patch in invalid_cases:
            with self.subTest(auto=auto_name, patch=patch):
                code, err = self.run_json(
                    "save",
                    "--bots-root",
                    self.bots_root,
                    "--skip-catalog",
                    payload={
                        "target": {"kind": "automation_settings", "botDir": "alpha", "automation": auto_name},
                        "expectedSha256": sha,
                        "patch": patch,
                    },
                )
                self.assertEqual(code, 1)
                self.assertEqual(err["code"], "validation_error")

        # Verify none of the files were mutated.
        self.assertEqual(_read(self.harvest_path), HARVEST_FULL_SAMPLE)
        self.assertEqual(_read(self.cd_path), CRAZY_DIAMOND_WITH_WM)
        self.assertEqual(_read(self.aero_path), AEROSMITH_FULL_SAMPLE)
        self.assertEqual(_read(self.hg_path), HIEROPHANT_FULL_SAMPLE)
        self.assertEqual(_read(self.unknown_path), "foo: bar\n")

    def test_rejects_path_traversal_on_automation_settings(self) -> None:
        code, err = self.run_json(
            "save",
            "--bots-root",
            self.bots_root,
            "--skip-catalog",
            payload={
                "target": {"kind": "automation_settings", "botDir": "../outside", "automation": "harvest"},
                "expectedSha256": None,
                "patch": {"follow_parent_pr": False},
            },
        )
        self.assertEqual(code, 1)
        self.assertEqual(err["code"], "validation_error")

    def test_crazy_diamond_round_limits_defaults_and_explicit_keys(self) -> None:
        code, snap = self.run_json("snapshot", "--bots-root", self.bots_root, "--skip-catalog")
        self.assertEqual(code, 0, snap)
        cd = {a["name"]: a for a in snap["bots"][0]["automations"]}["crazy-diamond"]
        self.assertEqual(cd["settings"]["round_limits.conflict"], 10)
        self.assertEqual(cd["settings"]["round_limits.ci_failed"], 10)
        self.assertEqual(cd["settings"]["round_limits.comment.machine"], 5)
        self.assertEqual(cd["settings"]["round_limits.comment.human"], 10)
        self.assertEqual(cd["settings"]["round_limits.total"], 20)
        self.assertEqual(cd["settings"]["round_limits.comment.overrides"], {})
        for key in (
            "round_limits.conflict",
            "round_limits.ci_failed",
            "round_limits.comment.machine",
            "round_limits.comment.human",
            "round_limits.total",
            "round_limits.comment.overrides",
        ):
            self.assertNotIn(key, cd["settingsExplicitKeys"])
        overrides_schema = next(f for f in cd["settingsSchema"] if f["key"] == "round_limits.comment.overrides")
        self.assertEqual(overrides_schema["type"], "int_map")
        self.assertEqual(overrides_schema["default"], {})
        self.assertEqual(overrides_schema["min"], 1)
        self.assertEqual(overrides_schema["keyPattern"], r"^[A-Za-z0-9-]+(\[bot\])?$")

        # Partial explicit YAML marks only written keys as explicit and normalizes override keys.
        partial_yaml = (
            "repositories:\n"
            "  - example-org/example-app\n"
            "round_limits:\n"
            "  conflict: 4\n"
            "  comment:\n"
            "    overrides:\n"
            "      Review-Bot[bot]: 3\n"
            "      Alice: 2\n"
        )
        _write(self.cd_path, partial_yaml)
        code, snap2 = self.run_json("snapshot", "--bots-root", self.bots_root, "--skip-catalog")
        self.assertEqual(code, 0, snap2)
        cd2 = {a["name"]: a for a in snap2["bots"][0]["automations"]}["crazy-diamond"]
        self.assertIsNone(cd2["settingsError"])
        self.assertEqual(cd2["settings"]["round_limits.conflict"], 4)
        self.assertEqual(cd2["settings"]["round_limits.ci_failed"], 10)
        self.assertEqual(cd2["settings"]["round_limits.comment.overrides"], {"review-bot": 3, "alice": 2})
        self.assertIn("round_limits.conflict", cd2["settingsExplicitKeys"])
        self.assertIn("round_limits.comment.overrides", cd2["settingsExplicitKeys"])
        self.assertNotIn("round_limits.ci_failed", cd2["settingsExplicitKeys"])

    def test_crazy_diamond_round_limits_crud_preserves_comments_and_worker_models(self) -> None:
        wm_tail = CRAZY_DIAMOND_WITH_WM[CRAZY_DIAMOND_WITH_WM.index("worker_models:"):]

        # Saving empty overrides when absent is a noop and does not insert round_limits.
        code, noop = self.run_json(
            "save",
            "--bots-root",
            self.bots_root,
            "--skip-catalog",
            payload={
                "target": {"kind": "automation_settings", "botDir": "alpha", "automation": "crazy-diamond"},
                "expectedSha256": _sha256_file(self.cd_path),
                "patch": {"round_limits.comment.overrides": {}},
            },
        )
        self.assertEqual(code, 0, noop)
        self.assertEqual(noop["action"], "noop")
        self.assertEqual(_read(self.cd_path), CRAZY_DIAMOND_WITH_WM)

        # Insert numeric limits and overrides before worker_models:.
        code, saved1 = self.run_json(
            "save",
            "--bots-root",
            self.bots_root,
            "--skip-catalog",
            payload={
                "target": {"kind": "automation_settings", "botDir": "alpha", "automation": "crazy-diamond"},
                "expectedSha256": _sha256_file(self.cd_path),
                "patch": {
                    "round_limits.conflict": 8,
                    "round_limits.ci_failed": 6,
                    "round_limits.comment.machine": 3,
                    "round_limits.comment.human": 7,
                    "round_limits.total": 15,
                    "round_limits.comment.overrides": {
                        "Review-Bot[bot]": 2,
                        "carol": 4,
                    },
                },
            },
        )
        self.assertEqual(code, 0, saved1)
        text1 = _read(self.cd_path)
        self.assertIn("# cd top comment\n", text1)
        self.assertIn('# exclude:\n#   drafts: "true"\n', text1)
        self.assertTrue(text1.endswith(wm_tail))
        self.assertIn("round_limits:\n", text1)
        self.assertIn("  conflict: 8\n", text1)
        self.assertIn("  ci_failed: 6\n", text1)
        self.assertIn("  total: 15\n", text1)
        self.assertIn("    machine: 3\n", text1)
        self.assertIn("    human: 7\n", text1)
        self.assertIn("    overrides:\n      carol: 4\n      review-bot: 2\n", text1)
        cd1 = {a["name"]: a for a in saved1["snapshot"]["bots"][0]["automations"]}["crazy-diamond"]
        self.assertIsNone(cd1["settingsError"])
        self.assertEqual(cd1["settings"]["round_limits.comment.overrides"], {"carol": 4, "review-bot": 2})

        # Update one override and remove another.
        code, saved2 = self.run_json(
            "save",
            "--bots-root",
            self.bots_root,
            "--skip-catalog",
            payload={
                "target": {"kind": "automation_settings", "botDir": "alpha", "automation": "crazy-diamond"},
                "expectedSha256": saved1["sha256"],
                "patch": {"round_limits.comment.overrides": {"review-bot": 5}},
            },
        )
        self.assertEqual(code, 0, saved2)
        text2 = _read(self.cd_path)
        self.assertIn("    overrides:\n      review-bot: 5\n", text2)
        self.assertNotIn("carol:", text2)

        # Remove the last override -> removes overrides: key cleanly.
        code, saved3 = self.run_json(
            "save",
            "--bots-root",
            self.bots_root,
            "--skip-catalog",
            payload={
                "target": {"kind": "automation_settings", "botDir": "alpha", "automation": "crazy-diamond"},
                "expectedSha256": saved2["sha256"],
                "patch": {"round_limits.comment.overrides": {}},
            },
        )
        self.assertEqual(code, 0, saved3)
        text3 = _read(self.cd_path)
        self.assertNotIn("overrides:", text3)
        self.assertIn("    machine: 3\n", text3)
        self.assertIn("    human: 7\n", text3)
        self.assertTrue(text3.endswith(wm_tail))

        # Trailing inline comment on overrides: is preserved when cleared to {}.
        with_comment = (
            "repositories:\n  - example-org/example-app\n"
            "round_limits:\n"
            "  conflict: 5 # keep conflict comment\n"
            "  comment:\n"
            "    overrides: # keep overrides comment\n"
            "      alice: 2\n"
            "    # keep inner comment\n"
        )
        _write(self.cd_path, with_comment)
        code, saved4 = self.run_json(
            "save",
            "--bots-root",
            self.bots_root,
            "--skip-catalog",
            payload={
                "target": {"kind": "automation_settings", "botDir": "alpha", "automation": "crazy-diamond"},
                "expectedSha256": _sha256_file(self.cd_path),
                "patch": {
                    "round_limits.conflict": 9,
                    "round_limits.comment.overrides": {},
                },
            },
        )
        self.assertEqual(code, 0, saved4)
        text4 = _read(self.cd_path)
        self.assertIn("  conflict: 9 # keep conflict comment\n", text4)
        self.assertIn("    overrides: # keep overrides comment\n", text4)
        self.assertIn("    # keep inner comment\n", text4)
        self.assertNotIn("alice:", text4)

    def test_crazy_diamond_round_limits_rejects_invalid_values_and_surfaces_existing_error(self) -> None:
        sha = _sha256_file(self.cd_path)
        invalid_patches = [
            {"round_limits.conflict": 0},
            {"round_limits.conflict": -1},
            {"round_limits.conflict": True},
            {"round_limits.conflict": "5"},
            {"round_limits.ci_failed": 0},
            {"round_limits.comment.machine": 0},
            {"round_limits.comment.human": 0},
            {"round_limits.total": 0},
            {"round_limits.comment.overrides": []},
            {"round_limits.comment.overrides": "alice:2"},
            {"round_limits.comment.overrides": None},
            {"round_limits.comment.overrides": {"org/team": 2}},
            {"round_limits.comment.overrides": {"bad_user": 2}},
            {"round_limits.comment.overrides": {"": 2}},
            {"round_limits.comment.overrides": {"Alice": 2, "alice": 3}},
            {"round_limits.comment.overrides": {"review-bot": 2, "review-bot[bot]": 3}},
            {"round_limits.comment.overrides": {"alice": 0}},
            {"round_limits.comment.overrides": {"alice": -2}},
            {"round_limits.comment.overrides": {"alice": True}},
            {"round_limits.comment.overrides": {"alice": "2"}},
            {"round_limits.comment.overrides": {"alice": 1.5}},
        ]
        for patch in invalid_patches:
            with self.subTest(patch=patch):
                code, err = self.run_json(
                    "save",
                    "--bots-root",
                    self.bots_root,
                    "--skip-catalog",
                    payload={
                        "target": {"kind": "automation_settings", "botDir": "alpha", "automation": "crazy-diamond"},
                        "expectedSha256": sha,
                        "patch": patch,
                    },
                )
                self.assertEqual(code, 1)
                self.assertEqual(err["code"], "validation_error")
        self.assertEqual(_read(self.cd_path), CRAZY_DIAMOND_WITH_WM)

        # Duplicate normalized override already on disk surfaces in settingsError without failing snapshot.
        dup_yaml = (
            "repositories:\n  - example-org/example-app\n"
            "round_limits:\n"
            "  comment:\n"
            "    overrides:\n"
            "      Alice: 2\n"
            "      alice: 3\n"
        )
        _write(self.cd_path, dup_yaml)
        code, snap = self.run_json("snapshot", "--bots-root", self.bots_root, "--skip-catalog")
        self.assertEqual(code, 0, snap)
        cd = {a["name"]: a for a in snap["bots"][0]["automations"]}["crazy-diamond"]
        self.assertIsNotNone(cd["settingsError"])
        self.assertIn("duplicate override", cd["settingsError"])


MOODY_BLUES_SAMPLE = """# mb top comment
repositories:
  - example-org/example-app

# path_globs:
#   - "**/migrations/**"

checks:
  interrogate: true # inline bool comment
  blast_radius: false
  thermos: false

require_ci_green: true
max_parallel_workers: 1
state_dir: "state/moody-blues"
artifacts_dir: "state/verifications"
publish_pr_artifact: false

worker_models:
  default:
    claude:
      model: claude-opus-5-6
      effort: high
"""


REPLIES_SAMPLE = """\
# My replies
repositories: [example-org/example-app]
replies:
  human:   # people
    wont_fix: post   # they like answers
    # between
    fixed: post
  overrides:
    carol:
      agree: none
actions:
  comment: triage_fix
"""


class ReplySettingsApiTest(BotConfigApiFixtureTest):
    HUMAN, MACHINE = "replies.human.wont_fix_allowed", "replies.machine.wont_fix_allowed"

    def setUp(self) -> None:
        super().setUp()
        self.cd_path = os.path.join(self.make_bot("alpha", agent="claude", name="Alpha"), "config", "automations",
                                    "crazy-diamond.yaml")
        _write(self.cd_path, REPLIES_SAMPLE)

    def entry(self) -> dict:
        code, snap = self.run_json("snapshot", "--bots-root", self.bots_root, "--skip-catalog")
        self.assertEqual(code, 0, snap)
        return snap["bots"][0]["automations"][0]

    def values(self) -> tuple:
        entry = self.entry()
        return tuple((entry["settings"][key], key in entry["settingsExplicitKeys"]) for key in (self.HUMAN, self.MACHINE))

    def save(self, patch: dict, code: int = 0) -> dict:
        got, res = self.run_json(
            "save", "--bots-root", self.bots_root, "--skip-catalog",
            payload={"target": {"kind": "automation_settings", "botDir": "alpha", "automation": "crazy-diamond"},
                     "expectedSha256": _sha256_file(self.cd_path), "patch": patch})
        self.assertEqual(got, code, res)
        return res

    def test_unset_reads_as_the_wont_fix_beside_it(self) -> None:
        self.assertEqual(self.values(), (("post", False), ("draft", False)))
        for value in ("draft", "react", "none"):
            _write(self.cd_path, REPLIES_SAMPLE.replace("wont_fix: post", f"wont_fix: {value}"))
            self.assertEqual(self.values()[0], (value, False))
            self.assertIsNone(self.entry()["settingsError"])
        [field] = [f for f in self.entry()["settingsSchema"] if f["key"] == self.HUMAN]
        self.assertEqual((field["options"], field["default"], field["inherits"]),
                         (["post", "draft"], "draft", "replies.human.wont_fix"))

    def test_saves_a_value_and_takes_it_out_again(self) -> None:
        self.save({self.HUMAN: "draft", self.MACHINE: "post"})
        self.assertEqual(self.values(), (("draft", True), ("post", True)))
        self.assertEqual(
            _read(self.cd_path),
            REPLIES_SAMPLE.replace("    fixed: post\n", "    fixed: post\n    wont_fix_allowed: draft\n")
            .replace("      agree: none\n", "      agree: none\n  machine:\n    wont_fix_allowed: post\n"))
        self.save({self.HUMAN: ""})
        self.assertEqual(self.values(), (("post", False), ("post", True)))
        self.assertEqual(
            _read(self.cd_path),
            REPLIES_SAMPLE.replace("      agree: none\n", "      agree: none\n  machine:\n    wont_fix_allowed: post\n"))
        self.assertEqual(self.save({self.HUMAN: ""})["action"], "noop")
        self.save({self.MACHINE: ""})  # the last key of its section
        self.assertEqual(self.values(), (("post", False), ("draft", False)))
        self.assertIsNone(self.entry()["settingsError"])

    def test_taking_it_out_keeps_the_comment_of_its_line(self) -> None:
        _write(self.cd_path, REPLIES_SAMPLE.replace("    # between\n", "    wont_fix_allowed: draft   # ask me\n    # between\n"))
        self.save({self.HUMAN: ""})
        self.assertEqual(_read(self.cd_path), REPLIES_SAMPLE.replace("    # between\n", "    # ask me\n    # between\n"))

    def test_refuses_what_crazy_diamond_refuses(self) -> None:
        for bad in ("react", "none", "skill:x"):
            self.assertEqual(self.save({self.HUMAN: bad}, code=1)["code"], "validation_error")
        self.assertEqual(self.save({"actions.comment": ""}, code=1)["code"], "validation_error")
        self.assertEqual(_read(self.cd_path), REPLIES_SAMPLE)
        _write(self.cd_path, REPLIES_SAMPLE.replace("    # between\n", "    wont_fix_allowed: react\n"))
        self.assertEqual(self.values()[0], ("react", True))
        self.assertIn("wont_fix_allowed: react is not one of post, draft", self.entry()["settingsError"])


class VerificationSettingsApiTest(BotConfigApiFixtureTest):
    """moody-blues, and the crazy-diamond settings that read its results."""

    def setUp(self) -> None:
        super().setUp()
        self.bot = self.make_bot("alpha", agent="claude", name="Alpha")
        self.mb_path = os.path.join(self.bot, "config", "automations", "moody-blues.yaml")
        self.cd_path = os.path.join(self.bot, "config", "automations", "crazy-diamond.yaml")
        _write(self.mb_path, MOODY_BLUES_SAMPLE)
        _write(self.cd_path, CRAZY_DIAMOND_WITH_WM)

    def entry(self, name: str) -> dict:
        code, snap = self.run_json("snapshot", "--bots-root", self.bots_root, "--skip-catalog")
        self.assertEqual(code, 0, snap)
        return {a["name"]: a for a in snap["bots"][0]["automations"]}[name]

    def save(self, name: str, patch: dict) -> tuple[int, dict]:
        return self.run_json(
            "save",
            "--bots-root",
            self.bots_root,
            "--skip-catalog",
            payload={
                "target": {"kind": "automation_settings", "botDir": "alpha", "automation": name},
                "expectedSha256": _sha256_file(os.path.join(self.bot, "config", "automations", f"{name}.yaml")),
                "patch": patch,
            },
        )

    def test_moody_blues_saves_every_setting_and_moody_blues_reads_it_back(self) -> None:
        code, res = self.save(
            "moody-blues",
            {
                "repositories": ["example-org/example-app", "example-org/second-app"],
                "path_globs": ["**/webhooks/**"],
                "exclude.labels": ["no-moody-blues"],
                "exclude.branches": ["release/*"],
                "exclude.drafts": True,
                "checks.interrogate": False,
                "checks.blast_radius": True,
                "checks.thermos": True,
                "require_ci_green": False,
                "max_parallel_workers": 3,
                "state_dir": "state/mb",
                "artifacts_dir": "state/results",
                "crazy_diamond_outlook": "state/crazy-diamond/outlook.json",
                "publish_pr_artifact": True,
            },
        )
        self.assertEqual(code, 0, res)

        cfg = moody_blues.load_config(self.bot)
        self.assertEqual(cfg.repositories, ("example-org/example-app", "example-org/second-app"))
        self.assertEqual(cfg.path_globs, ("**/webhooks/**",))
        self.assertEqual(cfg.exclude_labels, ("no-moody-blues",))
        self.assertEqual(cfg.exclude_branches, ("release/*",))
        self.assertTrue(cfg.exclude_drafts)
        self.assertEqual(cfg.checks, {"interrogate": False, "blast_radius": True, "thermos": True})
        self.assertFalse(cfg.require_ci_green)
        self.assertEqual(cfg.max_parallel_workers, 3)
        self.assertEqual(cfg.state_dir, os.path.join(self.bot, "state/mb"))
        self.assertEqual(cfg.artifacts_dir, os.path.join(self.bot, "state/results"))
        self.assertEqual(cfg.crazy_diamond_outlook, os.path.join(self.bot, "state/crazy-diamond/outlook.json"))
        self.assertTrue(cfg.publish_pr_artifact)

        text = _read(self.mb_path)
        self.assertIn("# mb top comment\n", text)
        self.assertIn('# path_globs:\n#   - "**/migrations/**"\n', text)
        self.assertIn("  interrogate: false # inline bool comment\n", text)
        self.assertTrue(text.endswith(MOODY_BLUES_SAMPLE[MOODY_BLUES_SAMPLE.index("worker_models:"):]))

    def test_moody_blues_checks_follow_its_all_or_defaults_rule(self) -> None:
        # Once `checks` is written, moody-blues runs only the checks written as true.
        _write(self.mb_path, "repositories:\n  - example-org/example-app\nchecks:\n  thermos: true\n")
        settings = self.entry("moody-blues")["settings"]
        self.assertEqual(
            {k: v for k, v in settings.items() if k.startswith("checks.")},
            {"checks.interrogate": False, "checks.blast_radius": False, "checks.thermos": True},
        )

        # Without `checks`, interrogate runs by default, and turning another check on keeps it running.
        _write(self.mb_path, "repositories:\n  - example-org/example-app\n")
        self.assertTrue(self.entry("moody-blues")["settings"]["checks.interrogate"])
        code, res = self.save("moody-blues", {"checks.thermos": True})
        self.assertEqual(code, 0, res)
        self.assertEqual(
            moody_blues.load_config(self.bot).checks,
            {"interrogate": True, "blast_radius": False, "thermos": True},
        )

    def test_moody_blues_clears_path_globs_back_to_every_pr(self) -> None:
        code, res = self.save("moody-blues", {"path_globs": ["src/**"]})
        self.assertEqual(code, 0, res)
        code, res = self.save("moody-blues", {"path_globs": []})
        self.assertEqual(code, 0, res)
        self.assertEqual(moody_blues.load_config(self.bot).path_globs, ())
        self.assertEqual(self.entry("moody-blues")["settings"]["path_globs"], [])

        # A comment on the key's own line stays.
        _write(self.mb_path, MOODY_BLUES_SAMPLE + "path_globs: # only these\n  - src/**\n")
        code, res = self.save("moody-blues", {"path_globs": []})
        self.assertEqual(code, 0, res)
        self.assertEqual(_read(self.mb_path), MOODY_BLUES_SAMPLE + "path_globs: # only these\n")
        self.assertEqual(moody_blues.load_config(self.bot).path_globs, ())

    def test_moody_blues_clears_crazy_diamond_outlook_back_to_working_alone(self) -> None:
        code, res = self.save("moody-blues", {"crazy_diamond_outlook": "state/crazy-diamond/outlook.json"})
        self.assertEqual(code, 0, res)
        code, res = self.save("moody-blues", {"crazy_diamond_outlook": ""})
        self.assertEqual(code, 0, res)
        self.assertNotIn("crazy_diamond_outlook", parse_yaml(_read(self.mb_path)))
        self.assertIsNone(moody_blues.load_config(self.bot).crazy_diamond_outlook)
        self.assertEqual(self.entry("moody-blues")["settings"]["crazy_diamond_outlook"], "")

    def test_moody_blues_refuses_what_moody_blues_refuses(self) -> None:
        for patch in (
            {"repositories": []},
            {"repositories": ["not-a-repo"]},
            {"repositories": ["../example-app"]},
            {"path_globs": ["  "]},
            {"checks.interrogate": False},  # the only check that is on
            {"max_parallel_workers": 0},
            {"state_dir": ""},
            {"artifacts_dir": " "},
            {"crazy_diamond_outlook": "/srv/outlook.json"},
            {"crazy_diamond_outlook": "../other-bot/state/crazy-diamond/outlook.json"},
            {"publish_pr_artifact": "true"},
            {"checks.unknown": True},
        ):
            with self.subTest(patch=patch):
                code, res = self.save("moody-blues", patch)
                self.assertEqual(code, 1, res)
                self.assertEqual(res["code"], "validation_error")
                self.assertEqual(_read(self.mb_path), MOODY_BLUES_SAMPLE)

    def test_moody_blues_reports_a_blank_exclude_item_instead_of_ignoring_the_list(self) -> None:
        text = MOODY_BLUES_SAMPLE + "exclude:\n  labels:\n    - no-moody-blues\n    - \"\"\n"
        _write(self.mb_path, text)
        self.assertIn("exclude.labels", self.entry("moody-blues")["settingsError"] or "")
        code, res = self.save("moody-blues", {"exclude.branches": ["  "]})
        self.assertEqual(code, 1, res)
        self.assertEqual(_read(self.mb_path), text)

    def test_moody_blues_worker_models_round_trip(self) -> None:
        self.assertEqual(
            self.entry("moody-blues")["workerModels"],
            {"default": {"claude": {"model": "claude-opus-5-6", "effort": "high"}}},
        )

        def save_models(worker_models: dict) -> tuple[int, dict]:
            return self.run_json(
                "save",
                "--bots-root",
                self.bots_root,
                "--skip-catalog",
                payload={
                    "target": {"kind": "automation_worker_models", "botDir": "alpha", "automation": "moody-blues"},
                    "expectedSha256": _sha256_file(self.mb_path),
                    "workerModels": worker_models,
                },
            )

        code, res = save_models({"default": {"codex": {"model": "example-model", "effort": "low"}}})
        self.assertEqual(code, 0, res)
        models = moody_blues.load_config(self.bot).worker_models
        self.assertEqual({agent: (m.model, m.effort) for agent, m in models.items()}, {"codex": ("example-model", "low")})

        code, res = save_models({"by_event": {"conflict": {"codex": {"model": "example-model"}}}})
        self.assertEqual(code, 1, res)
        self.assertEqual(res["code"], "validation_error")

    def test_crazy_diamond_verifier_settings_save_and_clear(self) -> None:
        code, res = self.save(
            "crazy-diamond",
            {"verifier_artifacts_dir": "state/verifications", "round_limits.verifier": 4, "publish_pr_artifact": True},
        )
        self.assertEqual(code, 0, res)
        entry = self.entry("crazy-diamond")
        self.assertIsNone(entry["settingsError"])
        self.assertEqual(entry["settings"]["verifier_artifacts_dir"], "state/verifications")
        self.assertEqual(entry["settings"]["round_limits.verifier"], 4)
        self.assertTrue(entry["settings"]["publish_pr_artifact"])

        # crazy-diamond refuses an empty path, so clearing it drops the key, which turns verifier events off.
        for bad in ("/srv/verifications", "../verifications", "."):
            with self.subTest(bad=bad):
                code, res = self.save("crazy-diamond", {"verifier_artifacts_dir": bad})
                self.assertEqual(code, 1, res)
                self.assertEqual(res["code"], "validation_error")
        code, res = self.save("crazy-diamond", {"verifier_artifacts_dir": ""})
        self.assertEqual(code, 0, res)
        self.assertNotIn("verifier_artifacts_dir", parse_yaml(_read(self.cd_path)))
        self.assertIsNone(self.entry("crazy-diamond")["settingsError"])


if __name__ == "__main__":
    unittest.main()
