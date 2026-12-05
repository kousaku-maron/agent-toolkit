import * as assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { appendFileSync, readdirSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import Mocha from "mocha";
import * as vscode from "vscode";
import type { OrcaBuildApi } from "../../src/extension";
import type { SearchQuery, SearchState, ViewedState } from "../../src/changes/protocol";
import type { Row, RowContext } from "../../src/protocol";
import { NO_PR } from "../../src/changes/state";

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

/** The fake gh's "GitHub" (see runTest.ts). */
interface FakeGitHub {
  prs: Record<string, unknown>;
  files: Record<string, string>;
  failMutations: boolean;
}
const sandboxFile = (name: string) => join(process.env.ORCA_BUILD_SANDBOX ?? "", name);
const gitHub = (): FakeGitHub => JSON.parse(readFileSync(sandboxFile("github.json"), "utf8"));
function setGitHub(change: (state: FakeGitHub) => void): void {
  const state = gitHub();
  change(state);
  writeFileSync(sandboxFile("github.json"), JSON.stringify(state));
}
/** The mutations the fake gh was asked for. */
const mutations = () => readFileSync(sandboxFile("gh-calls"), "utf8").split("\n").filter((l) => /markFileAsViewed/.test(l));

/** The Explorer section's Viewed line. */
function progress(api: OrcaBuildApi): string | undefined {
  const state = api.changes.lastState;
  return state?.type === "state" && state.viewed.kind !== "hidden" ? state.viewed.text : undefined;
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

    test("diff base: PR changes by default, then Off and Unpushed", async () => {
      const api = await activate();
      await api.diffBase.ready;
      const folder = vscode.workspace.workspaceFolders?.[0];
      assert.ok(folder);
      const root = folder.uri.fsPath;
      const current = () => api.diffBase.snapshot.get(root);
      const changed = () => (current()?.state?.state === "ready" ? current()?.changes : current()?.state?.state);

      // PR changes: the commit on the branch, from the fork point with origin/main.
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

        // The branch has no upstream: Unpushed says so instead of showing a diff.
        await api.diffBase.select(folder, { kind: "unpushed" });
        const state = current()?.state;
        assert.equal(state?.state, "error");
        assert.match(state?.state === "error" ? state.message : "", /no upstream branch/);
      } finally {
        await vscode.workspace.fs.delete(notes);
        await api.diffBase.select(folder, { kind: "pr" });
      }
      assert.deepEqual(changed(), ["A pr.txt", "M base.txt"]);
    });

    test("Explorer section: follows the status bar's choice", async () => {
      const api = await activate();
      await api.diffBase.ready;
      const folder = vscode.workspace.workspaceFolders?.[0];
      assert.ok(folder);
      const viewed = (want: (v: ViewedState) => boolean, what: string) =>
        until(() => {
          const state = api.changes.lastState;
          return state?.type === "state" && want(state.viewed) ? state.viewed : undefined;
        }, what);

      assert.deepEqual(await viewed((v) => v.kind === "progress", "progress in the pane"), {
        kind: "progress",
        viewed: 0,
        total: 2,
        text: "0 / 2 viewed",
      });
      try {
        // The status bar's picker ends in select().
        await api.diffBase.select(folder, { kind: "off" });
        await until(
          () => (api.changes.lastState?.type === "message" && api.changes.lastState.message.startsWith("Diff is off.") ? true : undefined),
          "Off in the pane",
        );
        // Viewed follows the PR whatever the base; only the search needs a base.
        await api.diffBase.select(folder, { kind: "unpushed" });
        await until(() => {
          const state = api.changes.lastState;
          return state?.type === "state" && state.search.disabled === "No diff base to search against." ? true : undefined;
        }, "Unpushed error in the search");
        await viewed((v) => v.kind === "progress" && v.text === "0 / 2 viewed", "the PR's progress under Unpushed");
      } finally {
        await api.diffBase.select(folder, { kind: "pr" });
      }
      await viewed((v) => v.kind === "progress", "progress back in the pane");
    });

    test("Viewed: follows the PR on GitHub, writes with gh without GitHub Pull Requests, and catches up", async () => {
      const api = await activate();
      await api.diffBase.ready;
      const folder = vscode.workspace.workspaceFolders?.[0];
      assert.ok(folder);
      const pr = vscode.Uri.file(join(folder.uri.fsPath, "pr.txt"));
      const badge = () => api.viewed.decoration(pr)?.badge;
      await until(() => (progress(api) === "0 / 2 viewed" ? true : undefined), "the PR's files, none viewed");
      const before = mutations().length;

      try {
        await vscode.commands.executeCommand("orcaBuild.viewed.mark", pr);
        assert.equal(badge(), "✓");
        assert.equal(progress(api), "1 / 2 viewed");
        assert.equal(gitHub().files["pr.txt"], "VIEWED");
        assert.equal(mutations().length, before + 1);

        // Unmarked on GitHub (another window, the browser): the ✓ goes on the next read.
        setGitHub((s) => (s.files["pr.txt"] = "UNVIEWED"));
        await until(() => (badge() === undefined ? true : undefined), "the ✓ to follow GitHub");
        assert.equal(progress(api), "0 / 2 viewed");

        // Off hides badges; back on, they come back from GitHub.
        setGitHub((s) => (s.files["pr.txt"] = "VIEWED"));
        await until(() => badge(), "the ✓ from GitHub");
        await api.diffBase.select(folder, { kind: "off" });
        assert.equal(badge(), undefined);
        await api.diffBase.select(folder, { kind: "pr" });
        await until(() => badge(), "the ✓ after turning Diff back on");

        // The SCM view passes resource states.
        await vscode.commands.executeCommand("orcaBuild.viewed.unmark", { resourceUri: pr });
        assert.equal(badge(), undefined);
        assert.equal(gitHub().files["pr.txt"], "UNVIEWED");
      } finally {
        setGitHub((s) => (s.files["pr.txt"] = "UNVIEWED"));
        await api.diffBase.select(folder, { kind: "pr" });
      }
    });

    test("Viewed: writes through GitHub Pull Requests when it works, and with gh when it changes nothing", async () => {
      const api = await activate();
      await api.diffBase.ready;
      const folder = vscode.workspace.workspaceFolders?.[0];
      assert.ok(folder);
      const pr = vscode.Uri.file(join(folder.uri.fsPath, "pr.txt"));
      await until(() => (progress(api) === "0 / 2 viewed" ? true : undefined), "nothing viewed");
      const before = mutations().length;
      const received: vscode.Uri[] = [];
      // Stand-ins for GitHub Pull Requests: one that marks the file on "GitHub", one that does nothing.
      const marks = vscode.commands.registerCommand("pr.markFileAsViewed", (uri: vscode.Uri) => {
        received.push(uri);
        setGitHub((s) => (s.files["pr.txt"] = "VIEWED"));
      });
      const unmarks = vscode.commands.registerCommand("pr.unmarkFileAsViewed", () => undefined);
      try {
        await vscode.commands.executeCommand("orcaBuild.viewed.mark", pr);
        assert.equal(api.viewed.decoration(pr)?.badge, "✓");
        assert.equal(mutations().length, before, "gh wrote nothing");
        assert.equal(received[0]?.fsPath, pr.fsPath);
        assert.equal(received[0]?.fragment, "orca-build");

        await vscode.commands.executeCommand("orcaBuild.viewed.unmark", pr);
        assert.equal(api.viewed.decoration(pr)?.badge, undefined);
        assert.equal(gitHub().files["pr.txt"], "UNVIEWED");
        assert.equal(mutations().length, before + 1, "gh wrote the unmark");
      } finally {
        marks.dispose();
        unmarks.dispose();
        setGitHub((s) => (s.files["pr.txt"] = "UNVIEWED"));
      }
    });

    test("Viewed: a write GitHub refuses takes the ✓ back", async () => {
      const api = await activate();
      await api.diffBase.ready;
      const folder = vscode.workspace.workspaceFolders?.[0];
      assert.ok(folder);
      const pr = vscode.Uri.file(join(folder.uri.fsPath, "pr.txt"));
      await until(() => (progress(api) === "0 / 2 viewed" ? true : undefined), "nothing viewed");
      setGitHub((s) => (s.failMutations = true));
      try {
        await vscode.commands.executeCommand("orcaBuild.viewed.mark", pr);
        assert.equal(api.viewed.decoration(pr)?.badge, undefined);
        assert.equal(progress(api), "0 / 2 viewed");
        assert.equal(gitHub().files["pr.txt"], "UNVIEWED");
      } finally {
        setGitHub((s) => (s.failMutations = false));
      }
    });

    test("Viewed: a branch without a PR shows why, and no ✓", async () => {
      const api = await activate();
      await api.diffBase.ready;
      const folder = vscode.workspace.workspaceFolders?.[0];
      assert.ok(folder);
      const root = folder.uri.fsPath;
      const pr = vscode.Uri.file(join(root, "pr.txt"));
      const git = (...args: string[]) => execFileSync("git", args, { cwd: root, stdio: "ignore" });
      setGitHub((s) => (s.files["pr.txt"] = "VIEWED"));
      await until(() => api.viewed.decoration(pr), "the ✓ from GitHub");
      try {
        git("checkout", "-q", "-b", "no-pr");
        await until(() => (progress(api) === NO_PR ? true : undefined), "the no-PR note");
        assert.equal(api.viewed.decoration(pr), undefined);
      } finally {
        git("checkout", "-q", "feature");
        git("branch", "-q", "-D", "no-pr");
        setGitHub((s) => (s.files["pr.txt"] = "UNVIEWED"));
      }
      await until(() => (progress(api) === "0 / 2 viewed" ? true : undefined), "the PR again");
    });

    test("Search in Changes: finds changed lines only, deleted ones on request, and opens them", async () => {
      const api = await activate();
      await api.diffBase.ready;
      const folder = vscode.workspace.workspaceFolders?.[0];
      assert.ok(folder);
      const root = folder.uri.fsPath;
      const notes = vscode.Uri.file(join(root, "notes.txt"));
      const base = vscode.Uri.file(join(root, "base.txt"));
      const searchState = () => {
        const state = api.changes.lastState;
        return state?.type === "state" ? state.search : undefined;
      };
      /** `path:side:line` of each match, once the pane shows results for this query. */
      const find = async (query: string, options: Partial<SearchQuery> = {}) => {
        const q = { query, regex: false, matchCase: true, includeDeleted: false, ...options };
        await api.search.setQuery(q);
        const results = await until(() => {
          const s = searchState();
          return s && s.query === q && s.results.kind === "results" ? s.results : undefined;
        }, `results for ${query}`);
        return results.files.flatMap((f) => f.matches.map((m) => `${f.repoPath}:${m.side}:${m.line}`));
      };
      const pane = (want: (s: SearchState) => boolean, what: string) => until(() => (searchState() && want(searchState()!) ? searchState() : undefined), what);

      await vscode.workspace.fs.writeFile(notes, new TextEncoder().encode("first\nuntracked needle\n"));
      try {
        await until(() => (api.diffBase.snapshot.get(root)?.changes.includes("U notes.txt") ? true : undefined), "untracked file in the diff");
        // An added line in a commit, in an untracked file, and nothing from unchanged lines.
        assert.deepEqual(await find("added in the PR"), ["pr.txt:added:1"]);
        assert.deepEqual(await find("needle"), ["notes.txt:added:2"]);
        assert.deepEqual(await find("one"), []);
        // base.txt went from "two" to "TWO": the old line only with Include deleted lines.
        assert.deepEqual(await find("two"), []);
        assert.deepEqual(await find("two", { includeDeleted: true }), ["base.txt:deleted:2"]);
        assert.deepEqual(await find("t.o", { regex: true, matchCase: false, includeDeleted: true }), ["base.txt:deleted:2", "base.txt:added:2"]);

        // An added line opens the working file with the match selected.
        await api.search.open({ repoPath: "pr.txt", side: "added", line: 1, column: [9, 11] });
        const editor = vscode.window.activeTextEditor;
        assert.equal(editor?.document.uri.fsPath, join(root, "pr.txt"));
        assert.deepEqual([editor?.selection.start.line, editor?.selection.start.character, editor?.selection.end.character], [0, 9, 11]);

        // A deleted line opens the diff, with the line selected on the base side.
        await api.search.open({ repoPath: "base.txt", side: "deleted", line: 2, column: [0, 3] });
        const original = vscode.window.visibleTextEditors.find((e) => e.document.uri.scheme === "orcabuild-base");
        assert.equal(original?.document.uri.fsPath, base.fsPath);
        assert.deepEqual([original?.selection.start.line, original?.selection.end.character], [1, 3]);
        assert.ok(vscode.window.visibleTextEditors.some((e) => e.document.uri.toString() === base.toString()));

        // A file deleted entirely: its lines are deleted lines, opened in the base version.
        await vscode.commands.executeCommand("workbench.action.closeAllEditors");
        await vscode.workspace.fs.delete(base);
        await until(() => (api.diffBase.snapshot.get(root)?.changes.includes("D base.txt") ? true : undefined), "deleted file in the diff");
        assert.deepEqual(await find("one", { includeDeleted: true }), ["base.txt:deleted:1"]);
        await api.search.open({ repoPath: "base.txt", side: "deleted", line: 1, column: [0, 3] });
        const deleted = vscode.window.activeTextEditor;
        assert.equal(deleted?.document.uri.toString(), base.with({ scheme: "orcabuild-base" }).toString());
        assert.equal(deleted?.selection.start.line, 0);

        // The query stays and re-runs when the diff refreshes.
        await vscode.workspace.fs.writeFile(notes, new TextEncoder().encode("one more\n"));
        await pane((s) => s.results.kind === "results" && s.results.files.some((f) => f.repoPath === "notes.txt"), "the re-run that sees notes.txt");

        // Off: the section shows only a sentence; back on, the query and its results return.
        await api.diffBase.select(folder, { kind: "off" });
        await until(() => (api.changes.lastState?.type === "message" ? true : undefined), "only a sentence while Off");
        await api.diffBase.select(folder, { kind: "pr" });
        const back = await pane((s) => s.results.kind === "results", "results after turning Diff back on");
        assert.equal(back.query.query, "one");
      } finally {
        await vscode.commands.executeCommand("workbench.action.closeAllEditors");
        await vscode.workspace.fs.writeFile(base, new TextEncoder().encode("one\nTWO\n"));
        await vscode.workspace.fs.delete(notes).then(undefined, () => undefined);
        await api.search.setQuery({ query: "", regex: false, matchCase: false, includeDeleted: false });
        await api.diffBase.select(folder, { kind: "pr" });
      }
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
