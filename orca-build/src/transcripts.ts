// Reads Claude Code and Codex conversation logs: the title the agent gave a
// conversation, its first request and last reply, the Orca session it belongs
// to, and which worktrees it made with `git worktree add`. Read only. No
// `vscode` import.
import { open, readdir, stat } from "node:fs/promises";
import { homedir } from "node:os";
import { basename, join, resolve } from "node:path";
import { type AgentKind, type AgentTitle, type LogRef, requestText } from "./model";

export interface Conversation {
  readonly agent: AgentKind;
  readonly id: string;
  readonly file: string;
}

/** What one log file says so far. Logs only grow, so a later read continues from here. */
export interface FileScan {
  readonly conversation: Conversation;
  /** The first request, without Orca's dispatch preamble. */
  readonly firstPrompt: string | undefined;
  /** The Orca session the conversation runs in, from "Your Orca session ID is: …" in the first request. */
  readonly orcaSessionId: string | undefined;
  /** The agent's last text reply. */
  readonly lastReply: string | undefined;
  /** Claude Code only: the latest `ai-title` record. Codex keeps its titles in a database. */
  readonly aiTitle: string | undefined;
  /** Where this conversation ran `git worktree add` (absolute), and when (ms). */
  readonly added: readonly { readonly path: string; readonly at: number }[];
  /** Codex only: the folder the session started in (session_meta.payload.cwd). */
  readonly cwd?: string;
  /** The newest timestamp seen (ms). */
  readonly lastTime: number;
}

/** A conversation that ran `git worktree add` for a worktree. */
export interface Creator {
  readonly conversation: Conversation;
  /** Undefined when the log has no readable request (e.g. it starts mid-conversation). */
  readonly firstPrompt: string | undefined;
  readonly lastReply: string | undefined;
  /** The title the agent gave the conversation, if any. */
  readonly title: AgentTitle | undefined;
  /** When it ran the add (ms). */
  readonly at: number;
}

// ---------------------------------------------------------------------------
// A small shell reader: just enough to follow `cd` and find `git worktree add`.

/** A word, or a separator; `(` and `)` are kept apart because a subshell's `cd` ends at its `)`. */
type Token = { readonly word: string } | { readonly separator: ";" | "(" | ")" };

/** Splits a command into words and separators (`;` `&&` `||` `|` `&` newline), removing quotes. */
function tokenize(command: string): Token[] {
  const tokens: Token[] = [];
  let word = "";
  let inWord = false;
  const end = () => {
    if (inWord) tokens.push({ word });
    word = "";
    inWord = false;
  };
  for (let i = 0; i < command.length; i++) {
    const c = command[i]!;
    if (c === "'") {
      const close = command.indexOf(c, i + 1);
      const stop = close < 0 ? command.length : close;
      word += command.slice(i + 1, stop);
      inWord = true;
      i = stop;
    } else if (c === '"') {
      // Inside double quotes a backslash escapes `"`, `\`, `$` and backquote.
      for (i++; i < command.length && command[i] !== '"'; i++) {
        if (command[i] === "\\" && /["\\$`]/.test(command[i + 1] ?? "")) i++;
        word += command[i];
      }
      inWord = true;
    } else if (c === "\\" && i + 1 < command.length) {
      if (command[i + 1] !== "\n") {
        word += command[i + 1];
        inWord = true;
      }
      i++;
    } else if (c === ";" || c === "\n" || c === "|" || c === "&" || c === "(" || c === ")") {
      // `2>&1` keeps its `&`: it is part of a redirect, not a separator.
      if (c === "&" && command[i - 1] === ">") {
        word += c;
        continue;
      }
      end();
      tokens.push({ separator: c === "(" || c === ")" ? c : ";" });
      if ((c === "|" || c === "&") && command[i + 1] === c) i++;
    } else if (/\s/.test(c)) {
      end();
    } else {
      word += c;
      inWord = true;
    }
  }
  end();
  return tokens;
}

/** `$HOME`, `${HOME}` and a leading `~` are expanded; any other `$` or backquote makes the word unknown. */
function expand(word: string, home: string): string | undefined {
  const w = word
    .replace(/^~(?=\/|$)/, home)
    .replace(/\$\{HOME\}|\$HOME(?![A-Za-z0-9_])/g, home);
  return /[$`]/.test(w) ? undefined : w;
}

const isRedirect = (word: string) => /^\d*[<>]/.test(word);

/** The folder `to` names from `from`; unknown when `to` is unknown, or relative to an unknown folder. */
function cdTo(from: string | undefined, to: string | undefined): string | undefined {
  if (to === undefined || to === "-") return undefined;
  if (to.startsWith("/")) return resolve(to);
  return from === undefined ? undefined : resolve(from, to);
}

/** `git worktree add` options that take a value. */
const ADD_VALUE_OPTIONS = new Set(["-b", "-B", "--reason"]);

/** The target of `git … worktree add …` in one simple command, resolved from `cwd`, or undefined. */
function gitWorktreeAdd(words: readonly string[], cwd: string | undefined, home: string): string | undefined {
  let i = words.findIndex((w) => !/^[A-Za-z_][A-Za-z0-9_]*=/.test(w));
  if (i < 0 || basename(words[i]!) !== "git") return undefined;
  let dir = cwd;
  for (i++; i < words.length && words[i]!.startsWith("-"); i++) {
    if (words[i] === "-C") dir = cdTo(dir, expand(words[++i] ?? "", home));
    else if (words[i] === "-c") i++;
  }
  if (words[i] !== "worktree" || words[i + 1] !== "add") return undefined;
  for (i += 2; i < words.length; i++) {
    const w = words[i]!;
    if (w === "--") {
      i++;
      break;
    }
    if (isRedirect(w)) continue;
    if (!w.startsWith("-")) break;
    if (ADD_VALUE_OPTIONS.has(w)) i++;
  }
  return words[i] === undefined ? undefined : cdTo(dir, expand(words[i]!, home));
}

const SHELL_KEYWORDS = new Set(["{", "}", "!", "if", "then", "else", "elif", "fi", "do", "done", "while", "until"]);

/**
 * The folders a shell command adds with `git worktree add`, as absolute paths.
 * Follows `cd`, `git -C`, `$HOME` and `~`; a folder that depends on any other
 * variable is unknown, and so is every relative path after it.
 */
export function worktreeAddTargets(command: string, cwd: string, home: string): string[] {
  if (!command.includes("worktree")) return [];
  const targets: string[] = [];
  let dir: string | undefined = cwd;
  let words: string[] = [];
  const flush = () => {
    // `{ … }`, `if … then`, `for … do`: the command starts after the keyword.
    while (words.length > 0 && SHELL_KEYWORDS.has(words[0]!)) words.shift();
    if (words[0] === "cd") {
      const to = words.slice(1).find((w) => !/^-[LPe@]*$/.test(w) && w !== "--");
      dir = cdTo(dir, to === undefined ? home : expand(to, home));
    } else {
      const target = gitWorktreeAdd(words, dir, home);
      if (target) targets.push(target);
    }
    words = [];
  };
  const outer: (string | undefined)[] = [];
  for (const t of tokenize(command)) {
    if ("word" in t) {
      words.push(t.word);
      continue;
    }
    flush();
    if (t.separator === "(") outer.push(dir);
    else if (t.separator === ")" && outer.length > 0) dir = outer.pop();
  }
  flush();
  return targets;
}

// ---------------------------------------------------------------------------
// Log files.

type Json = Record<string, unknown>;

const isObject = (v: unknown): v is Json => typeof v === "object" && v !== null && !Array.isArray(v);
const str = (v: unknown): string | undefined => (typeof v === "string" ? v : undefined);
const oneLine = (text: string | undefined) => text?.replace(/\s+/g, " ").trim() || undefined;

function parse(line: string): Json | undefined {
  try {
    const v: unknown = JSON.parse(line);
    return isObject(v) ? v : undefined;
  } catch {
    return undefined;
  }
}

function time(o: Json): number | undefined {
  const t = Date.parse(str(o.timestamp) ?? "");
  return Number.isNaN(t) ? undefined : t;
}

/** Text the harness puts in a user turn that is not something the user asked. */
const NOT_A_REQUEST = [
  "<task-notification>",
  "<command-name>",
  "<command-message>",
  "<command-args>",
  "<local-command-",
  "<system-reminder>",
  "<environment_context>",
  "<user_instructions>",
  "# AGENTS.md instructions",
  "Caveat: ",
];

/** The request in a piece of user text, or undefined when it is harness text or empty. */
function request(text: string): string | undefined {
  const t = text.trim();
  if (!t || NOT_A_REQUEST.some((p) => t.startsWith(p))) return undefined;
  return requestText(t) || undefined;
}

const ORCA_SESSION = /Your Orca session ID is: orca_session_id:([0-9A-Za-z-]+)/;

/** The text of the parts of a message content array whose type is in `types`. */
function texts(content: unknown, types: readonly string[], each: (text: string) => string | undefined): string | undefined {
  if (typeof content === "string") return each(content);
  if (!Array.isArray(content)) return undefined;
  const parts = content.flatMap((c) => (isObject(c) && types.includes(str(c.type) ?? "") ? (each(str(c.text) ?? "") ?? []) : []));
  return parts.length > 0 ? parts.join("\n") : undefined;
}

const conversationId = (file: string) => basename(file).replace(/\.jsonl$/, "");

const emptyScan = (conversation: Conversation, cwd?: string): FileScan => ({
  conversation,
  firstPrompt: undefined,
  orcaSessionId: undefined,
  lastReply: undefined,
  aiTitle: undefined,
  added: [],
  cwd,
  lastTime: 0,
});

/**
 * Continues reading a Claude Code log (`~/.claude/projects/<folder>/<id>.jsonl`)
 * with `text`, whole lines that follow what `prev` has read. Only lines that
 * can matter are parsed: user lines until the first request, `ai-title`
 * records, assistant text (only the last one per call), and lines that
 * mention `worktree add`.
 */
export function scanClaude(text: string, file: string, home: string = homedir(), prev?: FileScan): FileScan {
  let { firstPrompt, orcaSessionId, lastReply, aiTitle, lastTime } = prev ?? emptyScan({ agent: "claude", id: "", file });
  const added = [...(prev?.added ?? [])];
  let replyLine: string | undefined;
  for (const line of text.split("\n")) {
    const wantsPrompt = firstPrompt === undefined && line.includes('"type":"user"');
    const mentionsAdd = line.includes("worktree add");
    if (line.includes('"type":"ai-title"')) aiTitle = oneLine(str(parse(line)?.aiTitle)) ?? aiTitle;
    if (line.includes('"type":"assistant"') && line.includes('"type":"text"')) replyLine = line;
    if (!wantsPrompt && !mentionsAdd) continue;
    const o = parse(line);
    if (!o) continue;
    lastTime = time(o) ?? lastTime;
    const message = isObject(o.message) ? o.message : {};
    if (wantsPrompt && o.type === "user" && o.isMeta !== true) {
      firstPrompt = texts(message.content, ["text"], request);
      if (firstPrompt) orcaSessionId = ORCA_SESSION.exec(line)?.[1];
    }
    if (mentionsAdd && o.type === "assistant" && Array.isArray(message.content)) {
      const cwd = str(o.cwd);
      for (const c of message.content) {
        if (!cwd || !isObject(c) || c.type !== "tool_use" || c.name !== "Bash" || !isObject(c.input)) continue;
        for (const path of worktreeAddTargets(str(c.input.command) ?? "", cwd, home)) added.push({ path, at: lastTime });
      }
    }
  }
  const reply = replyLine ? parse(replyLine) : undefined;
  if (reply) {
    lastTime = time(reply) ?? lastTime;
    lastReply = texts(isObject(reply.message) ? reply.message.content : undefined, ["text"], (t) => t.trim() || undefined) ?? lastReply;
  }
  return {
    conversation: { agent: "claude", id: conversationId(file), file },
    firstPrompt,
    orcaSessionId,
    lastReply,
    aiTitle,
    added,
    lastTime,
  };
}

/** The shell command in a Codex tool call: `bash -lc "<script>"` gives the script, other argv is joined. */
function codexCommand(command: unknown): string | undefined {
  if (typeof command === "string") return command;
  if (!Array.isArray(command) || !command.every((c) => typeof c === "string")) return undefined;
  const argv = command as string[];
  const script = argv.findIndex((a) => a === "-c" || a === "-lc");
  if (script >= 0 && /(^|\/)(ba|z)?sh$/.test(argv[0] ?? "")) return argv[script + 1];
  return argv.map((a) => (/\s/.test(a) ? `'${a}'` : a)).join(" ");
}

/** Command and folder of a Codex `function_call` (shell, shell_command, exec_command) or `local_shell_call`. */
function codexCall(payload: Json): { command: string; workdir: string | undefined } | undefined {
  if (payload.type === "local_shell_call" && isObject(payload.action)) {
    const command = codexCommand(payload.action.command);
    return command ? { command, workdir: str(payload.action.working_directory) } : undefined;
  }
  if (payload.type !== "function_call") return undefined;
  if (!["shell", "shell_command", "exec_command"].includes(str(payload.name) ?? "")) return undefined;
  const args = parse(str(payload.arguments) ?? "");
  const command = args && codexCommand(args.command ?? args.cmd);
  return command ? { command, workdir: str(args.workdir) } : undefined;
}

/**
 * Continues reading a Codex log (`~/.codex/sessions/YYYY/MM/DD/rollout-*.jsonl`)
 * like scanClaude. Without `prev`, the first line is session_meta. The request
 * is the first `user_message` event, else the first user `message` item; the
 * reply is the last `agent_message` event.
 */
export function scanCodex(text: string, file: string, home: string = homedir(), prev?: FileScan): FileScan {
  let lines = text.split("\n");
  let scan = prev;
  if (!scan) {
    const meta = parse(lines[0] ?? "");
    const payload = meta?.type === "session_meta" && isObject(meta.payload) ? meta.payload : {};
    scan = {
      ...emptyScan({ agent: "codex", id: str(payload.id) ?? conversationId(file), file }, str(payload.cwd)),
      lastTime: (meta && time(meta)) ?? 0,
    };
    lines = lines.slice(1);
  }
  let { firstPrompt, orcaSessionId, lastReply, lastTime } = scan;
  let fromItem: string | undefined;
  const added = [...scan.added];
  for (const line of lines) {
    const wantsPrompt = firstPrompt === undefined && (line.includes('"user_message"') || line.includes('"role":"user"'));
    // An argv array (local_shell_call) has the words as separate strings.
    const mentionsAdd = line.includes("worktree add") || line.includes('"worktree","add"');
    const isReply = line.includes('"agent_message"');
    if (!wantsPrompt && !mentionsAdd && !isReply) continue;
    const o = parse(line);
    if (!o || !isObject(o.payload)) continue;
    lastTime = time(o) ?? lastTime;
    const p = o.payload;
    if (isReply && o.type === "event_msg" && p.type === "agent_message") lastReply = str(p.message)?.trim() || lastReply;
    if (wantsPrompt && o.type === "event_msg" && p.type === "user_message") {
      firstPrompt = request(str(p.message) ?? "");
      if (firstPrompt) orcaSessionId = ORCA_SESSION.exec(str(p.message) ?? "")?.[1];
    } else if (wantsPrompt && o.type === "response_item" && p.type === "message" && p.role === "user" && fromItem === undefined) {
      fromItem = texts(p.content, ["input_text"], request);
      if (fromItem) orcaSessionId ??= ORCA_SESSION.exec(line)?.[1];
    }
    if (mentionsAdd && o.type === "response_item") {
      const call = codexCall(p);
      const dir = call?.workdir ?? scan.cwd;
      if (call && dir) {
        for (const path of worktreeAddTargets(call.command, dir, home)) added.push({ path, at: lastTime });
      }
    }
  }
  return { ...scan, firstPrompt: firstPrompt ?? fromItem, orcaSessionId, lastReply, added, lastTime };
}

// ---------------------------------------------------------------------------
// Codex's thread titles (state_<n>.sqlite, table threads).

export interface CodexThread {
  readonly id: string;
  readonly title: string;
  readonly firstUserMessage: string;
}

/**
 * The title Codex gave a thread: `name` when set, else `title` unless it is
 * only a copy of the first message (older Codex filled it that way).
 */
export function codexThreadTitle(row: Readonly<Record<string, unknown>>): string | undefined {
  const name = oneLine(str(row.name));
  if (name) return name;
  const title = oneLine(str(row.title));
  return title && title !== oneLine(str(row.first_user_message)) ? title : undefined;
}

let warnedNoSqlite = false;

/** Reads Codex's threads with node:sqlite; empty when the runtime has no node:sqlite or the file is unreadable. */
export async function readCodexThreads(dbPath: string): Promise<CodexThread[]> {
  let sqlite: typeof import("node:sqlite");
  try {
    sqlite = await import("node:sqlite");
  } catch {
    if (!warnedNoSqlite) console.warn("Orca Build: node:sqlite is not available, so Codex titles are not read");
    warnedNoSqlite = true;
    return [];
  }
  try {
    const db = new sqlite.DatabaseSync(dbPath, { readOnly: true });
    try {
      // SELECT *: older databases have no `name` column.
      return db.prepare("SELECT * FROM threads").all().flatMap((r) => {
        const title = codexThreadTitle(r);
        return typeof r.id === "string" && title
          ? [{ id: r.id, title, firstUserMessage: typeof r.first_user_message === "string" ? r.first_user_message : "" }]
          : [];
      });
    } finally {
      db.close();
    }
  } catch {
    return [];
  }
}

// ---------------------------------------------------------------------------
// The index.

export interface ConversationIndexOptions {
  readonly home?: string;
  /** Claude Code's config folder; default CLAUDE_CONFIG_DIR, else ~/.claude. */
  readonly claudeDir?: string;
  /** Codex's home; default CODEX_HOME, else ~/.codex. */
  readonly codexDir?: string;
  /** Reads a file from byte `start` to its end (replaced in tests to count reads). */
  readonly readFrom?: (path: string, start: number) => Promise<string>;
  readonly now?: () => number;
}

/** Claude Code's folder name for a project: every character but letters and digits becomes `-`. */
export const claudeProjectFolder = (root: string) => root.replace(/[^A-Za-z0-9]/g, "-");

/** Reads `path` from byte `start` to its end. */
async function readFrom(path: string, start: number): Promise<string> {
  const file = await open(path, "r");
  try {
    const { size } = await file.stat();
    const buffer = Buffer.alloc(Math.max(0, size - start));
    const { bytesRead } = await file.read(buffer, 0, buffer.length, start);
    return buffer.subarray(0, bytesRead).toString("utf8");
  } finally {
    await file.close();
  }
}

/** The first line of a file, read in chunks so a long log is not read whole. Session metas run to tens of KB. */
async function firstLine(path: string, max = 1 << 20): Promise<string> {
  const file = await open(path, "r");
  try {
    const chunks: Buffer[] = [];
    let length = 0;
    while (length < max) {
      const buffer = Buffer.alloc(64 * 1024);
      const { bytesRead } = await file.read(buffer, 0, buffer.length, length);
      if (bytesRead === 0) break;
      const chunk = buffer.subarray(0, bytesRead);
      const newline = chunk.indexOf(10);
      chunks.push(newline < 0 ? chunk : chunk.subarray(0, newline));
      length += bytesRead;
      if (newline >= 0) break;
    }
    return Buffer.concat(chunks).toString("utf8");
  } finally {
    await file.close();
  }
}

async function jsonlFiles(dir: string, depth: number): Promise<string[]> {
  let entries;
  try {
    entries = await readdir(dir, { withFileTypes: true });
  } catch {
    return [];
  }
  // A symlinked log counts too; stat follows it.
  const files = entries.filter((e) => (e.isFile() || e.isSymbolicLink()) && e.name.endsWith(".jsonl")).map((e) => join(dir, e.name));
  if (depth === 0) return files;
  const nested = await Promise.all(
    entries.filter((e) => e.isDirectory()).map((e) => jsonlFiles(join(dir, e.name), depth - 1)),
  );
  return [...files, ...nested.flat()];
}

/** How long the list of Codex session files is reused: it spans every project, so listing it is not free. */
export const CODEX_LIST_TTL_MS = 30_000;

interface CachedScan {
  /** mtime and size when last read. */
  readonly signature: string;
  /** Bytes read so far, up to the last whole line. */
  readonly offset: number;
  readonly scan: FileScan;
  /** A Codex session read only up to its session_meta (it started outside every wrapper asked about). */
  readonly partial: boolean;
}

/**
 * Reads conversation logs on demand and remembers them. Each file is stat'ed
 * on every call; when it grew, only the new lines are read.
 */
export class ConversationIndex {
  private readonly home: string;
  private readonly claudeDir: string;
  private readonly codexDir: string;
  private readonly read: (path: string, start: number) => Promise<string>;
  private readonly now: () => number;
  private readonly scans = new Map<string, CachedScan>();
  /** Roots asked about so far: a Codex session started elsewhere is never read past its first line. */
  private readonly wrapperRoots = new Set<string>();
  private codexList: { readonly at: number; readonly files: Promise<string[]> } | undefined;
  private codexDb: { readonly signature: string; readonly threads: Promise<CodexThread[]> } | undefined;

  constructor(options: ConversationIndexOptions = {}) {
    this.home = options.home ?? homedir();
    this.claudeDir = options.claudeDir ?? process.env.CLAUDE_CONFIG_DIR ?? join(this.home, ".claude");
    this.codexDir = options.codexDir ?? process.env.CODEX_HOME ?? join(this.home, ".codex");
    this.read = options.readFrom ?? readFrom;
    this.now = options.now ?? Date.now;
  }

  /** Every conversation that ran `git worktree add`, by worktree path, oldest add first. */
  async creators(wrapperRoot: string): Promise<ReadonlyMap<string, readonly Creator[]>> {
    const root = resolve(wrapperRoot);
    this.wrapperRoots.add(root);
    const scans = [
      ...(await this.claudeScans(root)),
      ...(await this.codexScans()).filter((s) => s.cwd !== undefined && resolve(s.cwd) === root),
    ];
    const threads = scans.some((s) => s.conversation.agent === "codex") ? await this.codexThreads() : [];
    const result = new Map<string, Creator[]>();
    for (const scan of scans) {
      const title = this.titleOf(scan, threads);
      for (const { path, at } of scan.added) {
        const creator = { conversation: scan.conversation, firstPrompt: scan.firstPrompt, lastReply: scan.lastReply, title, at };
        result.set(path, [...(result.get(path) ?? []), creator].sort((a, b) => a.at - b.at));
      }
    }
    return result;
  }

  /**
   * The title the agent gave the conversation of an Orca agent working in
   * `cwd`. Claude Code: the log in cwd's project folder whose first request
   * names the Orca session (the newest, when it was resumed into a new log).
   * Codex: the thread whose first message names it.
   */
  async orcaTitle(cwd: string, ref: LogRef): Promise<AgentTitle | undefined> {
    if (ref.agent === "codex") {
      const thread = (await this.codexThreads()).find((t) => ORCA_SESSION.exec(t.firstUserMessage)?.[1] === ref.orcaSessionId);
      return thread ? { title: thread.title, by: "codex" } : undefined;
    }
    const mine = (await this.claudeScans(resolve(cwd)))
      .filter((s) => s.orcaSessionId === ref.orcaSessionId && s.aiTitle)
      .sort((a, b) => b.lastTime - a.lastTime)[0];
    return mine?.aiTitle ? { title: mine.aiTitle, by: "claude" } : undefined;
  }

  private titleOf(scan: FileScan, threads: readonly CodexThread[]): AgentTitle | undefined {
    if (scan.conversation.agent === "claude") return scan.aiTitle ? { title: scan.aiTitle, by: "claude" } : undefined;
    const title = oneLine(threads.find((t) => t.id === scan.conversation.id)?.title);
    return title ? { title, by: "codex" } : undefined;
  }

  private async claudeScans(cwd: string): Promise<FileScan[]> {
    const files = await jsonlFiles(join(this.claudeDir, "projects", claudeProjectFolder(cwd)), 0);
    return (await Promise.all(files.map((f) => this.scan("claude", f)))).flatMap((s) => s ?? []);
  }

  private async codexScans(): Promise<FileScan[]> {
    if (!this.codexList || this.now() - this.codexList.at >= CODEX_LIST_TTL_MS) {
      const files = Promise.all(
        ["sessions", "archived_sessions"].map((d) => jsonlFiles(join(this.codexDir, d), 3)),
      ).then((lists) => lists.flat());
      this.codexList = { at: this.now(), files };
    }
    const files = await this.codexList.files;
    return (await Promise.all(files.map((f) => this.scan("codex", f)))).flatMap((s) => s ?? []);
  }

  /** Codex's threads, read again when the database or its WAL changes. */
  private async codexThreads(): Promise<CodexThread[]> {
    let names: string[];
    try {
      names = (await readdir(this.codexDir)).filter((n) => /^state_\d+\.sqlite$/.test(n));
    } catch {
      return [];
    }
    const db = names.sort((a, b) => Number(/\d+/.exec(b)?.[0]) - Number(/\d+/.exec(a)?.[0]))[0];
    if (!db) return [];
    const path = join(this.codexDir, db);
    const stamps = await Promise.all(
      [path, `${path}-wal`].map((p) => stat(p).then((s) => `${s.mtimeMs}:${s.size}`, () => "-")),
    );
    const signature = `${path}:${stamps.join(":")}`;
    if (this.codexDb?.signature !== signature) this.codexDb = { signature, threads: readCodexThreads(path) };
    return this.codexDb.threads;
  }

  private inWrapper(scan: FileScan): boolean {
    return scan.cwd !== undefined && this.wrapperRoots.has(resolve(scan.cwd));
  }

  private async scan(agent: AgentKind, file: string): Promise<FileScan | undefined> {
    try {
      const s = await stat(file);
      const signature = `${s.mtimeMs}:${s.size}`;
      const hit = this.scans.get(file);
      const stale = hit?.partial && this.inWrapper(hit.scan);
      if (hit && hit.signature === signature && !stale) return hit.scan;
      const reader = agent === "claude" ? scanClaude : scanCodex;

      // Codex keeps every project's sessions together: only sessions started in a wrapper are read whole.
      if (agent === "codex" && (!hit || hit.partial)) {
        const meta = scanCodex(await firstLine(file), file, this.home);
        if (!this.inWrapper(meta)) {
          this.scans.set(file, { signature, offset: 0, scan: meta, partial: true });
          return meta;
        }
      }
      // A log that grew is read from where the last read stopped; one that shrank is read again.
      const resume = hit && !hit.partial && s.size >= hit.offset ? hit : undefined;
      const start = resume?.offset ?? 0;
      const text = await this.read(file, start);
      const whole = text.slice(0, text.lastIndexOf("\n") + 1);
      // Not even one whole line yet (a session_meta still being written): read it next time.
      if (!whole && !resume) return undefined;
      const scan = reader(whole, file, this.home, resume?.scan);
      this.scans.set(file, { signature, offset: start + Buffer.byteLength(whole), scan, partial: false });
      return scan;
    } catch {
      return undefined;
    }
  }
}
