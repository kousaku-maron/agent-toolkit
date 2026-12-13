import * as assert from "node:assert/strict";
import { appendFileSync, readdirSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import Mocha from "mocha";
import * as vscode from "vscode";
import type { OrcaBuildApi } from "../../src/extension";
import type { SearchQuery, SearchState, ViewedState } from "../../src/changes/protocol";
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
      assert.deepEqual(running?.kind === "session" ? running.pr : undefined, {
        number: 18,
        title: "機能 X を追加する",
        url: "https://github.com/me/alpha/pull/18",
        state: "merged",
      });
      assert.match(running?.tooltip ?? "", /Title given by Claude Code to the conversation[\s\S]*Task: 機能 X の実装/);
      const wrapped = state.rows.at(-1);
      assert.match(wrapped?.tooltip ?? "", /Created by: Claude Code conversation 0f1e2d3c[\s\S]*worktree: feature-x[\s\S]*Branch: feature\/x[\s\S]*Request: WORKTREE-TASK[\s\S]*no status marker/);
      assert.equal(state.message, undefined);
      assert.equal(state.loading, false);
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

    test("looks PRs up with gh only for the sessions on screen", async () => {
      const api = await activate();
      const sandbox = process.env.ORCA_BUILD_SANDBOX ?? "";
      const queries = () => readFileSync(join(sandbox, "gh-queries"), "utf8").trim().split("\n");
      const prTitle = (path: string) => {
        const row = api.view.lastState?.rows.find((r) => r.kind === "session" && r.path === path);
        return row?.kind === "session" ? row.pr?.title : undefined;
      };
      const focus = () => vscode.commands.executeCommand("orcaBuild.sessions.focus");
      const hide = async () => {
        await vscode.commands.executeCommand("workbench.view.explorer");
        await until(() => (api.view.visible ? undefined : true), "the sidebar to hide");
      };
      const list = join(sandbox, "worktree-ps.json");
      const before = readFileSync(list, "utf8");
      const feature = join(sandbox, "wrapped", "worktrees", "feature-x");
      const onBranch = async (branch: string) => {
        const json = JSON.parse(before);
        json.result.worktrees.push({ workspaceKind: "git", worktreeId: "wt-x", repoId: "repo-wrapped", hostId: "local", path: feature, branch });
        writeFileSync(list, JSON.stringify(json));
        await vscode.commands.executeCommand("orcaBuild.refresh");
      };
      const toggleWrapped = () => api.view.toggle(join(sandbox, "wrapped"));

      await focus();
      await until(() => (prTitle(feature) === "PR of feature/x" ? true : undefined), "the PR row");
      assert.deepEqual(queries(), ["feature/x"]);
      try {
        await toggleWrapped();
        await onBranch("collapsed");
        await api.prs.idle();
        assert.deepEqual(queries(), ["feature/x"]);
        await toggleWrapped();
        await until(() => (prTitle(feature) === "PR of collapsed" ? true : undefined), "the PR after expanding");
        assert.deepEqual(queries(), ["feature/x", "collapsed"]);

        await hide();
        await onBranch("hidden");
        await api.prs.idle();
        assert.deepEqual(queries(), ["feature/x", "collapsed"]);
        await focus();
        await until(() => (prTitle(feature) === "PR of hidden" ? true : undefined), "the PR after showing the sidebar");
        assert.deepEqual(queries(), ["feature/x", "collapsed", "hidden"]);
      } finally {
        writeFileSync(list, before);
        await focus();
        await vscode.commands.executeCommand("orcaBuild.refresh");
      }
    });

    test("a repo collapsed and expanded again within 0.2 seconds stays expanded", async () => {
      const api = await activate();
      const alpha = await until(
        () => api.view.lastState?.rows.find((r) => r.kind === "repo" && r.label === "alpha"),
        "alpha row",
      );
      // Past the saves of earlier tests.
      await new Promise((r) => setTimeout(r, 500));
      await api.view.toggle(alpha.path);
      await new Promise((r) => setTimeout(r, 150));
      await api.view.toggle(alpha.path);
      const seen = new Set<boolean>();
      for (let i = 0; i < 40; i++) {
        api.view.post();
        const row = api.view.lastState?.rows.find((r) => r.path === alpha.path);
        if (row?.kind === "repo") seen.add(row.expanded !== false);
        await new Promise((r) => setTimeout(r, 10));
      }
      assert.deepEqual([...seen], [true]);
    });

    test("generates a title once for rows the agent has not titled, and prefers an agent title that arrives later", async () => {
      const api = await activate();
      await vscode.commands.executeCommand("orcaBuild.sessions.focus");
      await until(() => api.view.lastState?.rows.length || undefined, "rows");
      const config = vscode.workspace.getConfiguration("orcaBuild");
      // The user collapses and expands a repo while titles are made. Those saves share globalState with the titles,
      // and VS Code hands a window its own older save back some 200 ms later (see src/globalrecords.ts).
      const alpha = api.view.lastState?.rows.find((r) => r.kind === "repo" && r.label === "alpha");
      assert.ok(alpha);
      const seen: (string | undefined)[] = [];
      const watch = setInterval(() => {
        const title = api.titles.title("s-unread");
        if (title !== seen.at(-1)) seen.push(title);
      }, 5);
      const toggles = (async () => {
        for (let i = 0; i < 20; i++) {
          await api.view.toggle(alpha.path);
          await new Promise((r) => setTimeout(r, 150));
        }
      })();
      await config.update("generateTitles", true, vscode.ConfigurationTarget.Global);
      try {
        await toggles;
        await api.titles.idle();
        assert.deepEqual(seen, ["生成した題名"], "a title that was made never goes away");
        const row = await until(
          () => api.view.lastState?.rows.find((r) => r.kind === "session" && r.label === "生成した題名"),
          "generated title",
        );
        assert.match(row.tooltip, /made by Orca Build with claude[\s\S]*Conversation: ログイン画面の不具合を直して[\s\S]*worktree: me\/fix-y/);
        assert.equal(api.titles.title("s-unread"), "生成した題名");

        // The wrapper worktree's title is made from the conversation that made it.
        const worktree = await until(
          () => api.view.lastState?.rows.find((r) => r.kind === "session" && r.label === "決済テストの準備"),
          "worktree title",
        );
        assert.match(worktree.tooltip, /made by Orca Build with claude from the first request and last reply of the conversation that created this worktree[\s\S]*Claude Code conversation 0f1e2d3c[\s\S]*worktree: feature-x/);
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
        clearInterval(watch);
        await toggles;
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
        assert.equal(api.view.lastState?.message?.kind, "error");
        assert.match(api.view.lastState?.message?.text ?? "", /orca command not found/);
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
        await api.diffBase.select(folder, { kind: "unpushed" });
        await viewed((v) => v.kind === "note" && v.text === "This branch has no upstream branch.", "Unpushed error in the pane");
      } finally {
        await api.diffBase.select(folder, { kind: "pr" });
      }
      await viewed((v) => v.kind === "progress", "progress back in the pane");
    });

    test("Viewed: a mark shows as a badge and in the progress, survives an identical save, and drops on an edit, with no PR", async () => {
      const api = await activate();
      await api.diffBase.ready;
      const folder = vscode.workspace.workspaceFolders?.[0];
      assert.ok(folder);
      const root = folder.uri.fsPath;
      const pr = vscode.Uri.file(join(root, "pr.txt"));
      const notes = vscode.Uri.file(join(root, "notes.txt"));
      const progress = () => {
        const state = api.changes.lastState;
        return state?.type === "state" && state.viewed.kind !== "hidden" ? state.viewed.text : undefined;
      };
      const badge = () => api.viewed.decoration(pr)?.badge;
      const write = (uri: vscode.Uri, text: string) => vscode.workspace.fs.writeFile(uri, new TextEncoder().encode(text));
      await until(() => (progress() === "0 / 2 viewed" ? true : undefined), "nothing viewed");

      try {
        await vscode.commands.executeCommand("orcaBuild.viewed.mark", pr);
        assert.equal(badge(), "✓");
        await until(() => (progress() === "1 / 2 viewed" ? true : undefined), "1 / 2 viewed");

        // The sandbox has no PR (gh finds none for a local origin): Viewed is local to this worktree.
        // A save that leaves the bytes as they were: still Viewed once the diff has refreshed.
        const editor = await vscode.window.showTextDocument(pr);
        const end = editor.document.lineAt(editor.document.lineCount - 1).range.end;
        await editor.edit((e) => e.insert(end, "x"));
        await editor.edit((e) => e.delete(new vscode.Range(end, end.translate(0, 1))));
        assert.ok(editor.document.isDirty);
        assert.ok(await editor.document.save());
        await write(notes, "draft\n");
        await until(() => (progress() === "1 / 3 viewed" ? true : undefined), "the refresh that sees notes.txt");
        await new Promise((r) => setTimeout(r, 500));
        assert.equal(badge(), "✓");

        // Different content written by another process: back to Unviewed.
        writeFileSync(pr.fsPath, "edited by the AI\n");
        await until(() => (progress() === "0 / 3 viewed" ? true : undefined), "the mark to drop");
        assert.equal(badge(), undefined);

        // Off hides badges and keeps the mark for when it comes back on.
        await vscode.commands.executeCommand("orcaBuild.viewed.mark", pr);
        assert.equal(badge(), "✓");
        await api.diffBase.select(folder, { kind: "off" });
        assert.equal(badge(), undefined);
        await api.diffBase.select(folder, { kind: "pr" });
        assert.equal(badge(), "✓");

        // The SCM view passes resource states.
        await vscode.commands.executeCommand("orcaBuild.viewed.unmark", { resourceUri: pr });
        assert.equal(badge(), undefined);
      } finally {
        await vscode.commands.executeCommand("workbench.action.closeAllEditors");
        await write(pr, "added in the PR\n");
        await vscode.workspace.fs.delete(notes).then(undefined, () => undefined);
        await api.diffBase.select(folder, { kind: "pr" });
      }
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

    test("Comments for AI: added from the gutter, follow their code on disk, turn outdated, copy and delete", async () => {
      const api = await activate();
      await api.diffBase.ready;
      const folder = vscode.workspace.workspaceFolders?.[0];
      assert.ok(folder);
      const file = vscode.Uri.file(join(folder.uri.fsPath, "ai.ts"));
      const write = (...lines: string[]) => vscode.workspace.fs.writeFile(file, new TextEncoder().encode(`${lines.join("\n")}\n`));
      const records = () => api.comments.list(folder.uri.toString());
      const explorerCount = () => api.changes.lastState?.comments;
      let emptyThreadsClosed = 0;
      /** What the gutter's + hands the create command: the empty thread over the chosen lines, and the text. */
      const reply = (range: vscode.Range, text: string) => ({ thread: { uri: file, range, dispose: () => emptyThreadsClosed++ }, text });
      const confirm = api.comments.confirm;
      const route = vscode.Uri.file(join(folder.uri.fsPath, "app", "[id]", "page.ts"));
      const writeRoute = (...lines: string[]) => vscode.workspace.fs.writeFile(route, new TextEncoder().encode(`${lines.join("\n")}\n`));
      await writeRoute("p", "q", "r");
      await write("a", "b", "c", "d");
      try {
        // Lines 2-3 selected down to the start of line 4, which is not part of the comment.
        await vscode.commands.executeCommand("orcaBuild.comments.create", reply(new vscode.Range(1, 0, 3, 0), "Explain b and c."));
        const [moved] = records();
        assert.ok(moved);
        assert.deepEqual([moved.path, moved.start, moved.end, moved.code, moved.outdated], ["ai.ts", 1, 2, ["b", "c"], false]);
        assert.equal(emptyThreadsClosed, 1);
        const thread = api.comments.thread(moved.id);
        assert.ok(thread);
        assert.deepEqual([thread.range.start.line, thread.range.end.line, thread.canReply], [1, 2, false]);
        assert.equal(explorerCount(), "1 comment for AI");

        // Edit and save through the comment's own buttons.
        const shown = thread.comments[0];
        assert.ok(shown);
        await vscode.commands.executeCommand("orcaBuild.comments.edit", shown);
        assert.equal(thread.comments[0]?.mode, vscode.CommentMode.Editing);
        shown.body = "Explain b and c, briefly.";
        await vscode.commands.executeCommand("orcaBuild.comments.save", shown);
        assert.equal(records()[0]?.body, "Explain b and c, briefly.");
        assert.equal(thread.comments[0]?.mode, vscode.CommentMode.Preview);

        // An agent adds two lines above on disk: the thread follows its code.
        await write("x", "y", "a", "b", "c", "d");
        await until(() => (records()[0]?.start === 3 ? true : undefined), "the comment to follow its code");
        assert.deepEqual([thread.range.start.line, thread.range.end.line], [3, 4]);

        // The + is pressed on what the editor shows: wait until the open document has the lines written to disk.
        await until(() => (vscode.workspace.textDocuments.find((d) => d.uri.toString() === file.toString())?.lineCount === 7 ? true : undefined), "the editor to show the new lines");
        await vscode.commands.executeCommand("orcaBuild.comments.create", reply(new vscode.Range(5, 0, 5, 0), "Keep d."));
        assert.equal(records().length, 2);

        // A commented line changes: outdated, collapsed, labeled, and it stays so when the line comes back.
        await write("x", "y", "a", "B", "c", "d");
        await until(() => (records()[0]?.outdated ? true : undefined), "the comment to turn outdated");
        // Made anew, so the editor places it where it was rather than where its range drifted.
        const outdated = api.comments.thread(moved.id)!;
        assert.notEqual(outdated, thread);
        assert.deepEqual([outdated.range.start.line, outdated.range.end.line], [3, 3]);
        assert.equal(outdated.label, "Outdated");
        assert.equal(outdated.collapsibleState, vscode.CommentThreadCollapsibleState.Collapsed);
        assert.equal(outdated.comments[0]?.label, "Outdated");
        assert.equal(explorerCount(), "2 comments for AI · 1 outdated");
        await write("x", "y", "a", "b", "c", "d");

        await vscode.commands.executeCommand("orcaBuild.comments.copyAll");
        const all = await vscode.env.clipboard.readText();
        assert.match(all, /^Repository: .+\nBranch: feature\nDiff base: origin\/main/);
        assert.match(all, /### ai\.ts:4-5 \(Outdated\)\n\nThis code changed after the comment was added; below is the code as it was then\.\n\n```ts\nb\nc\n```\n\nExplain b and c, briefly\./);
        assert.match(all, /### ai\.ts:6\n\n```ts\nd\n```\n\nKeep d\.\n$/);

        await vscode.commands.executeCommand("orcaBuild.comments.copyCurrent");
        const current = await vscode.env.clipboard.readText();
        assert.doesNotMatch(current, /Outdated|Explain b/);
        assert.match(current, /### ai\.ts:6\n/);

        // Delete Outdated asks with the count, then deletes only the outdated one.
        const asked: string[] = [];
        api.comments.confirm = async (message, detail) => (asked.push(`${message} ${detail}`), false);
        await vscode.commands.executeCommand("orcaBuild.comments.deleteOutdated");
        assert.equal(records().length, 2);
        assert.deepEqual(asked.splice(0), [`Delete 1 outdated comment for AI in ${folder.name}? This cannot be undone.`]);
        const outdatedId = records().find((r) => r.outdated)!.id;
        api.comments.confirm = async () => true;
        await vscode.commands.executeCommand("orcaBuild.comments.deleteOutdated");
        assert.deepEqual(records().map((r) => r.body), ["Keep d."]);
        assert.equal(api.comments.thread(outdatedId), undefined);
        assert.equal(explorerCount(), "1 comment for AI");
        await vscode.commands.executeCommand("orcaBuild.comments.create", reply(new vscode.Range(2, 0, 2, 0), "Explain a."));
        await write("x", "y", "A", "b", "c", "d");
        await until(() => (records().some((r) => r.outdated) ? true : undefined), "the new comment to turn outdated");

        // Delete All asks first, naming how many and how many are outdated.
        api.comments.confirm = async (message, detail) => (asked.push(`${message} ${detail}`), false);
        await vscode.commands.executeCommand("orcaBuild.comments.deleteAll");
        assert.equal(records().length, 2);
        assert.deepEqual(asked, [`Delete all comments for AI in ${folder.name}? 2 comments for AI · 1 outdated. This cannot be undone.`]);
        api.comments.confirm = async () => true;
        await vscode.commands.executeCommand("orcaBuild.comments.deleteAll");
        assert.deepEqual(records(), []);
        assert.equal(api.comments.thread(moved.id), undefined);
        assert.equal(explorerCount(), undefined);

        // A file in a folder that VS Code's watcher does not report (see files.watcherExclude in runTest.ts) is still followed.
        await vscode.commands.executeCommand("orcaBuild.comments.create", { thread: { uri: route, range: new vscode.Range(1, 0, 1, 0), dispose: () => undefined }, text: "Why q?" });
        assert.equal(records()[0]?.path, "app/[id]/page.ts");
        await writeRoute("new", "p", "q", "r");
        await until(() => (records()[0]?.start === 2 ? true : undefined), "the comment in app/[id]/page.ts to follow its code");
      } finally {
        await vscode.workspace.fs.delete(vscode.Uri.file(join(folder.uri.fsPath, "app")), { recursive: true }).then(undefined, () => undefined);
        api.comments.confirm = async () => true;
        await vscode.commands.executeCommand("orcaBuild.comments.deleteAll");
        api.comments.confirm = confirm;
        await vscode.workspace.fs.delete(file).then(undefined, () => undefined);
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
