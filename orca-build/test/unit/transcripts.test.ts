import { appendFileSync, mkdirSync, mkdtempSync, readFileSync, symlinkSync, writeFileSync } from "node:fs";
import { DatabaseSync } from "node:sqlite";
import { tmpdir } from "node:os";
import { basename, join } from "node:path";
import { describe, expect, it } from "vitest";
import { claudeProjectFolder, codexThreadTitle, ConversationIndex, readCodexThreads, scanClaude, scanCodex, worktreeAddTargets } from "../../src/transcripts";

const HOME = "/home/me";
const W = `${HOME}/workspace/me/app-wrapped`;

describe("worktreeAddTargets", () => {
  it("reads the commands that made real worktrees", () => {
    expect(
      worktreeAddTargets(
        "cd $HOME/workspace/me/app-wrapped; git -C app fetch -q origin x && git -C app worktree add ../worktrees/pay-card-e2e-wsl --detach origin/x 2>&1 | tail -2; cd worktrees/pay-card-e2e-wsl && ls",
        "/somewhere/else",
        HOME,
      ),
    ).toEqual([`${W}/worktrees/pay-card-e2e-wsl`]);
    expect(
      worktreeAddTargets(
        "cd app && git fetch origin main -q && git worktree add ../worktrees/guardrail-lints -b chore/guardrail-lints origin/main 2>&1 | tail -2",
        W,
        HOME,
      ),
    ).toEqual([`${W}/worktrees/guardrail-lints`]);
    expect(
      worktreeAddTargets("git -C ./app worktree add ../worktrees/pay-store-overrides -b verify/pay-store-overrides origin/main", W, HOME),
    ).toEqual([`${W}/worktrees/pay-store-overrides`]);
  });

  it("drops a folder that depends on a variable it cannot know", () => {
    expect(worktreeAddTargets("W=$(cd ../.. && pwd); git -C $W worktree add -q --detach $R origin/main", W, HOME)).toEqual([]);
    expect(worktreeAddTargets("cd $SOMEWHERE && git worktree add ../x", W, HOME)).toEqual([]);
  });

  it("handles absolute paths, ~, quotes and options before the path", () => {
    expect(worktreeAddTargets("git worktree add -f --lock --reason 'why not' /abs/wt main", W, HOME)).toEqual(["/abs/wt"]);
    expect(worktreeAddTargets('git -c core.x=y -C "~/repo" worktree add -B b "../my wt"', "/", HOME)).toEqual([`${HOME}/my wt`]);
    expect(worktreeAddTargets("cd ${HOME}/r && git worktree add -- -odd-name", "/", HOME)).toEqual([`${HOME}/r/-odd-name`]);
    expect(worktreeAddTargets("git worktree list && git status", W, HOME)).toEqual([]);
    expect(worktreeAddTargets('git worktree add "a\\"b"', "/w", HOME)).toEqual(['/w/a"b']);
  });

  it("follows cd inside subshells, braces and if/for bodies", () => {
    expect(worktreeAddTargets("(cd /a && git worktree add b)", "/w", HOME)).toEqual(["/a/b"]);
    // A subshell's cd ends at its ")".
    expect(worktreeAddTargets("(cd app && git worktree add ../wt/a); git -C app worktree add ../wt/b", "/r", HOME)).toEqual(["/r/wt/a", "/r/wt/b"]);
    expect(worktreeAddTargets("{ cd /a; git worktree add b; }", "/w", HOME)).toEqual(["/a/b"]);
    expect(worktreeAddTargets("if true; then cd /a; fi; git worktree add b", "/w", HOME)).toEqual(["/a/b"]);
    expect(worktreeAddTargets("cd -- /a && git worktree add b", "/w", HOME)).toEqual(["/a/b"]);
  });
});

const line = (o: unknown) => JSON.stringify(o);
const preamble = (orca = "o-1") =>
  `You are working inside Orca, a multi-agent IDE.\nYour task ID is: t\nYour Orca session ID is: orca_session_id:${orca}\n=== TASK ===\n`;
const PREAMBLE = preamble();

function claudeLog(opts: { prompt: string; command: string; cwd?: string; at?: string; orca?: string; titles?: string[] }): string {
  return [
    line({ type: "queue-operation", timestamp: "2026-12-01T00:00:00.000Z" }),
    line({ type: "user", isMeta: true, message: { role: "user", content: "Base directory for this skill: …" }, timestamp: "2026-12-01T00:00:01.000Z" }),
    line({ type: "user", message: { role: "user", content: "<task-notification>done</task-notification>" } }),
    line({ type: "user", message: { role: "user", content: [{ type: "text", text: `${preamble(opts.orca)}${opts.prompt}` }] }, timestamp: "2026-12-01T00:00:02.000Z" }),
    ...(opts.titles ?? []).map((aiTitle) => line({ type: "ai-title", aiTitle, sessionId: "x" })),
    line({ type: "user", message: { role: "user", content: "後の依頼" }, timestamp: "2026-12-01T00:00:03.000Z" }),
    line({
      type: "assistant",
      cwd: opts.cwd ?? W,
      timestamp: opts.at ?? "2026-12-01T00:01:00.000Z",
      message: { role: "assistant", content: [{ type: "text", text: "作ります" }, { type: "tool_use", name: "Bash", input: { command: opts.command } }] },
    }),
    line({ type: "assistant", timestamp: opts.at ?? "2026-12-01T00:02:00.000Z", message: { role: "assistant", content: [{ type: "text", text: "終わりました" }] } }),
  ].map((l) => `${l}\n`).join("");
}

describe("scanClaude", () => {
  it("reads the first request without the preamble, its Orca session, the latest ai-title, the last reply and the worktrees it added", () => {
    const text = claudeLog({ prompt: "決済テストを通す", command: "git -C app worktree add ../worktrees/x -b x", titles: ["古い題名", "新しい題名"] });
    expect(scanClaude(text, "/p/abc.jsonl", HOME)).toEqual({
      conversation: { agent: "claude", id: "abc", file: "/p/abc.jsonl" },
      firstPrompt: "決済テストを通す",
      orcaSessionId: "o-1",
      lastReply: "終わりました",
      aiTitle: "新しい題名",
      added: [{ path: `${W}/worktrees/x`, at: Date.parse("2026-12-01T00:01:00.000Z") }],
      lastTime: Date.parse("2026-12-01T00:02:00.000Z"),
    });
  });

  it("continues from an earlier read: reading a log in two parts gives what reading it whole gives", () => {
    const lines = claudeLog({ prompt: "p", command: "git worktree add ../a", titles: ["t1"] }).split("\n");
    const whole = scanClaude(lines.join("\n"), "/p/a.jsonl", HOME);
    for (let cut = 1; cut < lines.length; cut++) {
      const first = scanClaude(lines.slice(0, cut).join("\n"), "/p/a.jsonl", HOME);
      expect(scanClaude(lines.slice(cut).join("\n"), "/p/a.jsonl", HOME, first), `cut at ${cut}`).toEqual(whole);
    }
  });

  it("ignores worktree add that only appears in text, not in a Bash call", () => {
    const text = [
      line({ type: "user", message: { role: "user", content: "git worktree add ../y を使って" } }),
      line({ type: "assistant", cwd: W, message: { content: [{ type: "text", text: "git worktree add ../z します" }] } }),
    ].join("\n");
    expect(scanClaude(text, "/p/a.jsonl", HOME).added).toEqual([]);
  });
});

function codexLog(opts: { cwd: string; calls: unknown[] }): string {
  return [
    line({ timestamp: "2026-12-01T00:00:00.000Z", type: "session_meta", payload: { id: "codex-1", cwd: opts.cwd, timestamp: "2026-12-01T00:00:00.000Z" } }),
    line({ type: "response_item", payload: { type: "message", role: "user", content: [{ type: "input_text", text: "<environment_context>cwd</environment_context>" }] } }),
    line({ type: "response_item", payload: { type: "message", role: "user", content: [{ type: "input_text", text: "項目の依頼" }] } }),
    line({ timestamp: "2026-12-01T00:00:01.000Z", type: "event_msg", payload: { type: "user_message", message: `${PREAMBLE}lint を足す` } }),
    ...opts.calls.map((payload, i) => line({ timestamp: `2026-12-01T00:0${i + 1}:00.000Z`, type: "response_item", payload })),
  ].map((l) => `${l}\n`).join("");
}

const shellCall = (name: string, args: unknown) => ({ type: "function_call", name, arguments: JSON.stringify(args) });

describe("scanCodex", () => {
  it("reads the session folder, the user_message, and each kind of shell call", () => {
    const scan = scanCodex(
      codexLog({
        cwd: W,
        calls: [
          shellCall("shell", { command: ["bash", "-lc", "git -C app worktree add ../worktrees/a"], workdir: W }),
          shellCall("exec_command", { cmd: "git worktree add ../worktrees/b", workdir: `${W}/app` }),
          shellCall("shell_command", { command: "cd app && git worktree add ../worktrees/c" }),
          { type: "local_shell_call", action: { command: ["git", "-C", "app", "worktree", "add", "../worktrees/d"], working_directory: W } },
        ],
      }),
      "/c/rollout-1.jsonl",
      HOME,
    );
    expect(scan.conversation).toEqual({ agent: "codex", id: "codex-1", file: "/c/rollout-1.jsonl" });
    expect(scan.cwd).toBe(W);
    expect(scan.firstPrompt).toBe("lint を足す");
    expect(scan.added.map((a) => a.path)).toEqual(["a", "b", "c", "d"].map((n) => `${W}/worktrees/${n}`));
    expect(scan.added[0]!.at).toBe(Date.parse("2026-12-01T00:01:00.000Z"));
  });

  it("falls back to the first user message item that is not harness text", () => {
    const text = codexLog({ cwd: W, calls: [] }).split("\n").filter((l) => !l.includes("user_message")).join("\n");
    expect(scanCodex(text, "/c/r.jsonl", HOME).firstPrompt).toBe("項目の依頼");
  });
});

function tmp(): string {
  return mkdtempSync(join(tmpdir(), "orca-transcripts-"));
}

describe("codexThreadTitle", () => {
  it("prefers name, and ignores a title that only copies the first message", () => {
    expect(codexThreadTitle({ name: "決済テスト修正", title: "x", first_user_message: "x" })).toBe("決済テスト修正");
    expect(codexThreadTitle({ name: null, title: "直す依頼", first_user_message: "直す依頼" })).toBeUndefined();
    expect(codexThreadTitle({ title: "Codex の題名", first_user_message: "依頼" })).toBe("Codex の題名");
    expect(codexThreadTitle({ title: "", first_user_message: "依頼" })).toBeUndefined();
  });
});

describe("ConversationIndex", () => {
  function fixture() {
    const home = tmp();
    const claudeDir = join(home, ".claude");
    const codexDir = join(home, ".codex");
    const project = join(claudeDir, "projects", claudeProjectFolder(W));
    mkdirSync(project, { recursive: true });
    mkdirSync(join(codexDir, "sessions", "2026", "12", "01"), { recursive: true });
    const reads: string[] = [];
    const index = new ConversationIndex({
      home,
      claudeDir,
      codexDir,
      readFrom: async (path, start) => (reads.push(`${basename(path)}@${start}`), readFileSync(path).subarray(start).toString("utf8")),
    });
    return { home, claudeDir, project, codexDir, reads, index };
  }

  function codexDb(codexDir: string, rows: { id: string; title: string; first: string }[]): void {
    const db = new DatabaseSync(join(codexDir, "state_5.sqlite"));
    db.exec("CREATE TABLE threads (id TEXT PRIMARY KEY, title TEXT NOT NULL, first_user_message TEXT NOT NULL DEFAULT '')");
    for (const r of rows) db.prepare("INSERT INTO threads (id, title, first_user_message) VALUES (?, ?, ?)").run(r.id, r.title, r.first);
    db.close();
  }

  it("lists every conversation that added a worktree, oldest first, and ignores Codex sessions from other folders", async () => {
    const { project, codexDir, reads, index } = fixture();
    const add = "git -C app worktree add ../worktrees/x";
    writeFileSync(join(project, "late.jsonl"), claudeLog({ prompt: "後から", command: add, at: "2026-12-02T00:00:00.000Z" }));
    writeFileSync(join(project, "early.jsonl"), claudeLog({ prompt: "最初に作った", command: add, at: "2026-12-01T00:00:00.000Z", titles: ["Claude の題名"] }));
    const day = join(codexDir, "sessions", "2026", "12", "01");
    writeFileSync(
      join(day, "rollout-other.jsonl"),
      codexLog({ cwd: "/elsewhere", calls: [shellCall("shell", { command: ["bash", "-lc", `git worktree add ${W}/worktrees/x`] })] }),
    );
    writeFileSync(
      join(day, "rollout-here.jsonl"),
      codexLog({ cwd: W, calls: [shellCall("shell", { command: ["bash", "-lc", "git -C app worktree add ../worktrees/y"] })] }),
    );
    codexDb(codexDir, [{ id: "codex-1", title: "Codex の題名", first: "lint を足す" }]);
    const creators = await index.creators(W);
    // The session from another folder is only read up to its first line.
    expect(reads.sort()).toEqual(["early.jsonl@0", "late.jsonl@0", "rollout-here.jsonl@0"]);
    expect(creators.get(`${W}/worktrees/x`)!.map((c) => [c.conversation.id, c.firstPrompt, c.title?.title])).toEqual([
      ["early", "最初に作った", "Claude の題名"],
      ["late", "後から", undefined],
    ]);
    expect(creators.get(`${W}/worktrees/y`)).toMatchObject([
      { conversation: { agent: "codex", id: "codex-1" }, firstPrompt: "lint を足す", title: { title: "Codex の題名", by: "codex" } },
    ]);
    expect(creators.size).toBe(2);
  });

  it("reads only what was appended to a log, and picks up new files", async () => {
    const { project, reads, index } = fixture();
    const a = join(project, "a.jsonl");
    const text = claudeLog({ prompt: "A", command: "git -C app worktree add ../worktrees/a" });
    writeFileSync(a, text);
    await index.creators(W);
    await index.creators(W);
    expect(reads).toEqual(["a.jsonl@0"]);

    // A half-written line is left for the next read.
    appendFileSync(a, line({ type: "ai-title", aiTitle: "付いた題名" }) + "\n" + '{"type":"ai-ti');
    const second = await index.creators(W);
    expect(reads).toEqual(["a.jsonl@0", `a.jsonl@${Buffer.byteLength(text)}`]);
    expect(second.get(`${W}/worktrees/a`)![0]!.title).toEqual({ title: "付いた題名", by: "claude" });
    appendFileSync(a, 'tle","aiTitle":"次の題名"}\n');
    expect((await index.creators(W)).get(`${W}/worktrees/a`)![0]!.title?.title).toBe("次の題名");

    // A new log, and one that is a symlink to a log elsewhere.
    writeFileSync(join(project, "b.jsonl"), claudeLog({ prompt: "B", command: "git -C app worktree add ../worktrees/b" }));
    const elsewhere = join(tmp(), "c.jsonl");
    writeFileSync(elsewhere, claudeLog({ prompt: "C", command: "git -C app worktree add ../worktrees/c" }));
    symlinkSync(elsewhere, join(project, "c.jsonl"));
    expect([...(await index.creators(W)).keys()].sort()).toEqual(["a", "b", "c"].map((n) => `${W}/worktrees/${n}`));
  });

  it("keeps a conversation with no readable request, so a later one is not taken for the maker", async () => {
    const { project, index } = fixture();
    const add = "git -C app worktree add ../worktrees/x";
    writeFileSync(join(project, "late.jsonl"), claudeLog({ prompt: "後から", command: add, at: "2026-12-02T00:00:00.000Z" }));
    // Only the add survives, as when the log starts mid-conversation.
    const early = claudeLog({ prompt: "x", command: add, at: "2026-12-01T00:00:00.000Z" }).split("\n").at(-3);
    writeFileSync(join(project, "early.jsonl"), `${early}\n`);
    expect((await index.creators(W)).get(`${W}/worktrees/x`)!.map((c) => [c.conversation.id, c.firstPrompt])).toEqual([
      ["early", undefined],
      ["late", "後から"],
    ]);
  });

  it("finds an Orca agent's Claude Code title by the Orca session ID in its first request, newest log first", async () => {
    const { claudeDir, index } = fixture();
    const wt = "/home/me/orca/workspaces/app/fix";
    const dir = join(claudeDir, "projects", claudeProjectFolder(wt));
    mkdirSync(dir, { recursive: true });
    writeFileSync(join(dir, "other.jsonl"), claudeLog({ prompt: "別", command: "ls", orca: "o-2", titles: ["別の会話"] }));
    writeFileSync(join(dir, "old.jsonl"), claudeLog({ prompt: "前", command: "ls", orca: "o-1", titles: ["前の題名"], at: "2026-12-01T00:00:00.000Z" }));
    writeFileSync(join(dir, "new.jsonl"), claudeLog({ prompt: "続き", command: "ls", orca: "o-1", titles: ["今の題名"], at: "2026-12-03T00:00:00.000Z" }));
    expect(await index.orcaTitle(wt, { agent: "claude", orcaSessionId: "o-1" })).toEqual({ title: "今の題名", by: "claude" });
    expect(await index.orcaTitle(wt, { agent: "claude", orcaSessionId: "o-9" })).toBeUndefined();
    // The agent retitles the conversation: the next read shows it.
    appendFileSync(join(dir, "new.jsonl"), line({ type: "ai-title", aiTitle: "変わった題名" }) + "\n");
    expect(await index.orcaTitle(wt, { agent: "claude", orcaSessionId: "o-1" })).toEqual({ title: "変わった題名", by: "claude" });
  });

  it("finds an Orca agent's Codex title in Codex's threads table, and notices changes to it", async () => {
    const { codexDir, index } = fixture();
    codexDb(codexDir, [
      { id: "t1", title: "Codex が付けた題名", first: `${preamble("o-5")}直して` },
      { id: "t2", title: "ほかの題名", first: "ほか" },
    ]);
    expect(await index.orcaTitle("/any", { agent: "codex", orcaSessionId: "o-5" })).toEqual({ title: "Codex が付けた題名", by: "codex" });
    expect(await index.orcaTitle("/any", { agent: "codex", orcaSessionId: "o-6" })).toBeUndefined();
    const db = new DatabaseSync(join(codexDir, "state_5.sqlite"));
    db.prepare("UPDATE threads SET title = ? WHERE id = ?").run("新しい Codex の題名", "t1");
    db.close();
    expect((await index.orcaTitle("/any", { agent: "codex", orcaSessionId: "o-5" }))?.title).toBe("新しい Codex の題名");
  });

  it("waits for a Codex session_meta line to be finished before reading the session", async () => {
    const { codexDir, index } = fixture();
    const file = join(codexDir, "sessions", "2026", "12", "01", "rollout-live.jsonl");
    const [meta, ...rest] = codexLog({ cwd: W, calls: [shellCall("shell", { command: ["bash", "-lc", "git -C app worktree add ../worktrees/z"] })] }).split("\n");
    writeFileSync(file, meta!);
    expect((await index.creators(W)).size).toBe(0);
    appendFileSync(file, `\n${rest.join("\n")}`);
    expect([...(await index.creators(W)).keys()]).toEqual([`${W}/worktrees/z`]);
  });

  it("has no Codex titles without a database", async () => {
    expect(await readCodexThreads("/nonexistent/state_5.sqlite")).toEqual([]);
  });
});
