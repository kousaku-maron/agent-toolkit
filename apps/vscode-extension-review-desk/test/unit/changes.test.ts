import { describe, expect, it } from "vitest";
import { changesState, DIFF_OFF, NO_REPOSITORY, type ChangesInput } from "../../src/changes/state";

const ready = { state: "ready", base: { sha: "abc", ref: "origin/main", source: "PR base" }, changedFiles: 11 } as const;
const query = { query: "foo", regex: false, matchCase: false, includeDeleted: false };
const found = { kind: "results", files: [], total: 0, truncated: false, notes: [] } as const;
const input = (over: Partial<ChangesInput> = {}): ChangesInput => ({
  choice: { kind: "pr" },
  state: ready,
  folder: undefined,
  progress: { viewed: 3, total: 11 },
  search: { query, results: found },
  comments: { total: 0, outdated: 0 },
  ...over,
});

describe("changesState", () => {
  it("counts viewed files", () => {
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

  it("explains a failing base, hides progress while loading, and says when nothing changed", () => {
    const viewed = (over: Partial<ChangesInput>) => {
      const state = changesState(input(over));
      return state.type === "state" ? state.viewed : state;
    };
    expect(viewed({ state: { state: "loading" } })).toEqual({ kind: "hidden" });
    expect(viewed({ choice: { kind: "unpushed" }, state: { state: "error", message: "This branch has no upstream branch" } })).toEqual({
      kind: "note",
      text: "This branch has no upstream branch.",
    });
    expect(viewed({ progress: { viewed: 0, total: 0 } })).toEqual({ kind: "note", text: "No changed files." });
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

  it("counts comments for AI, also while Diff is off, and says nothing when there are none", () => {
    const comments = { total: 3, outdated: 1 };
    expect(changesState(input({ comments }))).toMatchObject({ type: "state", comments: "3 comments for AI · 1 outdated" });
    expect(changesState(input({ comments, choice: { kind: "off" }, state: undefined }))).toEqual({
      type: "message",
      message: DIFF_OFF,
      comments: "3 comments for AI · 1 outdated",
    });
    expect(changesState(input())).toMatchObject({ comments: undefined });
  });

  it("asks for a trusted git folder when there is none", () => {
    expect(changesState(undefined)).toEqual({ type: "message", message: NO_REPOSITORY });
  });
});
