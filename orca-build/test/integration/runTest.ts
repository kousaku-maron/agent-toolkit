// Starts a real VS Code extension host with the built extension and runs suite.ts.
import { chmodSync, mkdirSync, mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { runTests } from "@vscode/test-electron";

async function main(): Promise<void> {
  const root = resolve(__dirname, "..", "..", "..");
  const fixtures = join(root, "test", "fixtures");
  const sandbox = mkdtempSync(join(tmpdir(), "orca-build-it-"));

  // A stand-in for the orca CLI that prints the unit-test fixtures.
  const fakeOrca = join(sandbox, "orca");
  writeFileSync(
    fakeOrca,
    `#!/bin/sh\ncase "$1" in repo) cat "${fixtures}/repo-list.json";; worktree) cat "${fixtures}/worktree-ps.json";; esac\n`,
  );
  chmodSync(fakeOrca, 0o755);

  // orcaBuild.orcaPath is machine-scoped, so it goes in user settings.
  const userDataDir = join(sandbox, "user-data");
  mkdirSync(join(userDataDir, "User"), { recursive: true });
  writeFileSync(
    join(userDataDir, "User", "settings.json"),
    JSON.stringify({ "orcaBuild.orcaPath": fakeOrca, "orcaBuild.refreshIntervalSeconds": 0 }),
  );
  const workspace = join(sandbox, "workspace");
  mkdirSync(workspace);

  await runTests({
    version: process.env.VSCODE_TEST_VERSION ?? "stable",
    extensionDevelopmentPath: root,
    extensionTestsPath: join(__dirname, "suite"),
    launchArgs: [workspace, "--disable-extensions", `--user-data-dir=${userDataDir}`, "--disable-gpu"],
    extensionTestsEnv: { ORCA_BUILD_FAKE_ORCA: fakeOrca },
  });
}

main().catch((error) => {
  console.error(error);
  process.exit(1);
});
