// Which repos the user collapsed, kept across reloads and windows. No `vscode` import.

/** The part of `vscode.Memento` this needs (globalState in the extension). */
export interface Memento {
  get<T>(key: string, defaultValue: T): T;
  update(key: string, value: unknown): Thenable<void>;
}

const KEY = "orcaBuild.collapsedRepos";

/** Repo paths whose sessions are hidden. Everything is expanded by default. */
export class CollapsedRepos {
  constructor(private readonly memento: Memento) {}

  get paths(): ReadonlySet<string> {
    const stored = this.memento.get<unknown>(KEY, []);
    return new Set(Array.isArray(stored) ? stored.filter((p): p is string => typeof p === "string") : []);
  }

  async toggle(path: string): Promise<void> {
    const paths = new Set(this.paths);
    if (!paths.delete(path)) paths.add(path);
    await this.memento.update(KEY, [...paths].sort());
  }
}
