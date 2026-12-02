// pstack wrappers: an Orca repo whose real checkout lives in a subfolder
// (`.pstack-wrapper` → `target_repo=<name>`), with git worktrees Orca does not
// know about. Lists those worktrees under the wrapper repo. No `vscode` import.
import { execFile } from "node:child_process";
import type { Dirent } from "node:fs";
import { lstat, readdir, readFile, stat } from "node:fs/promises";
import { basename, isAbsolute, join, resolve } from "node:path";
import type { RepoNode, Session, SessionStatus } from "./model";

/** Reads `target_repo=<name>` from a `.pstack-wrapper` file. */
export function parsePstackWrapper(text: string): string | undefined {
  for (const line of text.split(/\r?\n/)) {
    const m = /^\s*target_repo\s*=\s*(.+?)\s*$/.exec(line);
    if (m?.[1]) return m[1];
  }
  return undefined;
}

export interface GitWorktree {
  readonly path: string;
  readonly head: string | undefined;
  /** Short branch name, or undefined when detached. */
  readonly branch: string | undefined;
  readonly prunable: boolean;
}

/** Parses `git worktree list --porcelain`. */
export function parseWorktreePorcelain(text: string): GitWorktree[] {
  const result: GitWorktree[] = [];
  for (const block of text.split(/\n\s*\n/)) {
    const fields = new Map<string, string>();
    for (const line of block.split("\n")) {
      const i = line.indexOf(" ");
      if (line) fields.set(i < 0 ? line : line.slice(0, i), i < 0 ? "" : line.slice(i + 1));
    }
    const path = fields.get("worktree");
    if (!path) continue;
    result.push({
      path,
      head: fields.get("HEAD"),
      branch: fields.get("branch")?.replace(/^refs\/heads\//, ""),
      prunable: fields.has("prunable"),
    });
  }
  return result;
}

/** Files changed this recently make a worktree look busy. */
export const ACTIVE_WINDOW_MS = 5 * 60_000;

/**
 * Estimated marker for a worktree Orca does not track:
 * - running: an agent working in the wrapper's Orca sessions mentions the worktree folder name
 * - active:  a file in the worktree changed within ACTIVE_WINDOW_MS
 * - done:    otherwise
 */
export function estimateStatus(
  worktreeName: string,
  lastModified: number,
  now: number,
  workingAgentText: readonly string[],
): SessionStatus {
  if (workingAgentText.some((t) => t.includes(worktreeName))) return "running";
  if (lastModified > 0 && now - lastModified < ACTIVE_WINDOW_MS) return "active";
  return "done";
}

const SKIP_DIRS = new Set([
  ".git",
  "node_modules",
  ".pnpm-store",
  "dist",
  "build",
  "out",
  "coverage",
  ".next",
  ".turbo",
  ".cache",
  "target",
  "vendor",
  ".venv",
  "__pycache__",
]);

/** Most entries one scan looks at, so a huge worktree stays cheap. */
export const SCAN_LIMIT = 4000;
const SCAN_DEPTH = 8;

/**
 * Newest mtime in a worktree: git's own files for it (index, HEAD, reflog),
 * then a breadth-first walk of files and folders, skipping build output and
 * dependencies, stopping after SCAN_LIMIT entries.
 */
export async function latestModified(worktree: string): Promise<number> {
  let newest = 0;
  const note = (ms: number) => (newest = Math.max(newest, ms));

  try {
    const dotGit = await readFile(join(worktree, ".git"), "utf8");
    const gitdir = /^gitdir:\s*(.+)$/m.exec(dotGit)?.[1]?.trim();
    if (gitdir) {
      const dir = isAbsolute(gitdir) ? gitdir : resolve(worktree, gitdir);
      for (const f of ["index", "HEAD", join("logs", "HEAD")]) {
        await stat(join(dir, f)).then((s) => note(s.mtimeMs), () => undefined);
      }
    }
  } catch {
    // Not a linked worktree (.git is a folder or missing); the walk still runs.
  }

  let seen = 0;
  let level = [worktree];
  for (let depth = 0; depth <= SCAN_DEPTH && level.length > 0 && seen < SCAN_LIMIT; depth++) {
    const next: string[] = [];
    for (const dir of level) {
      if (seen >= SCAN_LIMIT) break;
      let entries: Dirent[];
      try {
        entries = await readdir(dir, { withFileTypes: true });
      } catch {
        continue;
      }
      for (const e of entries) {
        if (seen >= SCAN_LIMIT) break;
        if (e.isDirectory() && SKIP_DIRS.has(e.name)) continue;
        if (!e.isDirectory() && !e.isFile()) continue;
        seen++;
        const full = join(dir, e.name);
        await lstat(full).then((s) => note(s.mtimeMs), () => undefined);
        if (e.isDirectory()) next.push(full);
      }
    }
    level = next;
  }
  return newest;
}

function git(cwd: string, args: string[]): Promise<string> {
  return new Promise((resolvePromise, reject) => {
    // core.fsmonitor=false: never run a hook command configured in the repo.
    execFile("git", ["-c", "core.fsmonitor=false", "-C", cwd, ...args], { timeout: 10_000 }, (error, stdout) =>
      error ? reject(error) : resolvePromise(stdout),
    );
  });
}

async function readTarget(repoPath: string): Promise<string | undefined> {
  try {
    return parsePstackWrapper(await readFile(join(repoPath, ".pstack-wrapper"), "utf8"));
  } catch {
    return undefined;
  }
}

/** git and file scans are slow next to a 5 s refresh, so their results are reused this long. */
export const CACHE_TTL_MS = 30_000;

interface Cached<T> {
  readonly at: number;
  readonly value: T;
}

export class WrappedWorktrees {
  private readonly worktrees = new Map<string, Cached<GitWorktree[]>>();
  private readonly activity = new Map<string, Cached<number>>();

  constructor(private readonly now: () => number = Date.now) {}

  /** Forget cached git listings and scans (after a settings change). */
  clear(): void {
    this.worktrees.clear();
    this.activity.clear();
  }

  /**
   * Adds the wrapped worktrees to each repo that is a pstack wrapper.
   * `overrides` maps a repo path to its real checkout folder (absolute, or
   * relative to the repo) for repos without a `.pstack-wrapper` file.
   */
  async augment(nodes: readonly RepoNode[], overrides: Readonly<Record<string, string>>): Promise<RepoNode[]> {
    return Promise.all(
      nodes.map(async (node) => {
        const target = overrides[node.repo.path] ?? (await readTarget(node.repo.path));
        if (!target) return node;
        const checkout = resolve(node.repo.path, target);
        const extra = await this.sessionsFor(node, checkout);
        if (extra.length === 0) return node;
        const sessions = [...node.sessions, ...extra].sort((a, b) => b.lastActivityAt - a.lastActivityAt);
        return { ...node, sessions };
      }),
    );
  }

  private async sessionsFor(node: RepoNode, checkout: string): Promise<Session[]> {
    const listed = await this.cached(this.worktrees, checkout, async () =>
      parseWorktreePorcelain(await git(checkout, ["worktree", "list", "--porcelain"])),
    ).catch(() => []);
    const known = new Set(node.sessions.map((s) => s.path));
    const agentText = node.sessions.flatMap((s) => s.workingAgentText);
    const wanted = listed.filter((w) => !w.prunable && resolve(w.path) !== checkout && !known.has(w.path));
    return Promise.all(
      wanted.map(async (w) => {
        const name = basename(w.path);
        const lastModified = await this.cached(this.activity, w.path, () => latestModified(w.path));
        const status = estimateStatus(name, lastModified, this.now(), agentText);
        return {
          worktreeId: `pstack:${w.path}`,
          repoId: node.repo.id,
          name,
          titleSource: "worktree",
          worktreeName: name,
          path: w.path,
          branch: w.branch ?? `detached HEAD${w.head ? ` (${w.head.slice(0, 7)})` : ""}`,
          status,
          lastActivityAt: lastModified,
          lastPrompt: undefined,
          lastMessage: undefined,
          workingAgentText: [],
          note:
            "pstack のラッパーの worktree。Orca に無いので状態は推定" +
            (status === "running"
              ? "（ラッパーで動いているエージェントの依頼・返事にこの名前がある）"
              : "（ファイルの最終更新から。5 分以内なら動いていそう）"),
        } satisfies Session;
      }),
    );
  }

  private async cached<T>(map: Map<string, Cached<T>>, key: string, load: () => Promise<T>): Promise<T> {
    const hit = map.get(key);
    if (hit && this.now() - hit.at < CACHE_TTL_MS) return hit.value;
    const value = await load();
    map.set(key, { at: this.now(), value });
    return value;
  }
}
