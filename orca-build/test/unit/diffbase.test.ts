import { execFileSync } from "node:child_process";
import { mkdtempSync, renameSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { beforeEach, describe, expect, it } from "vitest";
import {
  BaseUnavailableError,
  changesSince,
  parseLog,
  parseNameStatus,
  existsInCommit,
  parseChoice,
  parseCreatedFrom,
  recentCommits,
  repoAt,
  resolveBase,
  showFile,
  type Repo,
} from "../../src/diffbase/git";
import { statusBar } from "../../src/diffbase/present";

const ID = ["-c", "user.name=t", "-c", "user.email=t@example.com"];
const git = (cwd: string, ...args: string[]) => execFileSync("git", [...ID, ...args], { cwd, encoding: "utf8" }).trim();

function repoWith(cwd: string, prBase?: string): Repo {
  return { git: repoAt(cwd).git, prBaseBranch: async () => prBase };
}
const gitIn = (cwd: string) => repoAt(cwd).git;

describe("parseNameStatus", () => {
  it("reads modified, added, deleted, renamed, copied and conflicted files", () => {
    const out = ["M", "a.ts", "A", "new dir/b.ts", "D", "gone.ts", "R087", "old.ts", "moved.ts", "C100", "src.ts", "copy.ts", "U", "both.ts", "T", "link", ""].join("\0");
    expect(parseNameStatus(out)).toEqual([
      { repoPath: "a.ts", kind: "modified" },
      { repoPath: "new dir/b.ts", kind: "added" },
      { repoPath: "gone.ts", kind: "deleted" },
      { repoPath: "moved.ts", kind: "renamed", oldRepoPath: "old.ts" },
      { repoPath: "copy.ts", kind: "added" },
      { repoPath: "both.ts", kind: "conflicted" },
      { repoPath: "link", kind: "modified" },
    ]);
    expect(parseNameStatus("")).toEqual([]);
  });
});

describe("parseCreatedFrom", () => {
  it("reads the ref of a branch's creation entry", () => {
    expect(parseCreatedFrom("branch: Created from refs/remotes/origin/main")).toBe("refs/remotes/origin/main");
    expect(parseCreatedFrom("branch: Created from feat/pay-card-1-schema\n")).toBe("feat/pay-card-1-schema");
    expect(parseCreatedFrom("commit: feature work")).toBeUndefined();
  });
});

describe("parseLog", () => {
  it("reads sha, subject and date of each record", () => {
    const out = "aaa\x1ffix: 直す\x1f2026-12-01T00:00:00+09:00\x1e\nbbb\x1finit\x1f2026-11-30T00:00:00+09:00\x1e\n";
    expect(parseLog(out)).toEqual([
      { sha: "aaa", subject: "fix: 直す", committedAt: "2026-12-01T00:00:00+09:00" },
      { sha: "bbb", subject: "init", committedAt: "2026-11-30T00:00:00+09:00" },
    ]);
  });
});

describe("a clone with a branch off origin/main", () => {
  let origin: string, repo: string, forkPoint: string;

  beforeEach(() => {
    const sandbox = mkdtempSync(join(tmpdir(), "orca-build-diffbase-"));
    origin = join(sandbox, "origin.git");
    repo = join(sandbox, "repo");
    const seed = join(sandbox, "seed");
    git(sandbox, "init", "-q", "-b", "main", seed);
    writeFileSync(join(seed, "keep.txt"), "keep\n");
    writeFileSync(join(seed, "edit.txt"), "one\ntwo\n");
    writeFileSync(join(seed, "remove.txt"), "bye\n");
    writeFileSync(join(seed, "rename.txt"), "a long enough body to be detected as a rename\n".repeat(5));
    git(seed, "add", ".");
    git(seed, "commit", "-q", "-m", "init");
    git(sandbox, "clone", "-q", "--bare", seed, origin);
    git(sandbox, "clone", "-q", origin, repo);
    forkPoint = git(repo, "rev-parse", "HEAD");
    // main moves on after the branch is cut; that change must not show in the PR's diff.
    writeFileSync(join(seed, "later-on-main.txt"), "x\n");
    git(seed, "add", ".");
    git(seed, "commit", "-q", "-m", "later on main");
    git(seed, "push", "-q", origin, "main");
    git(repo, "fetch", "-q");

    git(repo, "checkout", "-q", "-b", "feature");
    writeFileSync(join(repo, "edit.txt"), "one\nTWO\n");
    rmSync(join(repo, "remove.txt"));
    renameSync(join(repo, "rename.txt"), join(repo, "renamed.txt"));
    writeFileSync(join(repo, "added.txt"), "new\n");
    git(repo, "add", "-A");
    git(repo, "commit", "-q", "-m", "feature work");
  });

  it("PR 全体 falls back to origin/HEAD for a branch created from HEAD", async () => {
    expect(git(repo, "reflog", "show", "--format=%gs", "refs/heads/feature").split("\n").at(-1)).toBe("branch: Created from HEAD");
    const base = await resolveBase(repoWith(repo), { kind: "pr" });
    expect(base.sha).toBe(forkPoint);
    expect(base.from).toBe("origin/main から（origin/HEAD）");
  });

  it("PR 全体 without a PR compares with the branch it was created from, read in a linked worktree", async () => {
    // origin/HEAD points at release (cut at the fork point), so only the reflog leads to origin/main.
    git(repo, "branch", "-q", "release", forkPoint);
    git(repo, "push", "-q", "origin", "release");
    git(repo, "remote", "set-head", "origin", "release");
    const worktree = join(repo, "..", "wt");
    git(repo, "worktree", "add", "-q", "-b", "from-main", worktree, "origin/main");
    writeFileSync(join(worktree, "wt.txt"), "x\n");
    git(worktree, "add", ".");
    git(worktree, "commit", "-q", "-m", "worktree work");
    const base = await resolveBase(repoWith(worktree), { kind: "pr" });
    expect(base.sha).toBe(git(repo, "rev-parse", "origin/main"));
    expect(base.from).toBe("origin/main から（分岐元）");
    expect(base.detail).toBe(`origin/main から（分岐元）・分岐点 ${base.sha.slice(0, 7)}`);
  });

  it("PR 全体 compares a branch made from a local branch with that branch, and with origin/HEAD once it is deleted", async () => {
    git(repo, "checkout", "-q", "-b", "child", "feature");
    writeFileSync(join(repo, "child.txt"), "x\n");
    git(repo, "add", ".");
    git(repo, "commit", "-q", "-m", "child work");
    const parent = await resolveBase(repoWith(repo), { kind: "pr" });
    expect(parent.sha).toBe(git(repo, "rev-parse", "feature"));
    expect(parent.from).toBe("feature から（分岐元）");
    expect(await changesSince(gitIn(repo), parent.sha)).toEqual([{ repoPath: "child.txt", kind: "added" }]);

    git(repo, "branch", "-q", "-D", "feature");
    const fallback = await resolveBase(repoWith(repo), { kind: "pr" });
    expect(fallback.sha).toBe(forkPoint);
    expect(fallback.from).toBe("origin/main から（origin/HEAD）");
  });

  it("PR 全体 ignores a branch created from a SHA", async () => {
    git(repo, "checkout", "-q", "-b", "from-sha", git(repo, "rev-parse", "feature"));
    const base = await resolveBase(repoWith(repo), { kind: "pr" });
    expect(base.from).toBe("origin/main から（origin/HEAD）");
  });

  it("PR 全体 says when there is no branch to merge into", async () => {
    const lonely = mkdtempSync(join(tmpdir(), "orca-build-diffbase-"));
    git(lonely, "init", "-q", "-b", "trunk");
    git(lonely, "commit", "-q", "--allow-empty", "-m", "init");
    await expect(resolveBase(repoWith(lonely), { kind: "pr" })).rejects.toBeInstanceOf(BaseUnavailableError);
  });

  it("PR 全体 uses the PR's base branch from gh", async () => {
    git(repo, "branch", "-q", "release", forkPoint);
    git(repo, "push", "-q", "origin", "release");
    const base = await resolveBase(repoWith(repo, "release"), { kind: "pr" });
    expect(base.sha).toBe(forkPoint);
    expect(base.from).toBe("origin/release から（PR のマージ先）");
  });

  it("lists committed, uncommitted and untracked changes since the base, but not what main did later", async () => {
    writeFileSync(join(repo, "keep.txt"), "keep\nedited, not committed\n");
    writeFileSync(join(repo, "untracked.txt"), "?\n");
    const base = await resolveBase(repoWith(repo), { kind: "pr" });
    const changes = await changesSince(gitIn(repo), base.sha);
    expect(changes.sort((a, b) => a.repoPath.localeCompare(b.repoPath))).toEqual([
      { repoPath: "added.txt", kind: "added" },
      { repoPath: "edit.txt", kind: "modified" },
      { repoPath: "keep.txt", kind: "modified" },
      { repoPath: "remove.txt", kind: "deleted" },
      { repoPath: "renamed.txt", kind: "renamed", oldRepoPath: "rename.txt" },
      { repoPath: "untracked.txt", kind: "untracked" },
    ]);
  });

  it("shows a file as it was in the base, and nothing for a file the base lacks", async () => {
    expect(await showFile(gitIn(repo), forkPoint, "edit.txt")).toBe("one\ntwo\n");
    expect(await showFile(gitIn(repo), forkPoint, "added.txt")).toBeUndefined();
    expect(await existsInCommit(gitIn(repo), forkPoint, "edit.txt")).toBe(true);
    expect(await existsInCommit(gitIn(repo), forkPoint, "added.txt")).toBe(false);
  });

  it("未 push compares with the upstream, and is unavailable without one", async () => {
    await expect(resolveBase(repoWith(repo), { kind: "unpushed" })).rejects.toBeInstanceOf(BaseUnavailableError);
    git(repo, "push", "-q", "-u", "origin", "feature");
    const pushed = git(repo, "rev-parse", "HEAD");
    writeFileSync(join(repo, "local.txt"), "not pushed\n");
    git(repo, "add", ".");
    git(repo, "commit", "-q", "-m", "local only");
    const base = await resolveBase(repoWith(repo), { kind: "unpushed" });
    expect(base.sha).toBe(pushed);
    expect(base.detail).toContain("origin/feature");
    expect(await changesSince(gitIn(repo), base.sha)).toEqual([{ repoPath: "local.txt", kind: "added" }]);
  });

  it("このコミットから compares with a commit from the log, and says when it is gone", async () => {
    const [latest, first] = await recentCommits(gitIn(repo));
    expect(latest?.subject).toBe("feature work");
    expect(first?.sha).toBe(forkPoint);
    const base = await resolveBase(repoWith(repo), { kind: "commit", sha: forkPoint, subject: "init" });
    expect(base).toEqual({ sha: forkPoint, from: `${forkPoint.slice(0, 7)} から`, detail: `${forkPoint.slice(0, 7)} init` });
    await expect(
      resolveBase(repoWith(repo), { kind: "commit", sha: "0".repeat(40), subject: "gone" }),
    ).rejects.toBeInstanceOf(BaseUnavailableError);
  });
});

describe("parseChoice", () => {
  it("reads stored choices and drops shapes it does not know", () => {
    expect(parseChoice({ kind: "pr" })).toEqual({ kind: "pr" });
    expect(parseChoice({ kind: "commit", sha: "abc", subject: "s" })).toEqual({ kind: "commit", sha: "abc", subject: "s" });
    expect(parseChoice({ kind: "commit" })).toBeUndefined();
    expect(parseChoice({ kind: "range" })).toBeUndefined();
    expect(parseChoice("pr")).toBeUndefined();
  });
});

describe("statusBar", () => {
  it("names the choice and explains the base, an error, or that nothing is shown", () => {
    const ready = statusBar({ kind: "pr" }, { state: "ready", base: { sha: "f".repeat(40), from: "origin/main から（分岐元）", detail: "origin/main から（分岐元）・分岐点 fffffff" }, changedFiles: 3 });
    expect(ready.text).toBe("$(git-compare) 差分: PR 全体");
    expect(ready.tooltip).toMatch(/origin\/main から（分岐元）・分岐点 fffffff → 今の作業ツリー[\s\S]*変わったファイル: 3/);
    const error = statusBar({ kind: "unpushed" }, { state: "error", message: "このブランチには upstream がありません" }, "weever");
    expect(error.text).toBe("$(warning) 差分: 未 push");
    expect(error.tooltip).toMatch(/差分の比較先（weever）[\s\S]*upstream がありません/);
    expect(statusBar({ kind: "off" }, undefined).tooltip).toMatch(/この機能の表示なし/);
    expect(statusBar({ kind: "commit", sha: "1234567890", subject: "x" }, { state: "loading" }).text).toBe("$(git-compare) 差分: 1234567 から");
  });
});
