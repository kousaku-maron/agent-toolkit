import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import {
  buildTree,
  formatAge,
  OrcaOutputError,
  parseLinkedPr,
  PR_STATES,
  parseRepoList,
  parseSessions,
  requestText,
  sessionStatus,
  titleInputs,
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

  it("starts a row with the conversation's opening, never the bot's task name, and the worktree name without an agent", () => {
    const byId = Object.fromEntries(sessions.map((s) => [s.worktreeId, s]));
    expect(byId["repo-a::/wt/running"]).toMatchObject({
      name: "実装してください",
      titleSource: "conversation",
      worktreeName: "Feature X",
      taskName: "機能 X の実装",
      conversationName: "実装してください",
    });
    // Two agents: the most recent one (updatedAt 5000) is used.
    expect(byId["repo-a::/wt/done"]).toMatchObject({ name: "Old task", titleSource: "worktree" });
    expect(byId["repo-b::/home/me/workspace/beta"]).toMatchObject({ name: "main で作業", titleSource: "conversation" });
    expect(byId["repo-a::/wt/unread"]).toMatchObject({
      name: "ログイン画面の不具合を直して",
      titleSource: "conversation",
      worktreeName: "me/fix-y",
      logRef: { agent: "claude", orcaSessionId: "s-unread" },
      titleRequest: { key: "s-unread", firstPrompt: "ログイン画面の不具合を直して", lastReply: "直しました" },
    });
  });
});

describe("linkedPR", () => {
  it("gives a session Orca's linked PR, and none to the others", () => {
    const sessions = parseSessions(fixture("worktree-ps.json"));
    expect(sessions[0]?.pr).toEqual({ number: 18, title: "機能 X を追加する", url: "https://github.com/me/alpha/pull/18", state: "merged" });
    expect(sessions.slice(1).map((s) => s.pr)).toEqual(sessions.slice(1).map(() => undefined));
  });

  it("accepts the four states in any case and drops malformed values", () => {
    const pr = { number: 7, title: "T", url: "https://github.com/o/r/pull/7" };
    expect(PR_STATES.map((state) => parseLinkedPr({ ...pr, state: state.toUpperCase() })?.state)).toEqual(PR_STATES);
    expect(parseLinkedPr({ ...pr, state: "Open" })?.state).toBe("open");
    expect(parseLinkedPr(null)).toBeUndefined();
    expect(parseLinkedPr({ ...pr, state: "unknown" })).toBeUndefined();
    expect(parseLinkedPr({ ...pr, state: "open", number: "7" })).toBeUndefined();
    expect(parseLinkedPr({ ...pr, state: "open", url: "" })).toBeUndefined();
    expect(parseLinkedPr({ number: 7, url: pr.url, state: "open" })).toBeUndefined();
  });
});

describe("titleInputs", () => {
  it("uses the agent with the latest updatedAt, falling back to stateStartedAt", () => {
    const agents = [
      { taskTitle: "older", updatedAt: 10 },
      { taskTitle: "newer", stateStartedAt: 20 },
    ];
    expect(titleInputs(agents, "wt").taskName).toBe("newer");
  });

  it("titles a row with the conversation name, else the first request's opening, never the bot's task name", () => {
    expect(titleInputs([{ taskTitle: "A", displayName: "B", conversationName: "C..." }], "wt")).toMatchObject({ name: "C", titleSource: "conversation", taskName: "A" });
    const prompt = `You are working inside Orca…\n=== TASK ===\n${"長い依頼\n".repeat(20)}`;
    expect(titleInputs([{ prompt }], "wt").name).toBe(`${"長い依頼 ".repeat(8)}…`);
    expect(titleInputs([{ taskTitle: "A" }], "wt")).toMatchObject({ name: "wt", titleSource: "worktree" });
  });

  it("links a Claude or Codex agent's log by its Orca session ID", () => {
    expect(titleInputs([{ agentType: "codex", orcaSessionId: "id" }], "wt").logRef).toEqual({ agent: "codex", orcaSessionId: "id" });
    expect(titleInputs([{ agentType: "gemini", orcaSessionId: "id" }], "wt").logRef).toBeUndefined();
    expect(titleInputs([{ agentType: "claude" }], "wt").logRef).toBeUndefined();
  });

  it("keys the title request by orcaSessionId, else address, and needs a prompt", () => {
    const base = { prompt: "You are working inside Orca…\n=== TASK ===\n直して" };
    expect(titleInputs([{ ...base, orcaSessionId: "id", address: "addr" }], "wt").titleRequest).toEqual({ key: "id", firstPrompt: "直して", lastReply: undefined });
    expect(titleInputs([{ ...base, address: "addr" }], "wt").titleRequest?.key).toBe("addr");
    expect(titleInputs([{ orcaSessionId: "id" }], "wt").titleRequest).toBeUndefined();
  });

  it("has nothing but the worktree name without an agent", () => {
    expect(titleInputs([], "wt")).toEqual({ name: "wt", titleSource: "worktree" });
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
      ["repo-a", ["ログイン画面の不具合を直して", "実装してください", "Old task"]],
      ["repo-b", ["main で作業"]],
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
