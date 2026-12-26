// Where a comment's lines are now, like GitHub's outdated comments. No `vscode` import.

/** Lines kept above and below the commented code, to choose between copies of it. */
const CONTEXT_LINES = 3;

/** What a comment remembers about the lines it was written on. Lines are 0-based and inclusive. */
export interface Anchor {
  /** Last known lines. */
  readonly start: number;
  readonly end: number;
  /** The lines from start to end when the comment was written. */
  readonly code: readonly string[];
  /** Up to CONTEXT_LINES lines above and below them. */
  readonly before: readonly string[];
  readonly after: readonly string[];
  /** Once outdated, always outdated (as on GitHub). */
  readonly outdated: boolean;
}

export type Resolved = { readonly kind: "current"; readonly start: number; readonly end: number } | { readonly kind: "outdated" };

const OUTDATED: Resolved = { kind: "outdated" };

/** Splits a file the way an editor numbers its lines. */
export function splitLines(text: string): string[] {
  return text.split(/\r\n|\r|\n/);
}

/** The anchor for a comment on lines start..end of `lines`. */
export function capture(lines: readonly string[], start: number, end: number): Omit<Anchor, "outdated"> {
  return {
    start,
    end,
    code: lines.slice(start, end + 1),
    before: lines.slice(Math.max(0, start - CONTEXT_LINES), start),
    after: lines.slice(end + 1, end + 1 + CONTEXT_LINES),
  };
}

function codeAt(lines: readonly string[], code: readonly string[], at: number): boolean {
  return code.every((line, i) => lines[at + i] === line);
}

/** How many of the remembered lines around the code are still around the copy at `at`. */
function contextScore(lines: readonly string[], anchor: Anchor, at: number): number {
  const above = anchor.before.filter((line, i) => lines[at - anchor.before.length + i] === line).length;
  const below = anchor.after.filter((line, i) => lines[at + anchor.code.length + i] === line).length;
  return above + below;
}

/**
 * The comment's lines in the file as it is now (`undefined` when the file is gone): among the copies of the
 * code, the one whose surroundings match best, then the one closest to where it was. Short lines such as
 * `}` repeat, so the old position gets no head start. No copy of the code, or only copies with none of the
 * remembered surroundings, means the code changed: outdated.
 */
export function resolve(anchor: Anchor, lines: readonly string[] | undefined): Resolved {
  if (anchor.outdated || !lines) return OUTDATED;
  const span = anchor.code.length;
  const hasContext = anchor.before.length + anchor.after.length > 0;
  let best: { start: number; score: number; distance: number } | undefined;
  for (let start = 0; start + span <= lines.length; start++) {
    if (!codeAt(lines, anchor.code, start)) continue;
    const score = contextScore(lines, anchor, start);
    const distance = Math.abs(start - anchor.start);
    if (!best || score > best.score || (score === best.score && distance < best.distance)) best = { start, score, distance };
  }
  if (!best || (hasContext && best.score === 0)) return OUTDATED;
  return { kind: "current", start: best.start, end: best.start + span - 1 };
}
