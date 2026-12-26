import { describe, expect, it } from "vitest";
import { pullRequestList, type PrIndex } from "../../src/list";
import type { RepoNode } from "../../src/model";
import type { GitHubRepo, PullRequest } from "../../src/pr";

const repo = (nameWithOwner: string, host = "github.com"): GitHubRepo => {
  const [owner, name] = nameWithOwner.split("/") as [string, string];
  return { host, owner, name };
};
const pr = (number: number, branch: string, over: Partial<PullRequest> = {}): PullRequest => ({
  number,
  title: `PR ${number}`,
  url: `https://github.com/o/web/pull/${number}`,
  state: "open",
  branch,
  createdAt: `2026-12-0${number}T00:00:00Z`,
  repo: "o/web",
  host: "github.com",
  headRepo: "o/web",
  ...over,
});
const node = (id: string, worktrees: [string, string | undefined][]): RepoNode => ({
  repo: { id, name: id, path: `/repos/${id}` },
  worktrees: worktrees.map(([path, branch]) => ({ path, branch })),
});
const index = (repos: Record<string, GitHubRepo>, prs: Record<string, PullRequest[]>): PrIndex => ({
  repoOf: (path) => repos[path],
  prsOf: (host) => prs[host],
});
const summary = (groups: ReturnType<typeof pullRequestList>) => groups.map((g) => [g.repo, g.items.map((i) => [i.pr.number, i.path])]);

describe("pullRequestList", () => {
  it("shows an open PR only where a worktree has its branch, newest first, grouped by the PR's repository", () => {
    const groups = pullRequestList(
      [node("web", [["/w/a", "a"], ["/w/b", "b"], ["/w/main", "main"], ["/w/detached", undefined]])],
      index(
        { "/w/a": repo("o/web"), "/w/b": repo("o/web"), "/w/main": repo("o/web"), "/w/detached": repo("o/web") },
        { "github.com": [pr(1, "a"), pr(2, "b"), pr(3, "no-worktree")] },
      ),
    );
    expect(summary(groups)).toEqual([["o/web", [[2, "/w/b"], [1, "/w/a"]]]]);
    expect(groups[0]!.key).toBe("github.com/o/web");
  });

  it("shows a PR once when the same worktree comes from a wrapper and from the team repository's own Orca entry", () => {
    const groups = pullRequestList(
      [node("wrapper", [["/wrap/worktrees/x", "x"]]), node("team", [["/wrap/worktrees/x", "x"], ["/w/other-clone", "x"]])],
      index(
        { "/wrap/worktrees/x": repo("acme/app"), "/w/other-clone": repo("acme/app") },
        { "github.com": [pr(1, "x", { repo: "acme/app", headRepo: "acme/app", url: "https://github.com/acme/app/pull/1" })] },
      ),
    );
    expect(summary(groups)).toEqual([["acme/app", [[1, "/wrap/worktrees/x"]]]]);
  });

  it("matches a branch only in its own repository and host, and a fork's clone by the head repository", () => {
    const groups = pullRequestList(
      [node("r", [["/fork", "f"], ["/elsewhere", "a"], ["/ghe", "a"]])],
      index(
        { "/fork": repo("o/r"), "/elsewhere": repo("acme/app"), "/ghe": repo("o/web", "ghe.example.com") },
        { "github.com": [pr(1, "a"), pr(2, "f", { headRepo: "o/r" })], "ghe.example.com": [] },
      ),
    );
    expect(summary(groups)).toEqual([["o/web", [[2, "/fork"]]]]);
  });

  it("orders groups by their first worktree in Orca's order and ignores case in names", () => {
    const groups = pullRequestList(
      [node("api", [["/api", "x"]]), node("web", [["/web", "y"]])],
      index(
        { "/api": repo("ACME/APP"), "/web": repo("o/web") },
        { "github.com": [pr(1, "y"), pr(2, "x", { repo: "acme/app", url: "https://github.com/acme/app/pull/2" })] },
      ),
    );
    expect(summary(groups)).toEqual([["acme/app", [[2, "/api"]]], ["o/web", [[1, "/web"]]]]);
  });

  it("shows nothing before the repositories or PRs are known", () => {
    expect(pullRequestList([node("web", [["/w/a", "a"]])], index({}, {}))).toEqual([]);
    expect(pullRequestList([node("web", [["/w/a", "a"]])], index({ "/w/a": repo("o/web") }, {}))).toEqual([]);
  });
});
