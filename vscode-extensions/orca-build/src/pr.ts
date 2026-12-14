// Finds session PRs with gh when Orca has no linkedPR, one query per GitHub repository, cached in memory only. No `vscode` import.
import { execFile } from "node:child_process";
import type { PrState, PullRequest, RepoNode, Session } from "./model";

/** A lookup this old is due again, whether it found a PR, none, or failed. */
export const PR_REFETCH_MS = 5 * 60_000;

/** At most this many gh processes at a time. */
export const PR_CONCURRENCY = 2;

/** Branches in one query; more are split. GitHub charges 1 point for up to 100 of these. */
export const PR_BRANCHES_PER_QUERY = 50;

/** A worktree and the branch to search PRs for. */
export interface PrTarget {
  readonly path: string;
  readonly branch: string;
}

const GH_STATES: Readonly<Record<string, PrState>> = { OPEN: "open", MERGED: "merged", CLOSED: "closed" };

type Json = Record<string, unknown>;

function parsePr({ number, title, url, state, isDraft }: Json): PullRequest {
  const base = typeof state === "string" ? GH_STATES[state] : undefined;
  if (typeof number !== "number" || typeof title !== "string" || typeof url !== "string" || !base) {
    throw new Error("gh returned an unreadable PR");
  }
  return { number, title, url, state: base === "open" && isDraft === true ? "draft" : base };
}

export interface GitHubRepo {
  readonly host: string;
  readonly owner: string;
  readonly name: string;
}

export function parseGhRepo(stdout: string): GitHubRepo {
  const { owner, name, url } = JSON.parse(stdout) as { owner?: Json; name?: unknown; url?: unknown };
  if (typeof owner?.login !== "string" || typeof name !== "string" || typeof url !== "string") {
    throw new Error("gh returned an unreadable repository");
  }
  return { host: new URL(url).host, owner: owner.login, name };
}

/** The gh arguments that ask for the newest PR of each branch, in any state, like `gh pr list --head <branch> --state all --limit 1`. */
export function prQueryArgs(repo: GitHubRepo, branches: readonly string[]): string[] {
  const variables = branches.map((_, i) => `,$b${i}:String!`).join("");
  const fields = branches.map(
    (_, i) =>
      `b${i}:pullRequests(headRefName:$b${i},first:1,orderBy:{field:CREATED_AT,direction:DESC}){nodes{number title url state isDraft}}`,
  );
  const query = `query($owner:String!,$name:String!${variables}){repository(owner:$owner,name:$name){${fields.join(" ")}}}`;
  const values = [`query=${query}`, `owner=${repo.owner}`, `name=${repo.name}`, ...branches.map((b, i) => `b${i}=${b}`)];
  return ["api", "graphql", "--hostname", repo.host, ...values.flatMap((v) => ["-f", v])];
}

export function parsePrQuery(stdout: string, branches: readonly string[]): Map<string, PullRequest> {
  const { data } = JSON.parse(stdout) as { data: { repository: Record<string, { nodes: Json[] }> } };
  const found = new Map<string, PullRequest>();
  branches.forEach((branch, i) => {
    const answer = data.repository[`b${i}`];
    if (!answer) throw new Error(`gh returned no answer for ${branch}`);
    const [node] = answer.nodes;
    if (node) found.set(branch, parsePr(node));
  });
  return found;
}

/** What git does not allow in a branch name, so labels like the wrapper's `detached HEAD (abc1234)` are never looked up. */
const NOT_A_BRANCH = /[\s~^:?*[\\]|\.\.|^-/;

/** The branch to look a session's PR up by, or undefined when it has one already or its branch can have none. */
export function lookupBranch(s: Pick<Session, "pr" | "branch">): string | undefined {
  if (s.pr || !s.branch || s.branch === "main" || s.branch === "master" || NOT_A_BRANCH.test(s.branch)) return undefined;
  return s.branch;
}

export function prTargets(nodes: readonly RepoNode[], visible: boolean, collapsed: ReadonlySet<string>): PrTarget[] {
  if (!visible) return [];
  return nodes
    .filter((n) => !collapsed.has(n.repo.path))
    .flatMap((n) =>
      n.sessions.flatMap((s) => {
        const branch = lookupBranch(s);
        return branch ? [{ path: s.path, branch }] : [];
      }),
    );
}

export function isDue(askedAt: number | undefined, now: number): boolean {
  return askedAt === undefined || now - askedAt >= PR_REFETCH_MS;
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

/** Where PRs come from. Each call rejects when it fails, so a failure is never taken for "no PR". */
export interface PrSource {
  /** The git config that decides a worktree's GitHub repository; equal text means the same repository. Local only. */
  remotes(path: string): Promise<string>;
  repo(path: string): Promise<GitHubRepo>;
  /** The newest PR of each branch; branches without one are left out. */
  prs(repo: GitHubRepo, branches: readonly string[]): Promise<ReadonlyMap<string, PullRequest>>;
}

interface Entry {
  readonly askedAt: number;
  readonly repo?: GitHubRepo;
  readonly pr?: PullRequest;
}

const keyOf = (t: PrTarget) => `${t.path}\0${t.branch}`;

function groupBy<T>(items: readonly T[], key: (item: T) => string): T[][] {
  const groups = new Map<string, T[]>();
  for (const item of items) {
    const group = groups.get(key(item));
    if (group) group.push(item);
    else groups.set(key(item), [item]);
  }
  return [...groups.values()];
}

async function eachLimited<T>(items: readonly T[], run: (item: T) => Promise<void>): Promise<void> {
  const queue = [...items];
  const worker = async () => {
    for (let item = queue.shift(); item !== undefined; item = queue.shift()) await run(item);
  };
  await Promise.all(Array.from({ length: PR_CONCURRENCY }, worker));
}

/**
 * Background gh lookups, one round at a time. When any target of a GitHub
 * repository is due, the round asks for all of that repository's targets in
 * one query, so they stay due together and the number of queries follows the
 * number of repositories, not sessions.
 */
export class PrLookup {
  private readonly entries = new Map<string, Entry>();
  private readonly repoByRemotes = new Map<string, GitHubRepo>();
  private waiting: readonly PrTarget[] | undefined;
  private running: Promise<void> | undefined;
  private readonly listeners = new Set<() => void>();

  constructor(
    private readonly source: PrSource = ghSource,
    private readonly now: () => number = Date.now,
  ) {}

  /** The PR found for a worktree's branch, if any. */
  pr(path: string, branch: string): PullRequest | undefined {
    return this.entries.get(keyOf({ path, branch }))?.pr;
  }

  /** Called when a lookup's result changed. */
  onChange(listener: () => void): { dispose(): void } {
    this.listeners.add(listener);
    return { dispose: () => this.listeners.delete(listener) };
  }

  request(targets: readonly PrTarget[]): void {
    this.waiting = targets;
    this.running ??= this.drain();
  }

  async idle(): Promise<void> {
    await this.running;
  }

  private async drain(): Promise<void> {
    while (this.waiting) {
      const targets = this.waiting;
      this.waiting = undefined;
      await this.round(targets);
    }
    this.running = undefined;
  }

  private async round(targets: readonly PrTarget[]): Promise<void> {
    const askedAt = this.now();
    const due = new Set(targets.filter((t) => isDue(this.entries.get(keyOf(t))?.askedAt, askedAt)));
    const located = await this.locate([...new Set([...due].map((t) => t.path))]);

    const asks: { target: PrTarget; repo: GitHubRepo }[] = [];
    for (const target of targets) {
      const entry = this.entries.get(keyOf(target));
      const repo = due.has(target) ? located.get(target.path) : entry?.repo;
      if (repo) asks.push({ target, repo });
      else if (due.has(target)) this.entries.set(keyOf(target), { ...entry, askedAt });
    }
    const groups = groupBy(asks, ({ repo }) => `${repo.host}/${repo.owner}/${repo.name}`);
    const queries = groups
      .filter((group) => group.some(({ target }) => due.has(target)))
      .flatMap((group) => {
        const byBranch = groupBy(group, ({ target }) => target.branch);
        const count = Math.ceil(byBranch.length / PR_BRANCHES_PER_QUERY);
        return Array.from({ length: count }, (_, i) => byBranch.slice(i * PR_BRANCHES_PER_QUERY, (i + 1) * PR_BRANCHES_PER_QUERY).flat());
      });
    await eachLimited(queries, (query) => this.ask(query[0]!.repo, query.map(({ target }) => target), askedAt));
  }

  private async locate(paths: readonly string[]): Promise<Map<string, GitHubRepo>> {
    const read = await Promise.all(
      paths.map((path) => this.source.remotes(path).then((remotes) => [{ path, remotes }], () => [])),
    );
    const located = new Map<string, GitHubRepo>();
    await eachLimited(groupBy(read.flat(), ({ remotes }) => remotes), async (group) => {
      const { path, remotes } = group[0]!;
      const repo = this.repoByRemotes.get(remotes) ?? (await this.source.repo(path).catch(() => undefined));
      if (!repo) return;
      this.repoByRemotes.set(remotes, repo);
      for (const g of group) located.set(g.path, repo);
    });
    return located;
  }

  private async ask(repo: GitHubRepo, targets: readonly PrTarget[], askedAt: number): Promise<void> {
    const found = await this.source.prs(repo, [...new Set(targets.map((t) => t.branch))]).catch(() => undefined);
    let changed = false;
    for (const t of targets) {
      const before = this.pr(t.path, t.branch);
      const pr = found ? found.get(t.branch) : before;
      this.entries.set(keyOf(t), { askedAt, repo, pr });
      changed ||= JSON.stringify(before) !== JSON.stringify(pr);
    }
    if (changed) for (const l of this.listeners) l();
  }
}

function run(command: string, args: readonly string[], cwd?: string): Promise<string> {
  return new Promise((resolve, reject) => {
    execFile(command, args, { cwd, timeout: 15_000 }, (error, stdout) => (error ? reject(error) : resolve(stdout)));
  });
}

export const ghSource: PrSource = {
  remotes: (path) => run("git", ["config", "--get-regexp", "^(remote|url)\\."], path),
  repo: async (path) => parseGhRepo(await run("gh", ["repo", "view", "--json", "owner,name,url"], path)),
  prs: async (repo, branches) => parsePrQuery(await run("gh", prQueryArgs(repo, branches)), branches),
};
