import { existsSync } from "node:fs";
import * as vscode from "vscode";
import { expandHome, OrcaCli } from "./orca";
import { CollapsedRepos } from "./collapsed";
import { SessionsStore, type TreeSource } from "./store";
import { folderUriParts } from "./uri";
import { SessionsView } from "./view";
import { WrappedWorktrees } from "./wrapper";

type OpenMode = "sameWindow" | "newWindow" | "addToWorkspace";

function config() {
  const c = vscode.workspace.getConfiguration("orcaBuild");
  return {
    orcaPath: c.get<string>("orcaPath", "orca"),
    wrappedRepos: c.get<Record<string, string>>("wrappedRepos", {}),
    refreshIntervalSeconds: c.get<number>("refreshIntervalSeconds", 5),
    openIn: c.get<OpenMode>("openIn", "sameWindow"),
  };
}

/** `~/x` → `/home/me/x` in the keys and values of orcaBuild.wrappedRepos. */
function expandKeys(map: Record<string, string>): Record<string, string> {
  return Object.fromEntries(
    Object.entries(map)
      .filter((e): e is [string, string] => typeof e[1] === "string")
      .map(([repo, target]) => [expandHome(repo), expandHome(target)]),
  );
}

/** Right-click menu commands get the row's `data-vscode-context`. */
function contextPath(arg: unknown): string | undefined {
  const path = typeof arg === "object" && arg !== null ? (arg as { path?: unknown }).path : undefined;
  return typeof path === "string" ? path : undefined;
}

async function openFolder(path: string | undefined, mode: OpenMode): Promise<void> {
  if (!path) return;
  if (!existsSync(path)) {
    void vscode.window.showErrorMessage(`フォルダがありません（worktree が消された可能性があります）: ${path}`);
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
    void vscode.window.showInformationMessage(`すでに開いています: ${path}`);
    return;
  }
  await vscode.commands.executeCommand("vscode.openFolder", uri, { forceNewWindow: mode === "newWindow" });
}

export interface OrcaBuildApi {
  readonly store: SessionsStore;
  readonly view: SessionsView;
}

export function activate(context: vscode.ExtensionContext): OrcaBuildApi {
  const wrappers = new WrappedWorktrees();
  const source = (): TreeSource => {
    const cli = new OrcaCli(config().orcaPath);
    return { loadTree: async () => wrappers.augment(await cli.loadTree(), expandKeys(config().wrappedRepos)) };
  };
  const store = new SessionsStore(source());
  const view = new SessionsView(context.extensionUri, store, new CollapsedRepos(context.globalState), (path) => void openFolder(path, config().openIn));

  let timer: NodeJS.Timeout | undefined;
  const schedule = () => {
    clearTimeout(timer);
    const seconds = config().refreshIntervalSeconds;
    if (!(seconds > 0)) return;
    timer = setTimeout(
      async () => {
        if (view.visible) await store.refresh();
        schedule();
      },
      Math.max(1, seconds) * 1000,
    );
  };

  context.subscriptions.push(
    vscode.window.registerWebviewViewProvider(SessionsView.id, view),
    { dispose: () => clearTimeout(timer) },
    vscode.workspace.onDidChangeConfiguration((e) => {
      if (e.affectsConfiguration("orcaBuild.orcaPath") || e.affectsConfiguration("orcaBuild.wrappedRepos")) {
        wrappers.clear();
        store.setSource(source());
        void store.refresh();
      }
      if (e.affectsConfiguration("orcaBuild.refreshIntervalSeconds")) schedule();
    }),
    vscode.commands.registerCommand("orcaBuild.refresh", () => store.refresh()),
    vscode.commands.registerCommand("orcaBuild.openSessionInSameWindow", (arg: unknown) =>
      openFolder(contextPath(arg), "sameWindow"),
    ),
    vscode.commands.registerCommand("orcaBuild.openSessionInNewWindow", (arg: unknown) =>
      openFolder(contextPath(arg), "newWindow"),
    ),
    vscode.commands.registerCommand("orcaBuild.addSessionToWorkspace", (arg: unknown) =>
      openFolder(contextPath(arg), "addToWorkspace"),
    ),
  );

  schedule();
  return { store, view };
}

export function deactivate(): void {}
