// The "Review Desk" section in the Explorer: the Viewed progress of the folder the status bar speaks
// for, and Search in Changes. A thin view over DiffBaseController,
// ViewedController and SearchController.
import { randomBytes } from "node:crypto";
import * as vscode from "vscode";
import type { CommentsController } from "../comments/controller";
import type { DiffBaseController } from "../diffbase/controller";
import { CHANGES_BODY, renderHtml } from "../html";
import type { SearchController } from "../search/controller";
import type { ViewedController } from "../viewed/controller";
import type { ViewedMarks } from "../viewed/store";
import type { FromChanges, OpenTarget, SearchQuery, ToChanges } from "./protocol";
import { changesState } from "./state";

export class ChangesView implements vscode.WebviewViewProvider, vscode.Disposable {
  static readonly id = "reviewDesk.changes";

  private view: vscode.WebviewView | undefined;
  private readonly disposables: vscode.Disposable[];
  /** Last state sent to the webview (read by the integration test). */
  lastState: ToChanges | undefined;

  constructor(
    private readonly extensionUri: vscode.Uri,
    private readonly diffBase: DiffBaseController,
    private readonly viewed: ViewedController,
    private readonly search: SearchController,
    marks: ViewedMarks,
    private readonly comments: CommentsController,
  ) {
    this.disposables = [
      diffBase.onDidChange(() => this.post()),
      marks.onChange(() => this.post()),
      search.onDidChange(() => this.post()),
      comments.onDidChange(() => this.post()),
    ];
    this.post();
  }

  resolveWebviewView(view: vscode.WebviewView): void {
    this.view = view;
    const dist = vscode.Uri.joinPath(this.extensionUri, "dist");
    view.webview.options = { enableScripts: true, localResourceRoots: [dist] };
    view.webview.html = renderHtml({
      cspSource: view.webview.cspSource,
      nonce: randomBytes(16).toString("base64"),
      scriptUri: view.webview.asWebviewUri(vscode.Uri.joinPath(dist, "changes.js")).toString(),
      styleUri: view.webview.asWebviewUri(vscode.Uri.joinPath(dist, "changes.css")).toString(),
      codiconUri: view.webview.asWebviewUri(vscode.Uri.joinPath(dist, "codicons", "codicon.css")).toString(),
      lang: "en",
      body: CHANGES_BODY,
    });
    view.webview.onDidReceiveMessage((message: FromChanges) => {
      if (message.type === "ready") this.post();
      else if (message.type === "search" && isQuery(message.query)) void this.search.setQuery(message.query);
      else if (message.type === "open" && isTarget(message)) void this.search.open(message);
    });
    view.onDidDispose(() => (this.view = undefined));
  }

  /** Redraws from the active folder. */
  post(): void {
    const diff = this.diffBase.active;
    this.lastState = changesState(
      diff && {
        choice: diff.choice,
        state: diff.state,
        folder: (vscode.workspace.workspaceFolders?.length ?? 0) > 1 ? diff.folder.name : undefined,
        progress: this.viewed.progress(diff),
        search: { query: this.search.query, results: this.search.results },
        comments: this.comments.counts(diff.key),
      },
    );
    void this.view?.webview.postMessage(this.lastState);
  }

  dispose(): void {
    for (const d of this.disposables) d.dispose();
  }
}

function isQuery(q: SearchQuery): boolean {
  return typeof q?.query === "string" && [q.regex, q.matchCase, q.includeDeleted].every((b) => typeof b === "boolean");
}

function isTarget(t: OpenTarget): boolean {
  return (
    typeof t.repoPath === "string" &&
    (t.side === "added" || t.side === "deleted") &&
    Number.isInteger(t.line) &&
    t.line > 0 &&
    Array.isArray(t.column) &&
    t.column.every(Number.isInteger)
  );
}
