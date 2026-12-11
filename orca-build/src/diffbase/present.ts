// Words, letters and colors for the diff base; no `vscode` import, so unit tests cover them.
import type { BaseChoice, ChangeKind, ResolvedBase } from "./git";

export type DiffState =
  | { readonly state: "loading" }
  | { readonly state: "error"; readonly message: string }
  | { readonly state: "ready"; readonly base: ResolvedBase; readonly changedFiles: number };

/** The git extension's letters and theme colors, so the explorer looks the same as for local changes. */
export const CHANGE_LOOK: Record<ChangeKind, { badge: string; color: string; tooltip: string }> = {
  modified: { badge: "M", color: "gitDecoration.modifiedResourceForeground", tooltip: "Modified" },
  added: { badge: "A", color: "gitDecoration.addedResourceForeground", tooltip: "Added" },
  deleted: { badge: "D", color: "gitDecoration.deletedResourceForeground", tooltip: "Deleted" },
  renamed: { badge: "R", color: "gitDecoration.renamedResourceForeground", tooltip: "Renamed" },
  untracked: { badge: "U", color: "gitDecoration.untrackedResourceForeground", tooltip: "Untracked" },
  conflicted: { badge: "!", color: "gitDecoration.conflictingResourceForeground", tooltip: "Conflict" },
};

const LABELS: Record<BaseChoice["kind"], { label: string; short: string }> = {
  off: { label: "Off", short: "Off" },
  pr: { label: "PR changes", short: "PR" },
  unpushed: { label: "Unpushed", short: "Unpushed" },
};

export const choiceLabel = (choice: BaseChoice): string => LABELS[choice.kind].label;

/** `Diff: PR`, the status bar's words and the SCM view's title. */
export const diffTitle = (choice: BaseChoice): string => `Diff: ${LABELS[choice.kind].short}`;

/** `origin/main (PR base)` for PR changes, `origin/feature` for Unpushed. */
export const baseName = (base: ResolvedBase): string => (base.source ? `${base.ref} (${base.source})` : base.ref);

export function statusBar(choice: BaseChoice, state: DiffState | undefined): { text: string; tooltip: string } {
  const icon = state?.state === "error" ? "$(warning)" : "$(git-compare)";
  const body = !state
    ? "Diff view is off."
    : state.state === "loading"
      ? "Loading the diff base."
      : state.state === "error"
        ? `${state.message}.`
        : `Comparing with ${baseName(state.base)}.`;
  return { text: `${icon} ${diffTitle(choice)}`, tooltip: `${body} Click to change.` };
}
