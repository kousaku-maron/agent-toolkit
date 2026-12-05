// The Explorer section's words, from the active folder's diff base and its PR's Viewed. No `vscode` import.
import type { BaseChoice } from "../diffbase/git";
import type { DiffState } from "../diffbase/present";
import type { FolderViewed } from "../viewed/cache";
import type { SearchQuery, SearchResults, SearchState, ToChanges, ViewedState } from "./protocol";

export interface ChangesInput {
  readonly choice: BaseChoice;
  readonly state: DiffState | undefined;
  readonly folder: string | undefined;
  readonly viewed: FolderViewed;
  readonly search: { readonly query: SearchQuery; readonly results: SearchResults };
}

export const NO_REPOSITORY = "Open a trusted git repository folder to compare changes.";
export const DIFF_OFF = "Diff is off. Turn it on in the status bar to review changes.";
export const NO_PR = "No pull request for this branch. Viewed follows the PR on GitHub.";

function viewedState(viewed: FolderViewed): ViewedState {
  switch (viewed.kind) {
    case "loading":
      return { kind: "hidden" };
    case "no-pr":
      return { kind: "note", text: NO_PR };
    case "error":
      return { kind: "note", text: `Could not read Viewed from GitHub: ${viewed.message}` };
    case "pr": {
      const total = viewed.files.size;
      if (total === 0) return { kind: "note", text: "No changed files." };
      const count = [...viewed.files.values()].filter((s) => s === "VIEWED").length;
      return { kind: "progress", viewed: count, total, text: `${count} / ${total} viewed` };
    }
  }
}

export function changesState(input: ChangesInput | undefined): ToChanges {
  if (!input) return { type: "message", message: NO_REPOSITORY };
  const { choice, state } = input;
  if (choice.kind === "off") return { type: "message", message: DIFF_OFF };
  const viewed = viewedState(input.viewed);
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
  return { type: "state", folder: input.folder, viewed, search };
}
