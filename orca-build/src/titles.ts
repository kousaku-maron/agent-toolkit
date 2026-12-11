// Titles Orca Build generates with claude for conversations the agent has not
// titled: one at a time in the background, stored once and then kept. No `vscode` import.
import { entriesOf, type GlobalRecords, type GlobalStore } from "./globalrecords";
import type { AgentTitle, LogRef, RepoNode, TitleRequest } from "./model";

export type StoredTitle =
  | { readonly title: string; readonly at: number }
  | { readonly failedAt: number; readonly error: string };

const KEY = "orcaBuild.generatedTitles";

const parseTitles = (stored: unknown): [string, StoredTitle][] =>
  entriesOf(stored).filter((e): e is [string, StoredTitle] => {
    const v = e[1] as { title?: unknown; at?: unknown; failedAt?: unknown } | null;
    return (typeof v?.title === "string" && typeof v.at === "number") || typeof v?.failedAt === "number";
  });

/** Which to keep: a title over a failure, then the title made first, or the last failure. */
function compareTitles(a: StoredTitle, b: StoredTitle): number {
  if ("title" in a) return "title" in b ? b.at - a.at : 1;
  return "title" in b ? -1 : a.failedAt - b.failedAt;
}

/** After a failure, the same session is not tried again for this long. */
export const RETRY_AFTER_MS = 60 * 60_000;

/** Longest generated title kept. */
export const TITLE_MAX = 40;

/** Quotes and brackets claude may put around a whole title. */
const PAIRS: Readonly<Record<string, string>> = { "「": "」", "『": "』", '"': '"', "'": "'", "“": "”", "‘": "’", "【": "】" };

/**
 * Removes quotes around the whole text. Brackets that belong to the title stay:
 * "確認（WSL2）" keeps its "）", and "「設定」と「表示」" is two quotes, not one around it all.
 */
function unwrap(text: string): string {
  let t = text.trim();
  for (;;) {
    const open = t[0] ?? "";
    const close = PAIRS[open];
    const inner = t.slice(1, -1);
    if (t.length < 2 || close === undefined || t.at(-1) !== close || inner.includes(open) || inner.includes(close)) break;
    t = inner.trim();
  }
  return t;
}

/** First non-empty line, without quotes or a "題名:" label around it, cut to TITLE_MAX. */
export function cleanTitle(output: string): string | undefined {
  const line = output
    .split(/\r?\n/)
    .map((l) => l.trim())
    .find(Boolean);
  if (!line) return undefined;
  // Quotes may sit outside or inside a "題名:" label.
  const bare = unwrap(unwrap(line).replace(/^(題名|タイトル|title)\s*[:：]\s*/i, ""));
  if (!bare) return undefined;
  return bare.length > TITLE_MAX ? `${bare.slice(0, TITLE_MAX)}…` : bare;
}

/**
 * The title each row shows: the agent's own title, else a generated one,
 * else the worktree name it already has.
 */
export function applyTitles(nodes: readonly RepoNode[], titles: (key: string) => string | undefined): RepoNode[] {
  return nodes.map((node) => ({
    ...node,
    sessions: node.sessions.map((s) => {
      if (s.agentTitle) return { ...s, name: s.agentTitle.title, titleSource: "agent" as const };
      const generated = s.titleRequest && titles(s.titleRequest.key);
      return generated ? { ...s, name: generated, titleSource: "generated" as const } : s;
    }),
  }));
}

/** Finds the title an agent gave the conversation of an Orca agent working in `cwd` (ConversationIndex.orcaTitle). */
export type FindAgentTitle = (cwd: string, ref: LogRef) => Promise<AgentTitle | undefined>;

/** Reads each Orca row's agent title from the agent's log; read on every refresh, since the agent may retitle it. */
export async function withAgentTitles(nodes: readonly RepoNode[], find: FindAgentTitle): Promise<RepoNode[]> {
  return Promise.all(
    nodes.map(async (node) => ({
      ...node,
      sessions: await Promise.all(
        node.sessions.map(async (s) => {
          if (s.agentTitle || !s.logRef) return s;
          const agentTitle = await find(s.path, s.logRef).catch(() => undefined);
          return agentTitle ? { ...s, agentTitle } : s;
        }),
      ),
    })),
  );
}

/** What to generate titles for: rows with a request and no title from the agent. */
export function titleRequests(nodes: readonly RepoNode[]): TitleRequest[] {
  return nodes.flatMap((n) => n.sessions.flatMap((s) => (!s.agentTitle && s.titleRequest ? [s.titleRequest] : [])));
}

export type Generate = (request: TitleRequest) => Promise<string>;

export class TitleGenerator {
  private readonly queue: TitleRequest[] = [];
  private running = false;
  /** The key being generated now: a refresh meanwhile must not queue it again. */
  private current: string | undefined;
  private readonly listeners = new Set<() => void>();

  private readonly stored: GlobalRecords<StoredTitle>;

  constructor(
    store: GlobalStore,
    private readonly generate: Generate,
    private readonly now: () => number = Date.now,
  ) {
    this.stored = store.open(KEY, parseTitles, compareTitles);
  }

  /** The generated title for a session key, if one was made. */
  title(key: string): string | undefined {
    const entry = this.stored.read().get(key);
    return entry && "title" in entry ? entry.title : undefined;
  }

  /** Called after a title is stored (or a failure is recorded). */
  onChange(listener: () => void): { dispose(): void } {
    this.listeners.add(listener);
    return { dispose: () => this.listeners.delete(listener) };
  }

  /**
   * Queues sessions that have no title yet. Sessions with a title, already
   * queued or being made, or that failed within RETRY_AFTER_MS are skipped.
   */
  request(requests: readonly TitleRequest[]): void {
    const stored = this.stored.read();
    for (const r of requests) {
      const entry = stored.get(r.key);
      if (entry && ("title" in entry || this.now() - entry.failedAt < RETRY_AFTER_MS)) continue;
      if (r.key === this.current || this.queue.some((q) => q.key === r.key)) continue;
      this.queue.push(r);
    }
    void this.drain();
  }

  /** Resolves when nothing is queued or running (for tests). */
  async idle(): Promise<void> {
    while (this.running || this.queue.length > 0) await new Promise((r) => setTimeout(r, 10));
  }

  /** One generation at a time, in order. */
  private async drain(): Promise<void> {
    if (this.running) return;
    this.running = true;
    try {
      for (let r = this.queue.shift(); r; r = this.queue.shift()) {
        this.current = r.key;
        let entry: StoredTitle;
        try {
          const title = cleanTitle(await this.generate(r));
          entry = title ? { title, at: this.now() } : { failedAt: this.now(), error: "empty output" };
        } catch (error) {
          entry = { failedAt: this.now(), error: error instanceof Error ? error.message : String(error) };
        }
        await this.stored.set(r.key, entry);
        this.notify();
      }
    } finally {
      this.current = undefined;
      this.running = false;
    }
  }

  private notify(): void {
    for (const l of this.listeners) l();
  }
}
