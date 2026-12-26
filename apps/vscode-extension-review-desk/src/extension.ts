import { existsSync } from "node:fs";
import { join } from "node:path";
import * as vscode from "vscode";
import { expandHome, OrcaCli } from "./orca";
import { CollapsedRepos } from "./collapsed";
import { ChangesView } from "./changes/view";
import { CommentsController } from "./comments/controller";
import { DiffBaseController } from "./diffbase/controller";
import { GlobalStore } from "./globalrecords";
import { PrLookup } from "./pr";
import { readSavedList, SavedList } from "./savedlist";
import { WorktreeStore, type TreeSource } from "./store";
import { UI } from "./ui-text";
import { folderUriParts } from "./uri";
import { PullRequestsView } from "./view";
import { SearchController } from "./search/controller";
import { ViewedController } from "./viewed/controller";
import { ViewedMarks } from "./viewed/store";
import { addWrappedWorktrees } from "./wrapper";

type OpenMode = "sameWindow" | "newWindow" | "addToWorkspace";

function config() {
  const c = vscode.workspace.getConfiguration("reviewDesk");
  return {
    orcaPath: c.get<string>("orcaPath", "orca"),
    wrappedRepos: c.get<Record<string, string>>("wrappedRepos", {}),
    refreshIntervalSeconds: c.get<number>("refreshIntervalSeconds", 5),
    openIn: c.get<OpenMode>("openIn", "sameWindow"),
  };
}

/** `~/x` → `/home/me/x` in the keys and values of reviewDesk.wrappedRepos. */
function expandKeys(map: Record<string, string>): Record<string, string> {
  return Object.fromEntries(
    Object.entries(map)
      .filter((e): e is [string, string] => typeof e[1] === "string")
      .map(([repo, target]) => [expandHome(repo), expandHome(target)]),
  );
}

/** Right-click menu commands get the row's `data-vscode-context` (RowContext). */
function contextField(arg: unknown, key: "path" | "url"): string | undefined {
  const value = typeof arg === "object" && arg !== null ? (arg as Record<string, unknown>)[key] : undefined;
  return typeof value === "string" ? value : undefined;
}

function isHttpsUrl(url: string | undefined): url is string {
  try {
    return url !== undefined && new URL(url).protocol === "https:";
  } catch {
    return false;
  }
}

async function openFolder(path: string | undefined, mode: OpenMode, onMissing: () => void): Promise<void> {
  if (!path) return;
  if (!existsSync(path)) {
    void vscode.window.showErrorMessage(UI.folderMissing(path));
    // The row may come from the saved list; the fresh list drops it.
    onMissing();
    return;
  }
  // file://<path>; in a tunnel window VS Code turns it into vscode-remote://<authority><path> (see uri.ts).
  const uri = vscode.Uri.from(folderUriParts(path));
  const folders = vscode.workspace.workspaceFolders ?? [];
  if (mode === "addToWorkspace") {
    if (folders.some((f) => f.uri.toString() === uri.toString())) return;
    vscode.workspace.updateWorkspaceFolders(folders.length, 0, { uri });
    return;
  }
  // Reopening the folder that is already open would only reload the window.
  if (mode === "sameWindow" && folders.length === 1 && folders[0]?.uri.toString() === uri.toString()) {
    void vscode.window.showInformationMessage(UI.alreadyOpen(path));
    return;
  }
  await vscode.commands.executeCommand("vscode.openFolder", uri, { forceNewWindow: mode === "newWindow" });
}

export interface ReviewDeskApi {
  readonly store: WorktreeStore;
  readonly view: PullRequestsView;
  readonly prs: PrLookup;
  readonly diffBase: DiffBaseController;
  readonly viewed: ViewedController;
  readonly search: SearchController;
  readonly changes: ChangesView;
  readonly comments: CommentsController;
}

export function activate(context: vscode.ExtensionContext): ReviewDeskApi {
  const source = (): TreeSource => {
    const cli = new OrcaCli(config().orcaPath);
    return { loadTree: async () => addWrappedWorktrees(await cli.loadTree(), expandKeys(config().wrappedRepos)) };
  };
  const store = new WorktreeStore(source());
  const open = (path: string | undefined, mode: OpenMode) => openFolder(path, mode, () => void store.refresh());
  const prs = new PrLookup();
  const savedFile = join(context.globalStorageUri.fsPath, "last-list.json");
  const view = new PullRequestsView(
    context.extensionUri,
    store,
    prs,
    new CollapsedRepos(new GlobalStore(context.globalState)),
    { groups: readSavedList(savedFile), file: new SavedList(savedFile) },
    (path) => void open(path, config().openIn),
  );

  let timer: NodeJS.Timeout | undefined;
  const schedule = () => {
    clearTimeout(timer);
    const seconds = config().refreshIntervalSeconds;
    if (!(seconds > 0)) return;
    timer = setTimeout(
      async () => {
        if (view.visible) {
          await store.refresh();
          // An unchanged Orca list draws nothing, so the PRs' own five minutes are checked here.
          view.requestPrs();
        }
        schedule();
      },
      Math.max(1, seconds) * 1000,
    );
  };

  context.subscriptions.push(
    vscode.window.registerWebviewViewProvider(PullRequestsView.id, view),
    { dispose: () => clearTimeout(timer) },
    vscode.workspace.onDidChangeConfiguration((e) => {
      if (e.affectsConfiguration("reviewDesk.orcaPath") || e.affectsConfiguration("reviewDesk.wrappedRepos")) {
        store.setSource(source());
        void store.refresh();
      }
      if (e.affectsConfiguration("reviewDesk.refreshIntervalSeconds")) schedule();
    }),
    vscode.commands.registerCommand("reviewDesk.refresh", () => view.reload()),
    vscode.commands.registerCommand("reviewDesk.openWorktreeInSameWindow", (arg: unknown) =>
      open(contextField(arg, "path"), "sameWindow"),
    ),
    vscode.commands.registerCommand("reviewDesk.openWorktreeInNewWindow", (arg: unknown) =>
      open(contextField(arg, "path"), "newWindow"),
    ),
    vscode.commands.registerCommand("reviewDesk.addWorktreeToWorkspace", (arg: unknown) =>
      open(contextField(arg, "path"), "addToWorkspace"),
    ),
    vscode.commands.registerCommand("reviewDesk.openPullRequest", async (arg: unknown) => {
      const url = contextField(arg, "url");
      if (isHttpsUrl(url)) await vscode.env.openExternal(vscode.Uri.parse(url));
    }),
  );

  const marks = new ViewedMarks(context.workspaceState);
  const diffBase = new DiffBaseController(context.workspaceState, marks);
  const viewed = new ViewedController(marks, diffBase);
  const search = new SearchController(diffBase);
  const comments = new CommentsController(context.workspaceState, diffBase);
  const changes = new ChangesView(context.extensionUri, diffBase, viewed, search, marks, comments);
  context.subscriptions.push(diffBase, viewed, search, comments, changes, vscode.window.registerWebviewViewProvider(ChangesView.id, changes));

  schedule();
  return { store, view, prs, diffBase, viewed, search, changes, comments };
}

export function deactivate(): void {}
