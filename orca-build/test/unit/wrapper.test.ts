import { execFileSync } from "node:child_process";
import { mkdirSync, mkdtempSync, realpathSync, utimesSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import type { RepoNode, Session } from "../../src/model";
import type { Creator } from "../../src/transcripts";
import {
  CACHE_TTL_MS,
  latestModified,
  parsePstackWrapper,
  parseWorktreePorcelain,
  pickCreator,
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
    const rows = node!.sessions.map((s) => [s.name, s.branch, s.path, s.note?.includes("no status marker")]);
    expect(rows).toEqual(
      expect.arrayContaining([
        ["feature-x", "feature/x", join(wrapper, "worktrees", "feature-x"), true],
        [expect.stringMatching(/^detached-one$/), expect.stringMatching(/^detached HEAD \([0-9a-f]{7}\)$/), join(wrapper, "worktrees", "detached-one"), true],
      ]),
    );
    expect(node!.sessions).toHaveLength(2);
    // No marker, even though the files were just changed.
    expect(node!.sessions.every((s) => s.status === "none")).toBe(true);
  });

  it("uses orcaBuild.wrappedRepos when there is no marker file, and leaves other repos alone", async () => {
    const { wrapper } = wrapperFixture();
    const other = tmp();
    const nodes = await new WrappedWorktrees().augment([repoNode(wrapper), repoNode(other)], { [wrapper]: "app" });
    expect(nodes[0]!.sessions.map((s) => s.name).sort()).toEqual(["detached-one", "feature-x"]);
    expect(nodes[1]!.sessions).toEqual([]);
  });

  it("drops the wrapper's own main checkout row, keeps its other Orca rows, and marks no wrapped worktree", async () => {
    const { wrapper } = wrapperFixture();
    const orcaSession = (name: string, path: string): Session => ({
      worktreeId: name,
      repoId: "wrapped",
      name,
      titleSource: "worktree",
      worktreeName: name,
      path,
      branch: name,
      status: "running",
      lastActivityAt: 1,
      lastPrompt: "feature-x のテストを直して",
      lastMessage: undefined,
    });
    const sessions = [orcaSession("main", `${wrapper}/`), orcaSession("orca-wt", join(wrapper, "..", "orca-wt"))];
    const [node] = await new WrappedWorktrees().augment([repoNode(wrapper, sessions)], { [wrapper]: "app" });
    const byName = Object.fromEntries(node!.sessions.map((s) => [s.name, s.status]));
    expect(byName).toEqual({ "orca-wt": "running", "feature-x": "none", "detached-one": "none" });
  });

  it("leaves the main checkout row of a repo that is not a wrapper", async () => {
    const other = tmp();
    const main: Session = {
      worktreeId: "m",
      repoId: "wrapped",
      name: "main",
      titleSource: "worktree",
      worktreeName: "main",
      path: other,
      branch: "main",
      status: "running",
      lastActivityAt: 1,
      lastPrompt: undefined,
      lastMessage: undefined,
    };
    const [node] = await new WrappedWorktrees().augment([repoNode(other, [main])], {});
    expect(node!.sessions).toEqual([main]);
  });

  it("takes the titles of the conversation that made a worktree, and keeps the folder name when none is found", async () => {
    const { wrapper } = wrapperFixture();
    const made = join(wrapper, "worktrees", "feature-x");
    const creator: Creator = {
      conversation: { agent: "claude", id: "f2d7329f-b84e-4b1e", file: "/p/f2d7329f-b84e-4b1e.jsonl" },
      firstPrompt: "ストア の上書き設定を\n確かめる",
      lastReply: "確かめました",
      title: { title: "pnpm overrides の確認", by: "claude" },
      at: new Date(2026, 11, 3, 11, 0).getTime(),
    };
    const asked: string[] = [];
    const wrappers = new WrappedWorktrees(Date.now, async (root) => (asked.push(root), new Map([[made, [creator]]])));
    const [node] = await wrappers.augment([repoNode(wrapper)], { [wrapper]: "app" });
    const byName = Object.fromEntries(node!.sessions.map((s) => [s.worktreeName, s]));
    expect(asked).toEqual([wrapper]);
    expect(byName["feature-x"]).toMatchObject({
      // The opening of the first request, until the agent's or a generated title replaces it.
      name: "ストア の上書き設定を 確かめる",
      titleSource: "conversation",
      agentTitle: { title: "pnpm overrides の確認", by: "claude" },
      // A generated title is stored per conversation, so a reused path does not keep an old one.
      titleRequest: { key: "claude:f2d7329f-b84e-4b1e", firstPrompt: "ストア の上書き設定を\n確かめる", lastReply: "確かめました" },
      titleOrigin: "Claude Code conversation f2d7329f (2026-12-03)",
      lastPrompt: "ストア の上書き設定を 確かめる",
    });
    expect(byName["detached-one"]).toMatchObject({ name: "detached-one", titleSource: "worktree" });
    expect(byName["detached-one"]!.titleRequest).toBeUndefined();
    expect(byName["detached-one"]!.titleOrigin).toBeUndefined();
  });

  it("still lists worktrees when reading the conversations fails", async () => {
    const { wrapper } = wrapperFixture();
    const wrappers = new WrappedWorktrees(Date.now, async () => Promise.reject(new Error("EACCES")));
    const [node] = await wrappers.augment([repoNode(wrapper)], { [wrapper]: "app" });
    expect(node!.sessions.map((s) => s.name).sort()).toEqual(["detached-one", "feature-x"]);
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

describe("pickCreator", () => {
  const creator = (id: string, at: number): Creator => ({
    conversation: { agent: "claude", id, file: `/p/${id}.jsonl` },
    firstPrompt: id,
    lastReply: undefined,
    title: undefined,
    at,
  });
  const day = 24 * 60 * 60_000;

  it("takes the latest add before the worktree was made, so a reused path gets its new maker", () => {
    const made = [creator("jan", 0), creator("dec", 300 * day), creator("retry-later", 301 * day)];
    expect(pickCreator(made, 300 * day + 1000)?.conversation.id).toBe("dec");
    expect(pickCreator(made, 10 * day)?.conversation.id).toBe("jan");
  });

  it("falls back to the oldest add when the creation time is unknown or before every add", () => {
    const made = [creator("a", 100 * day), creator("b", 200 * day)];
    expect(pickCreator(made, undefined)?.conversation.id).toBe("a");
    expect(pickCreator(made, 0)?.conversation.id).toBe("a");
    expect(pickCreator([], 0)).toBeUndefined();
  });
});
