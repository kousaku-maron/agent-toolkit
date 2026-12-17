import { chmodSync, mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { OrcaCli, OrcaNotFoundError } from "../../src/orca";

const fixtures = join(__dirname, "..", "fixtures");

function fakeOrca(body: string): string {
  const dir = mkdtempSync(join(tmpdir(), "fake-orca-"));
  const file = join(dir, "orca");
  writeFileSync(file, `#!/bin/sh\n${body}\n`);
  chmodSync(file, 0o755);
  return file;
}

describe("OrcaCli", () => {
  it("loads the tree from repo list and worktree ps", async () => {
    const orca = fakeOrca(
      `case "$1" in repo) cat "${fixtures}/repo-list.json";; worktree) cat "${fixtures}/worktree-ps.json";; esac`,
    );
    const tree = await new OrcaCli(orca).loadTree();
    expect(tree.map((n) => n.repo.name)).toEqual(["alpha", "beta", "gamma"]);
    expect(tree[0]!.worktrees).toHaveLength(4);
  });

  it("surfaces the JSON error envelope even on a non-zero exit", async () => {
    const orca = fakeOrca(`echo '{"ok":false,"error":{"message":"Orca is not running"}}'; exit 1`);
    await expect(new OrcaCli(orca).loadTree()).rejects.toThrow(/Orca is not running/);
  });

  it("reports a missing command", async () => {
    await expect(new OrcaCli("/nonexistent/orca").loadTree()).rejects.toBeInstanceOf(OrcaNotFoundError);
  });
});
