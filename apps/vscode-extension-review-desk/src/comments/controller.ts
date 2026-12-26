// Comments for AI: line comments in the editor (a CommentController of its own, apart from GitHub),
// kept on this machine, moved with their code as files change on disk, and copied as Markdown.
import { randomUUID } from "node:crypto";
import { unwatchFile, watchFile } from "node:fs";
import { readFile } from "node:fs/promises";
import { join } from "node:path";
import * as vscode from "vscode";
import type { DiffBaseController } from "../diffbase/controller";
import type { FolderDiff } from "../diffbase/folder";
import { baseName } from "../diffbase/present";
import { capture, resolve, splitLines } from "./anchor";
import { copiedMessage, countText, fence, formatComments, languageOf, OUTDATED_NOTE, repositoryName, type CopyContext } from "./format";
import { CommentStore, type CommentRecord } from "./store";

/**
 * `reviewDesk.comments.enabled` in the editor title's when clause: some folder is loaded. It does not follow the
 * active editor, which is undefined while the comment box has focus and would hide the menu.
 */
const ENABLED_KEY = "reviewDesk.comments.enabled";
/** How often a commented file is polled. */
const POLL_MS = 250;
/** How long a file must go without changing before its comments are checked: past the next poll, so ongoing writes are waited out. */
const SETTLE_MS = POLL_MS + 50;

/** One thread's only comment. VS Code hands it back to the comment commands, with the edited text in `body`. */
class AiComment implements vscode.Comment {
  body: string | vscode.MarkdownString;
  mode = vscode.CommentMode.Preview;
  readonly author = { name: "You" };
  readonly label: string | undefined;
  readonly timestamp: Date;

  constructor(
    readonly folder: string,
    readonly record: CommentRecord,
  ) {
    this.label = record.outdated ? "Outdated" : undefined;
    this.timestamp = new Date(record.created);
    this.body = record.outdated
      ? new vscode.MarkdownString(`${record.body}\n\n---\n\n**Outdated.** ${OUTDATED_NOTE}\n\n${fence(record.code, languageOf(record.path))}`)
      : record.body;
  }

  edit(): void {
    this.mode = vscode.CommentMode.Editing;
    this.body = this.record.body;
  }
}

const isComment = (arg: unknown): arg is AiComment => arg instanceof AiComment;
const isReply = (arg: unknown): arg is vscode.CommentReply =>
  typeof arg === "object" && arg !== null && typeof (arg as vscode.CommentReply).text === "string" && (arg as vscode.CommentReply).thread !== undefined;

/** A file that exists but could not be read: its comments stay as they are. */
const UNREADABLE = Symbol("unreadable");

export class CommentsController implements vscode.Disposable {
  private readonly controller = vscode.comments.createCommentController("reviewDesk.comments", "Comments for AI (Review Desk)");
  private readonly store: CommentStore;
  /** Folders whose comments are shown, by key. */
  private readonly loaded = new Map<string, FolderDiff>();
  private readonly threads = new Map<string, vscode.CommentThread>();
  /** Files waiting for their writes to settle, by `<folder key>\n<path>`. */
  private readonly settling = new Map<string, NodeJS.Timeout>();
  /** A watcher per commented file, by `<folder key>\n<path>`. */
  private readonly watchers = new Map<string, vscode.Disposable>();
  /** Each file's line count when last read, to keep outdated threads inside it. */
  private readonly lineCounts = new Map<string, number>();
  /** Each file's latest read, so an older read that finishes later is dropped. */
  private readonly reads = new Map<string, number>();
  private readonly didChange = new vscode.EventEmitter<void>();
  /** Comments were added, changed, moved or deleted. */
  readonly onDidChange = this.didChange.event;
  private readonly disposables: vscode.Disposable[] = [];

  /** Asks before Delete All Comments; the integration test answers it. */
  confirm = async (message: string, detail: string): Promise<boolean> =>
    (await vscode.window.showWarningMessage(message, { modal: true, detail }, "Delete")) === "Delete";

  constructor(
    memento: vscode.Memento,
    private readonly diffBase: DiffBaseController,
  ) {
    this.store = new CommentStore(memento);
    this.controller.options = { placeHolder: "Write a comment for AI. It stays on this machine and is never sent to GitHub." };
    this.controller.commentingRangeProvider = {
      provideCommentingRanges: async (doc) => {
        // Folders load after activation; VS Code asks once per editor.
        await this.diffBase.ready;
        if (doc.uri.scheme !== "file" || !this.diffBase.folderOf(doc.uri)) return [];
        return [new vscode.Range(0, 0, Math.max(0, doc.lineCount - 1), 0)];
      },
    };
    const command = (id: string, run: (arg: unknown) => unknown) => vscode.commands.registerCommand(id, run);
    this.disposables.push(
      this.controller,
      this.didChange,
      { dispose: () => this.watchers.forEach((w) => w.dispose()) },
      { dispose: () => this.settling.forEach((t) => clearTimeout(t)) },
      diffBase.onDidChange(() => this.syncFolders()),
      this.onDidChange(() => this.syncWatchers()),
      vscode.workspace.onDidSaveTextDocument((doc) => {
        const folder = this.diffBase.folderOf(doc.uri);
        if (folder && this.loaded.get(folder.key) === folder) void this.reconcile(folder, folder.repoPath(doc.uri));
      }),
      command("reviewDesk.comments.create", (arg) => isReply(arg) && this.create(arg)),
      command("reviewDesk.comments.cancelCreate", (arg) => isReply(arg) && arg.thread.dispose()),
      command("reviewDesk.comments.edit", (arg) => isComment(arg) && this.edit(arg)),
      command("reviewDesk.comments.save", (arg) => isComment(arg) && this.save(arg)),
      command("reviewDesk.comments.cancelEdit", (arg) => isComment(arg) && this.endEdit(arg)),
      command("reviewDesk.comments.delete", (arg) => isComment(arg) && this.delete(arg)),
      command("reviewDesk.comments.copyAll", () => this.copy(true)),
      command("reviewDesk.comments.copyCurrent", () => this.copy(false)),
      command("reviewDesk.comments.deleteOutdated", () => this.deleteAll("outdated")),
      command("reviewDesk.comments.deleteAll", () => this.deleteAll("all")),
    );
    this.syncFolders();
  }

  list(folder: string): readonly CommentRecord[] {
    return this.store.list(folder);
  }

  thread(id: string): vscode.CommentThread | undefined {
    return this.threads.get(id);
  }

  counts(folder: string): { total: number; outdated: number } {
    const records = this.store.list(folder);
    return { total: records.length, outdated: records.filter((r) => r.outdated).length };
  }

  private fileUri(folder: FolderDiff, path: string): vscode.Uri {
    return vscode.Uri.file(join(folder.paths.root, path));
  }

  /** Shows the comments of folders that just loaded and checks them against the disk; drops folders that left. */
  private syncFolders(): void {
    const diffs = new Map([...this.diffBase.diffs].map((d) => [d.key, d]));
    for (const [key, folder] of this.loaded) {
      if (diffs.get(key) === folder) continue;
      this.loaded.delete(key);
      for (const record of this.store.list(key)) this.hide(record.id);
    }
    for (const [key, folder] of diffs) {
      if (this.loaded.has(key)) continue;
      this.loaded.set(key, folder);
      for (const record of this.store.list(key)) this.show(folder, record);
      void this.reconcileFolder(folder);
    }
    this.syncContext();
    this.didChange.fire();
  }

  private syncContext(): void {
    void vscode.commands.executeCommand("setContext", ENABLED_KEY, this.loaded.size > 0);
  }

  /**
   * AI agents edit files on disk. Commented files are polled rather than watched through VS Code, which on Linux
   * can miss a folder made inside a new folder and then reports no change in it.
   */
  private syncWatchers(): void {
    const commented = new Set<string>();
    for (const [key, folder] of this.loaded) {
      for (const { path } of this.store.list(key)) {
        const id = `${key}\n${path}`;
        commented.add(id);
        if (this.watchers.has(id)) continue;
        const file = this.fileUri(folder, path).fsPath;
        const check = () => this.reconcileSettled(key, path);
        watchFile(file, { interval: POLL_MS }, check);
        this.watchers.set(id, { dispose: () => unwatchFile(file, check) });
        // A change made before the first poll is not reported.
        check();
      }
    }
    for (const [id, watcher] of this.watchers) {
      if (commented.has(id)) continue;
      watcher.dispose();
      this.watchers.delete(id);
    }
  }

  /**
   * A write truncates the file before filling it, and an outdated comment never comes back, so the file
   * is read once its writes have settled rather than on the first change.
   */
  private reconcileSettled(key: string, path: string): void {
    const id = `${key}\n${path}`;
    clearTimeout(this.settling.get(id));
    this.settling.set(
      id,
      setTimeout(() => {
        this.settling.delete(id);
        const folder = this.loaded.get(key);
        if (folder) void this.reconcile(folder, path);
      }, SETTLE_MS),
    );
  }

  private async reconcileFolder(folder: FolderDiff): Promise<void> {
    const paths = new Set(this.store.list(folder.key).map((r) => r.path));
    await Promise.all([...paths].map((path) => this.reconcile(folder, path)));
  }

  /** Moves a file's comments to where their code is on disk now, or marks them outdated. */
  private async reconcile(folder: FolderDiff, path: string): Promise<void> {
    const key = `${folder.key}\n${path}`;
    const read = (this.reads.get(key) ?? 0) + 1;
    this.reads.set(key, read);
    const file = this.fileUri(folder, path);
    const text = await readFile(file.fsPath, "utf8").catch((error: NodeJS.ErrnoException) => (error.code === "ENOENT" ? undefined : UNREADABLE));
    if (this.reads.get(key) !== read || text === UNREADABLE) return;
    // Unsaved edits are not on disk yet: nothing turns outdated until they are saved.
    if (vscode.workspace.textDocuments.some((d) => d.isDirty && d.uri.toString() === file.toString())) return;
    const lines = text === undefined ? undefined : splitLines(text);
    if (lines) this.lineCounts.set(key, lines.length);
    let changed = false;
    for (const record of this.store.list(folder.key)) {
      if (record.path !== path) continue;
      // Shown before the file was first read, an outdated thread may sit past the end; this read clamps it.
      if (record.outdated) {
        if (lines && record.start >= lines.length) this.redraw(folder.key, record.id);
        continue;
      }
      const now = resolve(record, lines);
      if (now.kind === "current" && now.start === record.start) continue;
      void this.store.update(folder.key, record.id, now.kind === "outdated" ? { outdated: true } : { start: now.start, end: now.end });
      this.redraw(folder.key, record.id);
      changed = true;
    }
    if (changed) this.didChange.fire();
  }

  /** Creates or updates a record's thread. */
  private show(folder: FolderDiff, record: CommentRecord, expand = false): void {
    let thread = this.threads.get(record.id);
    const lineCount = this.lineCounts.get(`${folder.key}\n${record.path}`);
    // An outdated comment sits at its last known line, inside the file as it is now.
    const line = (n: number) => (record.outdated && lineCount !== undefined ? Math.min(n, Math.max(0, lineCount - 1)) : n);
    const range = record.outdated ? new vscode.Range(line(record.start), 0, line(record.start), 0) : new vscode.Range(record.start, 0, record.end, 0);
    const becameOutdated = record.outdated && thread !== undefined && thread.label !== "Outdated";
    // The editor moves its copy of a thread's range as the file changes, and a range set to the value the
    // extension last sent is not sent again, so a thread that turns outdated in place is made anew.
    if (becameOutdated) {
      this.hide(record.id);
      thread = undefined;
    }
    const isNew = !thread;
    if (!thread) {
      thread = this.controller.createCommentThread(this.fileUri(folder, record.path), range, []);
      thread.canReply = false;
      this.threads.set(record.id, thread);
    }
    thread.range = range;
    thread.label = record.outdated ? "Outdated" : "Comment for AI";
    if (expand || isNew) {
      thread.collapsibleState = record.outdated && !expand ? vscode.CommentThreadCollapsibleState.Collapsed : vscode.CommentThreadCollapsibleState.Expanded;
    }
    // Moving a comment that is being edited keeps the edit box.
    const editing = thread.comments[0]?.mode === vscode.CommentMode.Editing;
    if (!editing) thread.comments = [new AiComment(folder.key, record)];
  }

  private redraw(folderKey: string, id: string): void {
    const folder = this.loaded.get(folderKey);
    const record = this.store.get(folderKey, id);
    if (folder && record) this.show(folder, record);
  }

  /** Leaves the edit box, showing the comment as stored. */
  private endEdit(comment: AiComment): void {
    const thread = this.threads.get(comment.record.id);
    if (thread) thread.comments = [];
    this.redraw(comment.folder, comment.record.id);
  }

  private hide(id: string): void {
    this.threads.get(id)?.dispose();
    this.threads.delete(id);
  }

  private async create({ thread, text }: vscode.CommentReply): Promise<void> {
    const folder = this.diffBase.folderOf(thread.uri);
    if (!folder || !text.trim()) return;
    const doc = await vscode.workspace.openTextDocument(thread.uri);
    const lines = Array.from({ length: doc.lineCount }, (_, i) => doc.lineAt(i).text);
    const { start, end } = thread.range;
    // A selection that ends at the start of a line does not include that line.
    const last = Math.min(end.line > start.line && end.character === 0 ? end.line - 1 : end.line, lines.length - 1);
    // The editor shows the document, so the range is in it; a range past its end has nothing to remember.
    if (start.line > last) return;
    const record: CommentRecord = {
      id: randomUUID(),
      path: folder.repoPath(thread.uri),
      body: text,
      created: new Date().toISOString(),
      ...capture(lines, start.line, last),
      outdated: false,
    };
    thread.dispose();
    await this.store.add(folder.key, record);
    this.show(folder, record, true);
    this.didChange.fire();
  }

  private edit(comment: AiComment): void {
    const thread = this.threads.get(comment.record.id);
    if (!thread) return;
    comment.edit();
    thread.comments = [comment];
  }

  private async save(comment: AiComment): Promise<void> {
    const body = typeof comment.body === "string" ? comment.body : comment.body.value;
    if (body.trim()) await this.store.update(comment.folder, comment.record.id, { body });
    this.endEdit(comment);
  }

  private async delete(comment: AiComment): Promise<void> {
    await this.store.remove(comment.folder, comment.record.id);
    this.hide(comment.record.id);
    this.didChange.fire();
  }

  private async copyContext(folder: FolderDiff): Promise<CopyContext> {
    const ask = (args: string[]) => folder.git(args).then((out) => out.trim(), () => "");
    const [origin, branch, sha] = await Promise.all([
      ask(["remote", "get-url", "origin"]),
      ask(["symbolic-ref", "--short", "-q", "HEAD"]),
      ask(["rev-parse", "--short", "HEAD"]),
    ]);
    const state = folder.state;
    return {
      repository: repositoryName(origin) ?? folder.folder.name,
      branch: branch || sha,
      base: folder.choice.kind !== "off" && state?.state === "ready" ? baseName(state.base) : undefined,
    };
  }

  /** The folder the commands speak for: the active editor's, else the first. */
  private target(): FolderDiff | undefined {
    const folder = this.diffBase.active;
    if (!folder) void vscode.window.showInformationMessage("Open a trusted git repository folder to use comments for AI.");
    return folder;
  }

  private async copy(includeOutdated: boolean): Promise<void> {
    const folder = this.target();
    if (!folder) return;
    await this.reconcileFolder(folder);
    const records = this.store.list(folder.key);
    const copied = formatComments(await this.copyContext(folder), records, includeOutdated);
    if (copied.count) await vscode.env.clipboard.writeText(copied.markdown);
    const excluded = includeOutdated ? 0 : records.filter((r) => r.outdated).length;
    void vscode.window.showInformationMessage(copiedMessage(copied, excluded));
  }

  /** Deletes all of the folder's comments, or only the outdated ones, after asking with the count. */
  private async deleteAll(which: "all" | "outdated"): Promise<void> {
    const folder = this.target();
    if (!folder) return;
    const { total, outdated } = this.counts(folder.key);
    const count = which === "all" ? total : outdated;
    if (!count) {
      void vscode.window.showInformationMessage(which === "all" ? "No comments for AI to delete." : "No outdated comments for AI to delete.");
      return;
    }
    const name = folder.folder.name;
    const sure =
      which === "all"
        ? await this.confirm(`Delete all comments for AI in ${name}?`, `${countText(total, outdated)}. This cannot be undone.`)
        : await this.confirm(`Delete ${count} outdated ${count === 1 ? "comment" : "comments"} for AI in ${name}?`, "This cannot be undone.");
    if (!sure) return;
    for (const record of this.store.list(folder.key)) if (which === "all" || record.outdated) this.hide(record.id);
    await this.store.removeAll(folder.key, which);
    this.didChange.fire();
  }


  dispose(): void {
    for (const thread of this.threads.values()) thread.dispose();
    this.threads.clear();
    for (const d of this.disposables) d.dispose();
  }
}
