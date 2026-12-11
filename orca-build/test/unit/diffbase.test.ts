import { execFileSync } from "node:child_process";
import { mkdtempSync, renameSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { beforeEach, describe, expect, it } from "vitest";
import {
  BaseUnavailableError,
  changesSince,
  parseNameStatus,
  existsInCommit,
  parseChoice,
  parseCreatedFrom,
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

  it("PR changes falls back to origin/HEAD for a branch created from HEAD", async () => {
    expect(git(repo, "reflog", "show", "--format=%gs", "refs/heads/feature").split("\n").at(-1)).toBe("branch: Created from HEAD");
    const base = await resolveBase(repoWith(repo), { kind: "pr" });
    expect(base.sha).toBe(forkPoint);
    expect(base).toMatchObject({ ref: "origin/main", source: "default branch" });
  });

  it("PR changes without a PR compares with the branch it was created from, read in a linked worktree", async () => {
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
    expect(base).toMatchObject({ ref: "origin/main", source: "branched from" });
  });

  it("PR changes compares a branch made from a local branch with that branch, and with origin/HEAD once it is deleted", async () => {
    git(repo, "checkout", "-q", "-b", "child", "feature");
    writeFileSync(join(repo, "child.txt"), "x\n");
    git(repo, "add", ".");
    git(repo, "commit", "-q", "-m", "child work");
    const parent = await resolveBase(repoWith(repo), { kind: "pr" });
    expect(parent.sha).toBe(git(repo, "rev-parse", "feature"));
    expect(parent).toMatchObject({ ref: "feature", source: "branched from" });
    expect(await changesSince(gitIn(repo), parent.sha)).toEqual([{ repoPath: "child.txt", kind: "added" }]);

    git(repo, "branch", "-q", "-D", "feature");
    const fallback = await resolveBase(repoWith(repo), { kind: "pr" });
    expect(fallback.sha).toBe(forkPoint);
    expect(fallback).toMatchObject({ ref: "origin/main", source: "default branch" });
  });

  it("PR changes ignores a branch created from a SHA", async () => {
    git(repo, "checkout", "-q", "-b", "from-sha", git(repo, "rev-parse", "feature"));
    const base = await resolveBase(repoWith(repo), { kind: "pr" });
    expect(base).toMatchObject({ ref: "origin/main", source: "default branch" });
  });

  it("PR changes says when there is no branch to merge into", async () => {
    const lonely = mkdtempSync(join(tmpdir(), "orca-build-diffbase-"));
    git(lonely, "init", "-q", "-b", "trunk");
    git(lonely, "commit", "-q", "--allow-empty", "-m", "init");
    await expect(resolveBase(repoWith(lonely), { kind: "pr" })).rejects.toBeInstanceOf(BaseUnavailableError);
  });

  it("PR changes uses the PR's base branch from gh", async () => {
    git(repo, "branch", "-q", "release", forkPoint);
    git(repo, "push", "-q", "origin", "release");
    const base = await resolveBase(repoWith(repo, "release"), { kind: "pr" });
    expect(base.sha).toBe(forkPoint);
    expect(base).toMatchObject({ ref: "origin/release", source: "PR base" });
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

  it("Unpushed compares with the upstream, and is unavailable without one", async () => {
    await expect(resolveBase(repoWith(repo), { kind: "unpushed" })).rejects.toBeInstanceOf(BaseUnavailableError);
    git(repo, "push", "-q", "-u", "origin", "feature");
    const pushed = git(repo, "rev-parse", "HEAD");
    writeFileSync(join(repo, "local.txt"), "not pushed\n");
    git(repo, "add", ".");
    git(repo, "commit", "-q", "-m", "local only");
    const base = await resolveBase(repoWith(repo), { kind: "unpushed" });
    expect(base.sha).toBe(pushed);
    expect(base).toEqual({ sha: pushed, ref: "origin/feature" });
    expect(await changesSince(gitIn(repo), base.sha)).toEqual([{ repoPath: "local.txt", kind: "added" }]);
  });

});

describe("parseChoice", () => {
  it("reads Off and Unpushed back, and turns anything else into PR changes", () => {
    expect(parseChoice({ kind: "off" })).toEqual({ kind: "off" });
    expect(parseChoice({ kind: "unpushed" })).toEqual({ kind: "unpushed" });
    expect(parseChoice({ kind: "pr" })).toEqual({ kind: "pr" });
    // An older version could store a commit; that choice is gone.
    expect(parseChoice({ kind: "commit", sha: "abc", subject: "s" })).toEqual({ kind: "pr" });
    expect(parseChoice(undefined)).toEqual({ kind: "pr" });
    expect(parseChoice("off")).toEqual({ kind: "pr" });
  });
});

describe("statusBar", () => {
  it("names the choice and the base it compares with, an error, or that it is off", () => {
    const pr = statusBar({ kind: "pr" }, { state: "ready", base: { sha: "f".repeat(40), ref: "origin/main", source: "PR base" }, changedFiles: 3 });
    expect(pr).toEqual({ text: "$(git-compare) Diff: PR", tooltip: "Comparing with origin/main (PR base). Click to change." });
    const unpushed = statusBar({ kind: "unpushed" }, { state: "ready", base: { sha: "f".repeat(40), ref: "origin/feat" }, changedFiles: 1 });
    expect(unpushed).toEqual({ text: "$(git-compare) Diff: Unpushed", tooltip: "Comparing with origin/feat. Click to change." });
    expect(statusBar({ kind: "off" }, undefined)).toEqual({ text: "$(git-compare) Diff: Off", tooltip: "Diff view is off. Click to change." });
    const error = statusBar({ kind: "unpushed" }, { state: "error", message: "This branch has no upstream branch" });
    expect(error).toEqual({ text: "$(warning) Diff: Unpushed", tooltip: "This branch has no upstream branch. Click to change." });
  });
});
