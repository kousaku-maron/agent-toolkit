// The lines changed since the diff base, read from `git diff -U0` and untracked files.
// No `vscode` import: unit tests run this against real repositories.
import { spawn } from "node:child_process";
import { readFile, stat } from "node:fs/promises";
import { join } from "node:path";

export interface ChangedLine {
  readonly side: "added" | "deleted";
  /** 1-based: the working file's line for added, the base file's for deleted. */
  readonly line: number;
  readonly text: string;
}

export interface ChangedFile {
  /** The working tree's path (the new path of a rename, the old path of a deleted file). */
  readonly repoPath: string;
  readonly lines: ChangedLine[];
}

export interface ChangedLines {
  readonly files: ChangedFile[];
  /** What was left out, for the owner: a diff over the budget, untracked files too big to read. */
  readonly notes: string[];
}

/** About 32 MB of diff text; past it the rest is left out and the owner is told. */
export const BUDGET_CHARS = 32 * 1024 * 1024;
const UNTRACKED_MAX_BYTES = 1024 * 1024;
const BINARY_SNIFF_BYTES = 8000;

/** `"b/t\303\251st\t.txt"` → `b/tést\t.txt`: git's C quoting of unusual paths. */
export function unquote(path: string): string {
  if (!path.startsWith('"') || !path.endsWith('"') || path.length < 2) return path;
  const bytes: number[] = [];
  const escapes: Record<string, number> = { a: 7, b: 8, t: 9, n: 10, v: 11, f: 12, r: 13, '"': 34, "\\": 92 };
  const body = path.slice(1, -1);
  for (let i = 0; i < body.length; i++) {
    const c = body[i] ?? "";
    if (c !== "\\") {
      bytes.push(...Buffer.from(c, "utf8"));
      continue;
    }
    const next = body[i + 1] ?? "";
    const octal = /^[0-7]{3}/.exec(body.slice(i + 1, i + 4));
    if (octal) {
      bytes.push(parseInt(octal[0], 8));
      i += 3;
    } else {
      bytes.push(escapes[next] ?? next.charCodeAt(0));
      i += 1;
    }
  }
  return Buffer.from(bytes).toString("utf8");
}

/** `--- a/x`, `+++ b/x`: the path without its prefix, or undefined for /dev/null. */
function headerPath(rest: string): string | undefined {
  if (rest === "/dev/null") return undefined;
  // git ends an unquoted name that has a space with a tab.
  const path = unquote(rest.startsWith('"') ? rest : rest.replace(/\t$/, ""));
  return path.slice(2);
}

/** Reads `git diff -U0` output one line at a time, so it can be fed while git still writes. */
export class DiffParser {
  readonly files: ChangedFile[] = [];
  private file?: ChangedFile;
  private oldPath?: string;
  private oldLine = 0;
  private newLine = 0;
  /** Lines left in the current hunk, so a `--- x` line inside it is not taken for a header. */
  private oldLeft = 0;
  private newLeft = 0;

  push(raw: string): void {
    const line = raw.endsWith("\r") ? raw.slice(0, -1) : raw;
    if (this.oldLeft > 0 || this.newLeft > 0) {
      const text = line.slice(1);
      if (line.startsWith("-")) {
        this.file?.lines.push({ side: "deleted", line: this.oldLine++, text });
        this.oldLeft--;
        return;
      }
      if (line.startsWith("+")) {
        this.file?.lines.push({ side: "added", line: this.newLine++, text });
        this.newLeft--;
        return;
      }
    }
    if (line.startsWith("\\")) return; // \ No newline at end of file
    if (line.startsWith("diff --git ")) {
      this.file = undefined;
      this.oldPath = undefined;
      this.oldLeft = this.newLeft = 0;
    } else if (line.startsWith("--- ")) {
      this.oldPath = headerPath(line.slice(4));
    } else if (line.startsWith("+++ ")) {
      const repoPath = headerPath(line.slice(4)) ?? this.oldPath;
      if (repoPath === undefined) return;
      this.file = { repoPath, lines: [] };
      this.files.push(this.file);
    } else if (line.startsWith("@@ ")) {
      const hunk = /^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@/.exec(line);
      if (!hunk) return;
      this.oldLine = Number(hunk[1]);
      this.oldLeft = hunk[2] === undefined ? 1 : Number(hunk[2]);
      this.newLine = Number(hunk[3]);
      this.newLeft = hunk[4] === undefined ? 1 : Number(hunk[4]);
    }
  }
}

export function parseDiff(output: string): ChangedFile[] {
  const parser = new DiffParser();
  const lines = output.split("\n");
  if (lines.at(-1) === "") lines.pop();
  for (const line of lines) parser.push(line);
  return parser.files.filter((f) => f.lines.length > 0);
}

/** Streams `git diff -U0` from `sha` to the working tree, stopping once `budget` characters have been read. */
function diffSince(root: string, sha: string, budget: number): Promise<{ files: ChangedFile[]; truncated: boolean }> {
  return new Promise((resolve, reject) => {
    const args = [
      "-c", "core.fsmonitor=false", "-c", "core.quotepath=false",
      "diff", "-U0", "-M", "--no-color", "--no-ext-diff", "--no-textconv", "--no-relative",
      "--src-prefix=a/", "--dst-prefix=b/", sha, "--",
    ];
    const child = spawn("git", args, { cwd: root, stdio: ["ignore", "pipe", "pipe"] });
    const parser = new DiffParser();
    let rest = "";
    let read = 0;
    let truncated = false;
    let stderr = "";
    child.stdout.setEncoding("utf8");
    child.stderr.setEncoding("utf8");
    child.stderr.on("data", (chunk: string) => (stderr += chunk));
    child.stdout.on("data", (chunk: string) => {
      if (truncated) return;
      read += chunk.length;
      const lines = (rest + chunk).split("\n");
      rest = lines.pop() ?? "";
      for (const line of lines) parser.push(line);
      if (read > budget) {
        truncated = true;
        child.kill();
      }
    });
    child.on("error", reject);
    child.on("close", (code) => {
      if (!truncated && rest) parser.push(rest);
      if (!truncated && code !== 0) return reject(new Error(`git diff: ${stderr.trim() || `exit ${code}`}`));
      resolve({ files: parser.files.filter((f) => f.lines.length > 0), truncated });
    });
  });
}

/** An untracked file's lines, all added; undefined for a binary file (a NUL byte, as git decides). */
async function untrackedLines(path: string): Promise<ChangedLine[] | undefined> {
  const bytes = await readFile(path);
  if (bytes.subarray(0, BINARY_SNIFF_BYTES).includes(0)) return undefined;
  const lines = bytes.toString("utf8").split("\n");
  if (lines.at(-1) === "") lines.pop();
  return lines.map((text, i) => ({ side: "added", line: i + 1, text: text.endsWith("\r") ? text.slice(0, -1) : text }));
}

/** Every line added or deleted from `sha` to the working tree, untracked files included. */
export async function changedLines(
  root: string,
  sha: string,
  untracked: readonly string[],
  budget = BUDGET_CHARS,
): Promise<ChangedLines> {
  const diff = await diffSince(root, sha, budget);
  const files = diff.files;
  const notes: string[] = [];
  let left = budget;
  for (const file of files) for (const line of file.lines) left -= line.text.length;
  let tooBig = 0;
  let unread = 0;
  for (const repoPath of untracked) {
    if (diff.truncated || left <= 0) {
      unread++;
      continue;
    }
    const path = join(root, repoPath);
    try {
      const { size } = await stat(path);
      if (size > UNTRACKED_MAX_BYTES) {
        tooBig++;
        continue;
      }
      const lines = await untrackedLines(path);
      if (!lines?.length) continue;
      files.push({ repoPath, lines });
      left -= size;
    } catch {
      // Deleted since git listed it.
    }
  }
  if (diff.truncated || unread) notes.push(`Diff too large: searched the first ${files.length} ${files.length === 1 ? "file" : "files"}.`);
  if (tooBig) notes.push(`Skipped ${tooBig} untracked ${tooBig === 1 ? "file" : "files"} over 1 MB.`);
  return { files, notes };
}
