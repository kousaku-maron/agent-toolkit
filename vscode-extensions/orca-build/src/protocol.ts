// Messages and rows shared by the extension and the sidebar webview. Types only.
import type { PullRequest, SessionStatus } from "./model";

export interface RepoRow {
  readonly kind: "repo";
  readonly key: string;
  readonly label: string;
  readonly path: string;
  readonly tooltip: string;
  /** Whether its sessions are shown; undefined when it has none. */
  readonly expanded: boolean | undefined;
  /** While collapsed: the strongest marker among the hidden sessions, if any needs noticing. */
  readonly summary: "running" | "unread" | undefined;
}

export interface SessionRow {
  readonly kind: "session";
  readonly key: string;
  readonly label: string;
  readonly path: string;
  readonly status: SessionStatus;
  /** "now", "5m", "3h", "2d", or "" when unknown. */
  readonly age: string;
  readonly tooltip: string;
  /** The worktree this window has open. */
  readonly current: boolean;
  /** Key of the repo row it sits under. */
  readonly parentKey: string;
  /** Shown as a second line under the label. */
  readonly pr?: PullRequest;
}

export type Row = RepoRow | SessionRow;

export type ToWebview = {
  readonly type: "state";
  readonly rows: readonly Row[];
  readonly message?: { readonly kind: "error" | "empty"; readonly text: string };
  /** The first load has not settled yet. */
  readonly loading: boolean;
};

export type FromWebview =
  | { readonly type: "ready" }
  | { readonly type: "open"; readonly path: string }
  /** Collapse or expand the repo at `path`. */
  | { readonly type: "toggle"; readonly path: string }
  /** Open a session's PR in the browser. */
  | { readonly type: "openPr"; readonly url: string };

/** `data-vscode-context` on a row; VS Code passes it to the right-click menu commands. */
export interface RowContext {
  readonly webviewSection: Row["kind"];
  readonly path: string;
  readonly preventDefaultContextMenuItems: true;
}
