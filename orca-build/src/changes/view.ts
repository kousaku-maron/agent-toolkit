// The "Orca Build" section in the Explorer: the Viewed progress of the folder the status bar speaks
// for. A thin view over DiffBaseController and ViewedController.
import { randomBytes } from "node:crypto";
import * as vscode from "vscode";
import type { DiffBaseController } from "../diffbase/controller";
import { CHANGES_BODY, renderHtml } from "../html";
import type { ViewedController } from "../viewed/controller";
import type { ViewedMarks } from "../viewed/store";
import type { FromChanges, ToChanges } from "./protocol";
import { changesState } from "./state";

export class ChangesView implements vscode.WebviewViewProvider, vscode.Disposable {
  static readonly id = "orcaBuild.changes";

  private view: vscode.WebviewView | undefined;
  private readonly disposables: vscode.Disposable[];
  /** Last state sent to the webview (read by the integration test). */
  lastState: ToChanges | undefined;

  constructor(
    private readonly extensionUri: vscode.Uri,
    private readonly diffBase: DiffBaseController,
    private readonly viewed: ViewedController,
    marks: ViewedMarks,
  ) {
    this.disposables = [diffBase.onDidChange(() => this.post()), marks.onChange(() => this.post())];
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
      },
    );
    void this.view?.webview.postMessage(this.lastState);
  }

  dispose(): void {
    for (const d of this.disposables) d.dispose();
  }
}
