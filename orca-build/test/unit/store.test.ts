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
    expect(seen).toEqual([{ nodes: tree, message: undefined }]);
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
    expect(missing.current.message).toMatch(/orca コマンドが見つかりません（orca）.*orcaBuild\.orcaPath/);

    const empty = new SessionsStore(cli(async () => []));
    await empty.refresh();
    expect(empty.current.message).toMatch(/リポジトリがありません/);
  });
});
