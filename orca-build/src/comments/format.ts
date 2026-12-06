// The Markdown that "Copy Comments for AI" puts on the clipboard, and the words around it. No `vscode` import.
import type { CommentRecord } from "./store";

export interface CopyContext {
  /** `owner/repo`, or the folder's name when there is no origin. */
  readonly repository: string;
  /** The branch, or the short commit when detached. */
  readonly branch: string;
  /** The diff base's name (`origin/main (PR base)`) when Diff is on and resolved. */
  readonly base: string | undefined;
}

export const OUTDATED_NOTE = "This code changed after the comment was added; below is the code as it was then.";

/** `owner/repo` from an origin URL (https, ssh or scp-like), or undefined when it has no such path. */
export function repositoryName(url: string): string | undefined {
  const path = url.trim().replace(/\.git$/, "").replace(/\/+$/, "");
  return /([^/:]+)\/([^/:]+)$/.exec(path)?.slice(1, 3).join("/");
}

/** A fenced code block whose fence is longer than any run of backticks in the code. */
export function fence(code: readonly string[], language = ""): string {
  const longest = Math.max(0, ...code.join("\n").match(/`+/g)?.map((run) => run.length) ?? []);
  const marks = "`".repeat(Math.max(3, longest + 1));
  return `${marks}${language}\n${code.join("\n")}\n${marks}`;
}

/** The info string for a file's code block: its extension, which most Markdown renderers know. */
export function languageOf(path: string): string {
  const ext = /\.([A-Za-z0-9]+)$/.exec(path.slice(path.lastIndexOf("/") + 1))?.[1];
  return ext ? ext.toLowerCase() : "";
}

/** `path:12` or `path:12-14`, 1-based. */
export function location(record: Pick<CommentRecord, "path" | "start" | "end">): string {
  const lines = record.start === record.end ? `${record.start + 1}` : `${record.start + 1}-${record.end + 1}`;
  return `${record.path}:${lines}`;
}

const plural = (n: number) => `${n} ${n === 1 ? "comment" : "comments"} for AI`;

/** `3 comments for AI · 1 outdated`, or undefined when there are none. */
export function countText(total: number, outdated: number): string | undefined {
  if (total === 0) return undefined;
  return outdated ? `${plural(total)} · ${outdated} outdated` : plural(total);
}

export interface Copied {
  readonly markdown: string;
  readonly count: number;
  readonly outdated: number;
}

/** Comments sorted by path then line, each with the code it was written on; outdated ones say so. */
export function formatComments(context: CopyContext, records: readonly CommentRecord[], includeOutdated: boolean): Copied {
  const chosen = records
    .filter((r) => includeOutdated || !r.outdated)
    .sort((a, b) => (a.path < b.path ? -1 : a.path > b.path ? 1 : a.start - b.start || a.end - b.end));
  const header = [
    "# Comments for AI",
    "",
    `Repository: ${context.repository}`,
    `Branch: ${context.branch}`,
    ...(context.base ? [`Diff base: ${context.base}`] : []),
    "",
    "Line numbers are 1-based and refer to the working tree.",
  ].join("\n");
  const sections = chosen.map((r) =>
    [
      `### ${location(r)}${r.outdated ? " (Outdated)" : ""}`,
      ...(r.outdated ? [OUTDATED_NOTE] : []),
      fence(r.code, languageOf(r.path)),
      r.body.trim(),
    ].join("\n\n"),
  );
  return {
    markdown: `${[header, ...sections].join("\n\n")}\n`,
    count: chosen.length,
    outdated: chosen.filter((r) => r.outdated).length,
  };
}

/** The message after copying. */
export function copiedMessage(copied: Copied, excludedOutdated: number): string {
  if (copied.count === 0) {
    return excludedOutdated
      ? `No comments for AI to copy (${excludedOutdated} outdated excluded).`
      : "No comments for AI to copy.";
  }
  return `Copied ${plural(copied.count)}${copied.outdated ? ` (${copied.outdated} outdated)` : ""}.`;
}
