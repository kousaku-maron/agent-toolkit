import { describe, expect, it } from "vitest";
import { ViewedCache, type Route, type Writer } from "../../src/viewed/cache";
import type { FileViewedState, GitHub, PullRequest } from "../../src/viewed/github";

const PR: PullRequest = { id: "PR_1", host: "github.com", owner: "o", repo: "r", number: 1 };
const FOLDER = "file:///ws";
const ROOT = "/ws";

function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (error: unknown) => void;
  const promise = new Promise<T>((res, rej) => ((resolve = res), (reject = rej)));
  return { promise, resolve, reject };
}

/** A GitHub whose PR and files the test changes; `hold` makes the next files() wait for the test. */
function fakeGitHub(files: Record<string, FileViewedState>) {
  const side = {
    head: "feature",
    pr: PR as PullRequest | undefined,
    files: new Map(Object.entries(files)),
    fail: undefined as Error | undefined,
    held: [] as ReturnType<typeof deferred<void>>[],
    hold: false,
    lookups: 0,
  };
  const github: GitHub = {
    head: async () => side.head,
    pullRequest: async () => {
      side.lookups++;
      if (side.fail) throw side.fail;
      return side.pr;
    },
    files: async () => {
      if (side.hold) {
        const gate = deferred<void>();
        side.held.push(gate);
        await gate.promise;
      }
      if (side.fail) throw side.fail;
      return new Map(side.files);
    },
    setViewed: async () => {},
  };
  return { side, github };
}

/** A writer that waits until the test settles each call. */
function heldWriter() {
  const calls: { paths: readonly string[]; viewed: boolean; done: ReturnType<typeof deferred<Route>> }[] = [];
  const write: Writer = (_root, _pr, paths, viewed) => {
    const done = deferred<Route>();
    calls.push({ paths, viewed, done });
    return done.promise;
  };
  /** The i-th call, once set() has checked the branch and called the writer. */
  const call = async (i: number) => {
    while (!calls[i]) await new Promise((r) => setTimeout(r, 0));
    return calls[i];
  };
  return { calls, write, call };
}

const states = (cache: ViewedCache, ...paths: string[]) => paths.map((p) => cache.fileState(FOLDER, p));

describe("ViewedCache", () => {
  it("reads the PR's files, counting DISMISSED as unviewed", async () => {
    const { github } = fakeGitHub({ "a.ts": "VIEWED", "b.ts": "UNVIEWED", "c.ts": "DISMISSED" });
    const cache = new ViewedCache(github, heldWriter().write);
    expect(cache.state(FOLDER)).toEqual({ kind: "loading" });
    await cache.refresh(FOLDER, ROOT);
    expect(states(cache, "a.ts", "b.ts", "c.ts", "other.ts")).toEqual(["viewed", "unviewed", "unviewed", undefined]);
  });

  it("shows a change before the writer answers, and keeps it when the write succeeds", async () => {
    const { github } = fakeGitHub({ "a.ts": "UNVIEWED" });
    const writer = heldWriter();
    const cache = new ViewedCache(github, writer.write);
    await cache.refresh(FOLDER, ROOT);
    let seen: (string | undefined)[] = [];
    cache.onChange(() => (seen = states(cache, "a.ts")));
    const done = cache.set(FOLDER, ROOT, ["a.ts"], true);
    expect(seen).toEqual(["viewed"]);
    (await writer.call(0)).done.resolve("gh");
    expect(await done).toBe("gh");
    expect(states(cache, "a.ts")).toEqual(["viewed"]);
  });

  it("puts the previous state back and rethrows when the write fails", async () => {
    const { github } = fakeGitHub({ "a.ts": "UNVIEWED", "b.ts": "VIEWED" });
    const writer = heldWriter();
    const cache = new ViewedCache(github, writer.write);
    await cache.refresh(FOLDER, ROOT);
    const done = cache.set(FOLDER, ROOT, ["a.ts", "b.ts"], true);
    (await writer.call(0)).done.reject(new Error("offline"));
    await expect(done).rejects.toThrow("offline");
    expect(states(cache, "a.ts", "b.ts")).toEqual(["unviewed", "viewed"]);
  });

  it("does not undo a later write to the same path when an earlier one fails", async () => {
    const { github } = fakeGitHub({ "a.ts": "UNVIEWED" });
    const writer = heldWriter();
    const cache = new ViewedCache(github, writer.write);
    await cache.refresh(FOLDER, ROOT);
    const first = cache.set(FOLDER, ROOT, ["a.ts"], true);
    const second = cache.set(FOLDER, ROOT, ["a.ts"], false);
    const third = cache.set(FOLDER, ROOT, ["a.ts"], true);
    (await writer.call(0)).done.reject(new Error("offline"));
    await expect(first).rejects.toThrow();
    expect(states(cache, "a.ts")).toEqual(["viewed"]);
    (await writer.call(1)).done.resolve("gh");
    (await writer.call(2)).done.resolve("gh");
    await Promise.all([second, third]);
    expect(states(cache, "a.ts")).toEqual(["viewed"]);
  });

  it("keeps a path with a write in flight, or written after the read began, and takes the read's other paths", async () => {
    const { side, github } = fakeGitHub({ "a.ts": "UNVIEWED", "b.ts": "UNVIEWED", "c.ts": "UNVIEWED" });
    const writer = heldWriter();
    const cache = new ViewedCache(github, writer.write);
    await cache.refresh(FOLDER, ROOT);

    // A read starts; then a.ts is written and finishes, and b.ts is written and stays in flight.
    side.hold = true;
    const read = cache.refresh(FOLDER, ROOT);
    await Promise.resolve();
    const a = cache.set(FOLDER, ROOT, ["a.ts"], true);
    (await writer.call(0)).done.resolve("gh");
    await a;
    void cache.set(FOLDER, ROOT, ["b.ts"], true);
    // GitHub still says UNVIEWED for a.ts and b.ts (the read's answer predates them); c.ts changed elsewhere.
    side.files.set("c.ts", "VIEWED");
    side.hold = false;
    side.held[0]!.resolve();
    await read;
    expect(states(cache, "a.ts", "b.ts", "c.ts")).toEqual(["viewed", "viewed", "viewed"]);

    // A read that starts after a.ts finished takes GitHub's answer for it again.
    side.files.set("a.ts", "UNVIEWED");
    await cache.refresh(FOLDER, ROOT);
    expect(states(cache, "a.ts", "b.ts")).toEqual(["unviewed", "viewed"]);
  });

  it("follows changes made on GitHub", async () => {
    const { side, github } = fakeGitHub({ "a.ts": "VIEWED", "b.ts": "UNVIEWED" });
    const cache = new ViewedCache(github, heldWriter().write);
    await cache.refresh(FOLDER, ROOT);
    side.files.set("a.ts", "DISMISSED");
    side.files.set("b.ts", "VIEWED");
    side.files.set("new.ts", "UNVIEWED");
    let changes = 0;
    cache.onChange(() => changes++);
    await cache.refresh(FOLDER, ROOT);
    expect(states(cache, "a.ts", "b.ts", "new.ts")).toEqual(["unviewed", "viewed", "unviewed"]);
    expect(changes).toBe(1);
    // Nothing changed: no event.
    await cache.refresh(FOLDER, ROOT);
    expect(changes).toBe(1);
  });

  it("keeps the last files when a read fails, and reports the error when it never had any", async () => {
    const { side, github } = fakeGitHub({ "a.ts": "VIEWED" });
    const cache = new ViewedCache(github, heldWriter().write);
    side.fail = new Error("gh: could not connect");
    await cache.refresh(FOLDER, ROOT);
    expect(cache.state(FOLDER)).toEqual({ kind: "error", message: "gh: could not connect" });

    side.fail = undefined;
    await cache.refresh(FOLDER, ROOT);
    side.fail = new Error("gh: could not connect");
    await cache.refresh(FOLDER, ROOT, { lookUpPr: true });
    expect(cache.state(FOLDER).kind).toBe("pr");
    expect(states(cache, "a.ts")).toEqual(["viewed"]);
  });

  it("with no PR: no-pr, no file states, and nothing written", async () => {
    const { side, github } = fakeGitHub({ "a.ts": "VIEWED" });
    side.pr = undefined;
    const writer = heldWriter();
    const cache = new ViewedCache(github, writer.write);
    await cache.refresh(FOLDER, ROOT);
    expect(cache.state(FOLDER)).toEqual({ kind: "no-pr" });
    expect(states(cache, "a.ts")).toEqual([undefined]);
    expect(await cache.set(FOLDER, ROOT, ["a.ts"], true)).toBeUndefined();
    expect(writer.calls).toEqual([]);
  });

  it("writes only paths in the PR", async () => {
    const { github } = fakeGitHub({ "a.ts": "UNVIEWED" });
    const writer = heldWriter();
    const cache = new ViewedCache(github, writer.write);
    await cache.refresh(FOLDER, ROOT);
    expect(await cache.set(FOLDER, ROOT, ["local.ts"], true)).toBeUndefined();
    void cache.set(FOLDER, ROOT, ["a.ts", "local.ts"], true);
    expect((await writer.call(0)).paths).toEqual(["a.ts"]);
  });

  it("writes nothing to the old branch's PR after a checkout, and reads the new branch's PR", async () => {
    const { side, github } = fakeGitHub({ "a.ts": "UNVIEWED" });
    const writer = heldWriter();
    const cache = new ViewedCache(github, writer.write);
    await cache.refresh(FOLDER, ROOT);
    side.head = "other";
    side.pr = { ...PR, id: "PR_2", number: 2 };
    side.files = new Map([["a.ts", "VIEWED"]]);
    await expect(cache.set(FOLDER, ROOT, ["a.ts"], true)).rejects.toThrow("The branch changed");
    expect(writer.calls).toEqual([]);
    await new Promise((r) => setTimeout(r, 10));
    const state = cache.state(FOLDER);
    expect(state.kind === "pr" && state.pr.number).toBe(2);
    expect(states(cache, "a.ts")).toEqual(["viewed"]);
  });

  it("reads GitHub again after a failed write, so two failures in a row cannot leave a guess", async () => {
    const { github } = fakeGitHub({ "a.ts": "UNVIEWED" });
    const writer = heldWriter();
    const cache = new ViewedCache(github, writer.write);
    await cache.refresh(FOLDER, ROOT);
    const first = cache.set(FOLDER, ROOT, ["a.ts"], true);
    const second = cache.set(FOLDER, ROOT, ["a.ts"], false);
    (await writer.call(0)).done.reject(new Error("offline"));
    await expect(first).rejects.toThrow();
    (await writer.call(1)).done.reject(new Error("offline"));
    await expect(second).rejects.toThrow();
    await new Promise((r) => setTimeout(r, 10));
    expect(states(cache, "a.ts")).toEqual(["unviewed"]);
  });

  it("looks the PR up again when the branch changes, after a minute, or when asked", async () => {
    const { side, github } = fakeGitHub({ "a.ts": "VIEWED" });
    let now = 0;
    const cache = new ViewedCache(github, heldWriter().write, () => now);
    await cache.refresh(FOLDER, ROOT);
    await cache.refresh(FOLDER, ROOT);
    expect(side.lookups).toBe(1);

    side.pr = undefined;
    side.head = "no-pr-branch";
    await cache.refresh(FOLDER, ROOT);
    expect(cache.state(FOLDER)).toEqual({ kind: "no-pr" });

    side.pr = PR;
    now = 59_000;
    await cache.refresh(FOLDER, ROOT);
    expect(cache.state(FOLDER)).toEqual({ kind: "no-pr" });
    now = 61_000;
    await cache.refresh(FOLDER, ROOT);
    expect(cache.state(FOLDER).kind).toBe("pr");

    side.pr = undefined;
    await cache.refresh(FOLDER, ROOT, { lookUpPr: true });
    expect(cache.state(FOLDER)).toEqual({ kind: "no-pr" });
  });

  it("shares one read between concurrent refreshes, and drops a read for a forgotten folder", async () => {
    const { side, github } = fakeGitHub({ "a.ts": "VIEWED" });
    const cache = new ViewedCache(github, heldWriter().write);
    side.hold = true;
    const one = cache.refresh(FOLDER, ROOT);
    const two = cache.refresh(FOLDER, ROOT);
    await new Promise((r) => setTimeout(r, 0));
    expect(side.held).toHaveLength(1);
    cache.forget(FOLDER);
    side.held[0]!.resolve();
    await Promise.all([one, two]);
    expect(cache.state(FOLDER)).toEqual({ kind: "loading" });
  });
});
