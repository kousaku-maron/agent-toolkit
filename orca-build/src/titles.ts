// Short titles for sessions that only have a conversation name: generated
// one at a time in the background, stored once and then kept. No `vscode` import.
import type { Memento } from "./collapsed";
import type { RepoNode, TitleRequest } from "./model";

export type StoredTitle =
  | { readonly title: string; readonly at: number }
  | { readonly failedAt: number; readonly error: string };

const KEY = "orcaBuild.generatedTitles";

/** After a failure, the same session is not tried again for this long. */
export const RETRY_AFTER_MS = 60 * 60_000;

/** Longest generated title kept. */
export const TITLE_MAX = 40;

/** First non-empty line, without quotes or brackets around it, cut to TITLE_MAX. */
export function cleanTitle(output: string): string | undefined {
  const line = output
    .split(/\r?\n/)
    .map((l) => l.trim())
    .find(Boolean);
  if (!line) return undefined;
  const bare = line
    .replace(/^(題名|タイトル|title)\s*[:：]\s*/i, "")
    .replace(/^[「『"'“‘【[(（]+|[」』"'”’】\])）]+$/g, "")
    .trim();
  if (!bare) return undefined;
  return bare.length > TITLE_MAX ? `${bare.slice(0, TITLE_MAX)}…` : bare;
}

/** Puts generated titles over conversation-name titles. Nothing else changes. */
export function applyTitles(nodes: readonly RepoNode[], titles: (key: string) => string | undefined): RepoNode[] {
  return nodes.map((node) => ({
    ...node,
    sessions: node.sessions.map((s) => {
      const title = s.titleSource === "conversation" && s.titleRequest ? titles(s.titleRequest.key) : undefined;
      return title ? { ...s, name: title, titleSource: "generated" as const } : s;
    }),
  }));
}

export type Generate = (request: TitleRequest) => Promise<string>;

export class TitleGenerator {
  private readonly queue: TitleRequest[] = [];
  private running = false;
  private readonly listeners = new Set<() => void>();

  constructor(
    private readonly memento: Memento,
    private readonly generate: Generate,
    private readonly now: () => number = Date.now,
  ) {}

  private get stored(): Record<string, StoredTitle> {
    const v = this.memento.get<unknown>(KEY, {});
    return typeof v === "object" && v !== null && !Array.isArray(v) ? (v as Record<string, StoredTitle>) : {};
  }

  /** The generated title for a session key, if one was made. */
  title(key: string): string | undefined {
    const entry = this.stored[key];
    return entry && "title" in entry ? entry.title : undefined;
  }

  /** Called after a title is stored (or a failure is recorded). */
  onChange(listener: () => void): { dispose(): void } {
    this.listeners.add(listener);
    return { dispose: () => this.listeners.delete(listener) };
  }

  /**
   * Queues sessions that have no title yet. Sessions with a title, already
   * queued, or that failed within RETRY_AFTER_MS are skipped.
   */
  request(requests: readonly TitleRequest[]): void {
    const stored = this.stored;
    for (const r of requests) {
      const entry = stored[r.key];
      if (entry && ("title" in entry || this.now() - entry.failedAt < RETRY_AFTER_MS)) continue;
      if (this.queue.some((q) => q.key === r.key)) continue;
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
        let entry: StoredTitle;
        try {
          const title = cleanTitle(await this.generate(r));
          entry = title ? { title, at: this.now() } : { failedAt: this.now(), error: "empty output" };
        } catch (error) {
          entry = { failedAt: this.now(), error: error instanceof Error ? error.message : String(error) };
        }
        await this.memento.update(KEY, { ...this.stored, [r.key]: entry });
        this.notify();
      }
    } finally {
      this.running = false;
    }
  }

  private notify(): void {
    for (const l of this.listeners) l();
  }
}
