// Loads the tree from orca and tells listeners when it changed. No `vscode` import.
import type { RepoNode } from "./model";
import { OrcaNotFoundError } from "./orca";

export interface TreeSource {
  loadTree(): Promise<RepoNode[]>;
}

/** Shown instead of rows: a failed load, or "no repositories". */
export interface Message {
  readonly kind: "error" | "empty";
  readonly text: string;
}

export interface Snapshot {
  readonly nodes: readonly RepoNode[];
  readonly message: Message | undefined;
  /** True from construction until the first load settles (success or failure). */
  readonly loading: boolean;
}

export class SessionsStore {
  private snapshot: Snapshot = { nodes: [], message: undefined, loading: true };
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
      const nodes = await this.source.loadTree();
      next = {
        nodes,
        message: nodes.length === 0 ? { kind: "empty", text: "Orca にリポジトリがありません。Orca でリポジトリを追加してください。" } : undefined,
        loading: false,
      };
    } catch (error) {
      next = {
        nodes: [],
        message: {
          kind: "error",
          text:
            error instanceof OrcaNotFoundError
              ? `orca コマンドが見つかりません（${error.command}）。設定 orcaBuild.orcaPath に orca の絶対パスを入れてください。`
              : `Orca を読めませんでした: ${error instanceof Error ? error.message : String(error)}`,
        },
        loading: false,
      };
    }
    // Ages ("3m") change every minute, so the minute is part of the signature.
    const signature = JSON.stringify([next, Math.floor(Date.now() / 60_000)]);
    if (signature === this.signature) return;
    this.signature = signature;
    this.snapshot = next;
    for (const listener of this.listeners) listener(next);
  }
}
