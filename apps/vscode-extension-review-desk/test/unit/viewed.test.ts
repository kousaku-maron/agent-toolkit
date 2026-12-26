import { createHash } from "node:crypto";
import { mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { beforeEach, describe, expect, it } from "vitest";
import { ABSENT, parseRecords, ViewedMarks, type Memento } from "../../src/viewed/store";

function memory(initial: Record<string, unknown> = {}): Memento & { data: Record<string, unknown> } {
  const data = { ...initial };
  return {
    data,
    get: (key) => data[key],
    update: async (key, value) => {
      data[key] = value;
    },
  };
}

const FOLDER = "file:///work";

describe("ViewedMarks", () => {
  let root: string, memento: ReturnType<typeof memory>, marks: ViewedMarks;
  const write = (name: string, text: string) => writeFileSync(join(root, name), text);
  const viewed = () => Object.keys(marks.records(FOLDER)).sort();

  beforeEach(() => {
    root = mkdtempSync(join(tmpdir(), "review-desk-viewed-"));
    memento = memory();
    marks = new ViewedMarks(memento);
    write("a.ts", "one\n");
    write("b.ts", "two\n");
  });

  it("keeps a mark while the file has the same bytes, even after rewriting them", async () => {
    await marks.mark(FOLDER, root, ["a.ts"]);
    expect(marks.records(FOLDER)).toEqual({ "a.ts": createHash("sha256").update("one\n").digest("hex") });
    write("a.ts", "one\n");
    await marks.verify(FOLDER, root, new Set(["a.ts"]));
    expect(marks.isViewed(FOLDER, "a.ts")).toBe(true);
    expect(marks.isViewed(FOLDER, "b.ts")).toBe(false);
  });

  it("drops a mark when the file's content changes, and when it is deleted", async () => {
    await marks.mark(FOLDER, root, ["a.ts", "b.ts"]);
    write("a.ts", "edited\n");
    rmSync(join(root, "b.ts"));
    await marks.verify(FOLDER, root, new Set(["a.ts", "b.ts"]));
    expect(viewed()).toEqual([]);
    expect(memento.data["reviewDesk.viewed"]).toEqual({});
  });

  it("marks a file deleted in the diff as absent, until it comes back or leaves the diff", async () => {
    await marks.mark(FOLDER, root, ["gone.ts", "gone2.ts"]);
    expect(marks.records(FOLDER)).toEqual({ "gone.ts": ABSENT, "gone2.ts": ABSENT });
    await marks.verify(FOLDER, root, new Set(["gone.ts", "gone2.ts"]));
    expect(viewed()).toEqual(["gone.ts", "gone2.ts"]);

    write("gone.ts", "back\n");
    await marks.verify(FOLDER, root, new Set(["gone2.ts"]));
    expect(viewed()).toEqual(["gone2.ts"]);
    // Restored to the base: no longer in the diff, so the mark has nothing left to say.
    await marks.verify(FOLDER, root, new Set());
    expect(viewed()).toEqual([]);
  });

  it("keeps a present file's mark when it leaves the diff, for the other base to use", async () => {
    await marks.mark(FOLDER, root, ["a.ts"]);
    await marks.verify(FOLDER, root, new Set());
    expect(viewed()).toEqual(["a.ts"]);
  });

  it("keeps a mark made while a verify was hashing the old content", async () => {
    await marks.mark(FOLDER, root, ["a.ts"]);
    write("a.ts", "edited\n");
    const verifying = marks.verify(FOLDER, root, new Set(["a.ts"]));
    await marks.mark(FOLDER, root, ["a.ts"]);
    await verifying;
    expect(viewed()).toEqual(["a.ts"]);
  });

  it("unmarks, and keeps folders apart", async () => {
    await marks.mark(FOLDER, root, ["a.ts", "b.ts"]);
    await marks.mark("file:///other", root, ["a.ts"]);
    await marks.unmark(FOLDER, ["a.ts"]);
    expect(viewed()).toEqual(["b.ts"]);
    expect(marks.isViewed("file:///other", "a.ts")).toBe(true);
  });

  it("tells listeners about each change", async () => {
    let calls = 0;
    marks.onChange(() => calls++);
    await marks.mark(FOLDER, root, ["a.ts"]);
    await marks.verify(FOLDER, root, new Set(["a.ts"]));
    await marks.unmark(FOLDER, ["a.ts"]);
    expect(calls).toBe(2);
  });

  it("ignores junk in storage", () => {
    const hash = "0".repeat(64);
    const stored = new ViewedMarks(memory({ "reviewDesk.viewed": { [FOLDER]: { "a.ts": hash, "b.ts": 3, "c.ts": "nope", "": hash }, x: 1 } }));
    expect(stored.records(FOLDER)).toEqual({ "a.ts": hash });
    expect(new ViewedMarks(memory({ "reviewDesk.viewed": "junk" })).records(FOLDER)).toEqual({});
    expect(parseRecords(["a"])).toEqual({});
  });
});
