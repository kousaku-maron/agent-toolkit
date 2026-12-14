// Messages shared by the extension and the Explorer section's webview. Types only, and no imports:
// the webview is type-checked without Node's types.

export type ViewedState =
  | { readonly kind: "progress"; readonly viewed: number; readonly total: number; readonly text: string }
  | { readonly kind: "note"; readonly text: string }
  | { readonly kind: "hidden" };

export interface SearchQuery {
  readonly query: string;
  readonly regex: boolean;
  readonly matchCase: boolean;
  readonly includeDeleted: boolean;
}

export type Side = "added" | "deleted";

/** [start, end) in UTF-16 code units. */
export type Range = readonly [number, number];

export interface SearchMatch {
  readonly side: Side;
  /** 1-based: the working file's line for added, the base file's for deleted. */
  readonly line: number;
  /** The line, cut around the first match when long. */
  readonly text: string;
  /** The matches in `text`. */
  readonly ranges: readonly Range[];
  /** The first match in the whole line, for the editor's selection. */
  readonly column: Range;
}

export interface SearchFile {
  readonly repoPath: string;
  readonly matches: readonly SearchMatch[];
}

export type SearchResults =
  | { readonly kind: "idle" }
  | { readonly kind: "searching" }
  | { readonly kind: "error"; readonly message: string }
  | {
      readonly kind: "results";
      readonly files: readonly SearchFile[];
      /** Matching lines shown, at most the limit. */
      readonly total: number;
      /** More lines matched than the limit. */
      readonly truncated: boolean;
      /** What the search could not cover (a diff over the budget, big untracked files). */
      readonly notes: readonly string[];
    };

export interface SearchState {
  readonly query: SearchQuery;
  /** Why the search cannot run now, or undefined when it can. */
  readonly disabled: string | undefined;
  readonly results: SearchResults;
}

export interface OpenTarget {
  readonly repoPath: string;
  readonly side: Side;
  readonly line: number;
  readonly column: Range;
}

export type ToChanges =
  | {
      readonly type: "state";
      /** The folder it speaks for, named only when the workspace has several. */
      readonly folder: string | undefined;
      readonly viewed: ViewedState;
      readonly search: SearchState;
      /** `3 comments for AI · 1 outdated`, or undefined when there are none. */
      readonly comments?: string;
    }
  /** No trusted git folder, or Diff is off in the status bar: only this message (and the comments) is shown. */
  | { readonly type: "message"; readonly message: string; readonly comments?: string };

export type FromChanges =
  | { readonly type: "ready" }
  | { readonly type: "search"; readonly query: SearchQuery }
  | ({ readonly type: "open" } & OpenTarget);
