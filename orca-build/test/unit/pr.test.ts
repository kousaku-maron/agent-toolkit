import { describe, expect, it } from "vitest";
import type { PullRequest, RepoNode, Session } from "../../src/model";
import { applyPrs, isDue, lookupBranch, parseGhPrList, PR_REFETCH_MS, PrLookup, prTargets, type PrTarget } from "../../src/pr";

const gh = (over: Record<string, unknown>) =>
  JSON.stringify([{ number: 18, title: "Add X", url: "https://github.com/o/r/pull/18", state: "OPEN", isDraft: false, ...over }]);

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

describe("parseGhPrList", () => {
  it("reads open, draft, merged and closed", () => {
    expect(parseGhPrList(gh({}))).toEqual({ number: 18, title: "Add X", url: "https://github.com/o/r/pull/18", state: "open" });
    expect(parseGhPrList(gh({ isDraft: true }))?.state).toBe("draft");
    expect(parseGhPrList(gh({ state: "MERGED" }))?.state).toBe("merged");
    expect(parseGhPrList(gh({ state: "CLOSED" }))?.state).toBe("closed");
  });

  it("is null when there is no PR or the output is unreadable", () => {
    expect(parseGhPrList("[]")).toBeNull();
    expect(parseGhPrList("")).toBeNull();
    expect(parseGhPrList(gh({ state: "WEIRD" }))).toBeNull();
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
  it("is due when never fetched or after five minutes", () => {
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
  const target: PrTarget = { path: "/w/a", branch: "a" };

  function setup(result: (t: PrTarget) => PullRequest | null = () => pr(1)) {
    const clock = { now: 1_000_000 };
    const calls: PrTarget[] = [];
    const lookup = new PrLookup(async (t) => (calls.push(t), result(t)), () => clock.now);
    return { clock, calls, lookup };
  }

  it("fetches right away, then not again within five minutes", async () => {
    const { clock, calls, lookup } = setup();
    lookup.request([target]);
    await lookup.idle();
    expect(lookup.pr("/w/a", "a")).toEqual(pr(1));
    clock.now += PR_REFETCH_MS - 1;
    lookup.request([target]);
    await lookup.idle();
    expect(calls).toHaveLength(1);
    clock.now += 1;
    lookup.request([target]);
    await lookup.idle();
    expect(calls).toHaveLength(2);
  });

  it("keeps a no-PR result and a failure for five minutes too", async () => {
    const { calls, lookup } = setup((t) => {
      if (t.branch === "boom") throw new Error("gh: not logged in");
      return null;
    });
    const targets = [target, { path: "/w/b", branch: "boom" }];
    lookup.request(targets);
    await lookup.idle();
    lookup.request(targets);
    await lookup.idle();
    expect(calls).toHaveLength(2);
    expect(lookup.pr("/w/a", "a")).toBeUndefined();
    expect(lookup.pr("/w/b", "boom")).toBeUndefined();
  });

  it("does not queue a target twice while it is being fetched", async () => {
    const { calls, lookup } = setup();
    lookup.request([target]);
    lookup.request([target]);
    await lookup.idle();
    expect(calls).toHaveLength(1);
  });

  it("runs at most two fetches at a time and fetches them all", async () => {
    let running = 0;
    let peak = 0;
    const lookup = new PrLookup(async (t) => {
      peak = Math.max(peak, ++running);
      await new Promise((r) => setTimeout(r, 5));
      running--;
      return pr(Number(t.branch));
    });
    lookup.request(["1", "2", "3", "4", "5"].map((branch) => ({ path: `/w/${branch}`, branch })));
    await lookup.idle();
    expect(peak).toBe(2);
    expect(lookup.pr("/w/5", "5")?.number).toBe(5);
  });

  it("notifies only when what a row shows changed", async () => {
    let next: PullRequest | null = null;
    const clock = { now: 0 };
    const lookup = new PrLookup(async () => next, () => clock.now);
    let changes = 0;
    lookup.onChange(() => changes++);
    const again = async () => {
      lookup.request([target]);
      await lookup.idle();
      clock.now += PR_REFETCH_MS;
    };
    await again();
    expect(changes).toBe(0);
    next = pr(1);
    await again();
    await again();
    expect(changes).toBe(1);
    next = pr(1, "merged");
    await again();
    expect(changes).toBe(2);
  });

  it("never looks up a session that has Orca's linkedPR", async () => {
    const { calls, lookup } = setup();
    const nodes = tree(session({ path: "/w/linked", branch: "x", pr: pr(7) }), session({ path: "/w/a", branch: "a" }));
    lookup.request(prTargets(nodes));
    await lookup.idle();
    expect(calls).toEqual([target]);
    expect(applyPrs(nodes, (p, b) => lookup.pr(p, b))[0]?.sessions.map((s) => s.pr?.number)).toEqual([7, 1]);
  });
});
