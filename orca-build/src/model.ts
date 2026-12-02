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

/** Where a session's title came from. */
export type TitleSource = "task" | "conversation" | "worktree" | "generated";

/** What the title generator needs for a session titled by its conversation name. */
export interface TitleRequest {
  /** agents[].orcaSessionId, else agents[].address: the key a generated title is stored under. */
  readonly key: string;
  readonly firstPrompt: string;
  readonly lastReply: string | undefined;
}

export interface Session {
  readonly worktreeId: string;
  readonly repoId: string;
  /** The title shown on the row. */
  readonly name: string;
  readonly titleSource: TitleSource;
  /** The worktree's own name (Orca's displayName, or the folder name). */
  readonly worktreeName: string;
  /** The most recent agent's conversation name, one line. */
  readonly conversationName?: string;
  /** Set while the title is the conversation name, so a short one can be generated. */
  readonly titleRequest?: TitleRequest;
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

/** Longest conversation name shown as a title; Orca cuts them at about 60 characters with "...". */
export const CONVERSATION_TITLE_MAX = 40;

/** One line, without Orca's trailing "...", cut to CONVERSATION_TITLE_MAX characters. */
export function shortConversationName(name: string): string {
  const line = (oneLine(name) ?? "").replace(/(\.\.\.|…)$/, "").trimEnd();
  return line.length > CONVERSATION_TITLE_MAX ? `${line.slice(0, CONVERSATION_TITLE_MAX)}…` : line;
}

/** A worker's prompt starts with Orca's dispatch preamble; the request itself follows `=== TASK ===`. */
export function requestText(prompt: string): string {
  const i = prompt.indexOf("=== TASK ===");
  return (i >= 0 ? prompt.slice(i + "=== TASK ===".length) : prompt).trim();
}

function updatedAt(agent: Json): number {
  for (const key of ["updatedAt", "stateStartedAt"]) {
    if (typeof agent[key] === "number") return agent[key];
  }
  return 0;
}

/**
 * Title for a worktree row, from its most recent agent (largest
 * `updatedAt`, else `stateStartedAt`): the task name (`taskTitle`, else
 * the agent's `displayName`), else its `conversationName` (shortened),
 * else the worktree's own name.
 */
export function chooseTitle(
  agents: readonly Json[],
  worktreeName: string,
): Pick<Session, "name" | "titleSource" | "conversationName" | "titleRequest"> {
  const agent = [...agents].sort((a, b) => updatedAt(b) - updatedAt(a))[0];
  if (!agent) return { name: worktreeName, titleSource: "worktree" };
  const task = oneLine(str(agent, "taskTitle")) ?? oneLine(str(agent, "displayName"));
  const conversation = oneLine(str(agent, "conversationName"));
  if (task) return { name: task, titleSource: "task", conversationName: conversation };
  if (!conversation) return { name: worktreeName, titleSource: "worktree" };
  const key = str(agent, "orcaSessionId") || str(agent, "address");
  const prompt = str(agent, "prompt");
  return {
    name: shortConversationName(conversation),
    titleSource: "conversation",
    conversationName: conversation,
    titleRequest:
      key && prompt
        ? { key, firstPrompt: requestText(prompt), lastReply: str(agent, "lastAssistantMessage") }
        : undefined,
  };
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
      worktreeName: str(raw, "displayName") || branch || path,
      ...chooseTitle(agents, str(raw, "displayName") || branch || path),
      status: sessionStatus(raw),
      lastActivityAt: typeof raw.lastActivityAt === "number" ? raw.lastActivityAt : 0,
      lastPrompt: firstAgent ? oneLine(requestText(str(firstAgent, "prompt") ?? "")) : undefined,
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
