// Starts a real VS Code extension host with the built extension and runs suite.ts.
import { execFileSync } from "node:child_process";
import { chmodSync, mkdirSync, mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { runTests } from "@vscode/test-electron";

async function main(): Promise<void> {
  const root = resolve(__dirname, "..", "..", "..");
  const fixtures = join(root, "test", "fixtures");
  const sandbox = mkdtempSync(join(tmpdir(), "review-desk-it-"));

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

  // A worktree whose PR is a draft, and one whose branch has no PR.
  git("worktree", "add", "-q", "-b", "feature/draft", join(wrapper, "worktrees", "draft"));
  git("worktree", "add", "-q", "-b", "feature/no-pr", join(wrapper, "worktrees", "no-pr"));

  // The unit-test repo list plus the wrapper, and the team repository's clone inside it as an Orca repo of its own.
  const repoList = JSON.parse(readFileSync(join(fixtures, "repo-list.json"), "utf8"));
  repoList.result.repos.push({ id: "repo-wrapped", path: wrapper, displayName: "wrapped", kind: "git" });
  repoList.result.repos.push({ id: "repo-app", path: app, displayName: "app", kind: "git" });
  writeFileSync(join(sandbox, "repo-list.json"), JSON.stringify(repoList));

  // The unit-test worktrees (their folders do not exist, so they have no GitHub repository), plus feature-x as Orca
  // knows it through the clone's own repo: the same PR must not show twice.
  const worktreePs = JSON.parse(readFileSync(join(fixtures, "worktree-ps.json"), "utf8"));
  worktreePs.result.worktrees.push({
    workspaceKind: "git",
    worktreeId: "repo-app::feature-x",
    repoId: "repo-app",
    hostId: "local",
    path: join(wrapper, "worktrees", "feature-x"),
    branch: "refs/heads/feature/x",
    isArchived: false,
  });
  writeFileSync(join(sandbox, "worktree-ps.json"), JSON.stringify(worktreePs));

  // A stand-in for the orca CLI that prints the fixtures.
  const fakeOrca = join(sandbox, "orca");
  writeFileSync(
    fakeOrca,
    `#!/bin/sh\ncase "$1" in repo) cat "${sandbox}/repo-list.json";; worktree) cat "${sandbox}/worktree-ps.json";; esac\n`,
  );
  chmodSync(fakeOrca, 0o755);

  git("remote", "add", "origin", "https://github.com/me/wrapped.git");
  const bin = join(sandbox, "bin");
  mkdirSync(bin);
  const fakeGh = join(bin, "gh");
  writeFileSync(
    fakeGh,
    `#!${process.execPath}
const { appendFileSync, existsSync, readFileSync } = require("node:fs");
const extraFile = ${JSON.stringify(join(sandbox, "gh-extra-prs.json"))};
const extra = () => (existsSync(extraFile) ? JSON.parse(readFileSync(extraFile, "utf8")) : []);
const args = process.argv.slice(2);
if (args[0] === "repo") {
  console.log(JSON.stringify({ name: "wrapped", owner: { login: "me" }, url: "https://github.com/me/wrapped" }));
} else if (args[0] === "api") {
  appendFileSync(${JSON.stringify(join(sandbox, "gh-queries"))}, args[3] + "\\n");
  const pr = (number, title, branch, isDraft, createdAt) => ({
    number, title, url: "https://github.com/me/wrapped/pull/" + number, isDraft, createdAt, headRefName: branch,
    repository: { nameWithOwner: "me/wrapped" }, headRepository: { nameWithOwner: "me/wrapped" },
  });
  const nodes = [
    pr(3, "PR without a worktree", "feature/elsewhere", false, "2026-12-03T00:00:00Z"),
    pr(2, "下書きの PR", "feature/draft", true, "2026-12-02T00:00:00Z"),
    pr(1, "決済のテストを準備する", "feature/x", false, "2026-12-01T00:00:00Z"),
    ...extra(),
  ];
  console.log(JSON.stringify({ data: { viewer: { pullRequests: { nodes } } } }));
} else process.exit(1);
`,
  );
  chmodSync(fakeGh, 0o755);

  // reviewDesk.orcaPath is machine-scoped, so it goes in user settings.
  const userDataDir = join(sandbox, "user-data");
  mkdirSync(join(userDataDir, "User"), { recursive: true });
  writeFileSync(
    join(userDataDir, "User", "settings.json"),
    JSON.stringify({
      "reviewDesk.orcaPath": fakeOrca,
      "reviewDesk.refreshIntervalSeconds": 0,
      // On Linux, VS Code's file watcher sometimes misses a folder created inside a new folder, and then reports
      // nothing in it. Excluding the folder makes that happen on every run of the comments test.
      "files.watcherExclude": { "**/app/**": true },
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
      PATH: `${bin}:${process.env.PATH}`,
      // VS Code runs `code-tunnel tunnel kill` as it starts. Without its own CLI folder that reaches the tunnel of
      // whoever runs the tests (~/.vscode/cli) and disconnects them.
      VSCODE_CLI_DATA_DIR: join(sandbox, "vscode-cli"),
      REVIEW_DESK_FAKE_ORCA: fakeOrca,
      REVIEW_DESK_SANDBOX: sandbox,
    },
  });
}

main().catch((error) => {
  console.error(error);
  process.exit(1);
});
