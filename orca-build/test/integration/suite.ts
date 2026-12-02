import * as assert from "node:assert/strict";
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
        "me/fix-y (unread)",
        "Feature X (running)",
        "Old task (done)",
        "[beta]",
        "main (running)",
        "[gamma]",
        "[wrapped]",
        "feature-x (active)",
      ]);
      const wrapped = state.rows.at(-1);
      assert.match(wrapped?.tooltip ?? "", /ブランチ: feature\/x[\s\S]*推定/);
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
      assert.equal(api.view.lastState?.rows[1]?.label, "me/fix-y");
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
