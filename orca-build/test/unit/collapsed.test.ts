import { describe, expect, it } from "vitest";
import { CollapsedRepos, type Memento } from "../../src/collapsed";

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
    expect([...new CollapsedRepos(memento()).paths]).toEqual([]);
  });

  it("toggles a repo path and keeps it in the memento", async () => {
    const m = memento();
    const repos = new CollapsedRepos(m);
    await repos.toggle("/repos/web");
    await repos.toggle("/repos/api");
    expect([...repos.paths].sort()).toEqual(["/repos/api", "/repos/web"]);
    await repos.toggle("/repos/web");
    expect([...repos.paths]).toEqual(["/repos/api"]);
    // A new instance on the same storage (e.g. after a window reload) sees the same state.
    expect([...new CollapsedRepos(m).paths]).toEqual(["/repos/api"]);
  });

  it("ignores malformed stored values", () => {
    expect([...new CollapsedRepos(memento({ "orcaBuild.collapsedRepos": "oops" })).paths]).toEqual([]);
    expect([...new CollapsedRepos(memento({ "orcaBuild.collapsedRepos": ["/a", 3] })).paths]).toEqual(["/a"]);
  });
});
