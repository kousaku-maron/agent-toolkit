// "Viewed" for files changed since the diff base: the commands, the Explorer check badge, and the
// context keys that offer the commands only for changed files. Marks are dropped by ViewedMarks.verify.
import * as vscode from "vscode";
import type { DiffBaseController } from "../diffbase/controller";
import type { FolderDiff } from "../diffbase/folder";
import type { Change } from "../diffbase/git";
import type { ViewedMarks } from "./store";

/**
 * `resourcePath in <key>` in the menus' when clauses: paths, as object keys. Mark shows for a changed path
 * not in VIEWED_KEY and Unmark for one in it, so marking or unmarking changes one key and the two buttons
 * swap in one update; two keys set one after the other would hide both in between.
 */
const CHANGED_KEY = "reviewDesk.viewed.changed";
const VIEWED_KEY = "reviewDesk.viewed.viewed";

export class ViewedController implements vscode.Disposable {
  /** Changed files shown as Viewed, by URI. */
  private shown = new Set<string>();
  /** The changes each folder's marks were last verified against; a refresh makes a new map. */
  private readonly verified = new WeakMap<FolderDiff, ReadonlyMap<string, Change>>();
  /** The paths last sent for each context key. */
  private readonly contexts = new Map<string, string>();
  private readonly decorationsChanged = new vscode.EventEmitter<vscode.Uri[]>();
  private readonly disposables: vscode.Disposable[] = [];

  constructor(
    private readonly marks: ViewedMarks,
    private readonly diffBase: DiffBaseController,
  ) {
    this.disposables.push(
      this.decorationsChanged,
      vscode.window.registerFileDecorationProvider({
        onDidChangeFileDecorations: this.decorationsChanged.event,
        provideFileDecoration: (uri) => this.decoration(uri),
      }),
      diffBase.onDidChange(() => this.sync()),
      marks.onChange(() => this.sync()),
      vscode.commands.registerCommand("reviewDesk.viewed.mark", (...args: unknown[]) => this.mark(urisOf(args))),
      vscode.commands.registerCommand("reviewDesk.viewed.unmark", (...args: unknown[]) => this.unmark(urisOf(args))),
    );
    this.sync();
  }

  isViewed(uri: vscode.Uri): boolean {
    return this.shown.has(uri.toString());
  }

  /** Of the files changed since the base, how many are Viewed. */
  progress(diff: FolderDiff): { viewed: number; total: number } {
    const changes = [...diff.changes.values()];
    const records = this.marks.records(diff.key);
    return { viewed: changes.filter((c) => c.repoPath in records).length, total: changes.length };
  }

  /** Marks changed files Viewed; other files are left alone. No URIs: the active editor's file. */
  async mark(uris: readonly vscode.Uri[]): Promise<void> {
    await Promise.all(
      [...this.changedByFolder(uris)].map(([diff, paths]) => this.marks.mark(diff.key, diff.paths.root, paths)),
    );
  }

  async unmark(uris: readonly vscode.Uri[]): Promise<void> {
    await Promise.all([...this.changedByFolder(uris)].map(([diff, paths]) => this.marks.unmark(diff.key, paths)));
  }

  decoration(uri: vscode.Uri): vscode.FileDecoration | undefined {
    return this.isViewed(uri) ? new vscode.FileDecoration("✓", "Viewed") : undefined;
  }

  private changedByFolder(uris: readonly vscode.Uri[]): Map<FolderDiff, string[]> {
    const active = vscode.window.activeTextEditor?.document.uri;
    const targets = uris.length ? uris : active ? [active] : [];
    const byFolder = new Map<FolderDiff, string[]>();
    for (const uri of targets) {
      const diff = this.diffBase.folderOf(uri);
      const change = diff?.changes.get(uri.with({ scheme: "file" }).toString());
      if (!diff || !change) continue;
      byFolder.set(diff, [...(byFolder.get(diff) ?? []), change.repoPath]);
    }
    return byFolder;
  }

  private sync(): void {
    const next = new Set<string>();
    const changed: Record<string, true> = {};
    const viewed: Record<string, true> = {};
    for (const diff of this.diffBase.diffs) {
      if (this.verified.get(diff) !== diff.changes) {
        this.verified.set(diff, diff.changes);
        void this.verify(diff);
      }
      const records = this.marks.records(diff.key);
      for (const [key, change] of diff.changes) {
        const path = vscode.Uri.parse(key).fsPath;
        changed[path] = true;
        if (change.repoPath in records) {
          next.add(key);
          viewed[path] = true;
        }
      }
    }
    this.setContext(CHANGED_KEY, changed);
    this.setContext(VIEWED_KEY, viewed);
    const flipped = [...next].filter((k) => !this.shown.has(k)).concat([...this.shown].filter((k) => !next.has(k)));
    this.shown = next;
    if (flipped.length) this.decorationsChanged.fire(flipped.map((k) => vscode.Uri.parse(k)));
  }

  /** Sends a key only when its paths changed, so a mark touches only VIEWED_KEY. */
  private setContext(key: string, paths: Record<string, true>): void {
    const text = JSON.stringify(Object.keys(paths).sort());
    if (this.contexts.get(key) === text) return;
    this.contexts.set(key, text);
    void vscode.commands.executeCommand("setContext", key, paths);
  }

  private async verify(diff: FolderDiff): Promise<void> {
    if (diff.state?.state !== "ready") return;
    const changed = new Set([...diff.changes.values()].map((c) => c.repoPath));
    await this.marks.verify(diff.key, diff.paths.root, changed);
  }

  dispose(): void {
    for (const d of this.disposables) d.dispose();
  }
}

/**
 * Command arguments from each menu: the Explorer passes the clicked URI and the selected URIs,
 * the editor title the editor's URI, the SCM view the selected resource states.
 */
function urisOf(args: readonly unknown[]): vscode.Uri[] {
  const uris = new Map<string, vscode.Uri>();
  for (const arg of args.flat()) {
    const uri = arg instanceof vscode.Uri ? arg : (arg as Partial<vscode.SourceControlResourceState> | undefined)?.resourceUri;
    if (uri instanceof vscode.Uri) uris.set(uri.toString(), uri);
  }
  return [...uris.values()];
}
