import { describe, expect, it } from "vitest";
import type { RepoNode } from "../../src/model";
import { OrcaNotFoundError, type OrcaCli } from "../../src/orca";
import { SessionsStore, type Snapshot } from "../../src/store";

const tree: RepoNode[] = [{ repo: { id: "r", name: "web", path: "/r" }, sessions: [] }];
const cli = (load: () => Promise<RepoNode[]>) => ({ loadTree: load }) as unknown as OrcaCli;

describe("SessionsStore", () => {
  it("notifies only when the data changes", async () => {
    const store = new SessionsStore(cli(async () => tree));
    const seen: Snapshot[] = [];
    store.onChange((s) => seen.push(s));
    await store.refresh();
    await store.refresh();
    expect(seen).toEqual([{ nodes: tree, message: undefined, loading: false }]);
  });

  it("shares one orca run between concurrent refreshes", async () => {
    let calls = 0;
    const store = new SessionsStore(cli(async () => (calls++, tree)));
    await Promise.all([store.refresh(), store.refresh()]);
    expect(calls).toBe(1);
  });

  it("turns failures into a message for the view", async () => {
    const missing = new SessionsStore(cli(() => Promise.reject(new OrcaNotFoundError("orca"))));
    await missing.refresh();
    expect(missing.current.message?.kind).toBe("error");
    expect(missing.current.message?.text).toMatch(/orca command not found \(orca\).*orcaBuild\.orcaPath/);

    const empty = new SessionsStore(cli(async () => []));
    await empty.refresh();
    expect(empty.current.message?.kind).toBe("empty");
    expect(empty.current.message?.text).toMatch(/No repositories in Orca/);
  });

  it("is loading until the first load succeeds", async () => {
    const store = new SessionsStore(cli(async () => tree));
    expect(store.current.loading).toBe(true);
    await store.refresh();
    expect(store.current.loading).toBe(false);
  });

  it("stops loading when the first load fails, and tells listeners", async () => {
    const store = new SessionsStore(cli(() => Promise.reject(new Error("boom"))));
    const seen: boolean[] = [];
    store.onChange((s) => seen.push(s.loading));
    await store.refresh();
    expect(store.current.loading).toBe(false);
    expect(seen).toEqual([false]);
  });

  it("starts with the saved nodes while loading, then replaces them with the fresh ones", async () => {
    const fresh: RepoNode[] = [{ repo: { id: "q", name: "api", path: "/q" }, sessions: [] }];
    const store = new SessionsStore(cli(async () => fresh), tree);
    expect(store.current).toEqual({ nodes: tree, message: undefined, loading: true });
    await store.refresh();
    expect(store.current).toEqual({ nodes: fresh, message: undefined, loading: false });
  });

  it("reports loaded nodes only for a successful load", async () => {
    const loaded: (readonly RepoNode[])[] = [];
    const ok = new SessionsStore(cli(async () => tree), [], (nodes) => loaded.push(nodes));
    await ok.refresh();
    expect(loaded).toEqual([tree]);

    const failing = new SessionsStore(cli(() => Promise.reject(new Error("boom"))), tree, (nodes) => loaded.push(nodes));
    await failing.refresh();
    expect(loaded).toEqual([tree]);
    expect(failing.current.nodes).toEqual([]);
    expect(failing.current.message?.kind).toBe("error");
  });
});
