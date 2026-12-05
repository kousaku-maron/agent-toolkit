// "Search in Changes": searches the lines changed since the active folder's diff base, keeps the
// last query and results across the view being hidden, re-runs them when the diff refreshes, and
// opens a match in the editor.
import * as vscode from "vscode";
import type { OpenTarget, SearchQuery, SearchResults } from "../changes/protocol";
import type { DiffBaseController } from "../diffbase/controller";
import { changesTitle, originalUri, type FolderDiff } from "../diffbase/folder";
import type { Change } from "../diffbase/git";
import { changedLines, type ChangedLines } from "./diff";
import { search } from "./search";

/** A quick search keeps the old results up instead of flashing "Searching…". */
const SEARCHING_DELAY_MS = 200;

type Changes = ReadonlyMap<string, Change>;

export class SearchController implements vscode.Disposable {
  private current: SearchQuery = { query: "", regex: false, matchCase: false, includeDeleted: false };
  private shown: SearchResults = { kind: "idle" };
  /** The folder and the changes the shown results were searched in. */
  private searched?: { readonly diff: FolderDiff; readonly changes: Changes };
  private generation = 0;
  /** Changed lines per folder, read once per diff refresh (a refresh makes a new changes map). */
  private readonly cache = new WeakMap<FolderDiff, { readonly changes: Changes; readonly lines: Promise<ChangedLines> }>();
  private readonly didChange = new vscode.EventEmitter<void>();
  readonly onDidChange = this.didChange.event;
  private readonly disposables: vscode.Disposable[] = [];

  constructor(private readonly diffBase: DiffBaseController) {
    this.disposables.push(this.didChange, diffBase.onDidChange(() => this.sync()));
  }

  get query(): SearchQuery {
    return this.current;
  }

  get results(): SearchResults {
    return this.shown;
  }

  setQuery(query: SearchQuery): Promise<void> {
    this.current = query;
    return this.run();
  }

  /** A new diff, or another folder became active: the results follow it. */
  private sync(): void {
    const diff = this.diffBase.active;
    if (diff?.state?.state !== "ready") return;
    if (this.searched?.diff === diff && this.searched.changes === diff.changes) return;
    void this.run();
  }

  private show(results: SearchResults): void {
    this.shown = results;
    this.didChange.fire();
  }

  private async run(): Promise<void> {
    const generation = ++this.generation;
    const stale = () => generation !== this.generation;
    const diff = this.diffBase.active;
    const state = diff?.state;
    // The section says why it cannot search; the query waits for a base.
    if (!diff || state?.state !== "ready") return;
    const changes = diff.changes;
    this.searched = { diff, changes };
    if (!this.current.query) return this.show({ kind: "idle" });
    const timer = setTimeout(() => stale() || this.show({ kind: "searching" }), SEARCHING_DELAY_MS);
    try {
      const lines = await this.linesOf(diff, changes, state.base.sha);
      if (stale()) return;
      const results = await search(lines.files, this.current, stale);
      if (!results || stale()) return;
      this.show(results.kind === "results" ? { ...results, notes: lines.notes } : results);
    } catch (error) {
      if (!stale()) this.show({ kind: "error", message: `git failed: ${error instanceof Error ? error.message : error}` });
    } finally {
      clearTimeout(timer);
    }
  }

  private linesOf(diff: FolderDiff, changes: Changes, sha: string): Promise<ChangedLines> {
    const cached = this.cache.get(diff);
    if (cached?.changes === changes) return cached.lines;
    const untracked = [...changes.values()].filter((c) => c.kind === "untracked").map((c) => c.repoPath);
    const entry = { changes, lines: changedLines(diff.paths.root, sha, untracked) };
    this.cache.set(diff, entry);
    entry.lines.catch(() => {
      if (this.cache.get(diff) === entry) this.cache.delete(diff);
    });
    return entry.lines;
  }

  /**
   * An added line opens the working file; a deleted line opens the diff with the base side's line
   * selected, or the base version for a file deleted entirely.
   */
  async open(target: OpenTarget): Promise<void> {
    const diff = this.searched?.diff;
    const state = diff?.state;
    if (!diff || state?.state !== "ready") return;
    const uri = vscode.Uri.file(`${diff.paths.root}/${target.repoPath}`);
    const [start, end] = target.column;
    const range = new vscode.Range(target.line - 1, start, target.line - 1, end);
    if (target.side === "added") {
      await vscode.window.showTextDocument(uri, { selection: range });
      return;
    }
    const original = originalUri(uri);
    if (diff.changes.get(uri.toString())?.kind === "deleted") {
      await vscode.window.showTextDocument(original, { selection: range });
      return;
    }
    await vscode.commands.executeCommand("vscode.diff", original, uri, changesTitle(uri, state.base.ref));
    const editor = await visibleEditor(original);
    if (!editor) return;
    editor.selection = new vscode.Selection(range.start, range.end);
    editor.revealRange(range, vscode.TextEditorRevealType.InCenterIfOutsideViewport);
  }

  dispose(): void {
    this.generation++;
    for (const d of this.disposables) d.dispose();
  }
}

/** The diff editor's side showing `uri`, once VS Code has made it visible. */
function visibleEditor(uri: vscode.Uri, timeoutMs = 2000): Promise<vscode.TextEditor | undefined> {
  const find = () => vscode.window.visibleTextEditors.find((e) => e.document.uri.toString() === uri.toString());
  const now = find();
  if (now) return Promise.resolve(now);
  return new Promise((resolve) => {
    const done = (editor: vscode.TextEditor | undefined) => {
      clearTimeout(timer);
      listener.dispose();
      resolve(editor);
    };
    const timer = setTimeout(() => done(undefined), timeoutMs);
    const listener = vscode.window.onDidChangeVisibleTextEditors(() => {
      const editor = find();
      if (editor) done(editor);
    });
  });
}
