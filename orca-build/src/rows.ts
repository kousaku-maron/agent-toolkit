// Pure: turns the repo/session tree into the flat rows the sidebar shows.
import { formatAge, type RepoNode, type Session, type SessionStatus } from "./model";
import type { RepoRow, Row } from "./protocol";

const STATUS_LABEL: Record<SessionStatus, string> = {
  running: "動作中",
  unread: "未読",
  active: "動いていそう",
  done: "終了",
};

function clip(text: string, max = 200): string {
  return text.length > max ? `${text.slice(0, max)}…` : text;
}

const TITLE_NOTE: Record<Session["titleSource"], string | undefined> = {
  task: undefined,
  conversation: "題名は会話名（短い題名はまだ作っていない）",
  worktree: undefined,
  generated: "題名は会話から claude で作ったもの",
};

function sessionTooltip(s: Session): string {
  return [
    `${s.name}（${STATUS_LABEL[s.status]}）`,
    TITLE_NOTE[s.titleSource],
    s.conversationName && s.conversationName !== s.name && `会話名: ${clip(s.conversationName)}`,
    s.worktreeName !== s.name && `worktree: ${s.worktreeName}`,
    s.branch && `ブランチ: ${s.branch}`,
    `場所: ${s.path}`,
    s.lastPrompt && `依頼: ${clip(s.lastPrompt)}`,
    s.lastMessage && `最後の返事: ${clip(s.lastMessage)}`,
    s.note,
  ]
    .filter(Boolean)
    .join("\n");
}

/** Strongest first: what a collapsed repo shows for its hidden sessions. */
const SUMMARY_ORDER = ["running", "unread", "active"] as const;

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
      });
    }
  }
  return rows;
}
