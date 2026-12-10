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
    expect([...new CollapsedRepos(new GlobalStore(memento())).paths]).toEqual([]);
  });

  it("toggles a repo path and keeps it in the memento", async () => {
    const m = memento();
    const repos = new CollapsedRepos(new GlobalStore(m));
    await repos.toggle("/repos/web");
    await repos.toggle("/repos/api");
    expect([...repos.paths].sort()).toEqual(["/repos/api", "/repos/web"]);
    await repos.toggle("/repos/web");
    expect([...repos.paths]).toEqual(["/repos/api"]);
    // A new instance on the same storage (e.g. after a window reload) sees the same state.
    expect([...new CollapsedRepos(new GlobalStore(m)).paths]).toEqual(["/repos/api"]);
  });

  it("ignores malformed stored values", () => {
    expect([...new CollapsedRepos(new GlobalStore(memento({ "orcaBuild.collapsedRepos": "oops" }))).paths]).toEqual([]);
    expect([...new CollapsedRepos(new GlobalStore(memento({ "orcaBuild.collapsedRepos": ["/a", 3] }))).paths]).toEqual(["/a"]);
  });

  it("applies every click, also when the clock was set back", async () => {
    let now = 2000;
    const repos = new CollapsedRepos(new GlobalStore(memento()), () => now);
    await repos.toggle("/a");
    now = 1000;
    await repos.toggle("/a");
    expect([...repos.paths]).toEqual([]);
  });

  it("expands a repo that an earlier version stored as collapsed", async () => {
    const m = memento({ "orcaBuild.collapsedRepos": ["/a", "/b"] });
    await new CollapsedRepos(new GlobalStore(m)).toggle("/a");
    expect([...new CollapsedRepos(new GlobalStore(m)).paths]).toEqual(["/b"]);
  });
});
