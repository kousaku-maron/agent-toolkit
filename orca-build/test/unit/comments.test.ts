import { describe, expect, it } from "vitest";
import { capture, resolve, splitLines, type Anchor } from "../../src/comments/anchor";
import { copiedMessage, countText, fence, formatComments, OUTDATED_NOTE, repositoryName } from "../../src/comments/format";
import { CommentStore, type CommentRecord } from "../../src/comments/store";
import type { Memento } from "../../src/collapsed";

const FILE = ["import x", "", "function a() {", "  return 1;", "}", "", "function b() {", "  return 2;", "}"];

/** A comment written on lines start..end of FILE. */
const anchor = (start: number, end = start, lines = FILE): Anchor => ({ ...capture(lines, start, end), outdated: false });

describe("resolve", () => {
  it("stays where the code still is", () => {
    expect(resolve(anchor(2, 4), FILE)).toEqual({ kind: "current", start: 2, end: 4 });
  });

  it("follows the code down and up", () => {
    expect(resolve(anchor(2, 4), ["// new", "// lines", ...FILE])).toEqual({ kind: "current", start: 4, end: 6 });
    expect(resolve(anchor(6, 8), FILE.slice(2))).toEqual({ kind: "current", start: 4, end: 6 });
  });

  it("picks the copy whose surrounding lines match, then the one closest to where it was", () => {
    // `}` on line 4 closes a(); line 8 closes b(). Shift both down: the context says which is which.
    const shifted = ["// top", ...FILE];
    expect(resolve(anchor(4), shifted)).toEqual({ kind: "current", start: 5, end: 5 });
    expect(resolve(anchor(8), shifted)).toEqual({ kind: "current", start: 9, end: 9 });
    // a() moved below b(): its `}` is farther from line 4 than b()'s, but only its surroundings match.
    const swapped = ["function b() {", "  return 2;", "}", "x", "x", "x", "x", "x", "x", "function a() {", "  return 1;", "}"];
    expect(resolve(anchor(4), swapped)).toEqual({ kind: "current", start: 11, end: 11 });
    // No context left to tell copies apart: the nearest to the last known line wins.
    const bare = (start: number): Anchor => ({ start, end: start, code: ["}"], before: [], after: [], outdated: false });
    const braces = ["}", "x", "x", "x", "x", "x", "}"];
    expect(resolve(bare(2), braces)).toEqual({ kind: "current", start: 0, end: 0 });
    expect(resolve(bare(5), braces)).toEqual({ kind: "current", start: 6, end: 6 });
  });

  it("leaves a repeated line whose surroundings moved, rather than staying on another copy", () => {
    // A new function above a(): line 4 still reads `}`, but it is z()'s; a()'s moved to line 7.
    const z = ["import x", "", "function z() {", "  return 0;", "}", ...FILE.slice(2)];
    expect(resolve(anchor(4), z)).toEqual({ kind: "current", start: 7, end: 7 });
  });

  it("is outdated when the commented line is still there but all its surroundings were rewritten", () => {
    const lines = ["x = 1", "", "y = 2"];
    expect(resolve(anchor(1, 1, lines), ["totally", "", "different"])).toEqual({ kind: "outdated" });
  });

  it("is outdated when a commented line changed or the file is gone, and stays outdated", () => {
    const changed = FILE.map((l) => (l === "  return 1;" ? "  return 10;" : l));
    expect(resolve(anchor(2, 4), changed)).toEqual({ kind: "outdated" });
    expect(resolve(anchor(2, 4), undefined)).toEqual({ kind: "outdated" });
    expect(resolve({ ...anchor(2, 4), outdated: true }, FILE)).toEqual({ kind: "outdated" });
  });

  it("numbers lines like an editor, whatever the line endings", () => {
    expect(splitLines("a\r\nb\rc\nd\n")).toEqual(["a", "b", "c", "d", ""]);
  });
});

/** A memento that keeps values in a map, like workspaceState. */
function memento(initial: Record<string, unknown> = {}): Memento & { data: Map<string, unknown> } {
  const data = new Map(Object.entries(initial));
  return {
    data,
    get: <T>(key: string, fallback: T) => (data.has(key) ? (data.get(key) as T) : fallback),
    update: async (key: string, value: unknown) => void data.set(key, JSON.parse(JSON.stringify(value))),
  };
}

const record = (over: Partial<CommentRecord> = {}): CommentRecord => ({
  id: "c1",
  path: "src/a.ts",
  body: "Rename this.",
  created: "2026-12-06T00:00:00.000Z",
  ...capture(FILE, 2, 4),
  outdated: false,
  ...over,
});

describe("CommentStore", () => {
  it("keeps comments per folder across reloads", async () => {
    const m = memento();
    const store = new CommentStore(m);
    await store.add("file:///a", record());
    await store.add("file:///b", record({ id: "c2" }));
    await store.update("file:///a", "c1", { start: 5, end: 7 });
    const reloaded = new CommentStore(m);
    expect(reloaded.list("file:///a")).toEqual([record({ start: 5, end: 7 })]);
    expect(reloaded.list("file:///b").map((r) => r.id)).toEqual(["c2"]);
  });

  it("deletes one comment, a folder's outdated ones, or all of them, leaving other folders", async () => {
    const store = new CommentStore(memento());
    await store.add("file:///a", record());
    await store.add("file:///a", record({ id: "c2", outdated: true }));
    await store.add("file:///a", record({ id: "c3" }));
    await store.add("file:///b", record({ id: "c4" }));
    await store.remove("file:///a", "c3");
    expect(store.list("file:///a").map((r) => r.id)).toEqual(["c1", "c2"]);
    await store.removeAll("file:///a", "outdated");
    expect(store.list("file:///a").map((r) => r.id)).toEqual(["c1"]);
    await store.removeAll("file:///a", "all");
    expect(store.list("file:///a")).toEqual([]);
    expect(store.list("file:///b").map((r) => r.id)).toEqual(["c4"]);
  });

  it("ignores an update to a comment deleted meanwhile", async () => {
    const store = new CommentStore(memento());
    await store.add("file:///a", record());
    await store.update("file:///a", "gone", { body: "x" });
    expect(store.list("file:///a")).toEqual([record()]);
  });

  it("drops malformed stored entries", () => {
    const store = new CommentStore(
      memento({
        "orcaBuild.comments": {
          "file:///a": [record(), { ...record({ id: "bad" }), code: ["only one line"] }, null, { id: 1 }],
          "file:///b": "nonsense",
        },
      }),
    );
    expect(store.list("file:///a").map((r) => r.id)).toEqual(["c1"]);
    expect(store.list("file:///b")).toEqual([]);
  });
});

describe("formatComments", () => {
  const context = { repository: "acme/app", branch: "feature/x", base: "origin/main (PR base)" };
  const records = [
    record({ id: "z", path: "src/z.ts", ...capture(FILE, 0, 0), body: "Z first line." }),
    record({ id: "b", path: "src/a.ts", ...capture(FILE, 6, 8), body: "Second in a.ts." }),
    record({ id: "o", path: "src/a.ts", ...capture(FILE, 3, 3), body: "Was wrong.", outdated: true }),
    record({ id: "a", path: "src/a.ts", ...capture(FILE, 2, 2), body: "  First in a.ts.\n" }),
  ];

  it("lists current comments by path then line, each with its code, and leaves outdated ones out on request", () => {
    const copied = formatComments(context, records, false);
    expect(copied).toEqual({
      count: 3,
      outdated: 0,
      markdown: [
        "# Comments for AI",
        "",
        "Repository: acme/app",
        "Branch: feature/x",
        "Diff base: origin/main (PR base)",
        "",
        "Line numbers are 1-based and refer to the working tree.",
        "",
        "### src/a.ts:3",
        "",
        "```ts",
        "function a() {",
        "```",
        "",
        "First in a.ts.",
        "",
        "### src/a.ts:7-9",
        "",
        "```ts",
        "function b() {",
        "  return 2;",
        "}",
        "```",
        "",
        "Second in a.ts.",
        "",
        "### src/z.ts:1",
        "",
        "```ts",
        "import x",
        "```",
        "",
        "Z first line.",
        "",
      ].join("\n"),
    });
    expect(copiedMessage(copied, 1)).toBe("Copied 3 comments for AI.");
  });

  it("marks each outdated comment with a suffix, a sentence and the code as written, at its last known line", () => {
    const copied = formatComments({ ...context, base: undefined }, records, true);
    expect(copied.count).toBe(4);
    expect(copied.outdated).toBe(1);
    expect(copied.markdown).not.toContain("Diff base");
    expect(copied.markdown).toContain(["### src/a.ts:4 (Outdated)", "", OUTDATED_NOTE, "", "```ts", "  return 1;", "```", "", "Was wrong."].join("\n"));
    expect(copied.markdown.indexOf("src/a.ts:3")).toBeLessThan(copied.markdown.indexOf("src/a.ts:4 (Outdated)"));
    expect(copiedMessage(copied, 0)).toBe("Copied 4 comments for AI (1 outdated).");
  });

  it("says when there is nothing to copy", () => {
    const outdatedOnly = [record({ outdated: true })];
    expect(copiedMessage(formatComments(context, outdatedOnly, false), 1)).toBe("No comments for AI to copy (1 outdated excluded).");
    expect(copiedMessage(formatComments(context, [], true), 0)).toBe("No comments for AI to copy.");
  });

  it("fences code with more backticks than it contains", () => {
    expect(fence(["a ``` b", "````"], "md")).toBe("`````md\na ``` b\n````\n`````");
  });
});

describe("repositoryName", () => {
  it("reads owner/repo from https, ssh and scp-like URLs", () => {
    expect(repositoryName("https://github.com/acme/app.git\n")).toBe("acme/app");
    expect(repositoryName("https://github.com/acme/app/")).toBe("acme/app");
    expect(repositoryName("git@github.com:acme/app.git")).toBe("acme/app");
    expect(repositoryName("ssh://git@github.com/acme/app.git")).toBe("acme/app");
    expect(repositoryName("/srv/app.git")).toBe("srv/app");
    expect(repositoryName("app")).toBeUndefined();
  });
});

describe("countText", () => {
  it("counts comments and outdated ones, and is empty for none", () => {
    expect(countText(3, 1)).toBe("3 comments for AI · 1 outdated");
    expect(countText(1, 0)).toBe("1 comment for AI");
    expect(countText(0, 0)).toBeUndefined();
  });
});
