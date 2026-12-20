import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
import unittest

LIB_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
SCRIPT = os.path.join(LIB_DIR, "worker_model.py")
sys.path.insert(0, LIB_DIR)
from worker_model import (  # noqa: E402
    BOT_CONFIG_REL,
    BOT_JSON_REL,
    BOT_SOURCE,
    DEFAULT_SOURCE,
    GLOBAL_CONFIG_REL,
    GLOBAL_SOURCE,
    OVERRIDE_SOURCE,
    ModelSpec,
    ResolvedWorkerModel,
    WorkerModelError,
    format_worker_start_args,
    load_worker_models,
    resolve_agent,
    resolve_worker_model,
)


def _write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


class WorkerModelFixtureTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = self.tmp.name
        self.bots_root = os.path.join(self.root, "bots")
        self.bot_home = os.path.join(self.bots_root, "alpha")
        self.fake_home = os.path.join(self.root, "home")
        os.makedirs(self.bot_home, exist_ok=True)
        os.makedirs(self.fake_home, exist_ok=True)

    def write_global(self, text):
        path = os.path.join(self.bots_root, GLOBAL_CONFIG_REL)
        _write(path, text)
        return path

    def write_bot(self, text):
        path = os.path.join(self.bot_home, BOT_CONFIG_REL)
        _write(path, text)
        return path

    def write_bot_json(self, text):
        path = os.path.join(self.bot_home, BOT_JSON_REL)
        _write(path, text)
        return path

    def run_cli(self, *args, env_extra=None, cwd=None):
        env = {k: v for k, v in os.environ.items() if k != "ORCA_BOTS_ROOT"}
        env["HOME"] = self.fake_home
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        if env_extra:
            env.update(env_extra)
        return subprocess.run(
            [sys.executable, SCRIPT, *args],
            capture_output=True,
            text=True,
            env=env,
            cwd=cwd or self.root,
        )


class ModelTypesTest(unittest.TestCase):
    def test_model_spec_rejects_blank_values(self):
        for model, effort in [("", None), ("   ", None), (None, None), ("m", ""), ("m", "   "), ("m", 1)]:
            with self.subTest(model=model, effort=effort), self.assertRaises(WorkerModelError):
                ModelSpec(model=model, effort=effort)

    def test_resolved_worker_model_enforces_invariants(self):
        resolved = ResolvedWorkerModel(agent="claude", model="m", effort="high", source=BOT_SOURCE)
        self.assertEqual(
            resolved.to_dict(),
            {"agent": "claude", "model": "m", "effort": "high", "source": "bot"},
        )
        invalid = [
            {"agent": "", "source": DEFAULT_SOURCE},
            {"agent": "bad agent", "source": DEFAULT_SOURCE},
            {"agent": "claude", "source": "unknown"},
            {"agent": "claude", "model": None, "effort": "high", "source": OVERRIDE_SOURCE},
            {"agent": "claude", "model": "", "source": OVERRIDE_SOURCE},
            {"agent": "claude", "model": "m", "effort": "   ", "source": OVERRIDE_SOURCE},
        ]
        for kwargs in invalid:
            with self.subTest(kwargs=kwargs), self.assertRaises(WorkerModelError):
                ResolvedWorkerModel(**kwargs)


class ResolveTest(WorkerModelFixtureTest):
    def test_four_level_fallback_and_set_level_replacement(self):
        self.assertEqual(
            resolve_worker_model("claude", bot_home=self.bot_home),
            ResolvedWorkerModel(agent="claude", model=None, effort=None, source=DEFAULT_SOURCE),
        )

        self.write_global("claude:\n  model: global-model\n  effort: high\n")
        self.assertEqual(
            resolve_worker_model("claude", bot_home=self.bot_home),
            ResolvedWorkerModel(agent="claude", model="global-model", effort="high", source=GLOBAL_SOURCE),
        )

        self.write_bot("claude:\n  model: bot-model\n")
        self.assertEqual(
            resolve_worker_model("claude", bot_home=self.bot_home),
            ResolvedWorkerModel(agent="claude", model="bot-model", effort=None, source=BOT_SOURCE),
        )

        self.write_bot("claude:\n  model: bot-model\n  effort: high\n")
        self.assertEqual(
            resolve_worker_model("claude", bot_home=self.bot_home, override={"model": "override-model"}),
            ResolvedWorkerModel(agent="claude", model="override-model", effort=None, source=OVERRIDE_SOURCE),
        )
        self.assertEqual(
            resolve_worker_model(
                "claude",
                bot_home=self.bot_home,
                override={"claude": {"model": "map-model", "effort": "low"}},
            ),
            ResolvedWorkerModel(agent="claude", model="map-model", effort="low", source=OVERRIDE_SOURCE),
        )

    def test_antigravity_without_effort_and_claude_with_effort(self):
        self.write_global(
            "antigravity:\n"
            "  model: gemini-helium-xhigh\n"
            "\n"
            "claude:\n"
            "  model: claude-opus-5-5\n"
            "  effort: high\n"
        )
        antigravity = resolve_worker_model("antigravity", bot_home=self.bot_home)
        claude = resolve_worker_model("claude", bot_home=self.bot_home)
        self.assertEqual(format_worker_start_args(antigravity), ["--agent", "antigravity", "--model", "gemini-helium-xhigh"])
        self.assertEqual(format_worker_start_args(claude), ["--agent", "claude", "--model", "claude-opus-5-5", "--effort", "high"])

    def test_skips_missing_empty_comment_only_and_other_agent_configs(self):
        self.assertEqual(load_worker_models(os.path.join(self.bots_root, "missing.yaml")), {})
        for text in ["", "   \n", "# only a comment\n\n# another\n", "codex:\n  model: other-model\n"]:
            with self.subTest(text=text):
                self.write_global(text)
                self.write_bot(text)
                self.assertEqual(
                    resolve_worker_model("claude", bot_home=self.bot_home, override={"codex": {"model": "x"}}),
                    ResolvedWorkerModel(agent="claude", model=None, effort=None, source=DEFAULT_SOURCE),
                )

    def test_override_variants_and_bot_home_none(self):
        self.write_global("claude:\n  model: global-model\n  effort: medium\n")
        self.assertEqual(
            resolve_worker_model("claude", bot_home=None, bots_root=self.bots_root),
            ResolvedWorkerModel(agent="claude", model="global-model", effort="medium", source=GLOBAL_SOURCE),
        )
        self.assertEqual(
            resolve_worker_model("claude", bot_home=None, bots_root=None),
            ResolvedWorkerModel(agent="claude", model=None, effort=None, source=DEFAULT_SOURCE),
        )
        self.assertEqual(
            resolve_worker_model("claude", bot_home=self.bot_home, override=ModelSpec("spec-model", "high")),
            ResolvedWorkerModel(agent="claude", model="spec-model", effort="high", source=OVERRIDE_SOURCE),
        )
        self.assertEqual(
            resolve_worker_model("claude", bot_home=self.bot_home, override={"model": "dict-model", "effort": None}),
            ResolvedWorkerModel(agent="claude", model="dict-model", effort=None, source=OVERRIDE_SOURCE),
        )
        self.assertEqual(
            resolve_worker_model("claude", bot_home=self.bot_home, override={}),
            ResolvedWorkerModel(agent="claude", model="global-model", effort="medium", source=GLOBAL_SOURCE),
        )
        self.assertEqual(
            resolve_worker_model("claude", bot_home=self.bot_home, override={"codex": ModelSpec("c")}),
            ResolvedWorkerModel(agent="claude", model="global-model", effort="medium", source=GLOBAL_SOURCE),
        )

    def test_explicit_bots_root_overrides_parent_of_bot_home(self):
        other_root = os.path.join(self.root, "other-bots")
        _write(os.path.join(other_root, GLOBAL_CONFIG_REL), "claude:\n  model: other-global\n")
        self.write_global("claude:\n  model: parent-global\n")
        self.assertEqual(
            resolve_worker_model("claude", bot_home=self.bot_home, bots_root=other_root),
            ResolvedWorkerModel(agent="claude", model="other-global", effort=None, source=GLOBAL_SOURCE),
        )

    def test_resolve_agent_behavior(self):
        self.assertEqual(resolve_agent("antigravity", bot_home=self.bot_home), "antigravity")
        with self.assertRaises(WorkerModelError):
            resolve_agent("", bot_home=self.bot_home)
        with self.assertRaises(WorkerModelError):
            resolve_agent(None, bot_home=None)
        with self.assertRaises(WorkerModelError):
            resolve_agent(None, bot_home=self.bot_home)

        self.write_bot_json('{"agent": "claude"}')
        self.assertEqual(resolve_agent(None, bot_home=self.bot_home), "claude")
        with self.assertRaises(WorkerModelError):
            resolve_agent("", bot_home=self.bot_home)

        for bad in ["{", "[]", "{}", '{"agent": ""}', '{"agent": "   "}', '{"agent": "a b"}', '{"agent": 1}']:
            with self.subTest(bad=bad):
                self.write_bot_json(bad)
                with self.assertRaises(WorkerModelError):
                    resolve_agent(None, bot_home=self.bot_home)

    def test_rejects_invalid_yaml_configs(self):
        cases = [
            "claude: [unclosed\n",
            "claude:\n  model: a\nclaude:\n  model: b\n",
            "- claude\n",
            "agents:\n  claude:\n    model: m\n",
            "claude:\n  model: m\n  extra: x\n",
            "claude:\n  effort: high\n",
            'claude:\n  model: ""\n',
            'claude:\n  model: "   "\n',
            'claude:\n  model: m\n  effort: ""\n',
            'claude:\n  model: m\n  effort: "   "\n',
            "claude:\n  model: m\n  effort:\n",
            "claude:\n",
            "claude: foo\n",
            "bad agent:\n  model: m\n",
            "claude:\n  model: [a, b]\n",
            "claude:\n  model: m\n  effort: [high]\n",
        ]
        for text in cases:
            with self.subTest(text=text):
                path = self.write_global(text)
                with self.assertRaisesRegex(WorkerModelError, re.escape(path)):
                    load_worker_models(path)

    def test_corrupt_file_errors_even_when_higher_layer_matches(self):
        self.write_global("codex:\n  effort: high\n")
        with self.assertRaises(WorkerModelError):
            resolve_worker_model("claude", bot_home=self.bot_home, override={"model": "ok"})

        self.write_global("claude:\n  model: ok\n")
        self.write_bot("codex:\n  effort: high\n")
        with self.assertRaises(WorkerModelError):
            resolve_worker_model("claude", bot_home=self.bot_home, override={"model": "ok"})

    def test_unreadable_and_non_utf8_yaml_raise_worker_model_error(self):
        bad_utf8 = os.path.join(self.bots_root, "bad-utf8.yaml")
        with open(bad_utf8, "wb") as f:
            f.write(b"\xff\xfe")
        with self.assertRaisesRegex(WorkerModelError, re.escape(bad_utf8)):
            load_worker_models(bad_utf8)

        dir_path = os.path.join(self.bots_root, "is-a-dir")
        os.makedirs(dir_path)
        with self.assertRaisesRegex(WorkerModelError, re.escape(dir_path)):
            load_worker_models(dir_path)

    def test_rejects_invalid_override_shapes(self):
        cases = [
            "claude-opus-5-5",
            123,
            ["claude-opus-5-5"],
            {"claude": {"model": "m"}, "effort": "high"},
            {"model": "m", "extra": "x"},
            {"effort": "high"},
            {"model": ""},
            {"model": "   "},
            {"model": "m", "effort": ""},
            {"model": "m", "effort": "   "},
            {"codex": {"model": "m", "extra": "x"}},
            {"codex": {"effort": "high"}},
            {"codex": {"model": ""}},
            {"bad agent": {"model": "m"}},
            {"claude": {"model": "m"}, "codex": "bad"},
        ]
        for override in cases:
            with self.subTest(override=override), self.assertRaises(WorkerModelError):
                resolve_worker_model("claude", bot_home=self.bot_home, override=override)


class CliTest(WorkerModelFixtureTest):
    def test_formats_shell_args_and_json(self):
        self.write_bot_json('{"agent": "claude"}')
        self.write_global('claude:\n  model: "model with spaces; echo nope"\n  effort: high\n')

        res_shell = self.run_cli("--home", self.bot_home, "--format", "shell")
        self.assertEqual(res_shell.returncode, 0, res_shell.stderr)
        self.assertEqual(
            shlex.split(res_shell.stdout.strip()),
            ["--agent", "claude", "--model", "model with spaces; echo nope", "--effort", "high"],
        )
        self.assertIn("'", res_shell.stdout.strip())

        res_args = self.run_cli("--home", self.bot_home, "--format", "args")
        self.assertEqual(res_args.returncode, 0, res_args.stderr)
        self.assertEqual(
            res_args.stdout.splitlines(),
            ["--agent", "claude", "--model", "model with spaces; echo nope", "--effort", "high"],
        )

        res_json = self.run_cli("--home", self.bot_home, "--format", "json")
        self.assertEqual(res_json.returncode, 0, res_json.stderr)
        self.assertEqual(
            json.loads(res_json.stdout),
            {"agent": "claude", "model": "model with spaces; echo nope", "effort": "high", "source": "global"},
        )

    def test_default_home_dot_and_bots_root_precedence(self):
        self.write_bot_json('{"agent": "antigravity"}')
        self.write_global("antigravity:\n  model: parent-model\n")
        env_root = os.path.join(self.root, "env-bots")
        flag_root = os.path.join(self.root, "flag-bots")
        _write(os.path.join(env_root, GLOBAL_CONFIG_REL), "antigravity:\n  model: env-model\n")
        _write(os.path.join(flag_root, GLOBAL_CONFIG_REL), "antigravity:\n  model: flag-model\n")

        res_default = self.run_cli(cwd=self.bot_home)
        self.assertEqual(res_default.returncode, 0, res_default.stderr)
        self.assertEqual(res_default.stdout.strip(), "--agent antigravity --model parent-model")

        res_empty_env = self.run_cli("--home", self.bot_home, env_extra={"ORCA_BOTS_ROOT": ""})
        self.assertEqual(res_empty_env.returncode, 0, res_empty_env.stderr)
        self.assertEqual(res_empty_env.stdout.strip(), "--agent antigravity --model parent-model")

        res_env = self.run_cli("--home", self.bot_home, env_extra={"ORCA_BOTS_ROOT": env_root})
        self.assertEqual(res_env.returncode, 0, res_env.stderr)
        self.assertEqual(res_env.stdout.strip(), "--agent antigravity --model env-model")

        res_flag = self.run_cli(
            "--home", self.bot_home, "--bots-root", flag_root, env_extra={"ORCA_BOTS_ROOT": env_root}
        )
        self.assertEqual(res_flag.returncode, 0, res_flag.stderr)
        self.assertEqual(res_flag.stdout.strip(), "--agent antigravity --model flag-model")

    def test_cli_override_and_symlink_execution(self):
        self.write_bot("claude:\n  model: bot-model\n  effort: high\n")
        link_path = os.path.join(self.root, "worker_model_link.py")
        os.symlink(SCRIPT, link_path)

        env = {k: v for k, v in os.environ.items() if k != "ORCA_BOTS_ROOT"}
        env["HOME"] = self.fake_home
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        res = subprocess.run(
            [
                sys.executable,
                link_path,
                "--home",
                self.bot_home,
                "--agent",
                "claude",
                "--override-model",
                "override-model",
                "--format",
                "json",
            ],
            capture_output=True,
            text=True,
            env=env,
            cwd=self.root,
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(
            json.loads(res.stdout),
            {"agent": "claude", "model": "override-model", "effort": None, "source": "override"},
        )

        res_with_effort = self.run_cli(
            "--home",
            self.bot_home,
            "--agent",
            "claude",
            "--override-model",
            "override-model",
            "--override-effort",
            "low",
            "--format",
            "json",
        )
        self.assertEqual(res_with_effort.returncode, 0, res_with_effort.stderr)
        self.assertEqual(
            json.loads(res_with_effort.stdout),
            {"agent": "claude", "model": "override-model", "effort": "low", "source": "override"},
        )

    def test_cli_errors_exit_nonzero_with_prefix(self):
        self.write_bot_json('{"agent": "claude"}')
        cases = [
            ("--home", self.bot_home, "--override-effort", "high"),
            ("--home", self.bot_home, "--agent", ""),
            ("--home", self.bot_home, "--override-model", ""),
            ("--home", self.bot_home, "--override-model", "m", "--override-effort", "   "),
        ]
        for args in cases:
            with self.subTest(args=args):
                res = self.run_cli(*args)
                self.assertEqual(res.returncode, 1)
                self.assertTrue(res.stderr.startswith("worker_model: "), res.stderr)


if __name__ == "__main__":
    unittest.main()
