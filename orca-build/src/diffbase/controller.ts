// The diff base selector in the status bar: explorer colors (FileDecorationProvider) and gutter bars
// (a Quick Diff source per folder, see folder.ts) against a base chosen per workspace folder.
import * as vscode from "vscode";
import { BASE_SCHEME, FolderDiff, type FileViewed } from "./folder";
import { parseChoice, upstreamOf, type BaseChoice } from "./git";
import { baseName, CHANGE_LOOK, choiceLabel, statusBar, type DiffState } from "./present";

const STATE_KEY = "orcaBuild.diffBase";
const FETCH_TIMEOUT_MS = 5 * 60_000;

/** Each file's Viewed, for the SCM view's list (the Viewed cache). */
export interface ViewedStates {
  fileState(folder: string, repoPath: string): FileViewed;
  onChange(listener: () => void): { dispose(): void };
}

export class DiffBaseController implements vscode.Disposable {
  private readonly folders = new Map<string, FolderDiff>();
  private readonly opening = new Set<string>();
  private disposed = false;
  private readonly status = vscode.window.createStatusBarItem("orcaBuild.diffBase", vscode.StatusBarAlignment.Left, 10);
  private readonly decorationsChanged = new vscode.EventEmitter<vscode.Uri[]>();
  private readonly originalsChanged = new vscode.EventEmitter<vscode.Uri>();
  private readonly didChange = new vscode.EventEmitter<void>();
  /** Any folder's choice, state or changed files, or the active folder changed. */
  readonly onDidChange = this.didChange.event;
  private readonly disposables: vscode.Disposable[] = [];
  /** Resolves when the folders open at activation have loaded once. */
  readonly ready: Promise<void>;

  constructor(
    private readonly memento: vscode.Memento,
    private readonly viewed: ViewedStates,
  ) {
    this.status.name = "Orca Build: Diff Base";
    this.status.command = "orcaBuild.diffBase.pick";
    this.disposables.push(
      this.status,
      this.decorationsChanged,
      this.originalsChanged,
      this.didChange,
      viewed.onChange(() => {
        for (const diff of this.folders.values()) diff.restyle();
      }),
      vscode.window.registerFileDecorationProvider({
        onDidChangeFileDecorations: this.decorationsChanged.event,
        provideFileDecoration: (uri) => this.decoration(uri),
      }),
      vscode.workspace.registerTextDocumentContentProvider(BASE_SCHEME, {
        onDidChange: this.originalsChanged.event,
        provideTextDocumentContent: (uri) => this.folderOf(uri)?.originalText(uri.with({ scheme: "file" })) ?? "",
      }),
      vscode.workspace.onDidChangeWorkspaceFolders(() => void this.syncFolders()),
      vscode.workspace.onDidGrantWorkspaceTrust(() => void this.syncFolders()),
      // The tree watcher misses folders excluded by files.watcherExclude; a save is always seen.
      vscode.workspace.onDidSaveTextDocument((doc) => void this.folderOf(doc.uri)?.refresh()),
      vscode.window.onDidChangeActiveTextEditor(() => this.render()),
      vscode.commands.registerCommand("orcaBuild.diffBase.pick", () => this.pick()),
      vscode.commands.registerCommand("orcaBuild.diffBase.fetch", () => this.fetch(this.active)),
    );
    this.ready = this.syncFolders();
  }

  /** Each git folder's choice, state and changed files (`<badge> <path>`), by folder path. */
  get snapshot(): ReadonlyMap<string, { choice: BaseChoice; state: DiffState | undefined; changes: string[] }> {
    return new Map(
      [...this.folders.values()].map((f) => [
        f.folder.uri.fsPath,
        {
          choice: f.choice,
          state: f.state,
          changes: [...f.changes.values()].map((c) => `${CHANGE_LOOK[c.kind].badge} ${c.repoPath}`).sort(),
        },
      ]),
    );
  }

  get diffs(): Iterable<FolderDiff> {
    return this.folders.values();
  }

  async select(folder: vscode.WorkspaceFolder, choice: BaseChoice): Promise<void> {
    const diff = this.folders.get(folder.uri.toString());
    if (!diff) return;
    const done = diff.setChoice(choice);
    this.render();
    await done;
  }

  private storedChoices(): Record<string, unknown> {
    const all = this.memento.get<unknown>(STATE_KEY);
    return typeof all === "object" && all !== null ? (all as Record<string, unknown>) : {};
  }

  private async syncFolders(): Promise<void> {
    // A repository's own config can make git run commands (core.sshCommand on fetch, and more),
    // so like the git extension this waits until the folder is trusted.
    if (!vscode.workspace.isTrusted) return;
    const wanted = workspaceFolders();
    for (const [key, diff] of this.folders) {
      if (wanted.has(key)) continue;
      diff.dispose();
      this.folders.delete(key);
    }
    const missing = [...wanted].filter(([key]) => !this.folders.has(key) && !this.opening.has(key));
    await Promise.all(missing.map(([key, folder]) => this.openFolder(key, folder)));
    this.render();
  }

  private async openFolder(key: string, folder: vscode.WorkspaceFolder): Promise<void> {
    this.opening.add(key);
    try {
      const choice = parseChoice(this.storedChoices()[key]);
      const save = (c: BaseChoice) => this.memento.update(STATE_KEY, { ...this.storedChoices(), [key]: c });
      const diff = await FolderDiff.open(
        folder,
        choice,
        save,
        (uris) => this.changed(diff, uris),
        (repoPath) => this.viewed.fileState(key, repoPath),
      );
      if (!diff) return;
      // The folder may have left the workspace, or the extension stopped, while git answered.
      if (this.disposed || !workspaceFolders().has(key)) return diff.dispose();
      this.folders.set(key, diff);
      this.render();
      await diff.start();
    } finally {
      this.opening.delete(key);
    }
  }

  private changed(diff: FolderDiff | undefined, uris: vscode.Uri[]): void {
    this.decorationsChanged.fire(uris);
    for (const doc of vscode.workspace.textDocuments) {
      if (doc.uri.scheme === BASE_SCHEME && diff?.contains(doc.uri)) this.originalsChanged.fire(doc.uri);
    }
    this.render();
  }

  folderOf(uri: vscode.Uri): FolderDiff | undefined {
    const folder = vscode.workspace.getWorkspaceFolder(uri.with({ scheme: "file" }));
    return folder && this.folders.get(folder.uri.toString());
  }

  /** The folder the status bar and the Explorer section speak for: the active editor's, else the first. */
  get active(): FolderDiff | undefined {
    const uri = vscode.window.activeTextEditor?.document.uri;
    return (uri && this.folderOf(uri)) ?? this.folders.values().next().value;
  }

  private decoration(uri: vscode.Uri): vscode.FileDecoration | undefined {
    for (const diff of this.folders.values()) {
      const change = diff.changes.get(uri.toString());
      if (!change) continue;
      const look = CHANGE_LOOK[change.kind];
      const decoration = new vscode.FileDecoration(
        look.badge,
        `${look.tooltip} (${choiceLabel(diff.choice)})`,
        new vscode.ThemeColor(look.color),
      );
      decoration.propagate = true;
      return decoration;
    }
    return undefined;
  }

  private render(): void {
    this.didChange.fire();
    const diff = this.active;
    if (!diff) return this.status.hide();
    const { text, tooltip } = statusBar(diff.choice, diff.state);
    this.status.text = text;
    this.status.tooltip = tooltip;
    this.status.show();
  }

  private async pick(): Promise<void> {
    const diff = this.active;
    if (!diff) {
      void vscode.window.showInformationMessage("Open a trusted git repository folder to compare changes.");
      return;
    }
    const state = diff.state;
    const [upstream, prBase] = await Promise.all([
      upstreamOf(diff.git),
      diff.choice.kind === "pr" && state?.state === "ready"
        ? state.base
        : diff.resolve({ kind: "pr" }).catch((error: unknown) => (error instanceof Error ? error.message : String(error))),
    ]);
    const mark = (kind: BaseChoice["kind"]) => (diff.choice.kind === kind ? "$(check) " : "");
    const choose = (choice: BaseChoice) => () => this.select(diff.folder, choice);
    type Item = vscode.QuickPickItem & { action?: () => Promise<void>; choice?: BaseChoice["kind"] };
    const items: Item[] = [
      { choice: "off", label: `${mark("off")}Off`, description: "Built-in Git changes only", action: choose({ kind: "off" }) },
      { choice: "pr", label: `${mark("pr")}PR changes`, description: typeof prBase === "string" ? prBase : `vs ${baseName(prBase)}`, action: choose({ kind: "pr" }) },
      upstream
        ? { choice: "unpushed", label: `${mark("unpushed")}Unpushed`, description: `vs ${upstream}`, action: choose({ kind: "unpushed" }) }
        : { choice: "unpushed", label: `${mark("unpushed")}Unpushed`, description: "No upstream branch" },
      { label: "", kind: vscode.QuickPickItemKind.Separator },
      { label: "$(cloud-download) Fetch", description: "git fetch to update the base", action: () => this.fetch(diff) },
    ];
    const picked = await new Promise<Item | undefined>((resolve) => {
      const quickPick = vscode.window.createQuickPick<Item>();
      quickPick.title = "Compare changes against";
      quickPick.placeholder = `Current: ${choiceLabel(diff.choice)}`;
      quickPick.items = items;
      quickPick.activeItems = items.filter((item) => item.choice === diff.choice.kind);
      // Unpushed without an upstream has no action: accepting it keeps the picker open.
      quickPick.onDidAccept(() => {
        const item = quickPick.selectedItems[0];
        if (!item?.action) return;
        resolve(item);
        quickPick.hide();
      });
      quickPick.onDidHide(() => {
        resolve(undefined);
        quickPick.dispose();
      });
      quickPick.show();
    });
    await picked?.action?.();
  }

  private async fetch(diff: FolderDiff | undefined): Promise<void> {
    if (!diff) return;
    await vscode.window.withProgress(
      { location: vscode.ProgressLocation.Notification, title: `git fetch (${diff.folder.name})` },
      async () => {
        try {
          await diff.git(["fetch"], { timeoutMs: FETCH_TIMEOUT_MS });
        } catch (error) {
          void vscode.window.showErrorMessage(`git fetch failed: ${error}`);
        }
      },
    );
    diff.forgetMergeTarget();
    await diff.refresh();
  }

  dispose(): void {
    this.disposed = true;
    for (const diff of this.folders.values()) diff.dispose();
    this.folders.clear();
    for (const d of this.disposables) d.dispose();
  }
}

function workspaceFolders(): Map<string, vscode.WorkspaceFolder> {
  return new Map((vscode.workspace.workspaceFolders ?? []).map((f) => [f.uri.toString(), f]));
}

