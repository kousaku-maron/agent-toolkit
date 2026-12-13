// Pure: turns the repo/session tree into the flat rows the sidebar shows.
import { formatAge, type RepoNode, type Session, type SessionStatus } from "./model";
import type { RepoRow, Row } from "./protocol";

const STATUS_LABEL: Record<SessionStatus, string> = {
  running: "Running",
  unread: "Unread",
  done: "Done",
  none: "",
};

function clip(text: string, max = 200): string {
  return text.length > max ? `${text.slice(0, max)}…` : text;
}

const AGENT_NAME = { claude: "Claude Code", codex: "Codex" } as const;

/** Where the title came from, in words. */
function titleNote(s: Session): string | undefined {
  const of = s.titleOrigin ? "the conversation that created this worktree" : "the conversation";
  switch (s.titleSource) {
    case "agent":
      return s.agentTitle && `Title given by ${AGENT_NAME[s.agentTitle.by]} to ${of}`;
    case "generated":
      return `Title made by Orca Build with claude from the first request and last reply of ${of}`;
    case "conversation":
      return `Title is the opening of ${of} (no agent title or generated title yet)`;
    case "worktree":
      return undefined;
  }
}

function sessionTooltip(s: Session): string {
  return [
    s.status === "none" ? s.name : `${s.name} (${STATUS_LABEL[s.status]})`,
    titleNote(s),
    s.titleOrigin && `Created by: ${s.titleOrigin}`,
    s.taskName && s.taskName !== s.name && `Task: ${clip(s.taskName)}`,
    s.conversationName && s.conversationName !== s.name && s.conversationName !== s.taskName && `Conversation: ${clip(s.conversationName)}`,
    s.worktreeName !== s.name && `worktree: ${s.worktreeName}`,
    s.branch && `Branch: ${s.branch}`,
    `Path: ${s.path}`,
    s.lastPrompt && `Request: ${clip(s.lastPrompt)}`,
    s.lastMessage && `Last reply: ${clip(s.lastMessage)}`,
    s.note,
  ]
    .filter(Boolean)
    .join("\n");
}

/** Strongest first: what a collapsed repo shows for its hidden sessions. */
const SUMMARY_ORDER = ["running", "unread"] as const;

/** The marker a collapsed repo shows: the strongest status among its sessions that needs noticing. */
export function summaryStatus(sessions: readonly Session[]): RepoRow["summary"] {
  return SUMMARY_ORDER.find((status) => sessions.some((s) => s.status === status));
}

/**
 * One row per repo followed by its sessions, flat like Grok Build's
 * Repositories list. Sessions of repos in `collapsed` (by repo path) are left
 * out. `currentPath` marks the worktree this window has open.
 */
export function buildRows(
  nodes: readonly RepoNode[],
  now: number,
  currentPath: string | undefined,
  collapsed: ReadonlySet<string> = new Set(),
): Row[] {
  const rows: Row[] = [];
  for (const { repo, sessions } of nodes) {
    const key = `repo:${repo.id}`;
    const open = !collapsed.has(repo.path);
    rows.push({
      kind: "repo",
      key,
      label: repo.name,
      path: repo.path,
      tooltip: repo.path,
      expanded: sessions.length > 0 ? open : undefined,
      summary: sessions.length > 0 && !open ? summaryStatus(sessions) : undefined,
    });
    if (!open) continue;
    for (const s of sessions) {
      rows.push({
        kind: "session",
        key: `session:${s.worktreeId}`,
        label: s.name,
        path: s.path,
        status: s.status,
        age: formatAge(s.lastActivityAt, now),
        tooltip: sessionTooltip(s),
        current: s.path === currentPath,
        parentKey: key,
        ...(s.pr && { pr: s.pr }),
      });
    }
  }
  return rows;
}
