// No `vscode` import: unit tests run this against real repositories.
import { execFile } from "node:child_process";

export type BaseChoice =
  | { kind: "off" }
  | { kind: "pr" }
  | { kind: "unpushed" }
  | { kind: "commit"; sha: string; subject: string };

export type ActiveChoice = Exclude<BaseChoice, { kind: "off" }>;

export interface ResolvedBase {
  readonly sha: string;
  /** Where the base comes from, e.g. `origin/main から（分岐元）`. */
  readonly from: string;
  readonly detail: string;
}

export type Change =
  | { readonly repoPath: string; readonly kind: "modified" | "added" | "deleted" | "untracked" | "conflicted" }
  | { readonly repoPath: string; readonly kind: "renamed"; readonly oldRepoPath: string };

export type ChangeKind = Change["kind"];

export interface Commit {
  readonly sha: string;
  readonly subject: string;
  readonly committedAt: string;
}

export type Git = (args: readonly string[], options?: { timeoutMs?: number }) => Promise<string>;

export interface Repo {
  readonly git: Git;
  /** The base branch of this branch's PR, or `undefined` when it has none (or gh is missing). */
  prBaseBranch(): Promise<string | undefined>;
}

function exec(command: string, args: readonly string[], cwd: string, timeout = 20_000): Promise<string> {
  return new Promise((resolve, reject) => {
    execFile(command, args, { cwd, timeout, maxBuffer: 64 * 1024 * 1024 }, (error, stdout, stderr) =>
      error ? reject(new Error(`${command} ${args.join(" ")}: ${(stderr || error.message).trim()}`)) : resolve(stdout),
    );
  });
}

export function repoAt(cwd: string): Repo {
  return {
    git: (args, options) =>
      exec("git", ["-c", "core.fsmonitor=false", "-c", "core.quotepath=false", ...args], cwd, options?.timeoutMs),
    prBaseBranch: () =>
      exec("gh", ["pr", "view", "--json", "baseRefName", "--jq", ".baseRefName"], cwd).then(
        (out) => out.trim() || undefined,
        () => undefined,
      ),
  };
}

export const shortSha = (sha: string) => sha.slice(0, 7);

/** Reads a stored choice back; anything this version does not know is dropped. */
export function parseChoice(value: unknown): BaseChoice | undefined {
  if (typeof value !== "object" || value === null) return undefined;
  const v = value as Record<string, unknown>;
  if (v.kind === "off" || v.kind === "pr" || v.kind === "unpushed") return { kind: v.kind };
  if (v.kind === "commit" && typeof v.sha === "string" && typeof v.subject === "string") {
    return { kind: "commit", sha: v.sha, subject: v.subject };
  }
  return undefined;
}

/** Parses `git diff --name-status -z -M`. */
export function parseNameStatus(output: string): Change[] {
  const fields = output.split("\0");
  const changes: Change[] = [];
  for (let i = 0; i < fields.length; ) {
    const letter = (fields[i++] ?? "")[0];
    if (!letter) continue;
    if (letter === "R" || letter === "C") {
      const oldRepoPath = fields[i++] ?? "";
      const repoPath = fields[i++] ?? "";
      // A copy leaves its source in place, so the reader sees a new file.
      changes.push(letter === "R" ? { repoPath, kind: "renamed", oldRepoPath } : { repoPath, kind: "added" });
      continue;
    }
    const repoPath = fields[i++] ?? "";
    const kind = letter === "A" ? "added" : letter === "D" ? "deleted" : letter === "U" ? "conflicted" : "modified";
    changes.push({ repoPath, kind });
  }
  return changes;
}

const LOG_FORMAT = "--format=%H%x1f%s%x1f%cI%x1e";

export function parseLog(output: string): Commit[] {
  return output
    .split("\x1e")
    .map((record) => record.replace(/^\n/, ""))
    .filter(Boolean)
    .map((record) => {
      const [sha = "", subject = "", committedAt = ""] = record.split("\x1f");
      return { sha, subject, committedAt };
    });
}

export async function changesSince(git: Git, sha: string): Promise<Change[]> {
  const [diff, untracked] = await Promise.all([
    git(["diff", "--name-status", "-z", "-M", "--no-color", "--no-ext-diff", sha, "--"]),
    git(["ls-files", "--others", "--exclude-standard", "-z"]),
  ]);
  const changes = parseNameStatus(diff);
  for (const repoPath of untracked.split("\0")) if (repoPath) changes.push({ repoPath, kind: "untracked" });
  return changes;
}

/** The file in commit `sha`, or `undefined` when git cannot show it (the commit has no such file). */
export async function showFile(git: Git, sha: string, repoPath: string): Promise<string | undefined> {
  try {
    return await git(["show", `${sha}:${repoPath}`]);
  } catch {
    return undefined;
  }
}

export async function existsInCommit(git: Git, sha: string, repoPath: string): Promise<boolean> {
  return (await ask(git, ["cat-file", "-t", `${sha}:${repoPath}`])) !== undefined;
}

export async function recentCommits(git: Git, limit = 50): Promise<Commit[]> {
  return parseLog(await git(["log", `-n${limit}`, LOG_FORMAT]));
}

/** For questions git answers by failing: does this ref exist, is there an upstream. */
async function ask(git: Git, args: readonly string[]): Promise<string | undefined> {
  try {
    return (await git(args)).trim() || undefined;
  } catch {
    return undefined;
  }
}

export function upstreamOf(git: Git): Promise<string | undefined> {
  return ask(git, ["rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{upstream}"]);
}

/** `git reflog` subject of a branch's first entry, e.g. `branch: Created from origin/main`. */
export function parseCreatedFrom(subject: string): string | undefined {
  return /^branch: Created from (.+)$/.exec(subject.trim())?.[1]?.trim();
}

/** `refs/remotes/origin/main` → `origin/main`, `refs/heads/x` → `x`, for the status bar. */
const shortRef = (full: string) => full.replace(/^refs\/(heads|remotes)\//, "");

/**
 * The branch this one was created from, read from its reflog (kept in the common .git, so it works
 * from a linked worktree). A branch created from HEAD or a SHA, or from a branch deleted since, has none.
 */
async function createdFrom(git: Git): Promise<string | undefined> {
  const branch = await ask(git, ["symbolic-ref", "--quiet", "HEAD"]);
  if (!branch) return undefined;
  const subjects = await ask(git, ["reflog", "show", "--format=%gs", branch, "--"]);
  const source = subjects
    ?.split("\n")
    .reverse()
    .map(parseCreatedFrom)
    .find((s) => s !== undefined);
  if (!source) return undefined;
  // Only a branch that still exists: not HEAD, a SHA or a tag.
  const full = await ask(git, ["rev-parse", "--symbolic-full-name", source]);
  if (!full || !/^refs\/(heads|remotes)\//.test(full) || full === branch) return undefined;
  return (await ask(git, ["rev-parse", "--verify", "--quiet", `${full}^{commit}`])) ? shortRef(full) : undefined;
}

/**
 * What PR 全体 compares with, in the owner's order: the PR's base branch; else the branch this one
 * was created from (a local parent branch as is, since its fork point is exact even when the parent
 * has commits not pushed yet); else origin/HEAD (then main or master).
 */
async function mergeTarget(repo: Repo): Promise<{ ref: string; from: string }> {
  const { git } = repo;
  const exists = (ref: string) => ask(git, ["rev-parse", "--verify", "--quiet", `${ref}^{commit}`]);
  const pr = await repo.prBaseBranch();
  if (pr) {
    // origin/<branch> is what the PR merges into; a repository with no remote has only the local branch.
    for (const ref of [`origin/${pr}`, pr]) if (await exists(ref)) return { ref, from: "PR のマージ先" };
    throw new BaseUnavailableError(`PR のマージ先 origin/${pr} が見つかりません。git fetch で取得してください`);
  }
  const source = await createdFrom(git);
  if (source) return { ref: source, from: "分岐元" };
  const head = await ask(git, ["symbolic-ref", "--short", "refs/remotes/origin/HEAD"]);
  if (head && (await exists(head))) return { ref: head, from: "origin/HEAD" };
  for (const ref of ["origin/main", "origin/master", "main", "master"]) {
    if (await exists(ref)) return { ref, from: "既定のブランチ" };
  }
  throw new BaseUnavailableError("比べるブランチが見つかりません（PR・分岐元・origin/HEAD・main・master が無い）");
}

/** The choice has no commit to compare with (no upstream, no such commit). Shown to the owner as is. */
export class BaseUnavailableError extends Error {}

async function forkPoint(git: Git, ref: string): Promise<string> {
  return (await git(["merge-base", "HEAD", ref])).trim();
}

export async function resolveBase(repo: Repo, choice: ActiveChoice): Promise<ResolvedBase> {
  const { git } = repo;
  switch (choice.kind) {
    case "pr": {
      const target = await mergeTarget(repo);
      const sha = await forkPoint(git, target.ref);
      const from = `${target.ref} から（${target.from}）`;
      return { sha, from, detail: `${from}・分岐点 ${shortSha(sha)}` };
    }
    case "unpushed": {
      const upstream = await upstreamOf(git);
      if (!upstream) throw new BaseUnavailableError("このブランチには upstream がありません");
      const sha = await forkPoint(git, upstream);
      return { sha, from: `${upstream} から`, detail: `${upstream} から・分岐点 ${shortSha(sha)}` };
    }
    case "commit": {
      const sha = await ask(git, ["rev-parse", "--verify", "--quiet", `${choice.sha}^{commit}`]);
      if (!sha) throw new BaseUnavailableError(`コミット ${shortSha(choice.sha)} が見つかりません`);
      return { sha, from: `${shortSha(sha)} から`, detail: `${shortSha(sha)} ${choice.subject}` };
    }
  }
}
