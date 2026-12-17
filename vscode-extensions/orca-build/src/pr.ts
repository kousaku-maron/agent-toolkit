// Finds the signed-in gh user's open PRs, one query per GitHub host, and which GitHub repository each worktree
// belongs to. Cached in memory only. No `vscode` import.
import { execFile } from "node:child_process";
import { existsSync } from "node:fs";
import type { PrState } from "./protocol";
import { UI } from "./ui-text";

/** A lookup this old is due again, whether it found PRs, none, or failed. */
export const PR_REFETCH_MS = 5 * 60_000;

/** At most this many gh processes at a time. */
export const PR_CONCURRENCY = 2;

/** The most open PRs one query returns, newest first. */
export const PR_LIMIT = 100;

export interface GitHubRepo {
  readonly host: string;
  readonly owner: string;
  readonly name: string;
}

/** `host/owner/name` in lower case: GitHub ignores case in names. */
export type RepoKey = string;

export function repoKey(host: string, nameWithOwner: string): RepoKey {
  return `${host}/${nameWithOwner}`.toLowerCase();
}

/** An open PR of the signed-in user. */
export interface PullRequest {
  readonly number: number;
  readonly title: string;
  readonly url: string;
  readonly state: PrState;
  /** The head branch. */
  readonly branch: string;
  /** ISO 8601. */
  readonly createdAt: string;
  /** Where the PR lives, as `owner/name`. */
  readonly repo: string;
  readonly host: string;
  /** The repository the branch was pushed to, as `owner/name`: another one for a PR from a fork, undefined when it was deleted. */
  readonly headRepo: string | undefined;
}

export function parseGhRepo(stdout: string): GitHubRepo {
  const { owner, name, url } = JSON.parse(stdout) as { owner?: Record<string, unknown>; name?: unknown; url?: unknown };
  if (typeof owner?.login !== "string" || typeof name !== "string" || typeof url !== "string") {
    throw new Error("gh returned an unreadable repository");
  }
  return { host: new URL(url).host, owner: owner.login, name };
}

const VIEWER_QUERY = `query{viewer{pullRequests(states:OPEN,first:${PR_LIMIT},orderBy:{field:CREATED_AT,direction:DESC}){nodes{number title url isDraft createdAt headRefName repository{nameWithOwner} headRepository{nameWithOwner}}}}}`;

/** The gh arguments that ask for the signed-in user's open PRs on one host. */
export function viewerQueryArgs(host: string): string[] {
  return ["api", "graphql", "--hostname", host, "-f", `query=${VIEWER_QUERY}`];
}

type Json = Record<string, unknown>;

function nameWithOwner(value: unknown): string | undefined {
  const name = typeof value === "object" && value !== null ? (value as Json).nameWithOwner : undefined;
  return typeof name === "string" ? name : undefined;
}

export function parseViewerPrs(stdout: string, host: string): PullRequest[] {
  const parsed = JSON.parse(stdout) as { data?: { viewer?: { pullRequests?: { nodes?: unknown } } } };
  const nodes = parsed.data?.viewer?.pullRequests?.nodes;
  if (!Array.isArray(nodes)) throw new Error("gh returned no pull requests");
  return nodes.map((node: Json) => {
    const { number, title, url, isDraft, createdAt, headRefName } = node;
    const repo = nameWithOwner(node.repository);
    if (
      typeof number !== "number" ||
      typeof title !== "string" ||
      typeof url !== "string" ||
      typeof createdAt !== "string" ||
      typeof headRefName !== "string" ||
      !repo
    ) {
      throw new Error("gh returned an unreadable PR");
    }
    const state: PrState = isDraft === true ? "draft" : "open";
    return { number, title, url, state, branch: headRefName, createdAt, repo, host, headRepo: nameWithOwner(node.headRepository) };
  });
}

/** Where PRs come from. Each call rejects when it fails, so a failure is never taken for "no PR". */
export interface PrSource {
  /** The git config that decides a worktree's GitHub repository; equal text means the same repository. Local only. */
  remotes(path: string): Promise<string>;
  repo(path: string): Promise<GitHubRepo>;
  /** The signed-in user's open PRs on a host. */
  openPrs(host: string): Promise<readonly PullRequest[]>;
}

/** gh is not installed (or not where PATH says). */
export class GhNotFoundError extends Error {}

/** The folder's remotes point to no GitHub host: it has no PRs, and nothing needs explaining. */
export class NotGitHubError extends Error {}

/** What gh prints for a folder without a GitHub remote. */
const NOT_GITHUB = /^(no git remotes found|none of the git remotes configured for this repository point to a known GitHub host)/;

/** A worktree and its branch, for the lookups to cover. */
export interface PrTarget {
  readonly path: string;
  readonly branch: string;
}

interface Located {
  readonly askedAt: number;
  /** PrLookup.generation when it was asked. */
  readonly generation: number;
  /** Undefined: not a GitHub repository, or the lookup failed. */
  readonly repo?: GitHubRepo;
  /** Why the lookup failed, for the view. */
  readonly error?: string;
}

interface HostEntry {
  readonly askedAt: number;
  readonly generation: number;
  /** The repository and branch pairs on screen when it was asked: a new pair asks again at once. */
  readonly covered: ReadonlySet<string>;
  readonly prs?: readonly PullRequest[];
  readonly error?: string;
}

export function isDue(askedAt: number | undefined, now: number): boolean {
  return askedAt === undefined || now - askedAt >= PR_REFETCH_MS;
}

function groupBy<T>(items: readonly T[], key: (item: T) => string): Map<string, T[]> {
  const groups = new Map<string, T[]>();
  for (const item of items) {
    const group = groups.get(key(item));
    if (group) group.push(item);
    else groups.set(key(item), [item]);
  }
  return groups;
}

async function eachLimited<T>(items: readonly T[], run: (item: T) => Promise<void>): Promise<void> {
  const queue = [...items];
  const worker = async () => {
    for (let item = queue.shift(); item !== undefined; item = queue.shift()) await run(item);
  };
  await Promise.all(Array.from({ length: PR_CONCURRENCY }, worker));
}

const errorText = (error: unknown) => (error instanceof Error ? error.message : String(error));

/**
 * Background gh lookups, one round at a time. A host is asked again when its
 * answer is PR_REFETCH_MS old, or at once when a worktree shows a repository
 * and branch it was not asked with, so a new worktree finds its PR right away.
 */
export class PrLookup {
  private readonly located = new Map<string, Located>();
  private readonly repoByRemotes = new Map<string, GitHubRepo>();
  private readonly hosts = new Map<string, HostEntry>();
  /** Raised by ⟳: anything asked in an older generation is due, even by a round that was running then. */
  private generation = 0;
  private waiting: readonly PrTarget[] | undefined;
  private running: Promise<void> | undefined;
  private readonly listeners = new Set<() => void>();

  constructor(
    private readonly source: PrSource = ghSource,
    private readonly now: () => number = Date.now,
  ) {}

  /** Whether every target's repository has been looked up, and every host of those repositories asked. */
  answered(targets: readonly PrTarget[]): boolean {
    return targets.every((t) => {
      const located = this.located.get(t.path);
      return located !== undefined && (!located.repo || this.hosts.has(located.repo.host));
    });
  }

  /** The worktree's GitHub repository, once found. */
  repoOf(path: string): GitHubRepo | undefined {
    return this.located.get(path)?.repo;
  }

  /** The open PRs found on a host, once asked. */
  prsOf(host: string): readonly PullRequest[] | undefined {
    return this.hosts.get(host)?.prs;
  }

  /** Why some of the targets' PRs may be missing, each reason once. */
  errors(targets: readonly PrTarget[]): string[] {
    const errors = new Set<string>();
    for (const { path } of targets) {
      const located = this.located.get(path);
      const host = located?.repo && this.hosts.get(located.repo.host);
      if (located?.error) errors.add(located.error);
      if (host?.error && located?.repo) errors.add(UI.ghFailed(located.repo.host, host.error));
    }
    return [...errors];
  }

  /** Called when what the getters return changed. */
  onChange(listener: () => void): { dispose(): void } {
    this.listeners.add(listener);
    return { dispose: () => this.listeners.delete(listener) };
  }

  /** Makes every lookup due, so the next request asks again (the ⟳ button). */
  expire(): void {
    this.repoByRemotes.clear();
    this.generation++;
  }

  private due(entry: { askedAt: number; generation: number } | undefined, now: number): boolean {
    return !entry || entry.generation < this.generation || isDue(entry.askedAt, now);
  }

  request(targets: readonly PrTarget[]): void {
    this.waiting = targets;
    this.running ??= this.drain();
  }

  async idle(): Promise<void> {
    await this.running;
  }

  private signature(): string {
    return JSON.stringify([[...this.located].map(([p, l]) => [p, l.repo, l.error]), [...this.hosts].map(([h, e]) => [h, e.prs, e.error])]);
  }

  private async drain(): Promise<void> {
    while (this.waiting) {
      const targets = this.waiting;
      this.waiting = undefined;
      const before = this.signature();
      await this.round(targets);
      if (this.signature() !== before) for (const l of this.listeners) l();
    }
    this.running = undefined;
  }

  private async round(targets: readonly PrTarget[]): Promise<void> {
    const askedAt = this.now();
    const generation = this.generation;
    const paths = [...new Set(targets.map((t) => t.path))];
    await this.locate(paths.filter((p) => this.due(this.located.get(p), askedAt)), askedAt, generation);

    const pairs = targets.flatMap((t) => {
      const repo = this.repoOf(t.path);
      return repo ? [{ host: repo.host, pair: `${repoKey(repo.host, `${repo.owner}/${repo.name}`)}\0${t.branch}` }] : [];
    });
    const due = [...groupBy(pairs, (p) => p.host)].filter(([host, group]) => {
      const entry = this.hosts.get(host);
      return !entry || this.due(entry, askedAt) || group.some((p) => !entry.covered.has(p.pair));
    });
    await eachLimited(due, async ([host, group]) => {
      const covered = new Set(group.map((p) => p.pair));
      try {
        this.hosts.set(host, { askedAt, generation, covered, prs: await this.source.openPrs(host) });
      } catch (error) {
        this.hosts.set(host, { askedAt, generation, covered, prs: this.hosts.get(host)?.prs, error: errorText(error) });
      }
    });
  }

  private async locate(paths: readonly string[], askedAt: number, generation: number): Promise<void> {
    const read = await Promise.all(
      paths.map((path) =>
        this.source.remotes(path).then(
          (remotes) => [{ path, remotes }],
          () => {
            this.located.set(path, { askedAt, generation });
            return [];
          },
        ),
      ),
    );
    await eachLimited([...groupBy(read.flat(), ({ remotes }) => remotes)], async ([remotes, group]) => {
      let repo = this.repoByRemotes.get(remotes);
      let failed: string | undefined;
      if (!repo) {
        try {
          repo = await this.source.repo(group[0]!.path);
          this.repoByRemotes.set(remotes, repo);
        } catch (error) {
          if (error instanceof GhNotFoundError) failed = UI.ghNotFound;
          else if (!(error instanceof NotGitHubError)) failed = UI.ghRepoFailed(errorText(error));
        }
      }
      for (const { path } of group) this.located.set(path, { askedAt, generation, repo, error: failed });
    });
  }
}

function run(command: string, args: readonly string[], cwd?: string): Promise<string> {
  return new Promise((resolve, reject) => {
    execFile(command, args, { cwd, timeout: 15_000, maxBuffer: 16 * 1024 * 1024 }, (error, stdout, stderr) => {
      if (!error) return resolve(stdout);
      // A missing cwd fails with ENOENT too: a worktree removed meanwhile.
      if ((error as NodeJS.ErrnoException).code === "ENOENT" && (cwd === undefined || existsSync(cwd))) {
        return reject(new GhNotFoundError(command));
      }
      const message = (stderr.trim() || error.message).split("\n")[0] ?? "";
      reject(NOT_GITHUB.test(message) ? new NotGitHubError(message) : new Error(message));
    });
  });
}

export const ghSource: PrSource = {
  remotes: (path) => run("git", ["config", "--get-regexp", "^(remote|url)\\."], path),
  repo: async (path) => parseGhRepo(await run("gh", ["repo", "view", "--json", "owner,name,url"], path)),
  openPrs: async (host) => parseViewerPrs(await run("gh", viewerQueryArgs(host)), host),
};
