import { describe, expect, it } from "vitest";
import { changesState, DIFF_OFF, NO_REPOSITORY, type ChangesInput } from "../../src/changes/state";

const ready = { state: "ready", base: { sha: "abc", ref: "origin/main", source: "PR base" }, changedFiles: 11 } as const;
const input = (over: Partial<ChangesInput> = {}): ChangesInput => ({
  choice: { kind: "pr" },
  state: ready,
  folder: undefined,
  progress: { viewed: 3, total: 11 },
  ...over,
});

describe("changesState", () => {
  it("counts viewed files", () => {
    expect(changesState(input())).toEqual({
      type: "state",
      folder: undefined,
      viewed: { kind: "progress", viewed: 3, total: 11, text: "3 / 11 viewed" },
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

  it("asks for a trusted git folder when there is none", () => {
    expect(changesState(undefined)).toEqual({ type: "message", message: NO_REPOSITORY });
  });
});
