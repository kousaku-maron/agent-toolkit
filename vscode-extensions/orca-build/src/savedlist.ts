// The last list that loaded completely, kept in a file so the view can show it before the first load ends.
// A file, not globalState: every globalState save is broadcast to all windows (see globalrecords.ts).
// No `vscode` import.
import { readFileSync } from "node:fs";
import { mkdir, rename, writeFile } from "node:fs/promises";
import { dirname } from "node:path";
import type { PrGroup } from "./list";

const VERSION = 1;

const isRecord = (v: unknown): v is Record<string, unknown> => typeof v === "object" && v !== null;
const isString = (v: unknown): v is string => typeof v === "string";

function isItem(v: unknown): boolean {
  if (!isRecord(v) || !isString(v.path) || !isRecord(v.pr)) return false;
  const { number, title, url, state, branch } = v.pr;
  return typeof number === "number" && isString(title) && isString(url) && (state === "open" || state === "draft") && isString(branch);
}

function isGroup(v: unknown): v is PrGroup {
  if (!isRecord(v) || !isString(v.key) || !isString(v.repo) || !isString(v.host) || !Array.isArray(v.items)) return false;
  return v.items.every(isItem);
}

/** The boundary parse: anything that is not a current-version file of groups gives `[]`. */
export function readSavedList(file: string): readonly PrGroup[] {
  try {
    const parsed: unknown = JSON.parse(readFileSync(file, "utf8"));
    if (!isRecord(parsed) || parsed.version !== VERSION || !Array.isArray(parsed.groups)) return [];
    return parsed.groups.every(isGroup) ? parsed.groups : [];
  } catch {
    return [];
  }
}

/** Writes the list atomically, skips a list equal to the last written one, and keeps one write in flight (latest wins). Errors are swallowed: this is a cache. */
export class SavedList {
  private written = "";
  private pending: string | undefined;
  private writing = false;

  constructor(private readonly file: string) {}

  save(groups: readonly PrGroup[]): void {
    const json = JSON.stringify({ version: VERSION, groups });
    if (json === this.written) return;
    this.pending = json;
    if (!this.writing) void this.drain();
  }

  private async drain(): Promise<void> {
    this.writing = true;
    try {
      while (this.pending !== undefined) {
        const json = this.pending;
        this.pending = undefined;
        if (json === this.written) continue;
        try {
          await mkdir(dirname(this.file), { recursive: true });
          const temp = `${this.file}.${process.pid}.tmp`;
          await writeFile(temp, json);
          await rename(temp, this.file);
          this.written = json;
        } catch {
          // Not saved this time; the next successful load tries again.
        }
      }
    } finally {
      this.writing = false;
    }
  }
}
