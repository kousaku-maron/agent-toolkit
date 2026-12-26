// Loads the worktrees from orca and tells listeners when they changed. No `vscode` import.
import type { RepoNode } from "./model";
import { OrcaNotFoundError } from "./orca";
import { UI } from "./ui-text";

export interface TreeSource {
  loadTree(): Promise<RepoNode[]>;
}

export interface Snapshot {
  readonly nodes: readonly RepoNode[];
  /** Why the last load failed. */
  readonly error: string | undefined;
  /** True from construction until the first load settles (success or failure). */
  readonly loading: boolean;
}

export class WorktreeStore {
  private snapshot: Snapshot = { nodes: [], error: undefined, loading: true };
  private signature = "";
  private inFlight: Promise<void> | undefined;
  private readonly listeners = new Set<(s: Snapshot) => void>();

  constructor(private source: TreeSource) {}

  get current(): Snapshot {
    return this.snapshot;
  }

  setSource(source: TreeSource): void {
    this.source = source;
  }

  onChange(listener: (s: Snapshot) => void): { dispose(): void } {
    this.listeners.add(listener);
    return { dispose: () => this.listeners.delete(listener) };
  }

  /** Reloads from orca. Concurrent calls share one run. */
  refresh(): Promise<void> {
    this.inFlight ??= this.load().finally(() => (this.inFlight = undefined));
    return this.inFlight;
  }

  private async load(): Promise<void> {
    let next: Snapshot;
    try {
      next = { nodes: await this.source.loadTree(), error: undefined, loading: false };
    } catch (error) {
      const text =
        error instanceof OrcaNotFoundError
          ? UI.orcaNotFound(error.command)
          : UI.cannotRead(error instanceof Error ? error.message : String(error));
      next = { nodes: [], error: text, loading: false };
    }
    const signature = JSON.stringify(next);
    if (signature === this.signature) return;
    this.signature = signature;
    this.snapshot = next;
    for (const listener of this.listeners) listener(next);
  }
}
