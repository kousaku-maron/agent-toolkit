import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import {
  buildTree,
  chooseTitle,
  CONVERSATION_TITLE_MAX,
  formatAge,
  OrcaOutputError,
  parseRepoList,
  parseSessions,
  requestText,
  sessionStatus,
  shortConversationName,
} from "../../src/model";

const fixture = (name: string) => readFileSync(join(__dirname, "..", "fixtures", name), "utf8");

describe("parseRepoList", () => {
  it("reads repos and falls back to the folder name when displayName is empty", () => {
    expect(parseRepoList(fixture("repo-list.json"))).toEqual([
      { id: "repo-a", name: "alpha", path: "/home/me/workspace/alpha" },
      { id: "repo-b", name: "beta", path: "/home/me/workspace/beta" },
      { id: "repo-c", name: "gamma", path: "/home/me/workspace/gamma" },
    ]);
  });

  it("reports Orca's error envelope", () => {
    const text = JSON.stringify({ ok: false, error: { code: "x", message: "runtime not running" } });
    expect(() => parseRepoList(text)).toThrow(/runtime not running/);
  });

  it("rejects non-JSON and missing lists", () => {
    expect(() => parseRepoList("orca: not found")).toThrow(OrcaOutputError);
    expect(() => parseRepoList(JSON.stringify({ ok: true, result: {} }))).toThrow(/result\.repos/);
  });
});

describe("parseSessions", () => {
  const sessions = parseSessions(fixture("worktree-ps.json"));
  const ids = sessions.map((s) => s.worktreeId);

  it("leaves out Bot homes, archived rows, other hosts, and idle main checkouts", () => {
    expect(ids).toEqual([
      "repo-a::/wt/running",
      "repo-a::/wt/unread",
      "repo-a::/wt/done",
      "repo-b::/home/me/workspace/beta",
      "repo-zzz::/wt/orphan",
    ]);
  });

  it("marks running / unread / done", () => {
    const status = Object.fromEntries(sessions.map((s) => [s.worktreeId, s.status]));
    expect(status["repo-a::/wt/running"]).toBe("running");
    expect(status["repo-a::/wt/unread"]).toBe("unread");
    expect(status["repo-a::/wt/done"]).toBe("done");
    expect(status["repo-b::/home/me/workspace/beta"]).toBe("running");
  });

  it("shortens the branch and flattens the prompt", () => {
    const running = sessions[0]!;
    expect(running.branch).toBe("me/feature-x");
    expect(running.lastPrompt).toBe("実装して ください");
    expect(running.lastMessage).toBe("進めています");
  });

  it("titles rows by task name, else conversation name, else worktree name", () => {
    const byId = Object.fromEntries(sessions.map((s) => [s.worktreeId, s]));
    expect(byId["repo-a::/wt/running"]).toMatchObject({ name: "機能 X の実装", titleSource: "task", worktreeName: "Feature X" });
    expect(byId["repo-a::/wt/done"]).toMatchObject({ name: "Old task", titleSource: "worktree" });
    // Two agents: the most recent one (updatedAt 5000) has only a conversation name.
    expect(byId["repo-a::/wt/unread"]).toMatchObject({
      name: "ログイン画面の不具合を直して",
      titleSource: "conversation",
      worktreeName: "me/fix-y",
      titleRequest: { key: "s-unread", firstPrompt: "ログイン画面の不具合を直して", lastReply: "直しました" },
    });
  });
});

describe("chooseTitle", () => {
  it("prefers taskTitle, then the agent's displayName", () => {
    expect(chooseTitle([{ taskTitle: "A", displayName: "B" }], "wt").name).toBe("A");
    expect(chooseTitle([{ taskTitle: null, displayName: "B", conversationName: "C" }], "wt").name).toBe("B");
  });

  it("uses the agent with the latest updatedAt, falling back to stateStartedAt", () => {
    const agents = [
      { taskTitle: "older", updatedAt: 10 },
      { taskTitle: "newer", stateStartedAt: 20 },
    ];
    expect(chooseTitle(agents, "wt").name).toBe("newer");
  });

  it("keys the title request by orcaSessionId, else address", () => {
    const base = { conversationName: "c", prompt: "p" };
    expect(chooseTitle([{ ...base, orcaSessionId: "id", address: "addr" }], "wt").titleRequest?.key).toBe("id");
    expect(chooseTitle([{ ...base, address: "addr" }], "wt").titleRequest?.key).toBe("addr");
    expect(chooseTitle([{ conversationName: "c" }], "wt").titleRequest).toBeUndefined();
  });

  it("falls back to the worktree name when there is no agent or name", () => {
    expect(chooseTitle([], "wt")).toEqual({ name: "wt", titleSource: "worktree" });
    expect(chooseTitle([{ prompt: "x" }], "wt")).toEqual({ name: "wt", titleSource: "worktree" });
  });
});

describe("shortConversationName", () => {
  it("keeps one line, drops Orca's trailing dots, and cuts long names", () => {
    expect(shortConversationName("直して\nください...")).toBe("直して ください");
    expect(shortConversationName("あ".repeat(60))).toBe(`${"あ".repeat(CONVERSATION_TITLE_MAX)}…`);
  });
});

describe("requestText", () => {
  it("drops Orca's dispatch preamble", () => {
    expect(requestText("You are working inside Orca.\n=== TASK ===\n直して")).toBe("直して");
    expect(requestText("直接の依頼")).toBe("直接の依頼");
  });
});

describe("sessionStatus", () => {
  it("prefers running over unread", () => {
    expect(sessionStatus({ status: "working", unread: true })).toBe("running");
    expect(sessionStatus({ status: "inactive", unread: true, agents: [{ state: "done" }] })).toBe("unread");
    expect(sessionStatus({ status: "done" })).toBe("done");
  });
});

describe("buildTree", () => {
  it("nests sessions under repos in Orca's order, newest first, and drops orphans", () => {
    const tree = buildTree(parseRepoList(fixture("repo-list.json")), parseSessions(fixture("worktree-ps.json")));
    expect(tree.map((n) => [n.repo.id, n.sessions.map((s) => s.name)])).toEqual([
      ["repo-a", ["ログイン画面の不具合を直して", "機能 X の実装", "Old task"]],
      ["repo-b", ["main"]],
      ["repo-c", []],
    ]);
  });
});

describe("formatAge", () => {
  const now = 10 * 24 * 3600_000;
  it("formats short ages", () => {
    expect(formatAge(0, now)).toBe("");
    expect(formatAge(now - 10_000, now)).toBe("now");
    expect(formatAge(now - 5 * 60_000, now)).toBe("5m");
    expect(formatAge(now - 3 * 3600_000, now)).toBe("3h");
    expect(formatAge(now - 3 * 24 * 3600_000, now)).toBe("3d");
  });
});
