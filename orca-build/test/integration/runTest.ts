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

  // The unit-test repo list plus the wrapper.
  const repoList = JSON.parse(readFileSync(join(fixtures, "repo-list.json"), "utf8"));
  repoList.result.repos.push({ id: "repo-wrapped", path: wrapper, displayName: "wrapped", kind: "git" });
  writeFileSync(join(sandbox, "repo-list.json"), JSON.stringify(repoList));

  // A stand-in for the orca CLI that prints the fixtures.
  const fakeOrca = join(sandbox, "orca");
  writeFileSync(
    fakeOrca,
    `#!/bin/sh\ncase "$1" in repo) cat "${sandbox}/repo-list.json";; worktree) cat "${fixtures}/worktree-ps.json";; esac\n`,
  );
  chmodSync(fakeOrca, 0o755);

  // A stand-in for the claude CLI: records its arguments and prints a fixed title.
  const fakeClaude = join(sandbox, "claude");
  writeFileSync(fakeClaude, `#!/bin/sh\necho "$@" > "${sandbox}/claude-args"\ncat > /dev/null\necho "「生成した題名」"\n`);
  chmodSync(fakeClaude, 0o755);

  // orcaBuild.orcaPath is machine-scoped, so it goes in user settings.
  const userDataDir = join(sandbox, "user-data");
  mkdirSync(join(userDataDir, "User"), { recursive: true });
  writeFileSync(
    join(userDataDir, "User", "settings.json"),
    JSON.stringify({
      "orcaBuild.orcaPath": fakeOrca,
      "orcaBuild.refreshIntervalSeconds": 0,
      "orcaBuild.claudePath": fakeClaude,
      // Off at first so the first test sees conversation names; a test turns it on.
      "orcaBuild.generateTitles": false,
    }),
  );
  const workspace = join(sandbox, "workspace");
  mkdirSync(workspace);

  await runTests({
    version: process.env.VSCODE_TEST_VERSION ?? "stable",
    extensionDevelopmentPath: root,
    extensionTestsPath: join(__dirname, "suite"),
    launchArgs: [workspace, "--disable-extensions", `--user-data-dir=${userDataDir}`, "--disable-gpu"],
    extensionTestsEnv: { ORCA_BUILD_FAKE_ORCA: fakeOrca, ORCA_BUILD_SANDBOX: sandbox },
  });
}

main().catch((error) => {
  console.error(error);
  process.exit(1);
});
