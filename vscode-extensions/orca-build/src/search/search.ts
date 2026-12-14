// Searches the changed lines. No `vscode` import.
import type { Range, SearchFile, SearchMatch, SearchQuery, SearchResults } from "../changes/protocol";
import type { ChangedFile } from "./diff";

export const RESULT_LIMIT = 1000;
/** Longer lines are cut around their first match before they reach the webview. */
const SHOWN_CHARS = 240;
const SHOWN_BEFORE = 12;
const RANGES_PER_LINE = 50;
const LINES_PER_SLICE = 5000;

export function compile(query: SearchQuery): RegExp | { error: string } {
  const source = query.regex ? query.query : query.query.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  try {
    return new RegExp(source, query.matchCase ? "g" : "gi");
  } catch (error) {
    return { error: error instanceof Error ? error.message : String(error) };
  }
}

function matchRanges(pattern: RegExp, text: string): Range[] {
  const ranges: Range[] = [];
  pattern.lastIndex = 0;
  for (let m = pattern.exec(text); m && ranges.length < RANGES_PER_LINE; m = pattern.exec(text)) {
    if (m[0].length === 0) {
      pattern.lastIndex++;
      continue;
    }
    ranges.push([m.index, m.index + m[0].length]);
  }
  return ranges;
}

/**
 * Cuts a line to a window that starts a little before its first match, so the match stays in view in
 * a narrow section; indentation before the window is dropped. Moves the ranges with it.
 */
export function clip(text: string, ranges: readonly Range[]): { text: string; ranges: Range[] } {
  const first = ranges[0]?.[0] ?? 0;
  const indent = /^\s*/.exec(text)?.[0].length ?? 0;
  const start = first - indent > SHOWN_BEFORE ? first - SHOWN_BEFORE : Math.min(indent, first);
  const end = Math.min(text.length, start + SHOWN_CHARS);
  const prefix = start > indent ? "…" : "";
  const shift = prefix.length - start;
  return {
    text: prefix + text.slice(start, end) + (end < text.length ? "…" : ""),
    ranges: ranges
      .filter(([s, e]) => e > start && s < end)
      .map(([s, e]): Range => [Math.max(s, start) + shift, Math.min(e, end) + shift]),
  };
}

const nextTick = () => new Promise<void>((resolve) => setImmediate(resolve));

/**
 * Matching lines grouped by file, up to `limit` lines. Gives the event loop a turn every few
 * thousand lines, and returns undefined once `stale()` says a newer search replaced this one.
 */
export async function search(
  files: readonly ChangedFile[],
  query: SearchQuery,
  stale: () => boolean = () => false,
  limit = RESULT_LIMIT,
): Promise<SearchResults | undefined> {
  if (!query.query) return { kind: "idle" };
  const pattern = compile(query);
  if ("error" in pattern) return { kind: "error", message: pattern.error };
  const found: SearchFile[] = [];
  let total = 0;
  let scanned = 0;
  for (const file of files) {
    const matches: SearchMatch[] = [];
    for (const line of file.lines) {
      if (++scanned % LINES_PER_SLICE === 0) {
        await nextTick();
        if (stale()) return undefined;
      }
      if (line.side === "deleted" && !query.includeDeleted) continue;
      const ranges = matchRanges(pattern, line.text);
      const first = ranges[0];
      if (!first) continue;
      if (total === limit) {
        if (matches.length) found.push({ repoPath: file.repoPath, matches });
        return { kind: "results", files: found, total, truncated: true, notes: [] };
      }
      total++;
      matches.push({ side: line.side, line: line.line, column: first, ...clip(line.text, ranges) });
    }
    if (matches.length) found.push({ repoPath: file.repoPath, matches });
  }
  return { kind: "results", files: found, total, truncated: false, notes: [] };
}
