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
  ...over,
});
const nodes: RepoNode[] = [
  {
    repo: { id: "r1", name: "web", path: "/repos/web" },
    sessions: [
      session({
        worktreeId: "a",
        name: "Usage dashboard",
        path: "/w/a",
        status: "running",
        lastActivityAt: now,
        pr: { number: 18, title: "Add usage dashboard", url: "https://github.com/o/web/pull/18", state: "draft" },
      }),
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

  it("carries a session's PR, and none on rows without one", () => {
    expect(rows[1]).toMatchObject({ pr: { number: 18, title: "Add usage dashboard", url: "https://github.com/o/web/pull/18", state: "draft" } });
    expect(rows[2]).not.toHaveProperty("pr");
  });

  it("moves the branch and conversation into the tooltip", () => {
    expect(rows[2]?.label).toBe("Invite by email");
    expect(rows[2]?.tooltip).toBe(
      "Invite by email (Done)\nworktree: Task\nBranch: me/task\nPath: /w/b\nRequest: 招待を作って\nLast reply: 作りました",
    );
    expect(rows[0]?.tooltip).toBe("/repos/web");
  });
});

describe("pstack worktree tooltips", () => {
  const made = {
    worktreeId: "pstack:/w/pay-card",
    name: "pay-card",
    worktreeName: "pay-card",
    path: "/w/pay-card",
    branch: "detached HEAD (b4416fe)",
    titleSource: "worktree" as const,
    titleOrigin: "Claude Code conversation cd62c494 (2026-12-01)",
    titleRequest: { key: "claude:cd62c494", firstPrompt: "カード決済 の E2E を WSL で通す", lastReply: undefined },
    lastPrompt: "カード決済 の E2E を WSL で通す",
    status: "none" as const,
    note: "Worktree of a pstack wrapper. Not in Orca, so it shows no status marker (age is from the last file change).",
  };
  const tooltip = (over: Partial<Session>) =>
    buildRows([{ repo: { id: "r1", name: "web", path: "/repos/web" }, sessions: [session({ ...made, ...over })] }], now, undefined)[1]
      ?.tooltip;

  it("names the conversation that made the worktree, and where the title came from", () => {
    expect(tooltip({ name: "カード決済 の E2E を WSL で通す", titleSource: "conversation" })).toBe(
      [
        "カード決済 の E2E を WSL で通す",
        "Title is the opening of the conversation that created this worktree (no agent title or generated title yet)",
        "Created by: Claude Code conversation cd62c494 (2026-12-01)",
        "worktree: pay-card",
        "Branch: detached HEAD (b4416fe)",
        "Path: /w/pay-card",
        "Request: カード決済 の E2E を WSL で通す",
        made.note,
      ].join("\n"),
    );
    expect(tooltip({ name: "カード決済 E2E を WSL で通す", titleSource: "generated" })).toBe(
      [
        "カード決済 E2E を WSL で通す",
        "Title made by Orca Build with claude from the first request and last reply of the conversation that created this worktree",
        "Created by: Claude Code conversation cd62c494 (2026-12-01)",
        "worktree: pay-card",
        "Branch: detached HEAD (b4416fe)",
        "Path: /w/pay-card",
        "Request: カード決済 の E2E を WSL で通す",
        made.note,
      ].join("\n"),
    );
    expect(tooltip({ name: "カード 会員登録の動作確認", titleSource: "agent", agentTitle: { title: "カード 会員登録の動作確認", by: "claude" } })?.split("\n").slice(0, 3)).toEqual([
      "カード 会員登録の動作確認",
      "Title given by Claude Code to the conversation that created this worktree",
      "Created by: Claude Code conversation cd62c494 (2026-12-01)",
    ]);
  });

  it("says nothing about titles for a worktree whose maker is unknown", () => {
    expect(tooltip({ titleOrigin: undefined, titleRequest: undefined, lastPrompt: undefined })).toBe(
      ["pay-card", "Branch: detached HEAD (b4416fe)", "Path: /w/pay-card", made.note].join("\n"),
    );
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
    expect(of("done", "none", "unread", "running")).toBe("running");
    expect(of("none", "unread", "done")).toBe("unread");
    // Wrapper worktrees have no marker, so they never light up a collapsed repo.
    expect(of("done", "none")).toBeUndefined();
    expect(of("done", "done")).toBeUndefined();
  });
});

describe("Orca session tooltips", () => {
  it("shows the agent's title with the bot's task name and conversation name kept below it", () => {
    const tip = buildRows(
      [
        {
          repo: { id: "r1", name: "web", path: "/repos/web" },
          sessions: [
            session({
              name: "ログイン修正",
              titleSource: "agent",
              agentTitle: { title: "ログイン修正", by: "codex" },
              taskName: "まず poteto-mode スキルを読み込んで…",
              conversationName: "まず poteto-mode スキルを読み込んで…",
              worktreeName: "fix-login",
            }),
          ],
        },
      ],
      now,
      undefined,
    )[1]?.tooltip;
    expect(tip?.split("\n").slice(0, 4)).toEqual([
      "ログイン修正 (Done)",
      "Title given by Codex to the conversation",
      "Task: まず poteto-mode スキルを読み込んで…",
      "worktree: fix-login",
    ]);
  });
});
