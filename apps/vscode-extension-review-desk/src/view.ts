import { randomBytes } from "node:crypto";
import * as vscode from "vscode";
import type { CollapsedRepos } from "./collapsed";
import { LIST_BODY, renderHtml } from "./html";
import { pullRequestList, type PrGroup } from "./list";
import type { PrLookup, PrTarget } from "./pr";
import type { FromWebview, ToWebview } from "./protocol";
import { buildRows } from "./rows";
import type { SavedList } from "./savedlist";
import type { WorktreeStore } from "./store";
import { UI } from "./ui-text";

export class PullRequestsView implements vscode.WebviewViewProvider {
  static readonly id = "reviewDesk.pullRequests";

  private view: vscode.WebviewView | undefined;
  /** Last state sent to the webview (read by the integration test). */
  lastState: ToWebview | undefined;

  constructor(
    private readonly extensionUri: vscode.Uri,
    private readonly store: WorktreeStore,
    private readonly prs: PrLookup,
    private readonly collapsed: CollapsedRepos,
    /** Shown until the first load settles, then replaced by each complete list. */
    private readonly saved: { readonly groups: readonly PrGroup[]; readonly file: SavedList },
    private readonly onOpen: (path: string) => void,
  ) {
    store.onChange(() => this.post());
    prs.onChange(() => this.post());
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
      body: LIST_BODY,
    });
    view.webview.onDidReceiveMessage((message: FromWebview) => {
      if (message.type === "ready") this.post();
      else if (message.type === "open" && typeof message.path === "string") this.onOpen(message.path);
      else if (message.type === "toggle" && typeof message.repo === "string") void this.toggle(message.repo);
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
    return Promise.resolve(
      vscode.window.withProgress({ location: { viewId: PullRequestsView.id } }, async () => {
        await this.store.refresh();
        await this.prs.idle();
      }),
    );
  }

  /** The ⟳ button: asks orca and gh again now, whatever is cached. */
  reload(): Promise<void> {
    this.prs.expire();
    this.post();
    return this.refreshWithProgress();
  }

  /** Collapses or expands a repo, remembers it, and redraws without reloading. */
  async toggle(repoKey: string): Promise<void> {
    await this.collapsed.toggle(repoKey);
    this.post();
  }

  /** Redraws from the last loaded data, and asks gh for what is due. */
  post(): void {
    const { nodes, error, loading: orcaLoading } = this.store.current;
    const targets = this.targets();
    const loading = orcaLoading || !this.prs.answered(targets);
    const fresh = pullRequestList(nodes, this.prs);
    const prErrors = this.prs.errors(targets);
    if (!loading && !error && prErrors.length === 0) this.saved.file.save(fresh);
    const groups = loading && fresh.length === 0 ? this.saved.groups : fresh;
    const currentPath = vscode.workspace.workspaceFolders?.[0]?.uri.fsPath;
    const rows = buildRows(groups, currentPath, this.collapsed.keys);
    const errorText = error ?? (prErrors.length > 0 ? prErrors.join("\n") : undefined);
    const message: ToWebview["message"] = errorText
      ? { kind: "error", text: errorText }
      : !loading && rows.length === 0
        ? { kind: "empty", text: UI.noPrs }
        : undefined;
    this.lastState = { type: "state", rows, message, loading };
    void this.view?.webview.postMessage(this.lastState);
    this.requestPrs();
  }

  /** Asks gh for what is due while the view is visible; a changed answer redraws. */
  requestPrs(): void {
    if (this.visible) this.prs.request(this.targets());
  }

  /** Every worktree with a branch: the ones that can have a PR. */
  private targets(): PrTarget[] {
    return this.store.current.nodes.flatMap((n) => n.worktrees.flatMap((w) => (w.branch ? [{ path: w.path, branch: w.branch }] : [])));
  }
}
