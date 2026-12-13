// pstack wrappers: an Orca repo whose real checkout lives in a subfolder
// (`.pstack-wrapper` → `target_repo=<name>`), with git worktrees Orca does not
// know about. Lists those worktrees under the wrapper repo. No `vscode` import.
import { execFile } from "node:child_process";
import type { Dirent } from "node:fs";
import { lstat, readdir, readFile, stat } from "node:fs/promises";
import { basename, isAbsolute, join, resolve } from "node:path";
import { conversationOpening, type RepoNode, type Session, type TitleRequest } from "./model";
import type { Creator } from "./transcripts";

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

/** The conversations that ran `git worktree add` for each worktree, by path, oldest first (ConversationIndex.creators). */
export type CreatorsOf = (wrapperRoot: string) => Promise<ReadonlyMap<string, readonly Creator[]>>;

export const AGENT_LABEL: Record<Creator["conversation"]["agent"], string> = { claude: "Claude Code", codex: "Codex" };

/** A log line is written just before its command runs; this much slack covers clocks and slow commands. */
const CREATED_SLACK_MS = 5 * 60_000;

/**
 * The conversation that made the worktree that is there now: the latest add
 * before the worktree's `.git` file was written (a path can be reused after
 * `git worktree remove`), else the oldest add.
 */
export function pickCreator(creators: readonly Creator[], createdAt: number | undefined): Creator | undefined {
  const before = createdAt === undefined ? [] : creators.filter((c) => c.at <= createdAt + CREATED_SLACK_MS);
  return before.at(-1) ?? creators[0];
}

function localDate(ms: number): string {
  const d = new Date(ms);
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
}

/**
 * The titles of a worktree made by `creator`: the agent's own title, what a
 * generated one is made from (stored per conversation), and the opening of
 * its first request to show until then.
 */
export function creatorTitle(
  creator: Creator,
): Pick<Session, "agentTitle" | "titleRequest" | "titleOrigin"> & Partial<Pick<Session, "name" | "titleSource">> {
  const { agent, id } = creator.conversation;
  const date = creator.at > 0 ? ` (${localDate(creator.at)})` : "";
  const titleRequest: TitleRequest | undefined = creator.firstPrompt
    ? { key: `${agent}:${id}`, firstPrompt: creator.firstPrompt, lastReply: creator.lastReply }
    : undefined;
  const opening = creator.firstPrompt && conversationOpening(creator.firstPrompt);
  return {
    ...(opening ? { name: opening, titleSource: "conversation" as const } : {}),
    agentTitle: creator.title,
    titleRequest,
    titleOrigin: `${AGENT_LABEL[agent]} conversation ${id.slice(0, 8)}${date}`,
  };
}

/** When the worktree was made: its `.git` file is written by `git worktree add` and not touched after. */
async function createdAt(worktree: string): Promise<number | undefined> {
  return stat(join(worktree, ".git")).then((s) => s.mtimeMs, () => undefined);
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

  /** `creators` finds the conversation that made each worktree; without it, rows keep their folder names. */
  constructor(
    private readonly now: () => number = Date.now,
    private readonly creators: CreatorsOf = async () => new Map(),
  ) {}

  /** Forget cached git listings and scans (after a settings change). */
  clear(): void {
    this.worktrees.clear();
    this.activity.clear();
  }

  /**
   * Adds the wrapped worktrees to each repo that is a pstack wrapper, and drops
   * the wrapper's own main checkout row (agents there work on the wrapped
   * worktrees, which have rows of their own).
   * `overrides` maps a repo path to its real checkout folder (absolute, or
   * relative to the repo) for repos without a `.pstack-wrapper` file.
   */
  async augment(nodes: readonly RepoNode[], overrides: Readonly<Record<string, string>>): Promise<RepoNode[]> {
    return Promise.all(
      nodes.map(async (node) => {
        const target = overrides[node.repo.path] ?? (await readTarget(node.repo.path));
        if (!target) return node;
        const checkout = resolve(node.repo.path, target);
        const extra = await this.sessionsFor(node, checkout, await this.creators(node.repo.path).catch(() => new Map()));
        const own = node.sessions.filter((s) => resolve(s.path) !== resolve(node.repo.path));
        const sessions = [...own, ...extra].sort((a, b) => b.lastActivityAt - a.lastActivityAt);
        return { ...node, sessions };
      }),
    );
  }

  private async sessionsFor(
    node: RepoNode,
    checkout: string,
    creators: ReadonlyMap<string, readonly Creator[]>,
  ): Promise<Session[]> {
    const listed = await this.cached(this.worktrees, checkout, async () =>
      parseWorktreePorcelain(await git(checkout, ["worktree", "list", "--porcelain"])),
    ).catch(() => []);
    const known = new Set(node.sessions.map((s) => s.path));
    const wanted = listed.filter((w) => !w.prunable && resolve(w.path) !== checkout && !known.has(w.path));
    return Promise.all(
      wanted.map(async (w) => {
        const name = basename(w.path);
        const lastModified = await this.cached(this.activity, w.path, () => latestModified(w.path));
        const made = creators.get(resolve(w.path));
        const creator = made && pickCreator(made, await createdAt(w.path));
        return {
          worktreeId: `pstack:${w.path}`,
          repoId: node.repo.id,
          name,
          titleSource: "worktree",
          worktreeName: name,
          path: w.path,
          branch: w.branch ?? `detached HEAD${w.head ? ` (${w.head.slice(0, 7)})` : ""}`,
          status: "none",
          lastActivityAt: lastModified,
          lastPrompt: creator?.firstPrompt?.replace(/\s+/g, " ").trim(),
          lastMessage: undefined,
          note: "Worktree of a pstack wrapper. Not in Orca, so it shows no status marker (age is from the last file change).",
          // Last, so the conversation's opening replaces the folder name.
          ...(creator && creatorTitle(creator)),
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
