import { describe, expect, it } from "vitest";
import {
  GhNotFoundError,
  NotGitHubError,
  parseGhRepo,
  parseViewerPrs,
  PR_REFETCH_MS,
  PrLookup,
  viewerQueryArgs,
  type GitHubRepo,
  type PrSource,
  type PullRequest,
} from "../../src/pr";

const node = (over: Record<string, unknown> = {}) => ({
  number: 7,
  title: "Add search",
  url: "https://github.com/o/web/pull/7",
  isDraft: false,
  createdAt: "2026-12-01T00:00:00Z",
  headRefName: "me/search",
  repository: { nameWithOwner: "o/web" },
  headRepository: { nameWithOwner: "o/r" },
  ...over,
});
const answer = (nodes: unknown[]) => JSON.stringify({ data: { viewer: { pullRequests: { nodes } } } });

describe("viewer query", () => {
  it("asks one host for the signed-in user's open PRs", () => {
    const args = viewerQueryArgs("ghe.example.com");
    expect(args.slice(0, 4)).toEqual(["api", "graphql", "--hostname", "ghe.example.com"]);
    expect(args.at(-1)).toMatch(/viewer\{pullRequests\(states:OPEN,first:100/);
  });

  it("reads PRs, drafts, and PRs whose head repository was deleted", () => {
    const prs = parseViewerPrs(answer([node(), node({ number: 8, isDraft: true, headRepository: null })]), "github.com");
    expect(prs).toEqual([
      {
        number: 7,
        title: "Add search",
        url: "https://github.com/o/web/pull/7",
        state: "open",
        branch: "me/search",
        createdAt: "2026-12-01T00:00:00Z",
        repo: "o/web",
        host: "github.com",
        headRepo: "o/r",
      },
      expect.objectContaining({ number: 8, state: "draft", headRepo: undefined }),
    ]);
  });

  it("rejects an answer it cannot read, so a failure is never taken for no PRs", () => {
    expect(() => parseViewerPrs(JSON.stringify({ errors: [{ message: "bad" }] }), "github.com")).toThrow();
    expect(() => parseViewerPrs(answer([node({ title: null })]), "github.com")).toThrow();
  });

  it("reads gh repo view", () => {
    expect(parseGhRepo(JSON.stringify({ name: "web", owner: { login: "o" }, url: "https://github.com/o/web" }))).toEqual({
      host: "github.com",
      owner: "o",
      name: "web",
    });
  });
});

const web: GitHubRepo = { host: "github.com", owner: "o", name: "web" };
const pr = (number: number, branch: string): PullRequest => ({
  number,
  title: `PR ${number}`,
  url: `https://github.com/o/web/pull/${number}`,
  state: "open",
  branch,
  createdAt: "2026-12-01T00:00:00Z",
  repo: "o/web",
  host: "github.com",
  headRepo: "o/web",
});

/** A gh that records its calls; paths under /web are clones of o/web, /plain has no GitHub remote. */
function fakeSource(prs: () => Promise<readonly PullRequest[]>) {
  const calls: string[] = [];
  const source: PrSource = {
    remotes: async (path) => (calls.push(`remotes ${path}`), path.startsWith("/web") ? "remote.origin.url o/web" : "remote.origin.url plain"),
    repo: async (path) => {
      calls.push(`repo ${path}`);
      if (path.startsWith("/web")) return web;
      throw new NotGitHubError("no git remotes found");
    },
    openPrs: async (host) => (calls.push(`prs ${host}`), prs()),
  };
  return { source, calls };
}

describe("PrLookup", () => {
  it("finds each worktree's repository once per remote setup, and asks each host once", async () => {
    const { source, calls } = fakeSource(async () => [pr(1, "a")]);
    const lookup = new PrLookup(source, () => 0);
    lookup.request([
      { path: "/web/a", branch: "a" },
      { path: "/web/b", branch: "b" },
      { path: "/plain", branch: "c" },
    ]);
    await lookup.idle();
    expect(calls.filter((c) => c.startsWith("repo") || c.startsWith("prs"))).toEqual(["repo /web/a", "repo /plain", "prs github.com"]);
    expect(lookup.repoOf("/web/b")).toEqual(web);
    expect(lookup.repoOf("/plain")).toBeUndefined();
    expect(lookup.prsOf("github.com")).toEqual([pr(1, "a")]);
    const targets = [{ path: "/web/a", branch: "a" }, { path: "/plain", branch: "c" }];
    expect(lookup.answered(targets)).toBe(true);
    expect(lookup.answered([...targets, { path: "/web/new", branch: "n" }])).toBe(false);
    expect(lookup.errors(targets)).toEqual([]);
  });

  it("asks again after five minutes, or at once for a branch it was not asked with", async () => {
    let now = 0;
    const { source, calls } = fakeSource(async () => []);
    const lookup = new PrLookup(source, () => now);
    const ask = async (branch: string) => {
      lookup.request([{ path: "/web/a", branch }]);
      await lookup.idle();
      return calls.filter((c) => c.startsWith("prs")).length;
    };
    expect(await ask("a")).toBe(1);
    now = PR_REFETCH_MS - 1;
    expect(await ask("a")).toBe(1);
    expect(await ask("b")).toBe(2);
    now += PR_REFETCH_MS;
    expect(await ask("b")).toBe(3);
    lookup.expire();
    expect(await ask("b")).toBe(4);
  });

  it("keeps the last PRs and reports the error when a query fails", async () => {
    let fail = false;
    let now = 0;
    const { source } = fakeSource(async () => {
      if (fail) throw new Error("HTTP 401: Bad credentials");
      return [pr(1, "a")];
    });
    const lookup = new PrLookup(source, () => now);
    lookup.request([{ path: "/web/a", branch: "a" }]);
    await lookup.idle();
    fail = true;
    now = PR_REFETCH_MS;
    lookup.request([{ path: "/web/a", branch: "a" }]);
    await lookup.idle();
    expect(lookup.prsOf("github.com")).toEqual([pr(1, "a")]);
    expect(lookup.errors([{ path: "/web/a", branch: "a" }])).toEqual(["github.com から PR を読めませんでした: HTTP 401: Bad credentials"]);
    // Not on screen any more: not explained either.
    expect(lookup.errors([])).toEqual([]);
  });

  it("explains a missing gh and a failed repository lookup, but not a folder without a GitHub remote", async () => {
    const failures: Record<string, Error> = {
      "/missing": new GhNotFoundError("gh"),
      "/offline": new Error("error connecting to api.github.com"),
      "/gitlab": new NotGitHubError("none of the git remotes configured for this repository point to a known GitHub host"),
    };
    const lookup = new PrLookup(
      { remotes: async (path) => path, repo: (path) => Promise.reject(failures[path]), openPrs: async () => [] },
      () => 0,
    );
    const at = (path: string) => [{ path, branch: "a" }];
    lookup.request(Object.keys(failures).flatMap(at));
    await lookup.idle();
    expect(lookup.errors(at("/missing"))).toEqual([expect.stringMatching(/gh コマンドが見つかりません/)]);
    expect(lookup.errors(at("/offline"))).toEqual([expect.stringMatching(/error connecting to api\.github\.com/)]);
    expect(lookup.errors(at("/gitlab"))).toEqual([]);
    expect(lookup.answered(Object.keys(failures).flatMap(at))).toBe(true);
  });

  it("asks again after ⟳ even when the round that was running had just asked", async () => {
    let release = () => {};
    let calls = 0;
    const lookup = new PrLookup(
      {
        remotes: async () => "o/web",
        repo: async () => web,
        openPrs: async () => {
          calls++;
          if (calls === 1) await new Promise<void>((r) => (release = r));
          return [];
        },
      },
      () => 0,
    );
    const target = [{ path: "/web/a", branch: "a" }];
    lookup.request(target);
    await new Promise((r) => setTimeout(r, 10));
    lookup.expire();
    release();
    await lookup.idle();
    lookup.request(target);
    await lookup.idle();
    expect(calls).toBe(2);
  });

  it("tells listeners only when what it found changed", async () => {
    let now = 0;
    let prs = [pr(1, "a")];
    const { source } = fakeSource(async () => prs);
    const lookup = new PrLookup(source, () => now);
    let changes = 0;
    lookup.onChange(() => changes++);
    const round = async () => {
      lookup.request([{ path: "/web/a", branch: "a" }]);
      await lookup.idle();
    };
    await round();
    expect(changes).toBe(1);
    now = PR_REFETCH_MS;
    await round();
    expect(changes).toBe(1);
    prs = [];
    now = 2 * PR_REFETCH_MS;
    await round();
    expect(changes).toBe(2);
  });
});
