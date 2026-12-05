// What the UI shows as Viewed: a copy of the pull request's per-file viewerViewedState on GitHub,
// changed first on a click (optimistic) and caught up by reading GitHub again. No `vscode` import.
import type { FileViewedState, GitHub, PullRequest } from "./github";

export type FolderViewed =
  | { readonly kind: "loading" }
  | { readonly kind: "no-pr" }
  | { readonly kind: "error"; readonly message: string }
  | { readonly kind: "pr"; readonly pr: PullRequest; readonly files: ReadonlyMap<string, FileViewedState> };

/** Which way a write reached GitHub. */
export type Route = "GitHub Pull Requests" | "gh";

export type Writer = (root: string, pr: PullRequest, paths: readonly string[], viewed: boolean) => Promise<Route>;

/** The PR is looked up again after this long even when the branch stays. */
const LOOKUP_TTL_MS = 60_000;

const LOADING: FolderViewed = { kind: "loading" };

interface PathWrites {
  /** Writes started and not finished. */
  pending: number;
  /** Clock at the start of the latest write. */
  started: number;
  /** Clock when the latest write finished. */
  finished: number;
}

interface Entry {
  state: FolderViewed;
  /** The last PR lookup: the branch it was for, when, and its answer. */
  lookup?: { readonly head: string; readonly at: number; readonly pr: PullRequest | undefined };
  reading?: Promise<void>;
  readonly writes: Map<string, PathWrites>;
}

export class ViewedCache {
  private readonly entries = new Map<string, Entry>();
  private readonly listeners = new Set<() => void>();
  /** Orders reads against writes. */
  private clock = 0;

  constructor(
    private readonly github: GitHub,
    private readonly write: Writer,
    private readonly now: () => number = Date.now,
  ) {}

  /** `folder` is the workspace folder's URI string (FolderDiff.key). */
  state(folder: string): FolderViewed {
    return this.entries.get(folder)?.state ?? LOADING;
  }

  /** "viewed" | "unviewed" for a file in the PR (DISMISSED counts as unviewed), undefined when not in the PR or no PR. */
  fileState(folder: string, repoPath: string): "viewed" | "unviewed" | undefined {
    const state = this.state(folder);
    const file = state.kind === "pr" ? state.files.get(repoPath) : undefined;
    return file === undefined ? undefined : file === "VIEWED" ? "viewed" : "unviewed";
  }

  onChange(listener: () => void): { dispose(): void } {
    this.listeners.add(listener);
    return { dispose: () => this.listeners.delete(listener) };
  }

  /**
   * Re-reads GitHub. Concurrent calls for one folder share the in-flight read. `lookUpPr` forces the
   * PR lookup; otherwise the PR is looked up again when the branch changed or after 60 s.
   */
  refresh(folder: string, root: string, options: { lookUpPr?: boolean } = {}): Promise<void> {
    const entry = this.entry(folder);
    entry.reading ??= this.read(folder, entry, root, options.lookUpPr ?? false).finally(() => (entry.reading = undefined));
    return entry.reading;
  }

  /**
   * Changes the cache and tells listeners before the writer runs; when the branch changed since the last
   * read or the writer fails, puts back the previous states of the paths no later write touched, tells
   * listeners, rethrows, and reads GitHub again. Only paths in
   * the PR are written; undefined when nothing was.
   */
  async set(folder: string, root: string, paths: readonly string[], viewed: boolean): Promise<Route | undefined> {
    const entry = this.entries.get(folder);
    const state = entry?.state;
    if (!entry || state?.kind !== "pr") return undefined;
    const targets = [...new Set(paths)].filter((p) => state.files.has(p));
    if (!targets.length) return undefined;
    const previous = new Map(targets.map((p) => [p, state.files.get(p)!]));
    const files = new Map(state.files);
    for (const p of targets) files.set(p, viewed ? "VIEWED" : "UNVIEWED");
    entry.state = { ...state, files };
    const started = ++this.clock;
    const writes = targets.map((p) => {
      const w = entry.writes.get(p) ?? { pending: 0, started: 0, finished: 0 };
      entry.writes.set(p, w);
      w.pending++;
      w.started = started;
      return w;
    });
    this.fire();
    let failed = false;
    try {
      // A checkout since the last read means state.pr may be the old branch's PR.
      if ((await this.github.head(root)) !== entry.lookup?.head) throw new Error("The branch changed. Try again once Viewed is read again.");
      return await this.write(root, state.pr, targets, viewed);
    } catch (error) {
      failed = true;
      const now = entry.state;
      if (this.entries.get(folder) === entry && now.kind === "pr" && now.pr.id === state.pr.id) {
        const reverted = new Map(now.files);
        targets.forEach((p, i) => {
          if (writes[i]!.started === started && reverted.has(p)) reverted.set(p, previous.get(p)!);
        });
        entry.state = { ...now, files: reverted };
        this.fire();
      }
      throw error;
    } finally {
      const finished = ++this.clock;
      for (const w of writes) {
        w.pending--;
        w.finished = finished;
      }
      // The revert is a guess (an earlier write may have failed too, or gh wrote some paths); GitHub settles it.
      if (failed) {
        // A read already in flight began before this write ended and keeps the guess; read after it.
        void Promise.resolve(entry.reading)
          .then(() => this.refresh(folder, root))
          .catch(() => undefined);
      }
    }
  }

  forget(folder: string): void {
    if (this.entries.delete(folder)) this.fire();
  }

  private entry(folder: string): Entry {
    let entry = this.entries.get(folder);
    if (!entry) this.entries.set(folder, (entry = { state: LOADING, writes: new Map() }));
    return entry;
  }

  private async read(folder: string, entry: Entry, root: string, lookUpPr: boolean): Promise<void> {
    const started = ++this.clock;
    let next: FolderViewed;
    try {
      const head = await this.github.head(root);
      let lookup = entry.lookup;
      if (lookUpPr || !lookup || lookup.head !== head || this.now() - lookup.at >= LOOKUP_TTL_MS) {
        lookup = { head, at: this.now(), pr: await this.github.pullRequest(root) };
      }
      const pr = lookup.pr;
      const files = pr && (await this.github.files(root, pr));
      if (this.entries.get(folder) !== entry) return;
      entry.lookup = lookup;
      next = pr && files ? { kind: "pr", pr, files: this.merge(entry, pr, files, started) } : { kind: "no-pr" };
    } catch (error) {
      if (this.entries.get(folder) !== entry) return;
      // A failed read keeps what GitHub said last, so a dropped connection does not clear the ✓.
      if (entry.state.kind === "pr") return;
      next = { kind: "error", message: error instanceof Error ? error.message : String(error) };
    }
    if (sameState(entry.state, next)) return;
    entry.state = next;
    this.fire();
  }

  /** The read's states, except for paths with a write in flight or finished after the read started. */
  private merge(entry: Entry, pr: PullRequest, read: ReadonlyMap<string, FileViewedState>, started: number): ReadonlyMap<string, FileViewedState> {
    const cached = entry.state.kind === "pr" && entry.state.pr.id === pr.id ? entry.state.files : undefined;
    if (!cached) return read;
    const files = new Map(read);
    for (const [path, w] of entry.writes) {
      const own = cached.get(path);
      if ((w.pending > 0 || w.finished > started) && own !== undefined && files.has(path)) files.set(path, own);
    }
    return files;
  }

  private fire(): void {
    for (const listener of this.listeners) listener();
  }
}

function sameState(a: FolderViewed, b: FolderViewed): boolean {
  if (a.kind !== b.kind) return false;
  if (a.kind === "error" && b.kind === "error") return a.message === b.message;
  if (a.kind === "pr" && b.kind === "pr") {
    return a.pr.id === b.pr.id && a.files.size === b.files.size && [...a.files].every(([p, s]) => b.files.get(p) === s);
  }
  return true;
}
