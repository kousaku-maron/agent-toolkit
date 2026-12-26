// Comments for AI, kept per workspace folder in workspaceState: never in the repository, never on
// GitHub. Parsed once when read back. No `vscode` import.
import type { Memento } from "../collapsed";
import type { Anchor } from "./anchor";

const KEY = "reviewDesk.comments";

export interface CommentRecord extends Anchor {
  readonly id: string;
  /** Relative to the repository's top folder, with `/`. */
  readonly path: string;
  readonly body: string;
  /** ISO 8601. */
  readonly created: string;
}

const isLines = (v: unknown): v is string[] => Array.isArray(v) && v.every((l) => typeof l === "string");
const isLine = (v: unknown): v is number => Number.isInteger(v) && (v as number) >= 0;

function parseRecord(v: unknown): CommentRecord | undefined {
  if (typeof v !== "object" || v === null) return undefined;
  const r = v as Record<string, unknown>;
  const { id, path, body, created, start, end, code, before, after, outdated } = r;
  if (typeof id !== "string" || typeof path !== "string" || typeof body !== "string" || typeof created !== "string") return undefined;
  if (!isLine(start) || !isLine(end) || end < start || !isLines(code) || code.length !== end - start + 1) return undefined;
  if (!isLines(before) || !isLines(after) || typeof outdated !== "boolean") return undefined;
  return { id, path, body, created, start, end, code, before, after, outdated };
}

/** Each folder's comments, from what workspaceState returns; anything malformed is dropped. */
export function parseStored(value: unknown): Map<string, CommentRecord[]> {
  const folders = new Map<string, CommentRecord[]>();
  if (typeof value !== "object" || value === null) return folders;
  for (const [folder, list] of Object.entries(value)) {
    const records = Array.isArray(list) ? list.map(parseRecord).filter((r) => r !== undefined) : [];
    if (records.length) folders.set(folder, records);
  }
  return folders;
}

/** Comments by workspace folder URI. Changes apply at once in memory and are then written to the memento. */
export class CommentStore {
  private readonly folders: Map<string, CommentRecord[]>;

  constructor(private readonly memento: Memento) {
    this.folders = parseStored(memento.get<unknown>(KEY, undefined));
  }

  list(folder: string): readonly CommentRecord[] {
    return this.folders.get(folder) ?? [];
  }

  get(folder: string, id: string): CommentRecord | undefined {
    return this.list(folder).find((r) => r.id === id);
  }

  add(folder: string, record: CommentRecord): Thenable<void> {
    return this.set(folder, [...this.list(folder), record]);
  }

  /** Changes a comment that may have been deleted meanwhile (then nothing happens). */
  update(folder: string, id: string, change: Partial<Omit<CommentRecord, "id">>): Thenable<void> {
    return this.set(
      folder,
      this.list(folder).map((r) => (r.id === id ? { ...r, ...change } : r)),
    );
  }

  remove(folder: string, id: string): Thenable<void> {
    return this.set(
      folder,
      this.list(folder).filter((r) => r.id !== id),
    );
  }

  /** Deletes a folder's comments: all of them, or only the outdated ones. */
  removeAll(folder: string, which: "all" | "outdated"): Thenable<void> {
    return this.set(folder, which === "all" ? [] : this.list(folder).filter((r) => !r.outdated));
  }

  private set(folder: string, records: CommentRecord[]): Thenable<void> {
    if (records.length) this.folders.set(folder, records);
    else this.folders.delete(folder);
    return this.memento.update(KEY, Object.fromEntries(this.folders));
  }
}
