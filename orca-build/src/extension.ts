import { existsSync } from "node:fs";
import { join } from "node:path";
import { readFile } from "node:fs/promises";
import * as vscode from "vscode";
import { expandHome, OrcaCli } from "./orca";
import { parseEffort, runClaude } from "./claude";
import { CollapsedRepos } from "./collapsed";
import { ChangesView } from "./changes/view";
import { CommentsController } from "./comments/controller";
import { DiffBaseController } from "./diffbase/controller";
import { GlobalStore } from "./globalrecords";
import { applyPrs, PrLookup, prTargets } from "./pr";
import { readSavedTree, SavedTree } from "./savedtree";
import { SessionsStore, type TreeSource } from "./store";
import { applyTitles, TitleGenerator, titleRequests, withAgentTitles } from "./titles";
import { folderUriParts } from "./uri";
import { SessionsView } from "./view";
import { ConversationIndex } from "./transcripts";
import { SearchController } from "./search/controller";
import { ViewedController } from "./viewed/controller";
import { ViewedMarks } from "./viewed/store";
import { WrappedWorktrees } from "./wrapper";

type OpenMode = "sameWindow" | "newWindow" | "addToWorkspace";

function config() {
  const c = vscode.workspace.getConfiguration("orcaBuild");
  return {
    orcaPath: c.get<string>("orcaPath", "orca"),
    wrappedRepos: c.get<Record<string, string>>("wrappedRepos", {}),
    claudePath: c.get<string>("claudePath", "claude"),
    titleModel: c.get<string>("titleModel", "haiku"),
    titleEffort: c.get<string>("titleEffort", "low"),
    generateTitles: c.get<boolean>("generateTitles", true),
    refreshIntervalSeconds: c.get<number>("refreshIntervalSeconds", 5),
    openIn: c.get<OpenMode>("openIn", "sameWindow"),
  };
}

/** `~/x` → `/home/me/x` in the keys and values of orcaBuild.wrappedRepos. */
function expandKeys(map: Record<string, string>): Record<string, string> {
  return Object.fromEntries(
    Object.entries(map)
      .filter((e): e is [string, string] => typeof e[1] === "string")
      .map(([repo, target]) => [expandHome(repo), expandHome(target)]),
  );
}

/** Right-click menu commands get the row's `data-vscode-context`. */
function contextPath(arg: unknown): string | undefined {
  const path = typeof arg === "object" && arg !== null ? (arg as { path?: unknown }).path : undefined;
  return typeof path === "string" ? path : undefined;
}

async function openFolder(path: string | undefined, mode: OpenMode, onMissing: () => void): Promise<void> {
  if (!path) return;
  if (!existsSync(path)) {
    void vscode.window.showErrorMessage(`Folder not found (the worktree may have been removed): ${path}`);
    // The row may come from the saved list; the fresh list drops it.
    onMissing();
    return;
  }
  // file://<path>; in a tunnel window VS Code turns it into vscode-remote://<authority><path> (see uri.ts).
  const uri = vscode.Uri.from(folderUriParts(path));
  const folders = vscode.workspace.workspaceFolders ?? [];
  if (mode === "addToWorkspace") {
    if (folders.some((f) => f.uri.toString() === uri.toString())) return;
    vscode.workspace.updateWorkspaceFolders(folders.length, 0, { uri });
    return;
  }
  // Reopening the folder that is already open would only reload the window.
  if (mode === "sameWindow" && folders.length === 1 && folders[0]?.uri.toString() === uri.toString()) {
    void vscode.window.showInformationMessage(`Already open: ${path}`);
    return;
  }
  await vscode.commands.executeCommand("vscode.openFolder", uri, { forceNewWindow: mode === "newWindow" });
}

export interface OrcaBuildApi {
  readonly store: SessionsStore;
  readonly view: SessionsView;
  readonly titles: TitleGenerator;
  readonly prs: PrLookup;
  readonly diffBase: DiffBaseController;
  readonly viewed: ViewedController;
  readonly search: SearchController;
  readonly changes: ChangesView;
  readonly comments: CommentsController;
}

export function activate(context: vscode.ExtensionContext): OrcaBuildApi {
  // Titles come from the agents' own logs: Orca agents' conversations, and the conversation that made a wrapper worktree.
  const conversations = new ConversationIndex();
  const wrappers = new WrappedWorktrees(Date.now, (root) => conversations.creators(root));
  const source = (): TreeSource => {
    const cli = new OrcaCli(config().orcaPath);
    return {
      loadTree: async () =>
        withAgentTitles(await wrappers.augment(await cli.loadTree(), expandKeys(config().wrappedRepos)), (cwd, ref) =>
          conversations.orcaTitle(cwd, ref),
        ),
    };
  };
  const savedFile = join(context.globalStorageUri.fsPath, "last-tree.json");
  const savedTree = new SavedTree(savedFile);
  const store = new SessionsStore(source(), readSavedTree(savedFile), (nodes) => savedTree.save(nodes));
  const open = (path: string | undefined, mode: OpenMode) => openFolder(path, mode, () => void store.refresh());

  // Titles for conversations the agent has not titled, made by claude one at a time.
  const promptPath = vscode.Uri.joinPath(context.extensionUri, "prompts", "session-title.md").fsPath;
  const log = vscode.window.createOutputChannel("Orca Build", { log: true });
  context.subscriptions.push(log);
  const globalStore = new GlobalStore(context.globalState);
  const titles = new TitleGenerator(globalStore, async (request) => {
    const started = Date.now();
    try {
      // Read per call: a changed model or effort applies to titles not made yet, never to stored ones.
      const { claudePath, titleModel, titleEffort } = config();
      const options = { model: titleModel, effort: parseEffort(titleEffort) };
      const output = await runClaude(claudePath, await readFile(promptPath, "utf8"), request, options);
      log.info(`title for ${request.key} (${options.model}${options.effort ? `, effort ${options.effort}` : ""}) in ${((Date.now() - started) / 1000).toFixed(1)}s: ${output.trim()}`);
      return output;
    } catch (error) {
      log.warn(`title for ${request.key} failed after ${((Date.now() - started) / 1000).toFixed(1)}s: ${error}`);
      throw error;
    }
  });
  const requestTitles = () => {
    if (!config().generateTitles) return;
    titles.request(titleRequests(store.current.nodes));
  };

  const prs = new PrLookup();

  const view = new SessionsView(
    context.extensionUri,
    store,
    new CollapsedRepos(globalStore),
    (path) => void open(path, config().openIn),
    (nodes) => applyPrs(applyTitles(nodes, (key) => titles.title(key)), (path, branch) => prs.pr(path, branch)),
    (nodes, visible, collapsed) => prs.request(prTargets(nodes, visible, collapsed)),
  );
  store.onChange(requestTitles);
  titles.onChange(() => view.post());
  prs.onChange(() => view.post());

  let timer: NodeJS.Timeout | undefined;
  const schedule = () => {
    clearTimeout(timer);
    const seconds = config().refreshIntervalSeconds;
    if (!(seconds > 0)) return;
    timer = setTimeout(
      async () => {
        if (view.visible) await store.refresh();
        schedule();
      },
      Math.max(1, seconds) * 1000,
    );
  };

  context.subscriptions.push(
    vscode.window.registerWebviewViewProvider(SessionsView.id, view),
    { dispose: () => clearTimeout(timer) },
    vscode.workspace.onDidChangeConfiguration((e) => {
      if (e.affectsConfiguration("orcaBuild.orcaPath") || e.affectsConfiguration("orcaBuild.wrappedRepos")) {
        wrappers.clear();
        store.setSource(source());
        void store.refresh();
      }
      if (e.affectsConfiguration("orcaBuild.refreshIntervalSeconds")) schedule();
      if (e.affectsConfiguration("orcaBuild.generateTitles")) requestTitles();
    }),
    vscode.commands.registerCommand("orcaBuild.refresh", () => view.refreshWithProgress()),
    vscode.commands.registerCommand("orcaBuild.openSessionInSameWindow", (arg: unknown) =>
      open(contextPath(arg), "sameWindow"),
    ),
    vscode.commands.registerCommand("orcaBuild.openSessionInNewWindow", (arg: unknown) =>
      open(contextPath(arg), "newWindow"),
    ),
    vscode.commands.registerCommand("orcaBuild.addSessionToWorkspace", (arg: unknown) =>
      open(contextPath(arg), "addToWorkspace"),
    ),
  );

  const marks = new ViewedMarks(context.workspaceState);
  const diffBase = new DiffBaseController(context.workspaceState, marks);
  const viewed = new ViewedController(marks, diffBase);
  const search = new SearchController(diffBase);
  const comments = new CommentsController(context.workspaceState, diffBase);
  const changes = new ChangesView(context.extensionUri, diffBase, viewed, search, marks, comments);
  context.subscriptions.push(diffBase, viewed, search, comments, changes, vscode.window.registerWebviewViewProvider(ChangesView.id, changes));

  schedule();
  return { store, view, titles, prs, diffBase, viewed, search, changes, comments };
}

export function deactivate(): void {}
