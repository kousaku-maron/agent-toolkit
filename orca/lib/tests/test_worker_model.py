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
    AGY_CLI_ENV,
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
        env = {
            k: v
            for k, v in os.environ.items()
            if k not in ("ORCA_BOTS_ROOT", AGY_CLI_ENV)
        }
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

    def make_fake_agy(self, body, *, name="fake_agy.py"):
        script_path = os.path.join(self.root, name)
        _write(script_path, "#!/usr/bin/env python3\n" + body)
        os.chmod(script_path, 0o755)
        return script_path

    def make_usage_agy(self, groups, *, status="SUCCESS", command_name="usage", marker=None, delay=0, name="fake_agy.py"):
        payload = {
            "status": status,
            "command": {"name": command_name, "data": {"groups": groups}},
        }
        marker_line = ""
        if marker is not None:
            marker_line = f"open({marker!r}, 'a', encoding='utf-8').write('called\\n')\n"
        return self.make_fake_agy(
            f"import json, sys, time\ntime.sleep({delay})\n"
            + marker_line
            + "assert sys.argv[1:] == ['usage', '--json'], sys.argv[1:]\n"
            + f"print({json.dumps(json.dumps(payload))})\n",
            name=name,
        )


class ModelTypesTest(unittest.TestCase):
    def test_model_spec_rejects_blank_values(self):
        for model, effort in [("", None), ("   ", None), (None, None), ("m", ""), ("m", "   "), ("m", 1)]:
            with self.subTest(model=model, effort=effort), self.assertRaises(WorkerModelError):
                ModelSpec(model=model, effort=effort)

    def test_model_spec_fallback_invariants_and_hashability(self):
        spec = ModelSpec(model="gemini-helium-high", fallbacks=("claude-opus-5-5-high", "claude-sonnet-5-5-high"), min_remaining_percent=10)
        self.assertEqual(len({spec}), 1)
        invalid = [
            {"model": "m", "fallbacks": ["a"]},
            {"model": "m", "fallbacks": "a"},
            {"model": "m", "fallbacks": ("",)},
            {"model": "m", "fallbacks": ("   ",)},
            {"model": "m", "fallbacks": ("m",)},
            {"model": "m", "fallbacks": ("a", "a")},
            {"model": "m", "fallbacks": (1,)},
            {"model": "m", "min_remaining_percent": 5},
            {"model": "m", "fallbacks": ("a",), "min_remaining_percent": -1},
            {"model": "m", "fallbacks": ("a",), "min_remaining_percent": 101},
            {"model": "m", "fallbacks": ("a",), "min_remaining_percent": True},
            {"model": "m", "fallbacks": ("a",), "min_remaining_percent": False},
            {"model": "m", "fallbacks": ("a",), "min_remaining_percent": 5.5},
            {"model": "m", "fallbacks": ("a",), "min_remaining_percent": "5"},
        ]
        for kwargs in invalid:
            with self.subTest(kwargs=kwargs), self.assertRaises(WorkerModelError):
                ModelSpec(**kwargs)

    def test_resolved_worker_model_enforces_invariants(self):
        resolved = ResolvedWorkerModel(agent="claude", model="m", effort="high", source=BOT_SOURCE)
        self.assertEqual(
            resolved.to_dict(),
            {"agent": "claude", "model": "m", "effort": "high", "source": "bot"},
        )
        fallback_resolved = ResolvedWorkerModel(
            agent="antigravity",
            model="claude-opus-5-5-high",
            source=GLOBAL_SOURCE,
            fallback_used=True,
            primary_model="gemini-helium-high",
        )
        self.assertEqual(
            fallback_resolved.to_dict(),
            {
                "agent": "antigravity",
                "model": "claude-opus-5-5-high",
                "effort": None,
                "source": "global",
                "fallback_used": True,
                "primary_model": "gemini-helium-high",
            },
        )
        invalid = [
            {"agent": "", "source": DEFAULT_SOURCE},
            {"agent": "bad agent", "source": DEFAULT_SOURCE},
            {"agent": "claude", "source": "unknown"},
            {"agent": "claude", "model": None, "effort": "high", "source": OVERRIDE_SOURCE},
            {"agent": "claude", "model": "", "source": OVERRIDE_SOURCE},
            {"agent": "claude", "model": "m", "effort": "   ", "source": OVERRIDE_SOURCE},
            {"agent": "antigravity", "model": None, "source": OVERRIDE_SOURCE, "fallback_used": True, "primary_model": "p"},
            {"agent": "antigravity", "model": "m", "source": OVERRIDE_SOURCE, "fallback_used": True, "primary_model": None},
            {"agent": "antigravity", "model": "m", "source": OVERRIDE_SOURCE, "fallback_used": True, "primary_model": "   "},
            {"agent": "antigravity", "model": "m", "source": OVERRIDE_SOURCE, "fallback_used": True, "primary_model": "m"},
            {"agent": "antigravity", "model": "m", "source": OVERRIDE_SOURCE, "fallback_used": False, "primary_model": "p"},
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
            "  model: claude-opus-5-6\n"
            "  effort: high\n"
        )
        antigravity = resolve_worker_model("antigravity", bot_home=self.bot_home)
        claude = resolve_worker_model("claude", bot_home=self.bot_home)
        self.assertEqual(format_worker_start_args(antigravity), ["--agent", "antigravity", "--model", "gemini-helium-xhigh"])
        self.assertEqual(format_worker_start_args(claude), ["--agent", "claude", "--model", "claude-opus-5-6", "--effort", "high"])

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
            "claude-opus-5-6",
            123,
            ["claude-opus-5-6"],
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


class FallbackValidationTest(WorkerModelFixtureTest):
    def test_parses_block_and_inline_fallbacks_and_bounds(self):
        cases = [
            (
                "antigravity:\n  model: gemini-helium-high\n  fallbacks:\n    - claude-opus-5-5-high\n    - claude-sonnet-5-5-high\n  min_remaining_percent: 0\n",
                ModelSpec("gemini-helium-high", None, ("claude-opus-5-5-high", "claude-sonnet-5-5-high"), 0),
            ),
            (
                "antigravity:\n  model: gemini-helium-high\n  fallbacks: [claude-opus-5-5-high, gpt-oss-120b]\n  min_remaining_percent: 100\n",
                ModelSpec("gemini-helium-high", None, ("claude-opus-5-5-high", "gpt-oss-120b"), 100),
            ),
            (
                "antigravity:\n  model: gemini-helium-high\n  fallbacks:\n    - claude-opus-5-5-high\n",
                ModelSpec("gemini-helium-high", None, ("claude-opus-5-5-high",), None),
            ),
        ]
        for text, expected in cases:
            with self.subTest(text=text):
                path = self.write_global(text)
                self.assertEqual(load_worker_models(path), {"antigravity": expected})

    def test_rejects_invalid_fallback_yaml(self):
        cases = [
            "claude:\n  model: claude-opus-5-6\n  fallbacks:\n    - claude-sonnet-5-6\n",
            "codex:\n  model: gpt-5\n  fallbacks: [other]\n",
            "claude:\n  model: claude-opus-5-6\n  min_remaining_percent: 5\n",
            "antigravity:\n  model: gemini-helium-high\n  fallback: claude-opus-5-5-high\n",
            "antigravity:\n  fallbacks:\n    - claude-opus-5-5-high\n",
            "antigravity:\n  model: gemini-helium-high\n  fallbacks: claude-opus-5-5-high\n",
            "antigravity:\n  model: gemini-helium-high\n  fallbacks: []\n",
            "antigravity:\n  model: gemini-helium-high\n  fallbacks:\n",
            'antigravity:\n  model: gemini-helium-high\n  fallbacks: [""]\n',
            'antigravity:\n  model: gemini-helium-high\n  fallbacks: ["   "]\n',
            "antigravity:\n  model: gemini-helium-high\n  fallbacks:\n    - gemini-helium-high\n",
            "antigravity:\n  model: gemini-helium-high\n  fallbacks:\n    - claude-opus-5-5-high\n    - claude-opus-5-5-high\n",
            "antigravity:\n  model: gemini-helium-high\n  min_remaining_percent: 5\n",
            "antigravity:\n  model: gemini-helium-high\n  fallbacks: [claude-opus-5-5-high]\n  min_remaining_percent:\n",
            "antigravity:\n  model: gemini-helium-high\n  fallbacks: [claude-opus-5-5-high]\n  min_remaining_percent: -1\n",
            "antigravity:\n  model: gemini-helium-high\n  fallbacks: [claude-opus-5-5-high]\n  min_remaining_percent: 101\n",
            "antigravity:\n  model: gemini-helium-high\n  fallbacks: [claude-opus-5-5-high]\n  min_remaining_percent: 5.0\n",
            "antigravity:\n  model: gemini-helium-high\n  fallbacks: [claude-opus-5-5-high]\n  min_remaining_percent: true\n",
            "antigravity:\n  model: gemini-helium-high\n  fallbacks: [claude-opus-5-5-high]\n  min_remaining_percent: false\n",
            'antigravity:\n  model: gemini-helium-high\n  fallbacks: [claude-opus-5-5-high]\n  min_remaining_percent: " 5 "\n',
            'antigravity:\n  model: gemini-helium-high\n  fallbacks: [claude-opus-5-5-high]\n  min_remaining_percent: ""\n',
            "antigravity:\n  model: gemini-helium-high\n  fallbacks: [claude-opus-5-5-high]\n  min_remaining_percent: abc\n",
        ]
        for text in cases:
            with self.subTest(text=text):
                path = self.write_global(text)
                with self.assertRaises(WorkerModelError):
                    load_worker_models(path)

    def test_override_rejects_invalid_fallbacks_and_replaces_lower_layer(self):
        self.write_global(
            "antigravity:\n"
            "  model: gemini-helium-high\n"
            "  fallbacks:\n"
            "    - claude-opus-5-5-high\n"
            "  min_remaining_percent: 20\n"
        )
        # Bot layer without fallbacks replaces global set completely (no quota call).
        self.write_bot("antigravity:\n  model: gemini-helium-low\n")
        marker = os.path.join(self.root, "agy.called")
        fake_agy = self.make_usage_agy([], marker=marker)
        res = self.run_cli(
            "--home", self.bot_home, "--agent", "antigravity", "--format", "json",
            env_extra={AGY_CLI_ENV: fake_agy},
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(json.loads(res.stdout)["model"], "gemini-helium-low")
        self.assertFalse(os.path.exists(marker))

        # Override accepts fallbacks: null as unset.
        self.assertEqual(
            resolve_worker_model(
                "antigravity",
                bot_home=self.bot_home,
                override={"model": "gemini-helium-xhigh", "fallbacks": None, "min_remaining_percent": None},
                check_quota=False,
            ),
            ResolvedWorkerModel(agent="antigravity", model="gemini-helium-xhigh", source=OVERRIDE_SOURCE),
        )

        # Invalid overrides raise WorkerModelError.
        invalid = [
            ("claude", ModelSpec("claude-opus-5-6", fallbacks=("claude-sonnet-5-6",))),
            ("claude", {"claude": ModelSpec("claude-opus-5-6", fallbacks=("claude-sonnet-5-6",))}),
            ("claude", {"model": "claude-opus-5-6", "fallbacks": ["claude-sonnet-5-6"]}),
            ("antigravity", {"model": "gemini-helium-high", "fallback": "claude-opus-5-5-high"}),
            ("antigravity", {"model": "gemini-helium-high", "fallbacks": []}),
            ("antigravity", {"model": "gemini-helium-high", "fallbacks": ["claude-opus-5-5-high"], "min_remaining_percent": "5"}),
            ("antigravity", {"model": "gemini-helium-high", "fallbacks": ["claude-opus-5-5-high"], "min_remaining_percent": True}),
            ("antigravity", {"model": "gemini-helium-high", "fallbacks": None, "min_remaining_percent": 5}),
        ]
        for agent, override in invalid:
            with self.subTest(agent=agent, override=override), self.assertRaises(WorkerModelError):
                resolve_worker_model(agent, bot_home=self.bot_home, override=override, check_quota=False)


class QuotaFallbackCliTest(WorkerModelFixtureTest):
    def setUp(self):
        super().setUp()
        self.write_bot_json('{"agent": "antigravity"}')

    def _groups(self, gemini_5h, gemini_weekly, claude_5h, claude_weekly):
        return [
            {
                "name": "Gemini Models",
                "buckets": [
                    {"name": "5h", "remaining_fraction": gemini_5h},
                    {"name": "weekly", "remaining_fraction": gemini_weekly},
                ],
            },
            {
                "name": "Claude and GPT models",
                "buckets": [
                    {"name": "5h", "remaining_fraction": claude_5h},
                    {"name": "weekly", "remaining_fraction": claude_weekly},
                ],
            },
        ]

    def test_keeps_primary_when_remaining_at_or_above_threshold(self):
        self.write_global(
            "antigravity:\n"
            "  model: gemini-helium-high\n"
            "  fallbacks:\n"
            "    - claude-opus-5-5-high\n"
        )
        fake_agy = self.make_usage_agy(self._groups(0.05, 0.9, 0.8, 0.8))
        res_json = self.run_cli("--home", self.bot_home, "--format", "json", env_extra={AGY_CLI_ENV: fake_agy})
        self.assertEqual(res_json.returncode, 0, res_json.stderr)
        data = json.loads(res_json.stdout)
        self.assertEqual(data, {"agent": "antigravity", "model": "gemini-helium-high", "effort": None, "source": "global"})

        res_shell = self.run_cli("--home", self.bot_home, "--format", "shell", env_extra={AGY_CLI_ENV: fake_agy})
        self.assertEqual(res_shell.stdout.strip(), "--agent antigravity --model gemini-helium-high")

    def test_switches_to_first_candidate_meeting_threshold_and_handles_min_bucket(self):
        self.write_global(
            "antigravity:\n"
            "  model: gemini-helium-high\n"
            "  fallbacks:\n"
            "    - gemini-helium-low\n"
            "    - claude-opus-5-5-high\n"
            "    - claude-sonnet-5-5-high\n"
        )
        for g5, gw in [(0.04, 0.8), (0.8, 0.04)]:
            with self.subTest(g5=g5, gw=gw):
                fake_agy = self.make_usage_agy(self._groups(g5, gw, 0.5, 0.5))
                res_json = self.run_cli("--home", self.bot_home, "--format", "json", env_extra={AGY_CLI_ENV: fake_agy})
                self.assertEqual(res_json.returncode, 0, res_json.stderr)
                self.assertEqual(
                    json.loads(res_json.stdout),
                    {
                        "agent": "antigravity",
                        "model": "claude-opus-5-5-high",
                        "effort": None,
                        "source": "global",
                        "fallback_used": True,
                        "primary_model": "gemini-helium-high",
                    },
                )
                res_shell = self.run_cli("--home", self.bot_home, "--format", "shell", env_extra={AGY_CLI_ENV: fake_agy})
                self.assertEqual(res_shell.stdout.strip(), "--agent antigravity --model claude-opus-5-5-high")

    def test_custom_threshold_and_decimal_precision(self):
        self.write_global(
            "antigravity:\n"
            "  model: gemini-helium-high\n"
            "  fallbacks:\n"
            "    - claude-opus-5-5-high\n"
            "  min_remaining_percent: 29\n"
        )
        # In float arithmetic 0.29 * 100 < 29; Decimal keeps primary.
        fake_agy = self.make_usage_agy(self._groups(0.29, 0.9, 0.9, 0.9))
        res = self.run_cli("--home", self.bot_home, "--format", "json", env_extra={AGY_CLI_ENV: fake_agy})
        self.assertEqual(json.loads(res.stdout)["model"], "gemini-helium-high")

        fake_low = self.make_usage_agy(self._groups(0.289, 0.9, 0.9, 0.9))
        res_low = self.run_cli("--home", self.bot_home, "--format", "json", env_extra={AGY_CLI_ENV: fake_low})
        self.assertEqual(json.loads(res_low.stdout)["model"], "claude-opus-5-5-high")

    def test_all_below_threshold_picks_highest_and_ties_prefer_earliest(self):
        self.write_global(
            "antigravity:\n"
            "  model: gemini-helium-high\n"
            "  fallbacks:\n"
            "    - claude-opus-5-5-high\n"
            "    - claude-sonnet-5-5-high\n"
        )
        # Both groups at 0% -> keep primary.
        res0 = self.run_cli("--home", self.bot_home, "--format", "json", env_extra={AGY_CLI_ENV: self.make_usage_agy(self._groups(0, 0, 0, 0))})
        self.assertEqual(json.loads(res0.stdout)["model"], "gemini-helium-high")
        self.assertNotIn("fallback_used", json.loads(res0.stdout))

        # Primary 2%, fallback lower (1%) -> keep primary.
        res_lower = self.run_cli("--home", self.bot_home, "--format", "json", env_extra={AGY_CLI_ENV: self.make_usage_agy(self._groups(0.02, 0.5, 0.01, 0.5))})
        self.assertEqual(json.loads(res_lower.stdout)["model"], "gemini-helium-high")

        # Primary 2%, both Claude fallbacks 4% (< 5%) -> pick earliest fallback.
        res_tie = self.run_cli("--home", self.bot_home, "--format", "json", env_extra={AGY_CLI_ENV: self.make_usage_agy(self._groups(0.02, 0.5, 0.04, 0.5))})
        data_tie = json.loads(res_tie.stdout)
        self.assertEqual(data_tie["model"], "claude-opus-5-5-high")
        self.assertTrue(data_tie["fallback_used"])
        self.assertEqual(data_tie["primary_model"], "gemini-helium-high")

    def test_unknown_prefixes_and_same_group_and_no_quota_flag(self):
        # Unknown primary skips calling agy.
        self.write_global(
            "antigravity:\n"
            "  model: custom-primary\n"
            "  fallbacks: [claude-opus-5-5-high]\n"
        )
        marker = os.path.join(self.root, "unknown.called")
        fake_agy = self.make_usage_agy(self._groups(0, 0, 1, 1), marker=marker)
        res = self.run_cli("--home", self.bot_home, "--format", "json", env_extra={AGY_CLI_ENV: fake_agy})
        self.assertEqual(json.loads(res.stdout)["model"], "custom-primary")
        self.assertFalse(os.path.exists(marker))

        # Unknown fallback is selected when primary is below threshold.
        self.write_global(
            "antigravity:\n"
            "  model: gemini-helium-high\n"
            "  fallbacks: [custom-fallback]\n"
        )
        res_fb = self.run_cli("--home", self.bot_home, "--format", "json", env_extra={AGY_CLI_ENV: self.make_usage_agy(self._groups(0.01, 0.5, 0.01, 0.5))})
        data_fb = json.loads(res_fb.stdout)
        self.assertEqual(data_fb["model"], "custom-fallback")
        self.assertTrue(data_fb["fallback_used"])

        # Same-group fallback keeps primary.
        self.write_global(
            "antigravity:\n"
            "  model: gemini-helium-high\n"
            "  fallbacks: [gemini-helium-low]\n"
        )
        res_same = self.run_cli("--home", self.bot_home, "--format", "json", env_extra={AGY_CLI_ENV: self.make_usage_agy(self._groups(0.01, 0.5, 0.9, 0.9))})
        self.assertEqual(json.loads(res_same.stdout)["model"], "gemini-helium-high")

        # --no-quota-check skips calling agy.
        self.write_global(
            "antigravity:\n"
            "  model: gemini-helium-high\n"
            "  fallbacks: [claude-opus-5-5-high]\n"
        )
        marker2 = os.path.join(self.root, "noquota.called")
        res_skip = self.run_cli(
            "--home", self.bot_home, "--no-quota-check", "--format", "json",
            env_extra={AGY_CLI_ENV: self.make_usage_agy(self._groups(0, 0, 1, 1), marker=marker2)},
        )
        self.assertEqual(json.loads(res_skip.stdout)["model"], "gemini-helium-high")
        self.assertFalse(os.path.exists(marker2))

    def test_fail_open_cases(self):
        self.write_global(
            "antigravity:\n"
            "  model: gemini-helium-high\n"
            "  fallbacks: [claude-opus-5-5-high]\n"
        )
        bad_scripts = {
            "missing": os.path.join(self.root, "no-such-agy"),
            "nonzero": self.make_fake_agy("import sys; sys.exit(2)\n", name="agy_nonzero.py"),
            "bad_json": self.make_fake_agy("print('not json')\n", name="agy_bad_json.py"),
            "bad_status": self.make_usage_agy(self._groups(0, 0, 1, 1), status="ERROR", name="agy_bad_status.py"),
            "missing_primary": self.make_usage_agy([
                {"name": "Claude and GPT models", "buckets": [{"name": "5h", "remaining_fraction": 1.0}]}
            ], name="agy_missing_primary.py"),
            "missing_fallback": self.make_usage_agy([
                {"name": "Gemini Models", "buckets": [{"name": "5h", "remaining_fraction": 0.01}]}
            ], name="agy_missing_fallback.py"),
            "bool_fraction": self.make_usage_agy([
                {"name": "Gemini Models", "buckets": [{"name": "5h", "remaining_fraction": False}]},
                {"name": "Claude and GPT models", "buckets": [{"name": "5h", "remaining_fraction": 1.0}]},
            ], name="agy_bool_fraction.py"),
            "str_fraction": self.make_usage_agy([
                {"name": "Gemini Models", "buckets": [{"name": "5h", "remaining_fraction": "0.01"}]},
                {"name": "Claude and GPT models", "buckets": [{"name": "5h", "remaining_fraction": 1.0}]},
            ], name="agy_str_fraction.py"),
            "nan_fraction": self.make_fake_agy(
                "print('{\"status\": \"SUCCESS\", \"command\": {\"name\": \"usage\", \"data\": {\"groups\": [{\"name\": \"Gemini Models\", \"buckets\": [{\"remaining_fraction\": NaN}]}]}}}')\n",
                name="agy_nan_fraction.py",
            ),
        }
        no_gemini = "no remaining quota for 'Gemini Models'"
        reasons = {
            "missing": "No such file or directory",
            "nonzero": "exit code 2",
            "bad_json": "not the expected JSON",
            "bad_status": "not the expected JSON",
            "missing_primary": no_gemini,
            "missing_fallback": "no remaining quota for 'Claude and GPT models'",
            "bool_fraction": no_gemini,
            "str_fraction": no_gemini,
            "nan_fraction": no_gemini,
        }
        for name, script in bad_scripts.items():
            with self.subTest(case=name):
                res = self.run_cli(
                    "--home", self.bot_home, "--format", "json", env_extra={AGY_CLI_ENV: script}
                )
                self.assertEqual(res.returncode, 0, f"{name}: {res.stderr}")
                data = json.loads(res.stdout)
                self.assertEqual(data["model"], "gemini-helium-high", name)
                self.assertNotIn("fallback_used", data, name)
                self.assert_one_reason(res.stderr, reasons[name])

    def assert_one_reason(self, stderr, reason):
        self.assertEqual(len(stderr.splitlines()), 1, stderr)
        self.assertTrue(stderr.startswith("worker_model: "), stderr)
        self.assertIn(reason, stderr)

    def test_switches_when_agy_answers_as_slowly_as_the_real_one(self):
        self.write_global(
            "antigravity:\n"
            "  model: gemini-helium-high\n"
            "  fallbacks: [claude-opus-5-5-high]\n"
        )
        slow_agy = self.make_usage_agy(self._groups(0.9, 0.02, 0.8, 0.8), delay=5.5)
        res = self.run_cli("--home", self.bot_home, "--format", "shell", env_extra={AGY_CLI_ENV: slow_agy})
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(res.stdout.strip(), "--agent antigravity --model claude-opus-5-5-high")
        self.assertEqual(res.stderr, "")

    def test_timeout_keeps_primary_and_says_why(self):
        self.write_global(
            "antigravity:\n"
            "  model: gemini-helium-high\n"
            "  fallbacks: [claude-opus-5-5-high]\n"
        )
        hanging_agy = self.make_usage_agy(self._groups(0, 0, 1, 1), delay=30)
        res = subprocess.run(
            [sys.executable, "-c",
             "import sys, worker_model\n"
             "worker_model.QUOTA_TIMEOUT_SECONDS = 0.2\n"
             "sys.exit(worker_model.main(sys.argv[1:]))",
             "--home", self.bot_home],
            capture_output=True,
            text=True,
            env=dict(os.environ, HOME=self.fake_home, PYTHONPATH=LIB_DIR, PYTHONDONTWRITEBYTECODE="1",
                     ORCA_BOTS_ROOT=self.bots_root, **{AGY_CLI_ENV: hanging_agy}),
            timeout=20,
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(res.stdout.strip(), "--agent antigravity --model gemini-helium-high")
        self.assert_one_reason(res.stderr, "no answer within 0.2 seconds")

    def test_skips_missing_known_fallback_group_and_uses_next_candidate(self):
        self.write_global(
            "antigravity:\n"
            "  model: gemini-helium-high\n"
            "  fallbacks:\n"
            "    - claude-opus-5-5-high\n"
            "    - custom-last-resort\n"
        )
        fake_agy = self.make_usage_agy([
            {"name": "Gemini Models", "buckets": [{"name": "5h", "remaining_fraction": 0.01}]}
        ])
        res = self.run_cli("--home", self.bot_home, "--format", "json", env_extra={AGY_CLI_ENV: fake_agy})
        self.assertEqual(res.returncode, 0, res.stderr)
        data = json.loads(res.stdout)
        self.assertEqual(data["model"], "custom-last-resort")
        self.assertTrue(data["fallback_used"])
        self.assertEqual(data["primary_model"], "gemini-helium-high")


if __name__ == "__main__":
    unittest.main()
