// What this extension keeps in globalState, as entries that are merged one by one. No `vscode` import.
//
// VS Code keeps the globalState of an extension as one value, and tells every window about each save,
// the window that saved included. That notice arrives some 200 ms later and replaces the window's copy, so
// a value saved meanwhile, under any key, is gone until its own notice arrives. A save made in that gap, or
// by another window that has not heard yet, stores the old copy of all other keys for good. So a window
// remembers every entry it has seen, reads through that, saves all keys at once, and later looks whether its
// save is still there.
import type { Memento } from "./collapsed";

/** When a window looks at what became of its save: well after the notices about it. */
export const CHECK_AFTER_MS = 1000;

export interface GlobalRecords<T> {
  /** Every entry by its ID. */
  read(): ReadonlyMap<string, T>;
  set(id: string, entry: T): Promise<void>;
}

interface Table {
  readonly key: string;
  read(): ReadonlyMap<string, unknown>;
  /** Whether the stored value lacks an entry this window knows, or has another version of it. */
  lost(): boolean;
}

export class GlobalStore {
  private readonly tables: Table[] = [];
  private check: NodeJS.Timeout | undefined;

  constructor(private readonly memento: Memento) {}

  /**
   * The entries stored under one key. `parse` drops what is malformed. Of two versions of an entry the greater
   * by `compare` is kept, in every window.
   */
  open<T>(key: string, parse: (stored: unknown) => readonly [string, T][], compare: (a: T, b: T) => number): GlobalRecords<T> {
    const known = new Map<string, T>();
    const stored = () => parse(this.memento.get<unknown>(key, undefined));
    const add = (id: string, entry: T) => {
      const mine = known.get(id);
      // Equal versions with other contents: any choice will do that is the same in all windows.
      if (mine === undefined || (compare(entry, mine) || (JSON.stringify(entry) > JSON.stringify(mine) ? 1 : -1)) > 0) known.set(id, entry);
    };
    const read = () => {
      for (const [id, entry] of stored()) add(id, entry);
      return known;
    };
    const lost = () => {
      const now = new Map(stored());
      return [...read()].some(([id, entry]) => JSON.stringify(now.get(id)) !== JSON.stringify(entry));
    };
    this.tables.push({ key, read, lost });
    return {
      read,
      set: async (id, entry) => {
        add(id, entry);
        await this.save();
      },
    };
  }

  private async save(): Promise<void> {
    clearTimeout(this.check);
    this.check = setTimeout(() => {
      if (this.tables.some((t) => t.lost())) void this.save();
    }, CHECK_AFTER_MS);
    await Promise.all(this.tables.map((t) => this.memento.update(t.key, Object.fromEntries(t.read()))));
  }
}

/** The fields of a stored object; none if it is anything else. */
export function entriesOf(stored: unknown): [string, unknown][] {
  return typeof stored === "object" && stored !== null && !Array.isArray(stored) ? Object.entries(stored) : [];
}
