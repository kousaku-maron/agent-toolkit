// Messages shared by the extension and the Explorer section's webview. Types only, and no imports:
// the webview is type-checked without Node's types.

export type ViewedState =
  | { readonly kind: "progress"; readonly viewed: number; readonly total: number; readonly text: string }
  | { readonly kind: "note"; readonly text: string }
  | { readonly kind: "hidden" };

export type ToChanges =
  | {
      readonly type: "state";
      /** The folder it speaks for, named only when the workspace has several. */
      readonly folder: string | undefined;
      readonly viewed: ViewedState;
    }
  /** No trusted git folder, or Diff is off in the status bar: only this message is shown. */
  | { readonly type: "message"; readonly message: string };

export type FromChanges = { readonly type: "ready" };
