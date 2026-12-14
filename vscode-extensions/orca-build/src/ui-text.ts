// The Japanese text the Repositories view and its notifications show. Every Japanese UI string of
// the extension lives here (and in package.json), so dev/japanese-allowlist.txt names one file.
// No `vscode` import: the webview bundles it too.

import type { SessionStatus } from "./model";

export type StatusKey = Exclude<SessionStatus, "none">;

export const STATUS: Readonly<Record<StatusKey, string>> = { running: "動作中", unread: "未読", done: "終了" };

export const UI = {
  loading: "Orca を読み込んでいます…",
  reloadHint: "右上の ⟳ で読み直せます。",
  noRepos: "Orca にリポジトリがありません。Orca でリポジトリを追加してください。",
  orcaNotFound: (command: string) => `orca コマンドが見つかりません（${command}）。設定 orcaBuild.orcaPath に orca の絶対パスを入れてください。`,
  cannotRead: (message: string) => `Orca を読めませんでした: ${message}`,
  folderMissing: (path: string) => `フォルダがありません（worktree が消された可能性があります）: ${path}`,
  alreadyOpen: (path: string) => `すでに開いています: ${path}`,

  /** Screen-reader label of a session row, and of a repo row that holds sessions in that state. */
  rowStatus: (label: string, status: StatusKey) => `${label}、${STATUS[status]}`,
  repoSummary: (label: string, status: StatusKey) => `${label}、中に${STATUS[status]}あり`,

  /** Session tooltip. */
  nameWithStatus: (name: string, status: StatusKey) => `${name}（${STATUS[status]}）`,
  conversation: (madeWorktree: boolean) => (madeWorktree ? "この worktree を作った会話" : "会話"),
  titleByAgent: (agent: string, of: string) => `題名は ${agent} が${of}に付けたもの`,
  titleGenerated: (of: string) => `題名は、${of}の最初の依頼と最後の返事から Orca Build が claude で作ったもの`,
  titleOpening: (of: string) => `題名は${of}の冒頭（エージェントの題名も生成した題名もまだ無い）`,
  createdBy: (origin: string) => `作った会話: ${origin}`,
  task: (name: string) => `作業名: ${name}`,
  conversationName: (name: string) => `会話名: ${name}`,
  branch: (name: string) => `ブランチ: ${name}`,
  path: (path: string) => `場所: ${path}`,
  request: (text: string) => `依頼: ${text}`,
  lastReply: (text: string) => `最後の返事: ${text}`,

  /** A pstack wrapper worktree, which Orca does not know. */
  wrapperOrigin: (agent: string, id: string, date: string | undefined) => `${agent} の会話 ${id}${date ? `（${date}）` : ""}`,
  wrapperNote: "pstack のラッパーの worktree。Orca に無いので状態の印は出さない（経過時間はファイルの最終更新から）",

  /** Errors that reach the view through cannotRead or a notification. */
  orcaNotJson: "orca の出力が JSON ではありません",
  orcaBadShape: "orca の出力の形が想定と違います",
  orcaError: (message: string | undefined) => `orca がエラーを返しました: ${message ?? "不明なエラー"}`,
  orcaMissingKey: (key: string) => `orca の出力に result.${key} がありません`,
  orcaCommandMissing: (command: string) => `orca コマンドが見つかりません: ${command}`,
  orcaFailed: (args: string, detail: string) => `orca ${args} が失敗しました: ${detail}`,
  notAbsolute: (path: string) => `worktree のパスが絶対パスではありません: ${path}`,
  claudeTimeout: (seconds: number) => `claude が ${seconds} 秒で終わらなかった`,
  claudeExit: (code: number | null, stderr: string) => `claude が終了コード ${code} で終わった: ${stderr}`,
} as const;
