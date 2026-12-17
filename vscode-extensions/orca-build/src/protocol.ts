// Messages and rows shared by the extension and the sidebar webview. Types only.
/** An open PR, or a draft one. */
export type PrState = "open" | "draft";

/** A GitHub repository with PRs on screen. */
export interface RepoRow {
  readonly kind: "repo";
  readonly key: string;
  /** The repository's key (`host/owner/name`), which collapsing goes by. */
  readonly repo: string;
  readonly label: string;
  readonly tooltip: string;
  /** Whether its PRs are shown. */
  readonly expanded: boolean;
}

export interface PrRow {
  readonly kind: "pr";
  readonly key: string;
  /** The PR's title. */
  readonly label: string;
  readonly number: number;
  readonly state: PrState;
  readonly url: string;
  /** The worktree that has the PR's branch checked out. */
  readonly path: string;
  readonly tooltip: string;
  /** The worktree this window has open. */
  readonly current: boolean;
  /** Key of the repo row it sits under. */
  readonly parentKey: string;
}

export type Row = RepoRow | PrRow;

export type ToWebview = {
  readonly type: "state";
  readonly rows: readonly Row[];
  readonly message?: { readonly kind: "error" | "empty"; readonly text: string };
  /** The first load has not settled yet. */
  readonly loading: boolean;
};

export type FromWebview =
  | { readonly type: "ready" }
  /** Open the worktree at `path`. */
  | { readonly type: "open"; readonly path: string }
  /** Collapse or expand the repository with this key (RepoRow.repo). */
  | { readonly type: "toggle"; readonly repo: string };

/** `data-vscode-context` on a PR row; VS Code passes it to the right-click menu commands. */
export interface RowContext {
  readonly webviewSection: "pr";
  readonly path: string;
  readonly url: string;
  readonly preventDefaultContextMenuItems: true;
}
