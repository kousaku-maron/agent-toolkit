// The Japanese text the Pull Requests view and its notifications show. Every Japanese UI string of
// the extension lives here (and in package.json), so dev/japanese-allowlist.txt names one file.
// No `vscode` import: the webview bundles it too.

import type { PrState } from "./protocol";

/** GitHub's own words for a PR's state. */
export const PR_STATE_TEXT: Readonly<Record<PrState, string>> = { open: "Open", draft: "Draft" };

export const UI = {
  loading: "Orca と GitHub を読み込んでいます…",
  reloadHint: "右上の ⟳ で読み直せます。",
  noPrs: "手元に worktree がある、自分の開いている PR はありません。",
  orcaNotFound: (command: string) => `orca コマンドが見つかりません（${command}）。設定 reviewDesk.orcaPath に orca の絶対パスを入れてください。`,
  cannotRead: (message: string) => `Orca を読めませんでした: ${message}`,
  ghNotFound: "gh コマンドが見つかりません。GitHub CLI を入れて gh auth login してください。",
  ghFailed: (host: string, message: string) => `${host} から PR を読めませんでした: ${message}`,
  ghRepoFailed: (message: string) => `gh で worktree の GitHub のリポジトリを調べられませんでした: ${message}`,
  folderMissing: (path: string) => `フォルダがありません（worktree が消された可能性があります）: ${path}`,
  alreadyOpen: (path: string) => `すでに開いています: ${path}`,

  /** PR row tooltip. */
  prTooltip: (pr: { number: number; title: string; state: PrState; branch: string }, path: string) =>
    [`${pr.title}`, `#${pr.number}（${PR_STATE_TEXT[pr.state]}）`, `ブランチ: ${pr.branch}`, `worktree: ${path}`].join("\n"),
  /** Screen-reader label of a PR row. */
  prLabel: (title: string, number: number, state: PrState) => `${title}、PR #${number} ${PR_STATE_TEXT[state]}`,

  /** Errors that reach the view through cannotRead or a notification. */
  orcaNotJson: "orca の出力が JSON ではありません",
  orcaBadShape: "orca の出力の形が想定と違います",
  orcaError: (message: string | undefined) => `orca がエラーを返しました: ${message ?? "不明なエラー"}`,
  orcaMissingKey: (key: string) => `orca の出力に result.${key} がありません`,
  orcaCommandMissing: (command: string) => `orca コマンドが見つかりません: ${command}`,
  orcaFailed: (args: string, detail: string) => `orca ${args} が失敗しました: ${detail}`,
  notAbsolute: (path: string) => `worktree のパスが絶対パスではありません: ${path}`,
} as const;
