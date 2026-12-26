// Pure: joins the worktrees on this machine with the user's open PRs into the list the sidebar shows.
import type { RepoNode } from "./model";
import { repoKey, type GitHubRepo, type PullRequest, type RepoKey } from "./pr";

/** A PR and the worktree that has its branch checked out. */
export interface PrItem {
  readonly pr: PullRequest;
  readonly path: string;
}

/** The PRs of one GitHub repository. */
export interface PrGroup {
  readonly key: RepoKey;
  /** `owner/name`. */
  readonly repo: string;
  readonly host: string;
  /** Newest first. */
  readonly items: readonly PrItem[];
}

export interface PrIndex {
  repoOf(path: string): GitHubRepo | undefined;
  prsOf(host: string): readonly PullRequest[] | undefined;
}

/** Whether `pr` is the PR of `branch` in a worktree of `repo`: a fork's clone matches by the head repository. */
function matches(pr: PullRequest, repo: GitHubRepo, branch: string): boolean {
  if (pr.branch !== branch || pr.host !== repo.host) return false;
  const key = repoKey(repo.host, `${repo.owner}/${repo.name}`);
  return repoKey(pr.host, pr.repo) === key || (pr.headRepo !== undefined && repoKey(pr.host, pr.headRepo) === key);
}

/**
 * One item per open PR whose branch a worktree has checked out, grouped by
 * the PR's repository. PRs without such a worktree are left out. A PR shows
 * once even when several worktrees have its branch (the same folder reached
 * from two Orca repos, or two clones): the first in Orca's order wins. Groups
 * come in the order of their first worktree in Orca's order.
 */
export function pullRequestList(nodes: readonly RepoNode[], index: PrIndex): PrGroup[] {
  const groups = new Map<RepoKey, { repo: string; host: string; items: PrItem[] }>();
  const shown = new Set<string>();
  for (const { worktrees } of nodes) {
    for (const { path, branch } of worktrees) {
      const repo = index.repoOf(path);
      if (!branch || !repo) continue;
      const pr = index.prsOf(repo.host)?.find((p) => matches(p, repo, branch));
      if (!pr || shown.has(pr.url)) continue;
      shown.add(pr.url);
      const key = repoKey(pr.host, pr.repo);
      const group = groups.get(key) ?? { repo: pr.repo, host: pr.host, items: [] };
      group.items.push({ pr, path });
      groups.set(key, group);
    }
  }
  return [...groups].map(([key, g]) => ({
    key,
    ...g,
    items: g.items.sort((a, b) => b.pr.createdAt.localeCompare(a.pr.createdAt)),
  }));
}
