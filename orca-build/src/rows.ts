// Pure: turns the repo/session tree into the flat rows the sidebar shows.
import { formatAge, type RepoNode, type Session, type SessionStatus } from "./model";
import type { Row } from "./protocol";

const STATUS_LABEL: Record<SessionStatus, string> = {
  running: "動作中",
  unread: "未読",
  active: "動いていそう",
  done: "終了",
};

function clip(text: string, max = 200): string {
  return text.length > max ? `${text.slice(0, max)}…` : text;
}

function sessionTooltip(s: Session): string {
  return [
    `${s.name}（${STATUS_LABEL[s.status]}）`,
    s.branch && `ブランチ: ${s.branch}`,
    `場所: ${s.path}`,
    s.lastPrompt && `依頼: ${clip(s.lastPrompt)}`,
    s.lastMessage && `最後の返事: ${clip(s.lastMessage)}`,
    s.note,
  ]
    .filter(Boolean)
    .join("\n");
}

/**
 * One row per repo followed by its sessions, flat like Grok Build's
 * Repositories list. `currentPath` marks the worktree this window has open.
 */
export function buildRows(nodes: readonly RepoNode[], now: number, currentPath: string | undefined): Row[] {
  const rows: Row[] = [];
  for (const { repo, sessions } of nodes) {
    rows.push({ kind: "repo", key: `repo:${repo.id}`, label: repo.name, path: repo.path, tooltip: repo.path });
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
      });
    }
  }
  return rows;
}
