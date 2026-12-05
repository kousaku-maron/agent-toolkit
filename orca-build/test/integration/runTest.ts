// Starts a real VS Code extension host with the built extension and runs suite.ts.
import { execFileSync } from "node:child_process";
import { chmodSync, mkdirSync, mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { runTests } from "@vscode/test-electron";

async function main(): Promise<void> {
  const root = resolve(__dirname, "..", "..", "..");
  const fixtures = join(root, "test", "fixtures");
  const sandbox = mkdtempSync(join(tmpdir(), "orca-build-it-"));

  // A pstack wrapper repo: <wrapper>/app is the real checkout, with one worktree.
  const wrapper = join(sandbox, "wrapped");
  const app = join(wrapper, "app");
  mkdirSync(app, { recursive: true });
  const git = (...args: string[]) =>
    execFileSync("git", ["-c", "user.name=t", "-c", "user.email=t@example.com", ...args], { cwd: app, stdio: "ignore" });
  git("init", "-q", "-b", "main");
  writeFileSync(join(app, "f.txt"), "1");
  git("add", ".");
  git("commit", "-q", "-m", "init");
  git("worktree", "add", "-q", "-b", "feature/x", join(wrapper, "worktrees", "feature-x"));
  writeFileSync(join(wrapper, ".pstack-wrapper"), "target_repo=app\n");

  // A Claude Code log of the conversation that made feature-x, started in the wrapper's root.
  const claudeConfig = join(sandbox, "claude-config");
  const project = join(claudeConfig, "projects", wrapper.replace(/[^A-Za-z0-9]/g, "-"));
  mkdirSync(project, { recursive: true });
  writeFileSync(
    join(project, "0f1e2d3c-aaaa-bbbb-cccc-000000000000.jsonl"),
    [
      { type: "user", timestamp: "2026-12-01T00:00:00.000Z", message: { role: "user", content: "You are working inside Orca.\n=== TASK ===\nWORKTREE-TASK: 決済のテストを準備する" } },
      {
        type: "assistant",
        cwd: wrapper,
        timestamp: "2026-12-01T00:01:00.000Z",
        message: { role: "assistant", content: [{ type: "tool_use", name: "Bash", input: { command: "git -C app worktree add ../worktrees/feature-x -b feature/x 2>&1 | tail -2" } }] },
      },
    ]
      .map((line) => `${JSON.stringify(line)}\n`)
      .join(""),
  );

  // The Claude Code log of the Orca agent s-running, which Claude Code titled.
  const runningProject = join(claudeConfig, "projects", "/home/me/orca/workspaces/alpha/running".replace(/[^A-Za-z0-9]/g, "-"));
  mkdirSync(runningProject, { recursive: true });
  writeFileSync(
    join(runningProject, "9a8b7c6d-aaaa-bbbb-cccc-000000000000.jsonl"),
    [
      { type: "user", timestamp: "2026-12-01T00:00:00.000Z", message: { role: "user", content: "You are working inside Orca.\nYour Orca session ID is: orca_session_id:s-running\n=== TASK ===\n実装して" } },
      { type: "ai-title", aiTitle: "Claude が付けた題名", sessionId: "9a8b7c6d" },
    ]
      .map((line) => `${JSON.stringify(line)}\n`)
      .join(""),
  );

  // The unit-test repo list plus the wrapper.
  const repoList = JSON.parse(readFileSync(join(fixtures, "repo-list.json"), "utf8"));
  repoList.result.repos.push({ id: "repo-wrapped", path: wrapper, displayName: "wrapped", kind: "git" });
  writeFileSync(join(sandbox, "repo-list.json"), JSON.stringify(repoList));

  // The unit-test worktrees plus the wrapper's own main checkout with a working agent: its row must not show.
  const worktreePs = JSON.parse(readFileSync(join(fixtures, "worktree-ps.json"), "utf8"));
  for (const w of worktreePs.result.worktrees) {
    for (const a of w.agents ?? []) if (a.orcaSessionId === "s-running") a.agentType = "claude";
  }
  worktreePs.result.worktrees.push({
    workspaceKind: "git",
    worktreeId: `repo-wrapped::${wrapper}`,
    repoId: "repo-wrapped",
    hostId: "local",
    path: wrapper,
    branch: "refs/heads/main",
    isArchived: false,
    isMainWorktree: true,
    displayName: "main",
    lastActivityAt: 9999,
    status: "working",
    agents: [{ state: "working", prompt: "feature-x を直して", conversationName: "WRAPPER-ROOT" }],
  });
  writeFileSync(join(sandbox, "worktree-ps.json"), JSON.stringify(worktreePs));

  // A stand-in for the orca CLI that prints the fixtures.
  const fakeOrca = join(sandbox, "orca");
  writeFileSync(
    fakeOrca,
    `#!/bin/sh\ncase "$1" in repo) cat "${sandbox}/repo-list.json";; worktree) cat "${sandbox}/worktree-ps.json";; esac\n`,
  );
  chmodSync(fakeOrca, 0o755);

  // A stand-in for the claude CLI: records its arguments and prints a fixed title.
  const fakeClaude = join(sandbox, "claude");
  writeFileSync(
    fakeClaude,
    [
      "#!/bin/sh",
      `echo "$@" > "${sandbox}/claude-args"`,
      'input=$(cat)',
      'case "$input" in',
      "  *WORKTREE-TASK*)",
      '    echo "決済テストの準備";;',
      '  *) echo "「生成した題名」";;',
      "esac",
      "",
    ].join("\n"),
  );
  chmodSync(fakeClaude, 0o755);

  // A stand-in for gh's Viewed calls: the PR of each branch and each file's Viewed live in github.json,
  // which tests rewrite to change things "on GitHub"; every call is appended to gh-calls.
  const github = join(sandbox, "github.json");
  writeFileSync(
    github,
    JSON.stringify({
      prs: { feature: { id: "PR_1", number: 1, url: "https://github.com/acme/workspace/pull/1" } },
      files: { "base.txt": "UNVIEWED", "pr.txt": "UNVIEWED" },
      failMutations: false,
    }),
  );
  const fakeGh = join(sandbox, "gh");
  writeFileSync(
    fakeGh,
    [
      "#!/usr/bin/env node",
      'const fs = require("fs");',
      `const STATE = ${JSON.stringify(github)};`,
      "const args = process.argv.slice(2);",
      `fs.appendFileSync(${JSON.stringify(join(sandbox, "gh-calls"))}, JSON.stringify(args) + "\\n");`,
      'const state = JSON.parse(fs.readFileSync(STATE, "utf8"));',
      'const field = (name) => args.find((a) => a.startsWith(name + "="))?.slice(name.length + 1);',
      'const fail = (message) => { process.stderr.write(message + "\\n"); process.exit(1); };',
      'if (args[0] === "pr" && args[1] === "view") {',
      '  const branch = require("child_process").execFileSync("git", ["rev-parse", "--abbrev-ref", "HEAD"], { encoding: "utf8" }).trim();',
      "  const pr = state.prs[branch];",
      '  if (!pr) fail(`no pull requests found for branch "${branch}"`);',
      "  process.stdout.write(JSON.stringify(pr));",
      '} else if (args[0] === "api" && args[1] === "graphql") {',
      '  const mutation = /\\b(markFileAsViewed|unmarkFileAsViewed)\\b/.exec(field("query"))?.[1];',
      "  if (mutation) {",
      '    if (state.failMutations) fail("GraphQL: Something went wrong");',
      '    state.files[field("path")] = mutation === "markFileAsViewed" ? "VIEWED" : "UNVIEWED";',
      "    fs.writeFileSync(STATE, JSON.stringify(state));",
      '    process.stdout.write("{}");',
      "  } else {",
      '    process.stdout.write(Object.entries(state.files).map(([p, s]) => `${s}\\t${p}\\n`).join(""));',
      "  }",
      "} else {",
      '  fail("fake gh: unknown command " + args.join(" "));',
      "}",
      "",
    ].join("\n"),
  );
  chmodSync(fakeGh, 0o755);

  // orcaBuild.orcaPath is machine-scoped, so it goes in user settings.
  const userDataDir = join(sandbox, "user-data");
  mkdirSync(join(userDataDir, "User"), { recursive: true });
  writeFileSync(
    join(userDataDir, "User", "settings.json"),
    JSON.stringify({
      "orcaBuild.orcaPath": fakeOrca,
      "orcaBuild.refreshIntervalSeconds": 0,
      "orcaBuild.claudePath": fakeClaude,
      // Off at first so the first test sees conversation openings; a test turns it on.
      "orcaBuild.generateTitles": false,
      // Viewed reads and writes GitHub through the fake gh only; diffbase's own `gh pr view` is not configurable.
      "orcaBuild.ghPath": fakeGh,
      "orcaBuild.viewed.refreshIntervalSeconds": 1,
    }),
  );
  // The open folder: a clone whose branch has one commit on top of origin/main, for the diff base selector.
  const origin = join(sandbox, "origin.git");
  execFileSync("git", ["init", "-q", "--bare", "-b", "main", origin]);
  const workspace = join(sandbox, "workspace");
  execFileSync("git", ["clone", "-q", origin, workspace], { stdio: "ignore" });
  const ws = (...args: string[]) =>
    execFileSync("git", ["-c", "user.name=t", "-c", "user.email=t@example.com", ...args], { cwd: workspace, stdio: "ignore" });
  writeFileSync(join(workspace, "base.txt"), "one\ntwo\n");
  ws("add", ".");
  ws("commit", "-q", "-m", "init");
  ws("push", "-q", "origin", "main");
  ws("remote", "set-head", "origin", "main");
  ws("checkout", "-q", "-b", "feature");
  writeFileSync(join(workspace, "base.txt"), "one\nTWO\n");
  writeFileSync(join(workspace, "pr.txt"), "added in the PR\n");
  ws("add", ".");
  ws("commit", "-q", "-m", "feature work");

  await runTests({
    version: process.env.VSCODE_TEST_VERSION ?? "stable",
    extensionDevelopmentPath: root,
    extensionTestsPath: join(__dirname, "suite"),
    launchArgs: [workspace, "--disable-extensions", `--user-data-dir=${userDataDir}`, "--disable-gpu"],
    extensionTestsEnv: {
      ORCA_BUILD_FAKE_ORCA: fakeOrca,
      ORCA_BUILD_SANDBOX: sandbox,
      // Conversation logs are read from the sandbox, never from the real ~/.claude or ~/.codex.
      CLAUDE_CONFIG_DIR: claudeConfig,
      CODEX_HOME: join(sandbox, "codex"),
    },
  });
}

main().catch((error) => {
  console.error(error);
  process.exit(1);
});
