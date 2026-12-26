// "Viewed" marks: per workspace folder, repo-relative path → hash of the file when it was marked.
// A mark holds only while the file still has that hash. No `vscode` import, so unit tests cover it.
import { createHash } from "node:crypto";
import { readFile } from "node:fs/promises";
import { join } from "node:path";

/** The hash of a file that does not exist (a file deleted in the diff can be marked Viewed). */
export const ABSENT = "absent";

/** sha256 of the file's bytes in hex, or ABSENT. */
export type FileHash = string;

export type Records = Readonly<Record<string, FileHash>>;

/** The part of `vscode.Memento` used here. */
export interface Memento {
  get(key: string): unknown;
  update(key: string, value: unknown): PromiseLike<void>;
}

const STATE_KEY = "reviewDesk.viewed";

export async function hashFile(path: string): Promise<FileHash> {
  try {
    return createHash("sha256").update(await readFile(path)).digest("hex");
  } catch {
    return ABSENT;
  }
}

const isHash = (value: unknown): value is FileHash =>
  value === ABSENT || (typeof value === "string" && /^[0-9a-f]{64}$/.test(value));

/** Reads one folder's stored records back, dropping anything that is not a path → hash. */
export function parseRecords(value: unknown): Records {
  if (typeof value !== "object" || value === null) return {};
  return Object.fromEntries(Object.entries(value).filter((entry): entry is [string, FileHash] => entry[0] !== "" && isHash(entry[1])));
}

export class ViewedMarks {
  private readonly listeners = new Set<() => void>();

  constructor(private readonly memento: Memento) {}

  onChange(listener: () => void): { dispose(): void } {
    this.listeners.add(listener);
    return { dispose: () => this.listeners.delete(listener) };
  }

  /** `folder` is the workspace folder's URI, `root` the repository's top folder. */
  records(folder: string): Records {
    return parseRecords(this.all()[folder]);
  }

  isViewed(folder: string, repoPath: string): boolean {
    return repoPath in this.records(folder);
  }

  async mark(folder: string, root: string, repoPaths: readonly string[]): Promise<void> {
    const hashes = await Promise.all(repoPaths.map(async (p) => [p, await hashFile(join(root, p))] as const));
    await this.write(folder, { ...this.records(folder), ...Object.fromEntries(hashes) });
  }

  async unmark(folder: string, repoPaths: readonly string[]): Promise<void> {
    const records = { ...this.records(folder) };
    for (const p of repoPaths) delete records[p];
    await this.write(folder, records);
  }

  /**
   * Drops marks whose file no longer has the marked hash, and marks of absent files that left the diff
   * (`changed`: repo paths changed since the base). Safe to run anytime, also next to mark and unmark:
   * only a record still holding the hash that was checked is dropped.
   */
  async verify(folder: string, root: string, changed: ReadonlySet<string>): Promise<void> {
    const checked = await Promise.all(
      Object.entries(this.records(folder)).map(async ([p, hash]) => ({ p, hash, now: await hashFile(join(root, p)) })),
    );
    const stale = checked.filter(({ p, hash, now }) => now !== hash || (now === ABSENT && !changed.has(p)));
    if (!stale.length) return;
    const records = { ...this.records(folder) };
    for (const { p, hash } of stale) if (records[p] === hash) delete records[p];
    await this.write(folder, records);
  }

  private all(): Record<string, unknown> {
    const all = this.memento.get(STATE_KEY);
    return typeof all === "object" && all !== null ? (all as Record<string, unknown>) : {};
  }

  private async write(folder: string, records: Records): Promise<void> {
    const all = { ...this.all() };
    delete all[folder];
    if (Object.keys(records).length) all[folder] = records;
    const done = this.memento.update(STATE_KEY, all);
    for (const listener of this.listeners) listener();
    await done;
  }
}
