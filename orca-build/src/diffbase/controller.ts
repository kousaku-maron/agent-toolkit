// The diff base selector in the status bar: explorer colors (FileDecorationProvider) and gutter bars
// (a Quick Diff source per folder, see folder.ts) against a base chosen per workspace folder.
import * as vscode from "vscode";
import { BASE_SCHEME, FolderDiff } from "./folder";
import { parseChoice, recentCommits, shortSha, upstreamOf, type BaseChoice } from "./git";
import { CHANGE_LOOK, choiceLabel, statusBar, type DiffState } from "./present";

const STATE_KEY = "orcaBuild.diffBase";
const DEFAULT_CHOICE: BaseChoice = { kind: "pr" };
const FETCH_TIMEOUT_MS = 5 * 60_000;

export class DiffBaseController implements vscode.Disposable {
  private readonly folders = new Map<string, FolderDiff>();
  private readonly opening = new Set<string>();
  private disposed = false;
  private readonly status = vscode.window.createStatusBarItem("orcaBuild.diffBase", vscode.StatusBarAlignment.Left, 10);
  private readonly decorationsChanged = new vscode.EventEmitter<vscode.Uri[]>();
  private readonly originalsChanged = new vscode.EventEmitter<vscode.Uri>();
  private readonly disposables: vscode.Disposable[] = [];
  /** Resolves when the folders open at activation have loaded once. */
  readonly ready: Promise<void>;

  constructor(private readonly memento: vscode.Memento) {
    this.status.name = "Orca Build: 差分の比較先";
    this.status.command = "orcaBuild.diffBase.pick";
    this.disposables.push(
      this.status,
      this.decorationsChanged,
      this.originalsChanged,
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
      vscode.commands.registerCommand("orcaBuild.diffBase.fetch", () => this.fetch(this.activeFolder())),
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
      const choice = parseChoice(this.storedChoices()[key]) ?? DEFAULT_CHOICE;
      const save = (c: BaseChoice) => this.memento.update(STATE_KEY, { ...this.storedChoices(), [key]: c });
      const diff = await FolderDiff.open(folder, choice, save, (uris) => this.changed(diff, uris));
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

  private folderOf(uri: vscode.Uri): FolderDiff | undefined {
    const folder = vscode.workspace.getWorkspaceFolder(uri.with({ scheme: "file" }));
    return folder && this.folders.get(folder.uri.toString());
  }

  /** The folder the status bar speaks for: the active editor's, else the first. */
  private activeFolder(): FolderDiff | undefined {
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
        `${look.tooltip}（${choiceLabel(diff.choice)}から）`,
        new vscode.ThemeColor(look.color),
      );
      decoration.propagate = true;
      return decoration;
    }
    return undefined;
  }

  private folderName(diff: FolderDiff): string | undefined {
    return this.folders.size > 1 ? diff.folder.name : undefined;
  }

  private render(): void {
    const diff = this.activeFolder();
    if (!diff) return this.status.hide();
    const { text, tooltip } = statusBar(diff.choice, diff.state, this.folderName(diff));
    this.status.text = text;
    this.status.tooltip = tooltip;
    this.status.show();
  }

  private async pick(): Promise<void> {
    const diff = this.activeFolder();
    if (!diff) {
      void vscode.window.showInformationMessage("信頼した git のリポジトリのフォルダを開くと、差分の比較先を選べます。");
      return;
    }
    const upstream = await upstreamOf(diff.git);
    const state = diff.state;
    const mark = (kind: BaseChoice["kind"]) => (diff.choice.kind === kind ? "$(check) " : "");
    const choose = (choice: BaseChoice) => () => this.select(diff.folder, choice);
    const items: (vscode.QuickPickItem & { action?: () => Promise<void> })[] = [
      { label: `${mark("off")}通常`, description: "この機能の表示なし（VS Code 標準の git の表示だけ）", action: choose({ kind: "off" }) },
      {
        label: `${mark("pr")}PR 全体`,
        description:
          diff.choice.kind === "pr" && state?.state === "ready"
            ? `今は ${state.base.from}`
            : "PR のマージ先 → 分岐元 → origin/HEAD の順に決める",
        action: choose({ kind: "pr" }),
      },
      {
        label: `${mark("unpushed")}未 push`,
        description: upstream ? `${upstream} から` : "このブランチには upstream が無いので選べません",
        action: upstream
          ? choose({ kind: "unpushed" })
          : async () => void vscode.window.showWarningMessage("このブランチには upstream が無いので「未 push」は選べません。一度 push すると選べます。"),
      },
      {
        label: `${mark("commit")}このコミットから…`,
        description: diff.choice.kind === "commit" ? `今は ${shortSha(diff.choice.sha)} ${diff.choice.subject}` : "コミット一覧から選ぶ",
        action: () => this.pickCommit(diff),
      },
      { label: "", kind: vscode.QuickPickItemKind.Separator },
      { label: "$(cloud-download) マージ先を取得し直す（git fetch）", action: () => this.fetch(diff) },
      {
        label: "$(eye) 標準の git の行の色帯の表示を切り替える",
        description: "行番号の右クリック →「Diff Decorations」と同じ",
        action: toggleGitGutter,
      },
    ];
    const name = this.folderName(diff);
    const picked = await vscode.window.showQuickPick(items, {
      title: `差分の比較先${name ? `（${name}）` : ""}: 起点 → 今の作業ツリー`,
      placeHolder: `今: ${choiceLabel(diff.choice)}`,
    });
    await picked?.action?.();
  }

  private async pickCommit(diff: FolderDiff): Promise<void> {
    const commits = await recentCommits(diff.git);
    const when = (iso: string) => new Date(iso).toLocaleString("ja-JP", { dateStyle: "short", timeStyle: "short" });
    const picked = await vscode.window.showQuickPick(
      commits.map((commit) => ({ label: commit.subject, description: `${shortSha(commit.sha)} · ${when(commit.committedAt)}`, commit })),
      { title: "このコミットから: 選んだコミット → 今の作業ツリー", placeHolder: "メッセージ・短い SHA で絞り込む", matchOnDescription: true },
    );
    if (picked) await this.select(diff.folder, { kind: "commit", sha: picked.commit.sha, subject: picked.commit.subject });
  }

  private async fetch(diff: FolderDiff | undefined): Promise<void> {
    if (!diff) return;
    await vscode.window.withProgress(
      { location: vscode.ProgressLocation.Notification, title: `git fetch（${diff.folder.name}）` },
      async () => {
        try {
          await diff.git(["fetch"], { timeoutMs: FETCH_TIMEOUT_MS });
        } catch (error) {
          void vscode.window.showErrorMessage(`git fetch が失敗しました: ${error}`);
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

/**
 * VS Code 1.149 lets each Quick Diff source be hidden from the gutter (line number context menu →
 * Diff Decorations) and remembers it. Extensions can flip it through this command but cannot read it.
 */
async function toggleGitGutter(): Promise<void> {
  try {
    await vscode.commands.executeCommand("workbench.scm.action.toggleQuickDiffVisibility.git.quickDiffProvider");
  } catch {
    void vscode.window.showWarningMessage("この VS Code では切り替えられません。行番号の右クリック →「Diff Decorations」から選んでください。");
  }
}
