// The Explorer section's words, from the active folder's diff base. No `vscode` import.
import { countText } from "../comments/format";
import type { BaseChoice } from "../diffbase/git";
import type { DiffState } from "../diffbase/present";
import type { SearchQuery, SearchResults, SearchState, ToChanges, ViewedState } from "./protocol";

export interface ChangesInput {
  readonly choice: BaseChoice;
  readonly state: DiffState | undefined;
  readonly folder: string | undefined;
  readonly progress: { readonly viewed: number; readonly total: number };
  readonly search: { readonly query: SearchQuery; readonly results: SearchResults };
  readonly comments: { readonly total: number; readonly outdated: number };
}

export const NO_REPOSITORY = "Open a trusted git repository folder to compare changes.";
export const DIFF_OFF = "Diff is off. Turn it on in the status bar to review changes.";

export function changesState(input: ChangesInput | undefined): ToChanges {
  if (!input) return { type: "message", message: NO_REPOSITORY };
  const { choice, state, progress } = input;
  const comments = countText(input.comments.total, input.comments.outdated);
  if (choice.kind === "off") return { type: "message", message: DIFF_OFF, comments };
  const viewed: ViewedState =
    state?.state === "error"
      ? { kind: "note", text: `${state.message}.` }
      : state?.state !== "ready"
        ? { kind: "hidden" }
        : progress.total === 0
          ? { kind: "note", text: "No changed files." }
          : { kind: "progress", ...progress, text: `${progress.viewed} / ${progress.total} viewed` };
  const disabled =
    state?.state === "loading"
      ? "Waiting for the diff base…"
      : state?.state === "error"
        ? "No diff base to search against."
        : undefined;
  const search: SearchState = {
    query: input.search.query,
    disabled,
    results: disabled ? { kind: "idle" } : input.search.results,
  };
  return { type: "state", folder: input.folder, viewed, search, comments };
}
