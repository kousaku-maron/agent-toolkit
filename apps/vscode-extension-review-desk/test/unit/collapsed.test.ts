import { describe, expect, it } from "vitest";
import { CollapsedRepos, type Memento } from "../../src/collapsed";
import { GlobalStore } from "../../src/globalrecords";

function memento(initial: Record<string, unknown> = {}): Memento & { data: Record<string, unknown> } {
  const data = { ...initial };
  return {
    data,
    get: <T>(key: string, fallback: T) => (key in data ? (data[key] as T) : fallback),
    update: async (key: string, value: unknown) => void (data[key] = value),
  };
}

describe("CollapsedRepos", () => {
  it("starts with everything expanded", () => {
    expect([...new CollapsedRepos(new GlobalStore(memento())).keys]).toEqual([]);
  });

  it("toggles a repo path and keeps it in the memento", async () => {
    const m = memento();
    const repos = new CollapsedRepos(new GlobalStore(m));
    await repos.toggle("github.com/o/web");
    await repos.toggle("github.com/acme/app");
    expect([...repos.keys].sort()).toEqual(["github.com/acme/app", "github.com/o/web"]);
    await repos.toggle("github.com/o/web");
    expect([...repos.keys]).toEqual(["github.com/acme/app"]);
    // A new instance on the same storage (e.g. after a window reload) sees the same state.
    expect([...new CollapsedRepos(new GlobalStore(m)).keys]).toEqual(["github.com/acme/app"]);
  });

  it("ignores malformed stored values", () => {
    expect([...new CollapsedRepos(new GlobalStore(memento({ "reviewDesk.collapsedRepos": "oops" }))).keys]).toEqual([]);
    expect([...new CollapsedRepos(new GlobalStore(memento({ "reviewDesk.collapsedRepos": ["/a", 3] }))).keys]).toEqual([]);
  });

  it("applies every click, also when the clock was set back", async () => {
    let now = 2000;
    const repos = new CollapsedRepos(new GlobalStore(memento()), () => now);
    await repos.toggle("/a");
    now = 1000;
    await repos.toggle("/a");
    expect([...repos.keys]).toEqual([]);
  });
});
