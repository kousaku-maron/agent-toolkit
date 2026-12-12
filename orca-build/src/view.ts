import { randomBytes } from "node:crypto";
import * as vscode from "vscode";
import { renderHtml, SESSIONS_BODY } from "./html";
import type { FromWebview, ToWebview } from "./protocol";
import { buildRows } from "./rows";
import type { CollapsedRepos } from "./collapsed";
import type { RepoNode } from "./model";
import type { SessionsStore } from "./store";

function isHttpsUrl(url: unknown): url is string {
  if (typeof url !== "string") return false;
  try {
    return new URL(url).protocol === "https:";
  } catch {
    return false;
  }
}

export class SessionsView implements vscode.WebviewViewProvider {
  static readonly id = "orcaBuild.sessions";

  private view: vscode.WebviewView | undefined;
  /** Last state sent to the webview (read by the integration test). */
  lastState: ToWebview | undefined;

  constructor(
    private readonly extensionUri: vscode.Uri,
    private readonly store: SessionsStore,
    private readonly collapsed: CollapsedRepos,
    private readonly onOpen: (path: string) => void,
    /** Last touches before drawing, e.g. generated titles over conversation names. */
    private readonly decorate: (nodes: readonly RepoNode[]) => readonly RepoNode[] = (n) => n,
    /** Called on every draw: new rows, a repo collapsed or expanded, and the view shown again (its webview reloads). */
    private readonly onDraw: (nodes: readonly RepoNode[], visible: boolean, collapsed: ReadonlySet<string>) => void = () => {},
  ) {
    store.onChange(() => this.post());
  }

  get visible(): boolean {
    return this.view?.visible ?? false;
  }

  resolveWebviewView(view: vscode.WebviewView): void {
    this.view = view;
    const dist = vscode.Uri.joinPath(this.extensionUri, "dist");
    view.webview.options = { enableScripts: true, localResourceRoots: [dist] };
    view.webview.html = renderHtml({
      cspSource: view.webview.cspSource,
      nonce: randomBytes(16).toString("base64"),
      scriptUri: view.webview.asWebviewUri(vscode.Uri.joinPath(dist, "webview.js")).toString(),
      styleUri: view.webview.asWebviewUri(vscode.Uri.joinPath(dist, "sidebar.css")).toString(),
      codiconUri: view.webview.asWebviewUri(vscode.Uri.joinPath(dist, "codicons", "codicon.css")).toString(),
      lang: "ja",
      body: SESSIONS_BODY,
    });
    view.webview.onDidReceiveMessage((message: FromWebview) => {
      if (message.type === "ready") this.post();
      else if (message.type === "open" && typeof message.path === "string") this.onOpen(message.path);
      else if (message.type === "toggle" && typeof message.path === "string") void this.toggle(message.path);
      else if (message.type === "openPr" && isHttpsUrl(message.url)) void vscode.env.openExternal(vscode.Uri.parse(message.url));
    });
    view.onDidChangeVisibility(() => {
      if (view.visible) void this.store.refresh();
    });
    view.onDidDispose(() => (this.view = undefined));
    if (this.store.current.loading) void this.refreshWithProgress();
    else void this.store.refresh();
  }

  /** Reloads with VS Code's progress bar over this view. Periodic and visibility refreshes stay silent. */
  refreshWithProgress(): Promise<void> {
    return Promise.resolve(vscode.window.withProgress({ location: { viewId: SessionsView.id } }, () => this.store.refresh()));
  }

  /** Collapses or expands a repo, remembers it, and redraws without reloading from orca. */
  async toggle(repoPath: string): Promise<void> {
    await this.collapsed.toggle(repoPath);
    this.post();
  }

  /** Redraws from the last loaded data (no orca call). */
  post(): void {
    const nodes = this.decorate(this.store.current.nodes);
    const { message, loading } = this.store.current;
    const currentPath = vscode.workspace.workspaceFolders?.[0]?.uri.fsPath;
    this.lastState = { type: "state", rows: buildRows(nodes, Date.now(), currentPath, this.collapsed.paths), message, loading };
    void this.view?.webview.postMessage(this.lastState);
    this.onDraw(this.store.current.nodes, this.visible, this.collapsed.paths);
  }
}
