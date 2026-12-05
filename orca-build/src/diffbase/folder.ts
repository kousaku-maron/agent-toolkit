// One workspace folder's diff base: the stored choice, and while it is not Off, the live diff
// (file watchers, the changed files, and a Quick Diff source with its SCM view file list).
import { relative, resolve, sep } from "node:path";
import * as vscode from "vscode";
import {
  changesSince,
  existsInCommit,
  repoAt,
  resolveBase,
  showFile,
  BaseUnavailableError,
  type ActiveChoice,
  type BaseChoice,
  type Change,
  type Git,
  type Repo,
  type ResolvedBase,
} from "./git";
import { diffTitle, type DiffState } from "./present";

export const BASE_SCHEME = "orcabuild-base";
const REFRESH_DELAY_MS = 400;

/** A file's Viewed on the PR; undefined when the file is not in the PR. */
export type FileViewed = "viewed" | "unviewed" | undefined;

/** The diff editor's title, as the SCM view's list opens it. */
export function changesTitle(uri: vscode.Uri, baseRef: string): string {
  return `${uri.path.slice(uri.path.lastIndexOf("/") + 1)} (${baseRef} ↔ Working Tree)`;
}

/** The base's copy of a file. It keeps its URI when the base moves; the content provider fires a change instead. */
export function originalUri(uri: vscode.Uri): vscode.Uri {
  return uri.with({ scheme: BASE_SCHEME });
}

type Live =
  | { readonly state: "loading" }
  | { readonly state: "error"; readonly message: string }
  | { readonly state: "ready"; readonly base: ResolvedBase; readonly changes: ReadonlyMap<string, Change> };

interface GitPaths {
  /** The repository's top folder, spelled through the workspace folder's path (symlinks kept). */
  readonly root: string;
  readonly gitDir: string;
  readonly commonDir: string;
}

export class FolderDiff implements vscode.Disposable {
  private active?: ActiveDiff;
  private prBase?: Promise<string | undefined>;
  /** gh asks GitHub over the network, so the PR's base is reused until HEAD moves or the owner fetches. */
  private readonly repo: Repo;

  private constructor(
    readonly folder: vscode.WorkspaceFolder,
    readonly paths: GitPaths,
    private chosen: BaseChoice,
    private readonly save: (choice: BaseChoice) => Thenable<void>,
    private readonly changed: (uris: vscode.Uri[]) => void,
    /** A file's (by repo path) Viewed on the PR, for the SCM view's list. */
    readonly viewed: (repoPath: string) => FileViewed,
  ) {
    const repo = repoAt(paths.root);
    this.repo = { git: repo.git, prBaseBranch: () => (this.prBase ??= repo.prBaseBranch()) };
  }

  static async open(
    folder: vscode.WorkspaceFolder,
    choice: BaseChoice,
    save: (choice: BaseChoice) => Thenable<void>,
    changed: (uris: vscode.Uri[]) => void,
    viewed: (repoPath: string) => FileViewed,
  ): Promise<FolderDiff | undefined> {
    if (folder.uri.scheme !== "file") return undefined;
    let out: string;
    try {
      out = await repoAt(folder.uri.fsPath).git([
        "rev-parse",
        "--path-format=absolute",
        "--is-inside-work-tree",
        "--show-cdup",
        "--git-dir",
        "--git-common-dir",
      ]);
    } catch {
      return undefined;
    }
    const [inside, cdup = "", gitDir = "", commonDir = ""] = out.split("\n");
    // A bare repository or a .git folder has no working tree to compare.
    if (inside !== "true") return undefined;
    const paths = { root: resolve(folder.uri.fsPath, cdup), gitDir, commonDir };
    return new FolderDiff(folder, paths, choice, save, changed, viewed);
  }

  /** The workspace folder's URI, the key for its stored choice and its Viewed. */
  get key(): string {
    return this.folder.uri.toString();
  }

  get git(): Git {
    return this.repo.git;
  }

  get choice(): BaseChoice {
    return this.chosen;
  }

  /** `undefined` while the choice is Off. */
  get state(): DiffState | undefined {
    const live = this.active?.live;
    if (!live) return undefined;
    return live.state === "ready" ? { state: "ready", base: live.base, changedFiles: live.changes.size } : live;
  }

  get changes(): ReadonlyMap<string, Change> {
    const live = this.active?.live;
    return live?.state === "ready" ? live.changes : new Map();
  }

  contains(uri: vscode.Uri): boolean {
    if (uri.scheme !== "file" && uri.scheme !== BASE_SCHEME) return false;
    const rel = relative(this.paths.root, uri.fsPath);
    return rel !== "" && rel !== ".." && !rel.startsWith(`..${sep}`);
  }

  repoPath(uri: vscode.Uri): string {
    return relative(this.paths.root, uri.fsPath).split(sep).join("/");
  }

  async setChoice(choice: BaseChoice): Promise<void> {
    this.chosen = choice;
    await Promise.all([this.save(choice), this.start()]);
  }

  /** The base a choice compares with now, for the picker to name a choice that is not live. */
  resolve(choice: ActiveChoice): Promise<ResolvedBase> {
    return resolveBase(this.repo, choice);
  }

  refresh(): Promise<void> {
    return this.active?.refresh() ?? Promise.resolve();
  }

  /** Redraws the SCM view's list, after Viewed changed. */
  restyle(): void {
    this.active?.syncScm();
  }

  forgetMergeTarget(): void {
    this.prBase = undefined;
  }

  /** The base's copy of a file for the gutter, or "" for a file the base does not have. */
  async originalText(file: vscode.Uri): Promise<string> {
    const live = this.active?.live;
    if (live?.state !== "ready") return "";
    const change = live.changes.get(file.toString());
    if (change?.kind === "added" || change?.kind === "untracked") return "";
    const path = change?.kind === "renamed" ? change.oldRepoPath : this.repoPath(file);
    return (await showFile(this.git, live.base.sha, path)) ?? "";
  }

  start(): Promise<void> {
    this.active?.dispose();
    const choice = this.chosen;
    this.active = choice.kind === "off" ? undefined : new ActiveDiff(this, this.repo, choice, this.changed);
    return this.refresh();
  }

  dispose(): void {
    this.active?.dispose();
    this.active = undefined;
  }
}

class ActiveDiff implements vscode.Disposable {
  live: Live = { state: "loading" };
  private generation = 0;
  private timer?: NodeJS.Timeout;
  private scm?: vscode.SourceControl;
  private group?: vscode.SourceControlResourceGroup;
  private readonly disposables: vscode.Disposable[] = [];

  constructor(
    private readonly folder: FolderDiff,
    private readonly repo: Repo,
    private readonly choice: ActiveChoice,
    private readonly changed: (uris: vscode.Uri[]) => void,
  ) {
    const { root, gitDir, commonDir } = folder.paths;
    const later = () => this.schedule();
    this.watch(root, "**/*", later);
    this.watch(gitDir, "index", later);
    this.watch(commonDir, "{packed-refs,refs/**}", later);
    this.watch(gitDir, "HEAD", () => {
      folder.forgetMergeTarget();
      this.schedule();
    });
  }

  private watch(base: string, pattern: string, onEvent: () => void): void {
    const w = vscode.workspace.createFileSystemWatcher(new vscode.RelativePattern(vscode.Uri.file(base), pattern));
    this.disposables.push(w, w.onDidChange(onEvent), w.onDidCreate(onEvent), w.onDidDelete(onEvent));
  }

  schedule(): void {
    clearTimeout(this.timer);
    this.timer = setTimeout(() => void this.refresh(), REFRESH_DELAY_MS);
  }

  async refresh(): Promise<void> {
    const generation = ++this.generation;
    let next: Live;
    try {
      const base = await resolveBase(this.repo, this.choice);
      const changes = new Map<string, Change>();
      for (const change of await changesSince(this.repo.git, base.sha)) {
        changes.set(vscode.Uri.file(`${this.folder.paths.root}/${change.repoPath}`).toString(), change);
      }
      next = { state: "ready", base, changes };
    } catch (error) {
      next = { state: "error", message: error instanceof BaseUnavailableError ? error.message : `git failed: ${error}` };
    }
    if (generation !== this.generation) return;
    const touched = this.touched();
    this.live = next;
    this.syncScm();
    this.changed([...new Set([...touched, ...this.touched()])].map((u) => vscode.Uri.parse(u)));
  }

  private touched(): string[] {
    return this.live.state === "ready" ? [...this.live.changes.keys()] : [];
  }

  /** The Quick Diff source lives only while a base is resolved, so an error leaves only the git extension's. */
  syncScm(): void {
    const live = this.live;
    if (live.state !== "ready") {
      this.scm?.dispose();
      this.scm = undefined;
      return;
    }
    if (!this.scm) {
      this.scm = vscode.scm.createSourceControl(
        "orcaBuild.diffBase",
        diffTitle(this.choice),
        vscode.Uri.file(this.folder.paths.root),
      );
      this.scm.inputBox.visible = false;
      // Left undefined, the SCM view would add this list to the activity bar badge next to git's count.
      this.scm.count = 0;
      this.scm.quickDiffProvider = { provideOriginalResource: (uri) => this.originalResource(uri) };
      this.group = this.scm.createResourceGroup("changes", "");
    }
    if (this.group) {
      // The base can move (a new PR base, a fetch), so the label follows it.
      this.group.label = `Changes since ${live.base.ref}`;
      this.group.resourceStates = [...live.changes].map(([key, change]) =>
        resourceState(vscode.Uri.parse(key), change, live.base.ref, this.folder.viewed(change.repoPath)),
      );
    }
  }

  /**
   * Files neither changed since the base nor in it (gitignored files, submodules, .git) get no base,
   * or the gutter would mark every line as added.
   */
  private async originalResource(uri: vscode.Uri): Promise<vscode.Uri | undefined> {
    const live = this.live;
    if (live.state !== "ready" || !this.folder.contains(uri)) return undefined;
    if (live.changes.has(uri.toString())) return originalUri(uri);
    return (await existsInCommit(this.repo.git, live.base.sha, this.folder.repoPath(uri))) ? originalUri(uri) : undefined;
  }

  dispose(): void {
    clearTimeout(this.timer);
    this.generation++;
    this.scm?.dispose();
    for (const d of this.disposables) d.dispose();
    const touched = this.touched();
    this.live = { state: "loading" };
    if (touched.length) this.changed(touched.map((u) => vscode.Uri.parse(u)));
  }
}

function resourceState(uri: vscode.Uri, change: Change, baseRef: string, viewed: FileViewed): vscode.SourceControlResourceState {
  const command: vscode.Command =
    change.kind === "deleted"
      ? { title: "Open Base Version", command: "vscode.open", arguments: [originalUri(uri)] }
      : { title: "Open Changes", command: "vscode.diff", arguments: [originalUri(uri), uri, changesTitle(uri, baseRef)] };
  return {
    resourceUri: uri,
    command,
    // `scmResourceState` in the Viewed menus' when clauses; files outside the PR get no Viewed button.
    contextValue: viewed,
    decorations: { strikeThrough: change.kind === "deleted", faded: viewed === "viewed", tooltip: viewed === "viewed" ? "Viewed" : undefined },
  };
}
