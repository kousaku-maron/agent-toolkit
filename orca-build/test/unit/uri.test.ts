import { describe, expect, it } from "vitest";
import { folderUriParts } from "../../src/uri";

describe("folderUriParts", () => {
  it("builds a file URI for the worktree path", () => {
    expect(folderUriParts("/home/me/orca/workspaces/alpha/wt")).toEqual({
      scheme: "file",
      authority: "",
      path: "/home/me/orca/workspaces/alpha/wt",
    });
  });

  it("rejects relative paths", () => {
    expect(() => folderUriParts("wt")).toThrow(/not absolute/);
  });
});
