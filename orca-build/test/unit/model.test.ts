import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { buildTree, formatAge, OrcaOutputError, parseRepoList, parseSessions, sessionStatus } from "../../src/model";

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

  it("shortens the branch, flattens the prompt, and names unnamed rows by branch", () => {
    const running = sessions[0]!;
    expect(running.branch).toBe("me/feature-x");
    expect(running.lastPrompt).toBe("実装して ください");
    expect(running.lastMessage).toBe("進めています");
    expect(sessions[1]!.name).toBe("me/fix-y");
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
      ["repo-a", ["me/fix-y", "Feature X", "Old task"]],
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
