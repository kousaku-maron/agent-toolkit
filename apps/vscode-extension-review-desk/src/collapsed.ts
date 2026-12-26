// Which repos the user collapsed, kept across reloads and windows. No `vscode` import.
import { entriesOf, type GlobalRecords, type GlobalStore } from "./globalrecords";

/** The part of `vscode.Memento` this needs (globalState in the extension). */
export interface Memento {
  get<T>(key: string, defaultValue: T): T;
  update(key: string, value: unknown): Thenable<void>;
}

const KEY = "reviewDesk.collapsedRepos";

/** The last click on a repo. Expanded repos stay stored, so that an older collapse does not come back. */
interface Toggle {
  readonly collapsed: boolean;
  readonly at: number;
}

function parse(stored: unknown): [string, Toggle][] {
  return entriesOf(stored).filter((e): e is [string, Toggle] => {
    const v = e[1] as Partial<Toggle> | null;
    return typeof v?.collapsed === "boolean" && typeof v.at === "number";
  });
}

/** Keys of the GitHub repositories whose PRs are hidden. Everything is expanded by default. */
export class CollapsedRepos {
  private readonly toggles: GlobalRecords<Toggle>;

  constructor(
    store: GlobalStore,
    private readonly now: () => number = Date.now,
  ) {
    this.toggles = store.open(KEY, parse, (a, b) => a.at - b.at);
  }

  get keys(): ReadonlySet<string> {
    return new Set([...this.toggles.read()].filter(([, t]) => t.collapsed).map(([key]) => key));
  }

  async toggle(key: string): Promise<void> {
    const last = this.toggles.read().get(key);
    // Always later than the click it replaces, also when the clock was set back.
    await this.toggles.set(key, { collapsed: !last?.collapsed, at: Math.max(this.now(), (last?.at ?? 0) + 1) });
  }
}
