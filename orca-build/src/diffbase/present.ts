// Words, letters and colors for the diff base; no `vscode` import, so unit tests cover them.
import { shortSha, type BaseChoice, type ChangeKind, type ResolvedBase } from "./git";

export type DiffState =
  | { readonly state: "loading" }
  | { readonly state: "error"; readonly message: string }
  | { readonly state: "ready"; readonly base: ResolvedBase; readonly changedFiles: number };

/** The git extension's letters and theme colors, so the explorer looks the same as for local changes. */
export const CHANGE_LOOK: Record<ChangeKind, { badge: string; color: string; tooltip: string }> = {
  modified: { badge: "M", color: "gitDecoration.modifiedResourceForeground", tooltip: "変更" },
  added: { badge: "A", color: "gitDecoration.addedResourceForeground", tooltip: "追加" },
  deleted: { badge: "D", color: "gitDecoration.deletedResourceForeground", tooltip: "削除" },
  renamed: { badge: "R", color: "gitDecoration.renamedResourceForeground", tooltip: "名前の変更" },
  untracked: { badge: "U", color: "gitDecoration.untrackedResourceForeground", tooltip: "追跡外" },
  conflicted: { badge: "!", color: "gitDecoration.conflictingResourceForeground", tooltip: "競合" },
};

export function choiceLabel(choice: BaseChoice): string {
  switch (choice.kind) {
    case "off":
      return "通常";
    case "pr":
      return "PR 全体";
    case "unpushed":
      return "未 push";
    case "commit":
      return `${shortSha(choice.sha)} から`;
  }
}

export function statusBar(
  choice: BaseChoice,
  state: DiffState | undefined,
  folderName?: string,
): { text: string; tooltip: string } {
  const label = choiceLabel(choice);
  const icon = state?.state === "error" ? "$(warning)" : "$(git-compare)";
  const body = !state
    ? "この機能の表示なし（VS Code 標準の git の表示だけ）"
    : state.state === "loading"
      ? "読み込み中…"
      : state.state === "error"
        ? state.message
        : `${state.base.detail} → 今の作業ツリー\n\n変わったファイル: ${state.changedFiles}`;
  const where = folderName ? `（${folderName}）` : "";
  return { text: `${icon} 差分: ${label}`, tooltip: `差分の比較先${where}: ${label}\n\n${body}\n\n押して比較先を選ぶ` };
}
