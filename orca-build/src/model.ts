// Pure logic: parse `orca … --json` output and build the sidebar tree.
// Nothing here imports `vscode`, so it runs under plain unit tests.

export interface Repo {
  readonly id: string;
  readonly name: string;
  readonly path: string;
}

/**
 * What the row marker shows. `active` is only estimated (pstack wrapper
 * worktrees that Orca does not know): files changed in the last few minutes.
 */
export type SessionStatus = "running" | "unread" | "active" | "done";

export interface Session {
  readonly worktreeId: string;
  readonly repoId: string;
  readonly name: string;
  readonly path: string;
  readonly branch: string;
  readonly status: SessionStatus;
  readonly lastActivityAt: number;
  readonly lastPrompt: string | undefined;
  readonly lastMessage: string | undefined;
  /** Prompt, last reply and tool input of each agent that is working now. */
  readonly workingAgentText: readonly string[];
  /** Extra tooltip line (e.g. how the status was estimated). */
  readonly note?: string;
}

export interface RepoNode {
  readonly repo: Repo;
  readonly sessions: readonly Session[];
}

export class OrcaOutputError extends Error {}

type Json = Record<string, unknown>;

function isObject(value: unknown): value is Json {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function str(obj: Json, key: string): string | undefined {
  const v = obj[key];
  return typeof v === "string" ? v : undefined;
}

/** Unwraps Orca's `{ ok, result }` envelope and returns `result[key]` as an array. */
function unwrapList(text: string, key: string): unknown[] {
  let parsed: unknown;
  try {
    parsed = JSON.parse(text);
  } catch {
    throw new OrcaOutputError("orca の出力が JSON ではありません");
  }
  if (!isObject(parsed)) {
    throw new OrcaOutputError("orca の出力の形が想定と違います");
  }
  if (parsed.ok === false) {
    const err = parsed.error;
    const message = isObject(err) ? str(err, "message") : typeof err === "string" ? err : undefined;
    throw new OrcaOutputError(`orca がエラーを返しました: ${message ?? "不明なエラー"}`);
  }
  const result = parsed.result;
  const list = isObject(result) ? result[key] : undefined;
  if (!Array.isArray(list)) {
    throw new OrcaOutputError(`orca の出力に result.${key} がありません`);
  }
  return list;
}

/** Parses `orca repo list --json`. Entries without an id or path are skipped. */
export function parseRepoList(text: string): Repo[] {
  const repos: Repo[] = [];
  for (const raw of unwrapList(text, "repos")) {
    if (!isObject(raw)) continue;
    const id = str(raw, "id");
    const path = str(raw, "path");
    if (!id || !path) continue;
    const name = str(raw, "displayName") || path.split("/").filter(Boolean).pop() || id;
    repos.push({ id, name, path });
  }
  return repos;
}

/**
 * Row marker, from one `orca worktree ps --json` row:
 * - running: `status === "working"` or any `agents[].state === "working"`
 * - unread:  otherwise, `unread === true`
 * - done:    everything else (`status` "inactive"/"done", agents "done" or none)
 */
export function sessionStatus(row: Json): SessionStatus {
  const agents = Array.isArray(row.agents) ? row.agents : [];
  const agentWorking = agents.some((a) => isObject(a) && a.state === "working");
  if (row.status === "working" || agentWorking) return "running";
  if (row.unread === true) return "unread";
  return "done";
}

function shortBranch(ref: string): string {
  return ref.replace(/^refs\/heads\//, "");
}

function oneLine(text: string | undefined): string | undefined {
  const t = text?.replace(/\s+/g, " ").trim();
  return t ? t : undefined;
}

/**
 * Parses `orca worktree ps --json` into AI sessions.
 *
 * A row is an AI session when it is a git worktree of a repo on this machine,
 * not archived, and not a Bot home. The repo's own main checkout counts only
 * while an agent is open in it; otherwise it is just the repository itself.
 */
export function parseSessions(text: string): Session[] {
  const sessions: Session[] = [];
  for (const raw of unwrapList(text, "worktrees")) {
    if (!isObject(raw)) continue;
    if (raw.workspaceKind !== "git") continue;
    if (raw.botHome === true || raw.isArchived === true) continue;
    const hostId = str(raw, "hostId");
    if (hostId !== undefined && hostId !== "local") continue;
    const agents = Array.isArray(raw.agents) ? raw.agents.filter(isObject) : [];
    if (raw.isMainWorktree === true && agents.length === 0) continue;

    const worktreeId = str(raw, "worktreeId");
    const repoId = str(raw, "repoId");
    const path = str(raw, "path");
    if (!worktreeId || !repoId || !path) continue;

    const branch = shortBranch(str(raw, "branch") ?? "");
    const firstAgent = agents[0];
    sessions.push({
      worktreeId,
      repoId,
      path,
      branch,
      name: str(raw, "displayName") || branch || path,
      status: sessionStatus(raw),
      lastActivityAt: typeof raw.lastActivityAt === "number" ? raw.lastActivityAt : 0,
      lastPrompt: firstAgent ? oneLine(str(firstAgent, "prompt")) : undefined,
      lastMessage: firstAgent ? oneLine(str(firstAgent, "lastAssistantMessage")) : undefined,
      workingAgentText: agents
        .filter((a) => a.state === "working")
        .flatMap((a) => [str(a, "prompt"), str(a, "lastAssistantMessage"), str(a, "toolInput")])
        .filter((t): t is string => !!t),
    });
  }
  return sessions;
}

/** Nests sessions under their repo, most recent activity first. Repos keep Orca's order. */
export function buildTree(repos: readonly Repo[], sessions: readonly Session[]): RepoNode[] {
  const byRepo = new Map<string, Session[]>();
  for (const s of sessions) {
    const list = byRepo.get(s.repoId) ?? [];
    list.push(s);
    byRepo.set(s.repoId, list);
  }
  return repos.map((repo) => ({
    repo,
    sessions: (byRepo.get(repo.id) ?? []).sort((a, b) => b.lastActivityAt - a.lastActivityAt),
  }));
}

/** "3m", "2h", "5d" — the short age Grok Build shows next to a row. */
export function formatAge(timestamp: number, now: number): string {
  if (timestamp <= 0) return "";
  const minutes = Math.max(0, Math.floor((now - timestamp) / 60_000));
  if (minutes < 1) return "now";
  if (minutes < 60) return `${minutes}m`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `${hours}h`;
  return `${Math.floor(hours / 24)}d`;
}
