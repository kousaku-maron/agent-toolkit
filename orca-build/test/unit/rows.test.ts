import { describe, expect, it } from "vitest";
import type { RepoNode, Session } from "../../src/model";
import { buildRows, summaryStatus } from "../../src/rows";

const now = 100 * 3600_000;
const session = (over: Partial<Session>): Session => ({
  worktreeId: "wt",
  repoId: "r1",
  name: "Task",
  titleSource: "worktree",
  worktreeName: "Task",
  path: "/w/task",
  branch: "me/task",
  status: "done",
  lastActivityAt: now - 3 * 3600_000,
  lastPrompt: undefined,
  lastMessage: undefined,
  workingAgentText: [],
  ...over,
});
const nodes: RepoNode[] = [
  {
    repo: { id: "r1", name: "web", path: "/repos/web" },
    sessions: [
      session({ worktreeId: "a", name: "Usage dashboard", path: "/w/a", status: "running", lastActivityAt: now }),
      session({ worktreeId: "b", name: "Invite by email", path: "/w/b", lastPrompt: "招待を作って", lastMessage: "作りました" }),
    ],
  },
  { repo: { id: "r2", name: "api", path: "/repos/api" }, sessions: [] },
];

describe("buildRows", () => {
  const rows = buildRows(nodes, now, "/w/a");

  it("lists each repo followed by its sessions, flat", () => {
    expect(rows.map((r) => [r.kind, r.label])).toEqual([
      ["repo", "web"],
      ["session", "Usage dashboard"],
      ["session", "Invite by email"],
      ["repo", "api"],
    ]);
  });

  it("gives sessions a status, a short age, and marks the open worktree", () => {
    expect(rows[1]).toMatchObject({ status: "running", age: "now", current: true, path: "/w/a" });
    expect(rows[2]).toMatchObject({ status: "done", age: "3h", current: false });
  });

  it("moves the branch and conversation into the tooltip", () => {
    expect(rows[2]?.label).toBe("Invite by email");
    expect(rows[2]?.tooltip).toBe(
      "Invite by email（終了）\nworktree: Task\nブランチ: me/task\n場所: /w/b\n依頼: 招待を作って\n最後の返事: 作りました",
    );
    expect(rows[0]?.tooltip).toBe("/repos/web");
  });
});

describe("collapsing", () => {
  it("hides a collapsed repo's sessions and marks expanded state", () => {
    const rows = buildRows(nodes, now, undefined, new Set(["/repos/web"]));
    expect(rows.map((r) => r.label)).toEqual(["web", "api"]);
    expect(rows[0]).toMatchObject({ kind: "repo", expanded: false, summary: "running" });
    // A repo without sessions has nothing to expand.
    expect(rows[1]).toMatchObject({ kind: "repo", expanded: undefined, summary: undefined });
  });

  it("shows no summary while expanded, and links sessions to their repo", () => {
    const rows = buildRows(nodes, now, undefined);
    expect(rows[0]).toMatchObject({ expanded: true, summary: undefined });
    expect(rows[1]).toMatchObject({ kind: "session", parentKey: "repo:r1" });
  });

  it("summarizes with the strongest status that needs noticing", () => {
    const of = (...statuses: Session["status"][]) => summaryStatus(statuses.map((status) => session({ status })));
    expect(of("done", "active", "unread", "running")).toBe("running");
    expect(of("active", "unread", "done")).toBe("unread");
    expect(of("done", "active")).toBe("active");
    expect(of("done", "done")).toBeUndefined();
  });
});
