// "Viewed" as the branch's pull request has it on GitHub: the commands, the Explorer check badge, the
// context keys that offer the commands for the PR's files, and when to read GitHub again.
import { join } from "node:path";
import * as vscode from "vscode";
import type { DiffBaseController } from "../diffbase/controller";
import type { FolderDiff } from "../diffbase/folder";
import type { ViewedCache, Writer } from "./cache";
import type { GitHub } from "./github";

/** `resourcePath in <key>` in the menus' when clauses: the PR's files' paths, as object keys. */
const UNVIEWED_KEY = "orcaBuild.viewed.unviewed";
const VIEWED_KEY = "orcaBuild.viewed.viewed";

/**
 * Writes through GitHub Pull Requests when it is installed and knows the PR, else with gh. That extension
 * catches its own errors and only logs them, so the result is read back from GitHub before trusting it.
 */
export function viewedWriter(github: GitHub, log: vscode.LogOutputChannel): Writer {
  return async (root, pr, paths, viewed) => {
    const command = viewed ? "pr.markFileAsViewed" : "pr.unmarkFileAsViewed";
    let missed = paths;
    try {
      for (const path of paths) {
        // GitHub Pull Requests closes the active tab when its URI equals the argument; it reads only the
        // path, so the fragment keeps the editor open.
        await vscode.commands.executeCommand(command, vscode.Uri.file(join(root, path)).with({ fragment: "orca-build" }));
      }
      const files = await github.files(root, pr);
      missed = paths.filter((p) => (files.get(p) === "VIEWED") !== viewed);
      if (!missed.length) return "GitHub Pull Requests";
      log.info(`viewed: ${command} left ${missed.join(", ")} unchanged on GitHub; writing with gh`);
    } catch (error) {
      log.info(`viewed: ${command} failed (${error}); writing with gh`);
    }
    await github.setViewed(root, pr, missed, viewed);
    return "gh";
  };
}

export class ViewedController implements vscode.Disposable {
  /** PR files shown as Viewed, by URI. */
  private shown = new Set<string>();
  /** Folders whose Viewed is read (Diff not Off), by key. */
  private readonly watched = new Map<string, FolderDiff>();
  private timer?: NodeJS.Timeout;
  private readonly decorationsChanged = new vscode.EventEmitter<vscode.Uri[]>();
  private readonly disposables: vscode.Disposable[] = [];

  constructor(
    private readonly cache: ViewedCache,
    private readonly diffBase: DiffBaseController,
    private readonly log: vscode.LogOutputChannel,
  ) {
    this.disposables.push(
      this.decorationsChanged,
      vscode.window.registerFileDecorationProvider({
        onDidChangeFileDecorations: this.decorationsChanged.event,
        provideFileDecoration: (uri) => this.decoration(uri),
      }),
      diffBase.onDidChange(() => this.syncFolders()),
      cache.onChange(() => this.sync()),
      vscode.window.onDidChangeWindowState((state) => {
        if (state.focused) this.refreshAll(true);
      }),
      vscode.window.onDidChangeActiveTextEditor(() => {
        const diff = this.diffBase.active;
        if (diff && this.watched.has(diff.key)) this.refresh(diff);
      }),
      vscode.workspace.onDidChangeConfiguration((e) => {
        if (e.affectsConfiguration("orcaBuild.viewed.refreshIntervalSeconds")) this.schedule();
      }),
      { dispose: () => clearTimeout(this.timer) },
      vscode.commands.registerCommand("orcaBuild.viewed.mark", (...args: unknown[]) => this.set(urisOf(args), true)),
      vscode.commands.registerCommand("orcaBuild.viewed.unmark", (...args: unknown[]) => this.set(urisOf(args), false)),
    );
    this.syncFolders();
    this.schedule();
  }

  decoration(uri: vscode.Uri): vscode.FileDecoration | undefined {
    return this.shown.has(uri.toString()) ? new vscode.FileDecoration("✓", "Viewed") : undefined;
  }

  /** Marks the PR's files Viewed or Unviewed on GitHub; other files are left alone. No URIs: the active editor's file. */
  async set(uris: readonly vscode.Uri[], viewed: boolean): Promise<void> {
    const active = vscode.window.activeTextEditor?.document.uri;
    const byFolder = new Map<FolderDiff, string[]>();
    for (const uri of uris.length ? uris : active ? [active] : []) {
      const diff = this.diffBase.folderOf(uri);
      if (!diff || !this.watched.has(diff.key)) continue;
      byFolder.set(diff, [...(byFolder.get(diff) ?? []), diff.repoPath(uri.with({ scheme: "file" }))]);
    }
    const state = viewed ? "VIEWED" : "UNVIEWED";
    await Promise.all(
      [...byFolder].map(async ([diff, paths]) => {
        try {
          const route = await this.cache.set(diff.key, diff.paths.root, paths, viewed);
          if (route) this.log.info(`viewed: ${paths.join(", ")} → ${state} via ${route}`);
        } catch (error) {
          const what = paths.length === 1 ? paths[0] : `${paths.length} files`;
          this.log.warn(`viewed: ${paths.join(", ")} → ${state} failed: ${error}`);
          void vscode.window.showErrorMessage(`Could not mark ${what} as ${viewed ? "viewed" : "unviewed"} on GitHub: ${message(error)}`);
        }
      }),
    );
  }

  /** Reads GitHub for folders that turned on, and forgets folders that left or turned Off. */
  private syncFolders(): void {
    const on = new Map([...this.diffBase.diffs].filter((d) => d.choice.kind !== "off").map((d) => [d.key, d]));
    for (const key of this.watched.keys()) {
      if (on.has(key)) continue;
      this.watched.delete(key);
      this.cache.forget(key);
    }
    for (const [key, diff] of on) {
      if (this.watched.get(key) === diff) continue;
      this.watched.set(key, diff);
      this.refresh(diff);
    }
    this.sync();
  }

  private refresh(diff: FolderDiff, lookUpPr = false): void {
    this.cache.refresh(diff.key, diff.paths.root, { lookUpPr }).catch((error: unknown) => this.log.warn(`viewed: reading GitHub failed: ${error}`));
  }

  private refreshAll(lookUpPr = false): void {
    for (const diff of this.watched.values()) this.refresh(diff, lookUpPr);
  }

  private schedule(): void {
    clearTimeout(this.timer);
    const seconds = vscode.workspace.getConfiguration("orcaBuild").get<number>("viewed.refreshIntervalSeconds", 5);
    if (!(seconds > 0)) return;
    this.timer = setTimeout(() => {
      this.refreshAll();
      this.schedule();
    }, seconds * 1000);
  }

  private sync(): void {
    const next = new Set<string>();
    const unviewed: Record<string, true> = {};
    const viewed: Record<string, true> = {};
    for (const diff of this.watched.values()) {
      const state = this.cache.state(diff.key);
      if (state.kind !== "pr") continue;
      for (const [repoPath, file] of state.files) {
        const uri = vscode.Uri.file(join(diff.paths.root, repoPath));
        if (file === "VIEWED") {
          next.add(uri.toString());
          viewed[uri.fsPath] = true;
        } else {
          unviewed[uri.fsPath] = true;
        }
      }
    }
    void vscode.commands.executeCommand("setContext", UNVIEWED_KEY, unviewed);
    void vscode.commands.executeCommand("setContext", VIEWED_KEY, viewed);
    const flipped = [...next].filter((k) => !this.shown.has(k)).concat([...this.shown].filter((k) => !next.has(k)));
    this.shown = next;
    if (flipped.length) this.decorationsChanged.fire(flipped.map((k) => vscode.Uri.parse(k)));
  }

  dispose(): void {
    for (const d of this.disposables) d.dispose();
  }
}

function message(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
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
