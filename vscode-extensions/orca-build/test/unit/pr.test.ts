import { describe, expect, it } from "vitest";
import type { PullRequest, RepoNode, Session } from "../../src/model";
import {
  applyPrs,
  isDue,
  lookupBranch,
  parseGhRepo,
  parsePrQuery,
  PR_BRANCHES_PER_QUERY,
  PR_REFETCH_MS,
  PrLookup,
  prQueryArgs,
  prTargets,
  type PrTarget,
} from "../../src/pr";

const pr = (number: number, state: PullRequest["state"] = "open"): PullRequest => ({
  number,
  title: `PR ${number}`,
  url: `https://github.com/o/r/pull/${number}`,
  state,
});

const session = (over: Partial<Session>): Session => ({
  worktreeId: "wt",
  repoId: "r",
  name: "Task",
  titleSource: "worktree",
  worktreeName: "Task",
  path: "/w/task",
  branch: "me/task",
  status: "done",
  lastActivityAt: 0,
  lastPrompt: undefined,
  lastMessage: undefined,
  ...over,
});

const tree = (...sessions: Session[]): RepoNode[] => [{ repo: { id: "r", name: "r", path: "/r" }, sessions }];

describe("parseGhRepo", () => {
  it("reads the host from the URL", () => {
    const stdout = JSON.stringify({ name: "r", owner: { id: "x", login: "o" }, url: "https://ghe.example.com/o/r" });
    expect(parseGhRepo(stdout)).toEqual({ host: "ghe.example.com", owner: "o", name: "r" });
  });

  it("throws when the output is unreadable", () => {
    expect(() => parseGhRepo("{}")).toThrow();
  });
});

describe("prQueryArgs", () => {
  it("passes branch names as variables, never in the query text", () => {
    const args = prQueryArgs({ host: "github.com", owner: "o", name: "r" }, ["feature/x", '"){evil}']);
    const query = args.find((a) => a.startsWith("query="));
    expect(query).not.toContain("feature/x");
    expect(query).not.toContain("evil");
    expect(args.slice(args.indexOf("b0=feature/x") - 1)).toEqual(["-f", "b0=feature/x", "-f", 'b1="){evil}']);
  });
});

describe("parsePrQuery", () => {
  const node = (over: Record<string, unknown> = {}) => ({
    number: 18,
    title: "Add X",
    url: "https://github.com/o/r/pull/18",
    state: "OPEN",
    isDraft: false,
    ...over,
  });
  const answer = (...nodes: (Record<string, unknown> | undefined)[]) =>
    JSON.stringify({ data: { repository: Object.fromEntries(nodes.map((n, i) => [`b${i}`, { nodes: n ? [n] : [] }])) } });

  it("reads open, draft, merged and closed, and leaves out a branch without a PR", () => {
    const stdout = answer(node(), node({ isDraft: true }), node({ state: "MERGED" }), node({ state: "CLOSED", isDraft: true }), undefined);
    const found = parsePrQuery(stdout, ["open", "draft", "merged", "closed", "none"]);
    expect(found.get("open")).toEqual({ number: 18, title: "Add X", url: "https://github.com/o/r/pull/18", state: "open" });
    expect([...found].map(([branch, p]) => [branch, p.state])).toEqual([
      ["open", "open"],
      ["draft", "draft"],
      ["merged", "merged"],
      ["closed", "closed"],
    ]);
  });

  it("throws instead of reporting no PR when the answer is unreadable", () => {
    expect(() => parsePrQuery("", ["a"])).toThrow();
    expect(() => parsePrQuery('{"data":{"repository":null}}', ["a"])).toThrow();
    expect(() => parsePrQuery(answer(undefined), ["a", "b"])).toThrow();
    expect(() => parsePrQuery(answer(node({ state: "WEIRD" })), ["a"])).toThrow();
  });
});

describe("lookupBranch", () => {
  it("skips sessions that have a PR or whose branch cannot have one", () => {
    expect(lookupBranch(session({ branch: "main" }))).toBeUndefined();
    expect(lookupBranch(session({ branch: "master" }))).toBeUndefined();
    expect(lookupBranch(session({ branch: "" }))).toBeUndefined();
    expect(lookupBranch(session({ branch: "detached HEAD (abc1234)" }))).toBeUndefined();
    expect(lookupBranch(session({ branch: "--help" }))).toBeUndefined();
    expect(lookupBranch(session({ pr: pr(1) }))).toBeUndefined();
  });

  it("looks up a wrapper worktree on a real branch", () => {
    expect(lookupBranch(session({ worktreeId: "pstack:/w/x", status: "none", branch: "feature/x" }))).toBe("feature/x");
  });
});

describe("isDue", () => {
  it("is due when never asked or after five minutes", () => {
    expect(isDue(undefined, 0)).toBe(true);
    expect(isDue(1000, 1000 + PR_REFETCH_MS - 1)).toBe(false);
    expect(isDue(1000, 1000 + PR_REFETCH_MS)).toBe(true);
  });
});

describe("applyPrs", () => {
  it("keeps Orca's linkedPR and fills the rest from the lookup", () => {
    const nodes = tree(session({ path: "/a", pr: pr(1) }), session({ path: "/b", branch: "b" }), session({ path: "/c", branch: "main" }));
    const out = applyPrs(nodes, (path) => (path === "/b" ? pr(2) : pr(99)));
    expect(out[0]?.sessions.map((s) => s.pr?.number)).toEqual([1, 2, undefined]);
  });
});

describe("PrLookup", () => {
  const at = (path: string, branch = path): PrTarget => ({ path, branch });

  /** A fake GitHub where a path's first letter is its repository: `a1` and `a2` are in repository `a`. */
  function setup(prs: Record<string, PullRequest> = {}) {
    const github = {
      now: 1_000_000,
      prs,
      down: false,
      remotes: (path: string) => path.slice(0, 1),
      queries: [] as string[][],
      identified: [] as string[],
    };
    const lookup = new PrLookup(
      {
        remotes: async (path) => github.remotes(path),
        repo: async (path) => {
          github.identified.push(path);
          if (github.down) throw new Error("offline");
          return { host: "github.com", owner: "o", name: path.slice(0, 1) };
        },
        prs: async (_repo, branches) => {
          github.queries.push([...branches]);
          if (github.down) throw new Error("rate limited");
          return new Map(branches.flatMap((b) => (github.prs[b] ? [[b, github.prs[b]]] : [])));
        },
      },
      () => github.now,
    );
    const request = async (...targets: PrTarget[]) => {
      const before = github.queries.length;
      lookup.request(targets);
      await lookup.idle();
      return github.queries.slice(before);
    };
    return { github, lookup, request };
  }

  it("asks once per GitHub repository, however many sessions it has", async () => {
    const { github, lookup, request } = setup({ a2: pr(2), b1: pr(3) });
    expect(await request(at("a1"), at("a2"), at("a3"), at("b1"))).toEqual([["a1", "a2", "a3"], ["b1"]]);
    expect(github.identified).toEqual(["a1", "b1"]);
    expect([lookup.pr("a1", "a1"), lookup.pr("a2", "a2"), lookup.pr("b1", "b1")]).toEqual([undefined, pr(2), pr(3)]);
  });

  it("puts different checkouts of one GitHub repository in one query", async () => {
    const { github, request } = setup();
    github.remotes = (path) => `checkout of ${path}`;
    expect(await request(at("a1"), at("a2"))).toEqual([["a1", "a2"]]);
  });

  it("asks for a branch two worktrees share only once, and answers both", async () => {
    const { lookup, request } = setup({ x: pr(1) });
    expect(await request(at("a1", "x"), at("a2", "x"))).toEqual([["x"]]);
    expect([lookup.pr("a1", "x"), lookup.pr("a2", "x")]).toEqual([pr(1), pr(1)]);
  });

  it("asks right away, then not again within five minutes", async () => {
    const { github, request } = setup();
    expect(await request(at("a1"))).toHaveLength(1);
    github.now += PR_REFETCH_MS - 1;
    expect(await request(at("a1"))).toHaveLength(0);
    github.now += 1;
    expect(await request(at("a1"))).toHaveLength(1);
    expect(github.identified).toEqual(["a1"]);
  });

  it("asks for new sessions right away in one query, and keeps the repository on one clock", async () => {
    const { github, request } = setup();
    const all = [at("a1"), at("a2"), at("a3")];
    await request(at("a1"));
    github.now += PR_REFETCH_MS / 2;
    expect(await request(...all)).toHaveLength(1);
    github.now += PR_REFETCH_MS / 2;
    expect(await request(...all)).toHaveLength(0);
    github.now += PR_REFETCH_MS / 2;
    expect(await request(...all)).toEqual([["a1", "a2", "a3"]]);
  });

  it("does not ask other repositories when one gets a new session", async () => {
    const { github, request } = setup();
    await request(at("a1"), at("b1"));
    github.now += 1;
    expect(await request(at("a1"), at("a2"), at("b1"))).toEqual([["a1", "a2"]]);
  });

  it("merges requests made during a round into the next one", async () => {
    const { github, lookup } = setup();
    lookup.request([at("a1")]);
    lookup.request([at("a1"), at("a2")]);
    lookup.request([at("a1"), at("a2"), at("a3")]);
    await lookup.idle();
    expect(github.queries).toEqual([["a1"], ["a1", "a2", "a3"]]);
  });

  it("splits a repository with too many branches", async () => {
    const { request } = setup();
    const targets = Array.from({ length: PR_BRANCHES_PER_QUERY + 1 }, (_, i) => at(`a${i}`));
    const queries = await request(...targets);
    expect(queries.map((q) => q.length)).toEqual([PR_BRANCHES_PER_QUERY, 1]);
    expect(queries.flat()).toEqual(targets.map((t) => t.branch));
  });

  it("keeps the PR through a failure, waits five minutes, and drops it once gh says there is none", async () => {
    const { github, lookup, request } = setup({ a1: pr(1) });
    await request(at("a1"));
    github.down = true;
    github.now += PR_REFETCH_MS;
    expect(await request(at("a1"))).toHaveLength(1);
    expect(lookup.pr("a1", "a1")).toEqual(pr(1));
    github.now += PR_REFETCH_MS - 1;
    expect(await request(at("a1"))).toHaveLength(0);

    github.down = false;
    github.prs = {};
    github.now += 1;
    await request(at("a1"));
    expect(lookup.pr("a1", "a1")).toBeUndefined();
  });

  it("waits five minutes after it could not tell the repository, asking once for all its sessions", async () => {
    const { github, lookup, request } = setup({ a1: pr(1) });
    const targets = [at("a1"), at("a2"), at("a3")];
    github.down = true;
    await request(...targets);
    github.now += PR_REFETCH_MS - 1;
    await request(...targets);
    expect(github.identified).toEqual(["a1"]);
    expect(github.queries).toEqual([]);

    github.down = false;
    github.now += 1;
    expect(await request(...targets)).toEqual([["a1", "a2", "a3"]]);
    expect(lookup.pr("a1", "a1")).toEqual(pr(1));
  });

  it("follows a worktree whose remotes changed", async () => {
    const { github, request } = setup();
    await request(at("a1"));
    github.remotes = () => "moved";
    github.now += PR_REFETCH_MS;
    await request(at("a1"));
    expect(github.identified).toEqual(["a1", "a1"]);
  });

  it("runs at most two queries at a time", async () => {
    let running = 0;
    let peak = 0;
    const asked: string[] = [];
    const lookup = new PrLookup({
      remotes: async (path) => path,
      repo: async (path) => ({ host: "github.com", owner: "o", name: path }),
      prs: async (repo) => {
        peak = Math.max(peak, ++running);
        await new Promise((r) => setTimeout(r, 5));
        running--;
        asked.push(repo.name);
        return new Map();
      },
    });
    lookup.request(["a", "b", "c", "d", "e"].map((p) => at(p)));
    await lookup.idle();
    expect(peak).toBe(2);
    expect(asked.sort()).toEqual(["a", "b", "c", "d", "e"]);
  });

  it("notifies only when what a row shows changed", async () => {
    const { github, lookup, request } = setup();
    let changes = 0;
    lookup.onChange(() => changes++);
    const again = async (prs: Record<string, PullRequest>) => {
      github.prs = prs;
      github.now += PR_REFETCH_MS;
      await request(at("a1"), at("a2"));
      return changes;
    };
    expect(await again({})).toBe(0);
    expect(await again({ a1: pr(1), a2: pr(2) })).toBe(1);
    expect(await again({ a1: pr(1), a2: pr(2) })).toBe(1);
    expect(await again({ a1: pr(1, "merged"), a2: pr(2) })).toBe(2);
  });

  describe("for the sessions on screen", () => {
    const node = (path: string, ...sessions: Session[]): RepoNode => ({ repo: { id: path, name: path, path }, sessions });
    const row = (path: string, over: Partial<Session> = {}) => session({ path, branch: path, ...over });
    const nodes = [node("/repo", row("a1")), node("/wrapper", row("a2"))];
    const shown = (...collapsed: string[]) => prTargets(nodes, true, new Set(collapsed));
    const hidden = () => prTargets(nodes, false, new Set());

    it("never asks for a session that has Orca's linkedPR", async () => {
      const { lookup, request } = setup({ a1: pr(1), a2: pr(2) });
      const linked = [node("/repo", row("a1", { pr: pr(7) }), row("a2"))];
      expect(await request(...prTargets(linked, true, new Set()))).toEqual([["a2"]]);
      expect(applyPrs(linked, (p, b) => lookup.pr(p, b))[0]?.sessions.map((s) => s.pr?.number)).toEqual([7, 2]);
    });

    it("leaves out a collapsed repo and asks right away when it is expanded", async () => {
      const { github, request } = setup();
      expect(await request(...shown("/wrapper"))).toEqual([["a1"]]);
      github.now += 1;
      expect(await request(...shown())).toEqual([["a1", "a2"]]);
    });

    it("uses the earlier result when expanded within five minutes, and asks when it is older", async () => {
      const { github, lookup, request } = setup({ a2: pr(2) });
      await request(...shown());
      github.now += PR_REFETCH_MS - 1;
      expect(await request(...shown("/wrapper"))).toEqual([]);
      expect(await request(...shown())).toEqual([]);
      expect(lookup.pr("a2", "a2")).toEqual(pr(2));

      github.now += 1;
      expect(await request(...shown("/wrapper"))).toEqual([["a1"]]);
      expect(lookup.pr("a2", "a2")).toEqual(pr(2));
      expect(await request(...shown())).toEqual([["a1", "a2"]]);
    });

    it("asks nothing while the sidebar is hidden, and follows the same rule when it is shown", async () => {
      const { github, lookup, request } = setup({ a1: pr(1) });
      expect(await request(...hidden())).toEqual([]);
      expect(await request(...shown())).toEqual([["a1", "a2"]]);
      github.now += PR_REFETCH_MS - 1;
      expect(await request(...hidden())).toEqual([]);
      expect(await request(...shown())).toEqual([]);
      github.now += PR_REFETCH_MS;
      expect(await request(...hidden())).toEqual([]);
      expect(lookup.pr("a1", "a1")).toEqual(pr(1));
      expect(await request(...shown())).toEqual([["a1", "a2"]]);
    });
  });
});
