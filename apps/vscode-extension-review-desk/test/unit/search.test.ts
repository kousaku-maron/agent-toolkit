import { execFileSync } from "node:child_process";
import { mkdtempSync, renameSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { beforeEach, describe, expect, it } from "vitest";
import type { SearchQuery } from "../../src/changes/protocol";
import { changedLines, parseDiff, unquote, type ChangedFile } from "../../src/search/diff";
import { clip, search } from "../../src/search/search";

const ID = ["-c", "user.name=t", "-c", "user.email=t@example.com"];
const git = (cwd: string, ...args: string[]) => execFileSync("git", [...ID, ...args], { cwd, encoding: "utf8" }).trim();

/** `+3 text` / `-3 text` per line, by file. */
const summary = (files: readonly ChangedFile[]) =>
  Object.fromEntries(files.map((f) => [f.repoPath, f.lines.map((l) => `${l.side === "added" ? "+" : "-"}${l.line} ${l.text}`)]));

describe("changedLines", () => {
  let repo: string, base: string;

  beforeEach(() => {
    repo = mkdtempSync(join(tmpdir(), "review-desk-search-"));
    git(repo, "init", "-q", "-b", "main");
    writeFileSync(join(repo, "edit.txt"), "a\nb\nc\nd\ne\nf\ng\nh\n");
    writeFileSync(join(repo, "gone.txt"), "gone 1\ngone 2\n");
    writeFileSync(join(repo, "old.txt"), "a long enough body to be detected as a rename\n".repeat(5));
    writeFileSync(join(repo, "eof.txt"), "x");
    writeFileSync(join(repo, "image.bin"), Buffer.from([0, 1, 2, 3]));
    git(repo, "add", ".");
    git(repo, "commit", "-q", "-m", "init");
    base = git(repo, "rev-parse", "HEAD");

    writeFileSync(join(repo, "edit.txt"), "a\nB\nc\nd\ne\nF\nF2\ng\n");
    rmSync(join(repo, "gone.txt"));
    renameSync(join(repo, "old.txt"), join(repo, "new name é.txt"));
    writeFileSync(join(repo, "new name é.txt"), "a long enough body to be detected as a rename\n".repeat(5) + "edited after the move\n");
    writeFileSync(join(repo, "eof.txt"), "y");
    writeFileSync(join(repo, "image.bin"), Buffer.from([0, 9, 9, 9]));
    writeFileSync(join(repo, "tab\tname.txt"), "quoted path\n");
    git(repo, "add", "-A");
    git(repo, "commit", "-q", "-m", "work");
    // Uncommitted on top of the commit, and untracked files.
    writeFileSync(join(repo, "edit.txt"), "a\nB\nc\nd\ne\nF\nF2\ng\nnot committed\n");
    writeFileSync(join(repo, "notes.md"), "draft one\r\ndraft two\n");
    writeFileSync(join(repo, "blob.dat"), Buffer.from([65, 0, 66]));
  });

  it("reads hunks of modified, added, deleted, renamed and quoted files, and untracked files, skipping binaries", async () => {
    const { files, notes } = await changedLines(repo, base, ["notes.md", "blob.dat"]);
    expect(summary(files)).toEqual({
      "edit.txt": ["-2 b", "+2 B", "-6 f", "+6 F", "+7 F2", "-8 h", "+9 not committed"],
      "eof.txt": ["-1 x", "+1 y"],
      "gone.txt": ["-1 gone 1", "-2 gone 2"],
      "new name é.txt": ["+6 edited after the move"],
      "tab\tname.txt": ["+1 quoted path"],
      "notes.md": ["+1 draft one", "+2 draft two"],
    });
    expect(notes).toEqual([]);
  });

  it("skips untracked files over 1 MB and says so", async () => {
    writeFileSync(join(repo, "huge.log"), "x\n".repeat(600_000));
    const { files, notes } = await changedLines(repo, base, ["huge.log", "notes.md"]);
    expect(files.map((f) => f.repoPath)).toContain("notes.md");
    expect(files.map((f) => f.repoPath)).not.toContain("huge.log");
    expect(notes).toEqual(["Skipped 1 untracked file over 1 MB."]);
  });

  it("stops reading a diff over the budget and says how far it got", async () => {
    const { files, notes } = await changedLines(repo, base, ["notes.md"], 10);
    expect(files.length).toBeLessThan(6);
    expect(notes).toEqual([`Diff too large: searched the first ${files.length} ${files.length === 1 ? "file" : "files"}.`]);
  });

  it("fails on a base git does not know", async () => {
    await expect(changedLines(repo, "f".repeat(40), [])).rejects.toThrow(/git diff/);
  });
});

describe("parseDiff", () => {
  it("does not take a deleted line that looks like a header for one", () => {
    const out = ["diff --git a/x b/x", "--- a/x", "+++ b/x", "@@ -1,2 +1 @@", "--- not a header", "-++ nor this", "+kept", ""].join("\n");
    expect(summary(parseDiff(out))).toEqual({ x: ["-1 -- not a header", "-2 ++ nor this", "+1 kept"] });
  });
});

describe("unquote", () => {
  it("decodes git's C quoting, octal UTF-8 bytes included", () => {
    expect(unquote('"b/t\\303\\251st\\t\\"q\\".txt"')).toBe('b/tést\t"q".txt');
    expect(unquote("b/plain.txt")).toBe("b/plain.txt");
  });
});

describe("search", () => {
  const files: ChangedFile[] = [
    {
      repoPath: "src/a.ts",
      lines: [
        { side: "added", line: 3, text: "const Foo = foo();" },
        { side: "deleted", line: 4, text: "const foo = old();" },
        { side: "added", line: 9, text: "nothing here" },
      ],
    },
    { repoPath: "b.ts", lines: [{ side: "added", line: 1, text: "FOO" }] },
  ];
  const q = (query: string, options: Partial<SearchQuery> = {}): SearchQuery => ({
    query,
    regex: false,
    matchCase: false,
    includeDeleted: false,
    ...options,
  });

  it("finds a plain string in added lines, ignoring case, with every range on the line", async () => {
    expect(await search(files, q("foo"))).toEqual({
      kind: "results",
      files: [
        { repoPath: "src/a.ts", matches: [{ side: "added", line: 3, text: "const Foo = foo();", ranges: [[6, 9], [12, 15]], column: [6, 9] }] },
        { repoPath: "b.ts", matches: [{ side: "added", line: 1, text: "FOO", ranges: [[0, 3]], column: [0, 3] }] },
      ],
      total: 2,
      truncated: false,
      notes: [],
    });
  });

  it("matches case, takes regex syntax only in regex mode, and includes deleted lines on request", async () => {
    const lines = async (query: SearchQuery) => {
      const result = await search(files, query);
      return result?.kind === "results" ? result.files.flatMap((f) => f.matches.map((m) => `${f.repoPath}:${m.side}:${m.line}`)) : result;
    };
    expect(await lines(q("Foo", { matchCase: true }))).toEqual(["src/a.ts:added:3"]);
    expect(await lines(q("fo+\\(", { regex: true }))).toEqual(["src/a.ts:added:3"]);
    expect(await lines(q("fo+\\("))).toEqual([]);
    expect(await lines(q("old", { includeDeleted: true }))).toEqual(["src/a.ts:deleted:4"]);
    expect(await lines(q("old"))).toEqual([]);
    expect(await lines(q("x*", { regex: true }))).toEqual([]);
  });

  it("stops at the limit and says more matched", async () => {
    const many: ChangedFile[] = [{ repoPath: "m.ts", lines: Array.from({ length: 12_000 }, (_, i) => ({ side: "added", line: i + 1, text: "hit" })) }];
    const result = await search(many, q("hit"), undefined, 1000);
    expect(result).toMatchObject({ kind: "results", total: 1000, truncated: true });
    expect(result?.kind === "results" && result.files[0]?.matches.length).toBe(1000);
  });

  it("drops a search a newer one replaced", async () => {
    const many: ChangedFile[] = [{ repoPath: "m.ts", lines: Array.from({ length: 12_000 }, (_, i) => ({ side: "added", line: i + 1, text: "miss" })) }];
    expect(await search(many, q("hit"), () => true)).toBeUndefined();
  });

  it("reports an invalid regex instead of throwing, and nothing for an empty query", async () => {
    expect(await search(files, q("(", { regex: true }))).toMatchObject({ kind: "error" });
    expect(await search(files, q(""))).toEqual({ kind: "idle" });
  });

  it("cuts a long line around its first match", () => {
    const text = `${"a".repeat(1000)}NEEDLE${"b".repeat(1000)}`;
    const clipped = clip(text, [[1000, 1006]]);
    expect(clipped.text.length).toBeLessThan(250);
    const [range] = clipped.ranges;
    expect(range && clipped.text.slice(...range)).toBe("NEEDLE");
    expect(clipped.text.startsWith("…") && clipped.text.endsWith("…")).toBe(true);
  });

  it("keeps a match late in a short line near the start, and drops indentation", () => {
    const late = clip("    ? \"Diff view is off. TODO: explain\"", [[25, 29]]);
    expect(late.text).toBe("…iew is off. TODO: explain\"");
    expect(late.text.slice(...(late.ranges[0] ?? [0, 0]))).toBe("TODO");
    const early = clip("    const x = 1;", [[10, 11]]);
    expect(early).toEqual({ text: "const x = 1;", ranges: [[6, 7]] });
  });
});
