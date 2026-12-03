import * as assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { appendFileSync, readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import Mocha from "mocha";
import * as vscode from "vscode";
import type { OrcaBuildApi } from "../../src/extension";
import type { Row, RowContext } from "../../src/protocol";

async function activate(): Promise<OrcaBuildApi> {
  const ext = vscode.extensions.getExtension<OrcaBuildApi>("kousaku-maron.orca-build");
  assert.ok(ext, "extension is installed");
  return ext.activate();
}

async function until<T>(get: () => T | undefined, what: string): Promise<T> {
  for (let i = 0; i < 100; i++) {
    const value = get();
    if (value !== undefined) return value;
    await new Promise((r) => setTimeout(r, 100));
  }
  throw new Error(`timed out waiting for ${what}`);
}

const summary = (rows: readonly Row[]) =>
  rows.map((r) => (r.kind === "repo" ? `[${r.label}]` : `${r.label} (${r.status})`));

function tests(): void {
  suite("Orca Build", () => {
    test("the sidebar webview gets repos and sessions from orca", async () => {
      const api = await activate();
      await vscode.commands.executeCommand("orcaBuild.sessions.focus");
      const state = await until(() => (api.view.lastState?.rows.length ? api.view.lastState : undefined), "rows");
      assert.equal(api.view.visible, true);
      assert.deepEqual(summary(state.rows), [
        "[alpha]",
        // No agent title yet and titles off: the conversation's opening.
        "ログイン画面の不具合を直して (unread)",
        // The title Claude Code gave the conversation, found by its Orca session ID; never the bot's task name.
        "Claude が付けた題名 (running)",
        // No agent: the worktree name.
        "Old task (done)",
        "[beta]",
        "main で作業 (running)",
        "[gamma]",
        // The wrapper's own main checkout row is not shown; its worktree shows the opening of the conversation that made it.
        "[wrapped]",
        "WORKTREE-TASK: 決済のテストを準備する (none)",
      ]);
      const running = state.rows.find((r) => r.label === "Claude が付けた題名");
      assert.match(running?.tooltip ?? "", /題名は Claude Code が会話に付けたもの[\s\S]*作業名: 機能 X の実装/);
      const wrapped = state.rows.at(-1);
      assert.match(wrapped?.tooltip ?? "", /作った会話: Claude Code の会話 0f1e2d3c[\s\S]*worktree: feature-x[\s\S]*ブランチ: feature\/x[\s\S]*依頼: WORKTREE-TASK[\s\S]*印は出さない/);
      assert.equal(state.message, undefined);
    });

    test("collapses a repo, keeps it collapsed across refreshes, and expands it again", async () => {
      const api = await activate();
      await vscode.commands.executeCommand("orcaBuild.sessions.focus");
      const alpha = await until(
        () => api.view.lastState?.rows.find((r) => r.kind === "repo" && r.label === "alpha"),
        "alpha row",
      );
      await api.view.toggle(alpha.path);
      try {
        await vscode.commands.executeCommand("orcaBuild.refresh");
        const rows = api.view.lastState?.rows ?? [];
        assert.deepEqual(summary(rows).slice(0, 2), ["[alpha]", "[beta]"]);
        assert.deepEqual(rows[0], { ...alpha, expanded: false, summary: "running" });
      } finally {
        await api.view.toggle(alpha.path);
      }
      assert.equal(api.view.lastState?.rows[1]?.label, "ログイン画面の不具合を直して");
    });

    test("generates a title once for rows the agent has not titled, and prefers an agent title that arrives later", async () => {
      const api = await activate();
      await vscode.commands.executeCommand("orcaBuild.sessions.focus");
      await until(() => api.view.lastState?.rows.length || undefined, "rows");
      const config = vscode.workspace.getConfiguration("orcaBuild");
      await config.update("generateTitles", true, vscode.ConfigurationTarget.Global);
      try {
        const row = await until(
          () => api.view.lastState?.rows.find((r) => r.kind === "session" && r.label === "生成した題名"),
          "generated title",
        );
        assert.match(row.tooltip, /Orca Build が claude で作った[\s\S]*会話名: ログイン画面の不具合を直して[\s\S]*worktree: me\/fix-y/);
        assert.equal(api.titles.title("s-unread"), "生成した題名");

        // The wrapper worktree's title is made from the conversation that made it.
        const worktree = await until(
          () => api.view.lastState?.rows.find((r) => r.kind === "session" && r.label === "決済テストの準備"),
          "worktree title",
        );
        assert.match(worktree.tooltip, /作った会話の最初の依頼と最後の返事から Orca Build が claude で作った[\s\S]*Claude Code の会話 0f1e2d3c[\s\S]*worktree: feature-x/);
        await api.titles.idle();
        // A row Claude Code titled is never generated for.
        assert.ok(api.view.lastState?.rows.some((r) => r.label === "Claude が付けた題名"));
        assert.equal(api.titles.title("s-running"), undefined);

        // Claude Code titles the wrapper's conversation later: its title wins over the generated one.
        const log = join(process.env.ORCA_BUILD_SANDBOX ?? "", "claude-config", "projects");
        const wrapperLog = readdirSync(log, { recursive: true, encoding: "utf8" }).find((f) => f.endsWith("0f1e2d3c-aaaa-bbbb-cccc-000000000000.jsonl"));
        assert.ok(wrapperLog);
        appendFileSync(join(log, wrapperLog), `${JSON.stringify({ type: "ai-title", aiTitle: "後から付いた Claude の題名" })}\n`);
        await vscode.commands.executeCommand("orcaBuild.refresh");
        assert.ok(api.view.lastState?.rows.some((r) => r.label === "後から付いた Claude の題名"));
        const args = readFileSync(join(process.env.ORCA_BUILD_SANDBOX ?? "", "claude-args"), "utf8");
        // Defaults: Haiku with effort low.
        assert.match(args, /-p --model haiku --effort low --no-session-persistence --restricted/);

        // Changing the model or effort must not remake a title that exists.
        await config.update("titleModel", "sonnet", vscode.ConfigurationTarget.Global);
        await config.update("titleEffort", "high", vscode.ConfigurationTarget.Global);
        await vscode.commands.executeCommand("orcaBuild.refresh");
        await api.titles.idle();
        assert.equal(api.titles.title("s-unread"), "生成した題名");
        assert.equal(readFileSync(join(process.env.ORCA_BUILD_SANDBOX ?? "", "claude-args"), "utf8"), args);
      } finally {
        await config.update("generateTitles", false, vscode.ConfigurationTarget.Global);
        await config.update("titleModel", undefined, vscode.ConfigurationTarget.Global);
        await config.update("titleEffort", undefined, vscode.ConfigurationTarget.Global);
      }
    });

    test("explains a missing orca command in the view", async () => {
      const api = await activate();
      const config = vscode.workspace.getConfiguration("orcaBuild");
      await config.update("orcaPath", "/nonexistent/orca", vscode.ConfigurationTarget.Global);
      try {
        await vscode.commands.executeCommand("orcaBuild.refresh");
        assert.match(api.view.lastState?.message ?? "", /orca コマンドが見つかりません/);
        assert.deepEqual(api.view.lastState?.rows, []);
      } finally {
        await config.update("orcaPath", process.env.ORCA_BUILD_FAKE_ORCA, vscode.ConfigurationTarget.Global);
        await vscode.commands.executeCommand("orcaBuild.refresh");
      }
    });

    // Both cases must return without reloading the window, which would end this test run.
    test("does not reopen the folder that is already open", async () => {
      await activate();
      const open = vscode.workspace.workspaceFolders?.[0];
      assert.ok(open);
      await vscode.commands.executeCommand("orcaBuild.openSessionInSameWindow", rowContext(open.uri.fsPath));
      assert.equal(vscode.workspace.workspaceFolders?.[0]?.uri.toString(), open.uri.toString());
    });

    test("refuses to open a folder that does not exist", async () => {
      await activate();
      await vscode.commands.executeCommand("orcaBuild.openSessionInNewWindow", rowContext("/nonexistent/worktree"));
    });

    test("diff base: PR 全体 by default, then 通常, このコミットから and 未 push", async () => {
      const api = await activate();
      await api.diffBase.ready;
      const folder = vscode.workspace.workspaceFolders?.[0];
      assert.ok(folder);
      const root = folder.uri.fsPath;
      const current = () => api.diffBase.snapshot.get(root);
      const changed = () => (current()?.state?.state === "ready" ? current()?.changes : current()?.state?.state);

      // PR 全体: the commit on the branch, from the fork point with origin/main.
      assert.deepEqual(current()?.choice, { kind: "pr" });
      assert.deepEqual(changed(), ["A pr.txt", "M base.txt"]);
      const original = await vscode.workspace.openTextDocument(vscode.Uri.file(join(root, "base.txt")).with({ scheme: "orcabuild-base" }));
      assert.equal(original.getText(), "one\ntwo\n");

      // A saved edit shows up without a manual refresh.
      const notes = vscode.Uri.file(join(root, "notes.txt"));
      await vscode.workspace.fs.writeFile(notes, new TextEncoder().encode("draft\n"));
      await until(() => (changed()?.includes("U notes.txt") ? true : undefined), "untracked file in the diff");

      try {
        await api.diffBase.select(folder, { kind: "off" });
        assert.equal(current()?.state, undefined);

        const head = execFileSync("git", ["rev-parse", "HEAD"], { cwd: root, encoding: "utf8" }).trim();
        await api.diffBase.select(folder, { kind: "commit", sha: head, subject: "feature work" });
        assert.deepEqual(changed(), ["U notes.txt"]);

        // The branch has no upstream: 未 push says so instead of showing a diff.
        await api.diffBase.select(folder, { kind: "unpushed" });
        const state = current()?.state;
        assert.equal(state?.state, "error");
        assert.match(state?.state === "error" ? state.message : "", /upstream がありません/);
      } finally {
        await vscode.workspace.fs.delete(notes);
        await api.diffBase.select(folder, { kind: "pr" });
      }
      assert.deepEqual(changed(), ["A pr.txt", "M base.txt"]);
    });
  });
}

function rowContext(path: string): RowContext & { webview: string } {
  return { webview: "orcaBuild.sessions", webviewSection: "session", path, preventDefaultContextMenuItems: true };
}

export function run(): Promise<void> {
  const mocha = new Mocha({ ui: "tdd", timeout: 20_000, color: true });
  mocha.suite.emit("pre-require", globalThis, "suite", mocha);
  tests();
  return new Promise((resolve, reject) => {
    mocha.run((failures) => (failures ? reject(new Error(`${failures} test(s) failed`)) : resolve()));
  });
}
