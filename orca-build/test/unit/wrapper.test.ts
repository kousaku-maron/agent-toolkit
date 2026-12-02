import { execFileSync } from "node:child_process";
import { mkdirSync, mkdtempSync, realpathSync, utimesSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import type { RepoNode, Session } from "../../src/model";
import {
  ACTIVE_WINDOW_MS,
  CACHE_TTL_MS,
  estimateStatus,
  latestModified,
  parsePstackWrapper,
  parseWorktreePorcelain,
  WrappedWorktrees,
} from "../../src/wrapper";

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
      { path: "/w/app", head: "b41a8b3e", branch: "main", prunable: false },
      { path: "/w/worktrees/pay-card", head: "b4416fef9345", branch: undefined, prunable: false },
      { path: "/w/worktrees/gone", head: "1234567", branch: "old", prunable: true },
    ]);
  });
});

describe("estimateStatus", () => {
  const now = 1_000_000_000;
  it("is running when a working agent of the wrapper mentions the worktree", () => {
    expect(estimateStatus("guardrail-lints", 0, now, ["cd worktrees/guardrail-lints && pnpm test"])).toBe("running");
  });
  it("is active when files changed within the window, otherwise done", () => {
    expect(estimateStatus("x", now - 60_000, now, [])).toBe("active");
    expect(estimateStatus("x", now - ACTIVE_WINDOW_MS - 1, now, [])).toBe("done");
    expect(estimateStatus("x", 0, now, ["about something else"])).toBe("done");
  });
});

function tmp(): string {
  return realpathSync(mkdtempSync(join(tmpdir(), "orca-wrapper-")));
}

function touch(path: string, seconds: number): void {
  writeFileSync(path, "x");
  utimesSync(path, seconds, seconds);
}

describe("latestModified", () => {
  it("takes the newest file but skips node_modules and .git", () => {
    const dir = tmp();
    mkdirSync(join(dir, "src", "deep"), { recursive: true });
    mkdirSync(join(dir, "node_modules", "pkg"), { recursive: true });
    touch(join(dir, "README.md"), 1000);
    touch(join(dir, "src", "deep", "a.ts"), 2000);
    touch(join(dir, "node_modules", "pkg", "index.js"), 9000);
    for (const d of ["src/deep", "src", "node_modules/pkg", "node_modules", "."]) utimesSync(join(dir, d), 500, 500);
    return latestModified(dir).then((ms) => expect(ms).toBe(2000_000));
  });
});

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

function repoNode(path: string, sessions: Session[] = []): RepoNode {
  return { repo: { id: "wrapped", name: "wrapped", path }, sessions };
}

describe("WrappedWorktrees", () => {
  it("lists the target's worktrees under a repo with .pstack-wrapper, without the main checkout", async () => {
    const { wrapper } = wrapperFixture();
    writeFileSync(join(wrapper, ".pstack-wrapper"), "# marker\ntarget_repo=app\n");
    const [node] = await new WrappedWorktrees().augment([repoNode(wrapper)], {});
    const rows = node!.sessions.map((s) => [s.name, s.branch, s.path, s.note?.includes("推定")]);
    expect(rows).toEqual(
      expect.arrayContaining([
        ["feature-x", "feature/x", join(wrapper, "worktrees", "feature-x"), true],
        [expect.stringMatching(/^detached-one$/), expect.stringMatching(/^detached HEAD \([0-9a-f]{7}\)$/), join(wrapper, "worktrees", "detached-one"), true],
      ]),
    );
    expect(node!.sessions).toHaveLength(2);
    // Just created, so the files are fresh.
    expect(node!.sessions.every((s) => s.status === "active")).toBe(true);
  });

  it("uses orcaBuild.wrappedRepos when there is no marker file, and leaves other repos alone", async () => {
    const { wrapper } = wrapperFixture();
    const other = tmp();
    const nodes = await new WrappedWorktrees().augment([repoNode(wrapper), repoNode(other)], { [wrapper]: "app" });
    expect(nodes[0]!.sessions.map((s) => s.name).sort()).toEqual(["detached-one", "feature-x"]);
    expect(nodes[1]!.sessions).toEqual([]);
  });

  it("marks a worktree running when a working Orca agent in the wrapper names it", async () => {
    const { wrapper } = wrapperFixture();
    const orcaSession: Session = {
      worktreeId: "orca",
      repoId: "wrapped",
      name: "main",
      titleSource: "worktree",
      worktreeName: "main",
      path: wrapper,
      branch: "main",
      status: "running",
      lastActivityAt: 1,
      lastPrompt: undefined,
      lastMessage: undefined,
      workingAgentText: ["feature-x のテストを直して"],
    };
    const [node] = await new WrappedWorktrees().augment([repoNode(wrapper, [orcaSession])], { [wrapper]: "app" });
    const byName = Object.fromEntries(node!.sessions.map((s) => [s.name, s.status]));
    expect(byName).toMatchObject({ main: "running", "feature-x": "running", "detached-one": "active" });
  });

  it("reuses git listings within the cache window", async () => {
    const { wrapper, app } = wrapperFixture();
    let now = 1_000_000;
    const wrappers = new WrappedWorktrees(() => now);
    const names = async () =>
      (await wrappers.augment([repoNode(wrapper)], { [wrapper]: "app" }))[0]!.sessions.map((s) => s.name).sort();
    expect(await names()).toEqual(["detached-one", "feature-x"]);
    sh(app, "worktree", "add", "-q", "--detach", join(wrapper, "worktrees", "later"));
    expect(await names()).toEqual(["detached-one", "feature-x"]);
    now += CACHE_TTL_MS;
    expect(await names()).toEqual(["detached-one", "feature-x", "later"]);
  });
});
