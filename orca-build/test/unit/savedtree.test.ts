import { mkdirSync, mkdtempSync, readdirSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import type { RepoNode } from "../../src/model";
import { readSavedTree, SavedTree } from "../../src/savedtree";

const tree: RepoNode[] = [{ repo: { id: "r", name: "web", path: "/r" }, sessions: [] }];
const dir = () => mkdtempSync(join(tmpdir(), "savedtree-"));
const settle = () => new Promise((resolve) => setTimeout(resolve, 100));

describe("saved tree", () => {
  it("reads back what was saved, creating the folder", async () => {
    const file = join(dir(), "nested", "last-tree.json");
    new SavedTree(file).save(tree);
    await settle();
    expect(readSavedTree(file)).toEqual(tree);
  });

  it("reads nothing from a missing, corrupt, wrong-version or wrongly shaped file", () => {
    const d = dir();
    const read = (content: string | undefined) => {
      const file = join(d, `f${Math.random()}.json`);
      if (content !== undefined) writeFileSync(file, content);
      return readSavedTree(file);
    };
    expect(read(undefined)).toEqual([]);
    expect(read("{not json")).toEqual([]);
    expect(read(JSON.stringify({ version: 2, nodes: tree }))).toEqual([]);
    expect(read(JSON.stringify({ version: 1, nodes: "x" }))).toEqual([]);
    expect(read(JSON.stringify({ version: 1, nodes: [{ repo: { id: "r", name: "web" }, sessions: [] }] }))).toEqual([]);
    expect(read(JSON.stringify({ version: 1, nodes: [{ repo: { id: "r", name: "web", path: "/r" } }] }))).toEqual([]);
  });

  it("skips a tree equal to the last written one", async () => {
    const d = dir();
    const file = join(d, "last-tree.json");
    const saved = new SavedTree(file);
    saved.save(tree);
    await settle();
    writeFileSync(file, "tampered");
    saved.save(tree);
    await settle();
    expect(readSavedTree(file)).toEqual([]);
    saved.save([]);
    await settle();
    expect(readSavedTree(file)).toEqual([]);
    expect(JSON.parse(readFileSync(file, "utf8"))).toEqual({ version: 1, nodes: [] });
  });

  it("keeps the latest of saves made while one is in flight, and leaves no temp file", async () => {
    const d = dir();
    const file = join(d, "last-tree.json");
    mkdirSync(d, { recursive: true });
    const saved = new SavedTree(file);
    const other: RepoNode[] = [{ repo: { id: "q", name: "api", path: "/q" }, sessions: [] }];
    saved.save(tree);
    saved.save([]);
    saved.save(other);
    await settle();
    expect(readSavedTree(file)).toEqual(other);
    expect(readdirSync(d)).toEqual(["last-tree.json"]);
  });
});
