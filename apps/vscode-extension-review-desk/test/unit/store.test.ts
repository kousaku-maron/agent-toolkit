import { describe, expect, it } from "vitest";
import type { RepoNode } from "../../src/model";
import { OrcaNotFoundError, type OrcaCli } from "../../src/orca";
import { WorktreeStore, type Snapshot } from "../../src/store";

const tree: RepoNode[] = [{ repo: { id: "r", name: "web", path: "/r" }, worktrees: [{ path: "/r", branch: "main" }] }];
const cli = (load: () => Promise<RepoNode[]>) => ({ loadTree: load }) as unknown as OrcaCli;

describe("WorktreeStore", () => {
  it("notifies only when the data changes", async () => {
    const store = new WorktreeStore(cli(async () => tree));
    const seen: Snapshot[] = [];
    store.onChange((s) => seen.push(s));
    await store.refresh();
    await store.refresh();
    expect(seen).toEqual([{ nodes: tree, error: undefined, loading: false }]);
  });

  it("shares one orca run between concurrent refreshes", async () => {
    let calls = 0;
    const store = new WorktreeStore(cli(async () => (calls++, tree)));
    await Promise.all([store.refresh(), store.refresh()]);
    expect(calls).toBe(1);
  });

  it("turns failures into an error for the view, with no worktrees", async () => {
    const missing = new WorktreeStore(cli(() => Promise.reject(new OrcaNotFoundError("orca"))));
    await missing.refresh();
    expect(missing.current.error).toMatch(/orca コマンドが見つかりません（orca）.*reviewDesk\.orcaPath/);
    expect(missing.current.nodes).toEqual([]);
  });

  it("is loading until the first load settles, and tells listeners when it fails", async () => {
    const store = new WorktreeStore(cli(() => Promise.reject(new Error("boom"))));
    const seen: boolean[] = [];
    store.onChange((s) => seen.push(s.loading));
    expect(store.current.loading).toBe(true);
    await store.refresh();
    expect(store.current.loading).toBe(false);
    expect(seen).toEqual([false]);
  });
});
