import { mkdirSync, mkdtempSync, readdirSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import type { PrGroup } from "../../src/list";
import { readSavedList, SavedList } from "../../src/savedlist";

const tree: PrGroup[] = [{ key: "github.com/o/web", repo: "o/web", host: "github.com", items: [{ pr: { number: 1, title: "t", url: "https://github.com/o/web/pull/1", state: "open", branch: "b", createdAt: "2026-01-01T00:00:00Z", repo: "o/web", host: "github.com", headRepo: "o/web" }, path: "/w" }] }];
const dir = () => mkdtempSync(join(tmpdir(), "savedlist-"));
const settle = () => new Promise((resolve) => setTimeout(resolve, 100));

describe("saved list", () => {
  it("reads back what was saved, creating the folder", async () => {
    const file = join(dir(), "nested", "last-list.json");
    new SavedList(file).save(tree);
    await settle();
    expect(readSavedList(file)).toEqual(tree);
  });

  it("reads nothing from a missing, corrupt, wrong-version or wrongly shaped file", () => {
    const d = dir();
    const read = (content: string | undefined) => {
      const file = join(d, `f${Math.random()}.json`);
      if (content !== undefined) writeFileSync(file, content);
      return readSavedList(file);
    };
    expect(read(undefined)).toEqual([]);
    expect(read("{not json")).toEqual([]);
    expect(read(JSON.stringify({ version: 2, groups: tree }))).toEqual([]);
    expect(read(JSON.stringify({ version: 1, groups: "x" }))).toEqual([]);
    expect(read(JSON.stringify({ version: 1, groups: [{ key: "k", repo: "o/web", items: [] }] }))).toEqual([]);
    expect(read(JSON.stringify({ version: 1, groups: [{ key: "k", repo: "o/web", host: "github.com", items: [{ path: "/w" }] }] }))).toEqual([]);
  });

  it("skips a list equal to the last written one", async () => {
    const d = dir();
    const file = join(d, "last-list.json");
    const saved = new SavedList(file);
    saved.save(tree);
    await settle();
    writeFileSync(file, "tampered");
    saved.save(tree);
    await settle();
    expect(readSavedList(file)).toEqual([]);
    saved.save([]);
    await settle();
    expect(readSavedList(file)).toEqual([]);
    expect(JSON.parse(readFileSync(file, "utf8"))).toEqual({ version: 1, groups: [] });
  });

  it("keeps the latest of saves made while one is in flight, and leaves no temp file", async () => {
    const d = dir();
    const file = join(d, "last-list.json");
    mkdirSync(d, { recursive: true });
    const saved = new SavedList(file);
    const other: PrGroup[] = [{ ...tree[0]!, key: "github.com/acme/app", repo: "acme/app" }];
    saved.save(tree);
    saved.save([]);
    saved.save(other);
    await settle();
    expect(readSavedList(file)).toEqual(other);
    expect(readdirSync(d)).toEqual(["last-list.json"]);
  });
});
