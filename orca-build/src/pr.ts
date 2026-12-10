// Finds session PRs with gh when Orca has no linkedPR, cached in memory only. No `vscode` import.
import { execFile } from "node:child_process";
import type { PrState, PullRequest, RepoNode, Session } from "./model";

/** A result (a PR or none) is used for this long before gh is asked again. */
export const PR_REFETCH_MS = 5 * 60_000;

/** At most this many gh processes at a time. */
export const PR_CONCURRENCY = 2;

/** A worktree and the branch to search PRs for. */
export interface PrTarget {
  readonly path: string;
  readonly branch: string;
}

const GH_STATES: Readonly<Record<string, PrState>> = { OPEN: "open", MERGED: "merged", CLOSED: "closed" };

/** Parses `gh pr list --json number,title,url,state,isDraft --limit 1`; no PR (or unreadable output) is null. */
export function parseGhPrList(stdout: string): PullRequest | null {
  let parsed: unknown;
  try {
    parsed = JSON.parse(stdout);
  } catch {
    return null;
  }
  const first: unknown = Array.isArray(parsed) ? parsed[0] : undefined;
  if (typeof first !== "object" || first === null) return null;
  const { number, title, url, state, isDraft } = first as Record<string, unknown>;
  const base = typeof state === "string" ? GH_STATES[state] : undefined;
  if (typeof number !== "number" || typeof title !== "string" || typeof url !== "string" || !base) return null;
  return { number, title, url, state: base === "open" && isDraft === true ? "draft" : base };
}

/** What git does not allow in a branch name, so labels like the wrapper's `detached HEAD (abc1234)` are never looked up. */
const NOT_A_BRANCH = /[\s~^:?*[\\]|\.\.|^-/;

/** The branch to look a session's PR up by, or undefined when it has one already or its branch can have none. */
export function lookupBranch(s: Pick<Session, "pr" | "branch">): string | undefined {
  if (s.pr || !s.branch || s.branch === "main" || s.branch === "master" || NOT_A_BRANCH.test(s.branch)) return undefined;
  return s.branch;
}

/** What to look up: every session without a linkedPR whose branch can have a PR. */
export function prTargets(nodes: readonly RepoNode[]): PrTarget[] {
  return nodes.flatMap((n) =>
    n.sessions.flatMap((s) => {
      const branch = lookupBranch(s);
      return branch ? [{ path: s.path, branch }] : [];
    }),
  );
}

/** Never fetched, or fetched PR_REFETCH_MS ago or more. */
export function isDue(fetchedAt: number | undefined, now: number): boolean {
  return fetchedAt === undefined || now - fetchedAt >= PR_REFETCH_MS;
}

/** The PR each row shows: Orca's linkedPR, else the one gh found for its branch. */
export function applyPrs(
  nodes: readonly RepoNode[],
  find: (path: string, branch: string) => PullRequest | undefined,
): RepoNode[] {
  return nodes.map((node) => ({
    ...node,
    sessions: node.sessions.map((s) => {
      if (s.pr) return s;
      const branch = lookupBranch(s);
      const pr = branch && find(s.path, branch);
      return pr ? { ...s, pr } : s;
    }),
  }));
}

/** Looks up one target's PR; null when it has none. */
export type FetchPr = (target: PrTarget) => Promise<PullRequest | null>;

interface Entry {
  readonly pr: PullRequest | null;
  readonly fetchedAt: number;
}

const keyOf = (t: PrTarget) => `${t.path}\0${t.branch}`;

/** Background gh lookups, at most PR_CONCURRENCY at a time, each result kept for PR_REFETCH_MS. */
export class PrLookup {
  private readonly cache = new Map<string, Entry>();
  private readonly queue: PrTarget[] = [];
  private readonly pending = new Set<string>();
  private running = 0;
  private readonly listeners = new Set<() => void>();

  constructor(
    private readonly fetch: FetchPr = ghPr,
    private readonly now: () => number = Date.now,
  ) {}

  /** The PR found for a worktree's branch, if any. */
  pr(path: string, branch: string): PullRequest | undefined {
    return this.cache.get(keyOf({ path, branch }))?.pr ?? undefined;
  }

  /** Called when a lookup's result changed. */
  onChange(listener: () => void): { dispose(): void } {
    this.listeners.add(listener);
    return { dispose: () => this.listeners.delete(listener) };
  }

  /** Queues targets that are due and not already queued or being fetched. */
  request(targets: readonly PrTarget[]): void {
    for (const t of targets) {
      const key = keyOf(t);
      if (this.pending.has(key) || !isDue(this.cache.get(key)?.fetchedAt, this.now())) continue;
      this.pending.add(key);
      this.queue.push(t);
    }
    this.pump();
  }

  /** Resolves when nothing is queued or running (for tests). */
  async idle(): Promise<void> {
    while (this.pending.size > 0) await new Promise((r) => setTimeout(r, 5));
  }

  private pump(): void {
    while (this.running < PR_CONCURRENCY) {
      const t = this.queue.shift();
      if (!t) return;
      this.running++;
      void this.run(t);
    }
  }

  private async run(t: PrTarget): Promise<void> {
    const key = keyOf(t);
    const pr = await this.fetch(t).catch(() => null);
    const before = this.cache.get(key)?.pr ?? null;
    this.cache.set(key, { pr, fetchedAt: this.now() });
    this.running--;
    this.pending.delete(key);
    if (JSON.stringify(before) !== JSON.stringify(pr)) for (const l of this.listeners) l();
    this.pump();
  }
}

/** Asks gh in the worktree for the newest PR of its branch; any failure (no gh, not logged in, no remote) is null. */
export function ghPr(t: PrTarget): Promise<PullRequest | null> {
  const args = ["pr", "list", "--head", t.branch, "--state", "all", "--json", "number,title,url,state,isDraft", "--limit", "1"];
  return new Promise((resolve) => {
    execFile("gh", args, { cwd: t.path, timeout: 15_000 }, (error, stdout) => resolve(error ? null : parseGhPrList(stdout)));
  });
}
