import { execFileSync } from "node:child_process";
import { mkdirSync, mkdtempSync, realpathSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import type { RepoNode, Worktree } from "../../src/model";
import { addWrappedWorktrees, parsePstackWrapper, parseWorktreePorcelain } from "../../src/wrapper";

describe("parsePstackWrapper", () => {
  it("reads target_repo and ignores comments", () => {
    expect(parsePstackWrapper("# marker\n# never commit\ntarget_repo=sample-app\n")).toBe("sample-app");
    expect(parsePstackWrapper("  target_repo = app  \r\n")).toBe("app");
    expect(parsePstackWrapper("# nothing here\n")).toBeUndefined();
  });
});

describe("parseWorktreePorcelain", () => {
  it("reads branch, detached and prunable worktrees", () => {
    const text = [
      "worktree /w/app",
      "HEAD b41a8b3e",
      "branch refs/heads/main",
      "",
      "worktree /w/worktrees/pay-card",
      "HEAD b4416fef9345",
      "detached",
      "",
      "worktree /w/worktrees/gone",
      "HEAD 1234567",
      "branch refs/heads/old",
      "prunable gitdir file points to non-existent location",
      "",
    ].join("\n");
    expect(parseWorktreePorcelain(text)).toEqual([
      { path: "/w/app", branch: "main", prunable: false },
      { path: "/w/worktrees/pay-card", branch: undefined, prunable: false },
      { path: "/w/worktrees/gone", branch: "old", prunable: true },
    ]);
  });
});

function tmp(): string {
  return realpathSync(mkdtempSync(join(tmpdir(), "orca-wrapper-")));
}

function sh(cwd: string, ...args: string[]): void {
  execFileSync("git", ["-c", "user.name=t", "-c", "user.email=t@example.com", ...args], { cwd, stdio: "ignore" });
}

function wrapperFixture() {
  const wrapper = tmp();
  const app = join(wrapper, "app");
  mkdirSync(app);
  sh(app, "init", "-q", "-b", "main");
  writeFileSync(join(app, "f.txt"), "1");
  sh(app, "add", ".");
  sh(app, "commit", "-q", "-m", "init");
  sh(app, "worktree", "add", "-q", "-b", "feature/x", join(wrapper, "worktrees", "feature-x"));
  sh(app, "worktree", "add", "-q", "--detach", join(wrapper, "worktrees", "detached-one"));
  return { wrapper, app };
}

function repoNode(path: string, worktrees: Worktree[] = []): RepoNode {
  return { repo: { id: "wrapped", name: "wrapped", path }, worktrees };
}

describe("addWrappedWorktrees", () => {
  it("adds the target's worktrees, its checkout included, to a repo with .pstack-wrapper", async () => {
    const { wrapper, app } = wrapperFixture();
    writeFileSync(join(wrapper, ".pstack-wrapper"), "# marker\ntarget_repo=app\n");
    const own = { path: wrapper, branch: "main" };
    const [node] = await addWrappedWorktrees([repoNode(wrapper, [own])], {});
    expect(node!.worktrees).toEqual([
      own,
      { path: app, branch: "main" },
      { path: join(wrapper, "worktrees", "detached-one"), branch: undefined },
      { path: join(wrapper, "worktrees", "feature-x"), branch: "feature/x" },
    ]);
  });

  it("uses reviewDesk.wrappedRepos when there is no marker file, and leaves other repos alone", async () => {
    const { wrapper } = wrapperFixture();
    const other = tmp();
    const nodes = await addWrappedWorktrees([repoNode(wrapper), repoNode(other)], { [wrapper]: "app" });
    expect(nodes[0]!.worktrees.map((w) => w.branch)).toEqual(["main", undefined, "feature/x"]);
    expect(nodes[1]!.worktrees).toEqual([]);
  });

  it("does not add a worktree Orca already lists, and adds nothing when the checkout is missing", async () => {
    const { wrapper } = wrapperFixture();
    const feature = { path: join(wrapper, "worktrees", "feature-x"), branch: "feature/x" };
    const [node] = await addWrappedWorktrees([repoNode(wrapper, [feature])], { [wrapper]: "app" });
    expect(node!.worktrees.filter((w) => w.path === feature.path)).toHaveLength(1);
    const [missing] = await addWrappedWorktrees([repoNode(wrapper)], { [wrapper]: "no-such-folder" });
    expect(missing!.worktrees).toEqual([]);
  });
});
