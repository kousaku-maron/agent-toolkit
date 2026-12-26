import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { buildTree, OrcaOutputError, parseRepoList, parseWorktrees } from "../../src/model";

const fixture = (name: string) => readFileSync(join(__dirname, "..", "fixtures", name), "utf8");

describe("parseRepoList", () => {
  it("reads repos and falls back to the folder name when displayName is empty", () => {
    expect(parseRepoList(fixture("repo-list.json"))).toEqual([
      { id: "repo-a", name: "alpha", path: "/home/me/workspace/alpha" },
      { id: "repo-b", name: "beta", path: "/home/me/workspace/beta" },
      { id: "repo-c", name: "gamma", path: "/home/me/workspace/gamma" },
    ]);
  });

  it("reports Orca's error envelope", () => {
    const text = JSON.stringify({ ok: false, error: { code: "x", message: "runtime not running" } });
    expect(() => parseRepoList(text)).toThrow(/runtime not running/);
  });

  it("rejects non-JSON and missing lists", () => {
    expect(() => parseRepoList("orca: not found")).toThrow(OrcaOutputError);
    expect(() => parseRepoList(JSON.stringify({ ok: true, result: {} }))).toThrow(/result\.repos/);
  });
});

describe("parseWorktrees", () => {
  const worktrees = parseWorktrees(fixture("worktree-ps.json"));

  it("keeps local git worktrees, main checkouts included, and leaves out Bot homes, archived rows, and other hosts", () => {
    expect(worktrees.map((w) => [w.repoId, w.path, w.branch])).toEqual([
      ["repo-a", "/home/me/orca/workspaces/alpha/running", "me/feature-x"],
      ["repo-a", "/home/me/orca/workspaces/alpha/unread", "me/fix-y"],
      ["repo-a", "/home/me/orca/workspaces/alpha/done", "me/old"],
      ["repo-a", "/home/me/workspace/alpha", "main"],
      ["repo-b", "/home/me/workspace/beta", "main"],
      ["repo-zzz", "/home/me/orca/workspaces/zzz/orphan", "me/orphan"],
    ]);
  });

  it("has no branch for a detached worktree", () => {
    const text = JSON.stringify({ ok: true, result: { worktrees: [{ workspaceKind: "git", repoId: "r", path: "/w", branch: "" }] } });
    expect(parseWorktrees(text)).toEqual([{ repoId: "r", path: "/w", branch: undefined }]);
  });
});

describe("buildTree", () => {
  it("nests worktrees under their repo in Orca's order, and drops worktrees of unknown repos", () => {
    const tree = buildTree(parseRepoList(fixture("repo-list.json")), parseWorktrees(fixture("worktree-ps.json")));
    expect(tree.map((n) => [n.repo.name, n.worktrees.map((w) => w.path)])).toEqual([
      [
        "alpha",
        [
          "/home/me/orca/workspaces/alpha/running",
          "/home/me/orca/workspaces/alpha/unread",
          "/home/me/orca/workspaces/alpha/done",
          "/home/me/workspace/alpha",
        ],
      ],
      ["beta", ["/home/me/workspace/beta"]],
      ["gamma", []],
    ]);
  });
});
