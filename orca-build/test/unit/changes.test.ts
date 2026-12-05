import { describe, expect, it } from "vitest";
import { changesState, DIFF_OFF, NO_PR, NO_REPOSITORY, type ChangesInput } from "../../src/changes/state";
import type { FolderViewed } from "../../src/viewed/cache";
import type { FileViewedState } from "../../src/viewed/github";

const ready = { state: "ready", base: { sha: "abc", ref: "origin/main", source: "PR base" }, changedFiles: 11 } as const;
const query = { query: "foo", regex: false, matchCase: false, includeDeleted: false };
const found = { kind: "results", files: [], total: 0, truncated: false, notes: [] } as const;
const pr = (states: FileViewedState[]): FolderViewed => ({
  kind: "pr",
  pr: { id: "PR_1", host: "github.com", owner: "o", repo: "r", number: 1 },
  files: new Map(states.map((s, i) => [`f${i}.ts`, s])),
});
const input = (over: Partial<ChangesInput> = {}): ChangesInput => ({
  choice: { kind: "pr" },
  state: ready,
  folder: undefined,
  viewed: pr(["VIEWED", "VIEWED", "VIEWED", "DISMISSED", ...Array<FileViewedState>(7).fill("UNVIEWED")]),
  search: { query, results: found },
  ...over,
});

describe("changesState", () => {
  it("counts the PR's files that are VIEWED on GitHub", () => {
    expect(changesState(input())).toEqual({
      type: "state",
      folder: undefined,
      viewed: { kind: "progress", viewed: 3, total: 11, text: "3 / 11 viewed" },
      search: { query, disabled: undefined, results: found },
    });
  });

  it("shows only a sentence while Diff is off", () => {
    expect(changesState(input({ choice: { kind: "off" }, state: undefined }))).toEqual({ type: "message", message: DIFF_OFF });
  });

  it("hides progress while GitHub is read, explains no PR or a failed read, and says when the PR has no files", () => {
    const viewed = (over: Partial<ChangesInput>) => {
      const state = changesState(input(over));
      return state.type === "state" ? state.viewed : state;
    };
    expect(viewed({ viewed: { kind: "loading" } })).toEqual({ kind: "hidden" });
    expect(viewed({ viewed: { kind: "no-pr" } })).toEqual({ kind: "note", text: NO_PR });
    expect(viewed({ viewed: { kind: "error", message: "gh not found" } })).toEqual({
      kind: "note",
      text: "Could not read Viewed from GitHub: gh not found",
    });
    expect(viewed({ viewed: pr([]) })).toEqual({ kind: "note", text: "No changed files." });
  });

  it("shows the PR's progress whatever the diff base says", () => {
    const state = changesState(input({ choice: { kind: "unpushed" }, state: { state: "error", message: "This branch has no upstream branch" } }));
    expect(state.type === "state" && state.viewed).toEqual({ kind: "progress", viewed: 3, total: 11, text: "3 / 11 viewed" });
  });

  it("names the folder it speaks for", () => {
    const state = changesState(input({ folder: "app" }));
    expect(state.type === "state" && state.folder).toBe("app");
  });

  it("disables the search with a reason while loading or failing, keeping the query", () => {
    const search = (over: Partial<ChangesInput>) => {
      const state = changesState(input(over));
      return state.type === "state" ? state.search : state;
    };
    const disabled = (reason: string) => ({ query, disabled: reason, results: { kind: "idle" } });
    expect(search({ state: { state: "loading" } })).toEqual(disabled("Waiting for the diff base…"));
    expect(search({ state: { state: "error", message: "x" } })).toEqual(disabled("No diff base to search against."));
  });

  it("asks for a trusted git folder when there is none", () => {
    expect(changesState(undefined)).toEqual({ type: "message", message: NO_REPOSITORY });
  });
});
