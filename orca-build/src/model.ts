// Pure logic: parse `orca … --json` output and build the sidebar tree.
// Nothing here imports `vscode`, so it runs under plain unit tests.

export interface Repo {
  readonly id: string;
  readonly name: string;
  readonly path: string;
}

/** What the row marker shows. `none`: no marker (pstack wrapper worktrees, whose state Orca does not know). */
export type SessionStatus = "running" | "unread" | "done" | "none";

/**
 * Where a session's title came from, strongest first:
 * - agent:     the title Claude Code or Codex gave the conversation
 * - generated:    made by Orca Build with claude from the first request and last reply
 * - conversation: neither exists yet (being made, failed, or turned off), so the
 *                 conversation's opening: its conversation name, else its first request
 * - worktree:     no conversation was found, so the worktree (or folder) name
 */
export type TitleSource = "agent" | "generated" | "conversation" | "worktree";

/** The agents whose conversation logs are read. */
export type AgentKind = "claude" | "codex";

/** The title an agent gave a conversation. */
export interface AgentTitle {
  readonly title: string;
  readonly by: AgentKind;
}

/** Which conversation log belongs to an Orca agent: found by the Orca session ID in its first message. */
export interface LogRef {
  readonly agent: AgentKind;
  readonly orcaSessionId: string;
}

/** What the title generator needs to make a title for a conversation. */
export interface TitleRequest {
  /**
   * The key a generated title is stored under: agents[].orcaSessionId, else
   * agents[].address; `claude:<id>` / `codex:<id>` (the conversation that made it) for a pstack wrapper worktree.
   */
  readonly key: string;
  readonly firstPrompt: string;
  readonly lastReply: string | undefined;
}

export type PrState = "open" | "draft" | "merged" | "closed";

export const PR_STATES: readonly PrState[] = ["open", "draft", "merged", "closed"];

/** The pull request a session's branch belongs to. */
export interface PullRequest {
  readonly number: number;
  readonly title: string;
  readonly url: string;
  readonly state: PrState;
}

export interface Session {
  readonly worktreeId: string;
  readonly repoId: string;
  /** The title shown on the row. */
  readonly name: string;
  readonly titleSource: TitleSource;
  /** The worktree's own name (Orca's displayName, or the folder name). */
  readonly worktreeName: string;
  /** The most recent agent's task name (from the bot), one line. Tooltip only. */
  readonly taskName?: string;
  /** The most recent agent's conversation name, one line. Tooltip only. */
  readonly conversationName?: string;
  /** The most recent Orca agent's conversation log, to read the agent's own title from. */
  readonly logRef?: LogRef;
  /** The title the agent gave the conversation, read again on every refresh. */
  readonly agentTitle?: AgentTitle;
  /** What a generated title is made from, for when there is no agentTitle. */
  readonly titleRequest?: TitleRequest;
  /** The conversation the titles come from, for the tooltip (e.g. the one that made a wrapper worktree). */
  readonly titleOrigin?: string;
  readonly path: string;
  readonly branch: string;
  readonly status: SessionStatus;
  readonly lastActivityAt: number;
  readonly lastPrompt: string | undefined;
  readonly lastMessage: string | undefined;
  /** Extra tooltip line (e.g. how the status was estimated). */
  readonly note?: string;
  /** The session's PR: Orca's linkedPR, else found with gh (pr.ts). */
  readonly pr?: PullRequest;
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
    throw new OrcaOutputError("orca output is not JSON");
  }
  if (!isObject(parsed)) {
    throw new OrcaOutputError("orca output has an unexpected shape");
  }
  if (parsed.ok === false) {
    const err = parsed.error;
    const message = isObject(err) ? str(err, "message") : typeof err === "string" ? err : undefined;
    throw new OrcaOutputError(`orca returned an error: ${message ?? "unknown error"}`);
  }
  const result = parsed.result;
  const list = isObject(result) ? result[key] : undefined;
  if (!Array.isArray(list)) {
    throw new OrcaOutputError(`orca output has no result.${key}`);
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

/** Longest conversation opening shown as a title; Orca cuts conversation names at about 60 characters with "...". */
export const OPENING_MAX = 40;

/** A conversation's opening as a title: one line, without Orca's trailing "...", cut to OPENING_MAX characters. */
export function conversationOpening(text: string): string | undefined {
  const line = (oneLine(text) ?? "").replace(/(\.\.\.|…)$/, "").trimEnd();
  if (!line) return undefined;
  return line.length > OPENING_MAX ? `${line.slice(0, OPENING_MAX)}…` : line;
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

const AGENT_KINDS: readonly AgentKind[] = ["claude", "codex"];

/**
 * What a worktree row's title is made from, from its most recent agent
 * (largest `updatedAt`, else `stateStartedAt`). The row starts with the
 * conversation's opening (its conversation name, else its first request), or
 * the worktree's name without an agent; the agent's own title (logRef) or a
 * generated one (titleRequest) replace it later. The bot's task name is kept
 * for the tooltip only.
 */
export function titleInputs(
  agents: readonly Json[],
  worktreeName: string,
): Pick<Session, "name" | "titleSource" | "taskName" | "conversationName" | "logRef" | "titleRequest"> {
  const agent = [...agents].sort((a, b) => updatedAt(b) - updatedAt(a))[0];
  const base = { name: worktreeName, titleSource: "worktree" as const };
  if (!agent) return base;
  const orcaSessionId = str(agent, "orcaSessionId");
  const kind = AGENT_KINDS.find((k) => k === agent.agentType);
  const key = orcaSessionId || str(agent, "address");
  const prompt = requestText(str(agent, "prompt") ?? "");
  const conversationName = oneLine(str(agent, "conversationName"));
  const opening = conversationOpening(conversationName ?? prompt);
  return {
    ...(opening ? { name: opening, titleSource: "conversation" as const } : base),
    taskName: oneLine(str(agent, "taskTitle")) ?? oneLine(str(agent, "displayName")),
    conversationName,
    logRef: orcaSessionId && kind ? { agent: kind, orcaSessionId } : undefined,
    titleRequest: key && prompt ? { key, firstPrompt: prompt, lastReply: str(agent, "lastAssistantMessage") } : undefined,
  };
}

/** Orca's `linkedPR` ({ number, state, title, url, … }); anything malformed is no PR. */
export function parseLinkedPr(value: unknown): PullRequest | undefined {
  if (!isObject(value)) return undefined;
  const { number } = value;
  const title = str(value, "title");
  const url = str(value, "url");
  const state = PR_STATES.find((s) => s === str(value, "state")?.toLowerCase());
  if (typeof number !== "number" || !Number.isInteger(number) || number <= 0) return undefined;
  if (title === undefined || !url || !state) return undefined;
  return { number, title, url, state };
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
    const pr = parseLinkedPr(raw.linkedPR);
    sessions.push({
      worktreeId,
      repoId,
      path,
      branch,
      worktreeName: str(raw, "displayName") || branch || path,
      ...titleInputs(agents, str(raw, "displayName") || branch || path),
      status: sessionStatus(raw),
      lastActivityAt: typeof raw.lastActivityAt === "number" ? raw.lastActivityAt : 0,
      lastPrompt: firstAgent ? oneLine(requestText(str(firstAgent, "prompt") ?? "")) : undefined,
      lastMessage: firstAgent ? oneLine(str(firstAgent, "lastAssistantMessage")) : undefined,
      ...(pr && { pr }),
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
