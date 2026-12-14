# orca-build

> **English (`README.md`)** | [日本語 (`README.ja.md`)](./README.ja.md)

An extension that lists Orca repositories and AI sessions in the VS Code sidebar.

Open "Orca Build" in the Activity Bar to see the repositories registered in Orca, with the workers' work (worktrees and conversations) under each. Click a session to open that worktree's folder in VS Code.

The Repositories view, its notifications, and the settings descriptions are in Japanese (the text lives in `src/ui-text.ts` and `package.json`).

It is a workspace extension (`extensionKind: ["workspace"]`) meant to be installed on a VS Code server running on a gaming PC (WSL) and used from a MacBook over Remote Tunnels. It is not published to the Marketplace.

## Screen

A flat list (WebviewView) modeled on the Repositories list in the left sidebar of Grok Build (formerly Cursor's Cloud Agent).

```
ORCA BUILD: REPOSITORIES                    ⟳
 🗀  pstack-out-of-tree
 •   Poteto mode task                      1d
 •   trial-linux-verify-pr30               1d
 🗀  orca-build
 ◌   Vscode extension orca sidebar        46m   ← the worktree open in this window is highlighted
```

- Repository row: an outline folder icon (codicon `folder`) and the name, in the order of `orca repo list --json`.
- Session row: a marker and the title, with the time since the last activity at the right edge (`now` / `5m` / `3h` / `2d`). The repository's AI sessions from `orca worktree ps --json` follow right after the repository row, most recently active first. There is no expanding or indenting; the markers line up in the same column as the folder icons.
- Row markers:

| Marker | Meaning | Rule (row of `orca worktree ps --json`) |
|---|---|---|
| Spinning icon (codicon `loading`) | Running | `status === "working"`, or any `agents[].state` is `"working"` |
| Blue dot | Unread | Not running and `unread === true` |
| Gray dot | Done | Anything else (`status` is `inactive` / `done`, and agents are `done` or absent) |
| None | — | A worktree of a pstack wrapper. Orca cannot tell its state, so no marker is shown (see "pstack wrappers" below) |

- Not shown: bot homes (`botHome: true`; the `folder-workspace` under `~/.orca/bots`), archived ones (`isArchived`), ones on another host (`hostId` other than `local`), and main checkouts with no agent (`isMainWorktree` with empty `agents`).
- Hovering a row shows the branch, path, last request, and last reply in a tooltip.
- Until the first load finishes, a spinning icon and a loading message are shown, along with VS Code's progress bar at the top of the view. Reloading with ⟳ at the top right also shows the progress bar (automatic reloads do not).
- Right after opening, the last list that loaded successfully appears at once, then is reloaded in the background and replaced with the new list. The progress bar stays until it is replaced, and the loading message above appears only when there is no previous list yet. The previous list is kept in `last-tree.json` in the extension's `globalStorage` folder (`globalState` is not used, because every save notifies all windows and drags in other keys saved around the same time).
- If loading fails, a red message with an error icon is shown, along with a hint to reload with ⟳ at the top right.
- Colors, fonts, and sizes follow VS Code's theme variables (`--vscode-*`). It is readable in light themes too.

## Session titles

An Orca session row's title comes from the conversation of the worktree's most recent agent (the one with the largest `agents[].updatedAt`, or `stateStartedAt` if absent), in the following order. A pstack wrapper's worktree also takes its title, in the same order, from the conversation that created it (see "pstack wrappers" below).

1. **Agent title**: the title Claude Code or Codex gave the conversation automatically. It can change as the conversation goes on, so the latest one is read on every reload.
   - Claude Code: the last `{"type":"ai-title","aiTitle":…}` in the transcript `~/.claude/projects/<working folder with non-alphanumerics replaced by ->/<session ID>.jsonl` (under `CLAUDE_CONFIG_DIR` if set). It is matched to the Orca agent (`agents[].orcaSessionId`) by the line "Your Orca session ID is: orca_session_id:<id>" in the conversation's first request. If several transcripts have the same ID, the newest wins.
   - Codex: `threads.title` in `~/.codex/state_<n>.sqlite` (under `CODEX_HOME` if set). It is matched to the Orca agent by the same line in `first_user_message`. It is read with `node:sqlite` in VS Code's extension host (if that fails, it is treated as absent).
2. **Title made by Orca Build**: for a conversation without 1, the signed-in `claude` CLI is asked in the background to make a short title. The model defaults to Haiku and the effort to `low`; change them with the `orcaBuild.titleModel` and `orcaBuild.titleEffort` settings. Once made, the title is kept, and if 1 appears later, 1 is shown.
3. **Opening of the conversation**: while there is neither 1 nor 2 yet (being made, failed, or turned off in settings), the conversation name `conversationName`, or else the first request shortened to one line of up to 40 characters.
4. **Worktree name**: only when no conversation is found (such as a worktree with no agent), the worktree's `displayName`.

The task name a bot gave (`taskTitle` / `displayName`) is not used as the title; it is shown in the tooltip.

How 2 is made:

- The input is the first request (after `=== TASK ===` in Orca's preamble) and, if present, the last reply, each cut to 2000 characters. The prompt is [`prompts/session-title.md`](prompts/session-title.md).
- The title is saved in VS Code's `globalState` per session (`agents[].orcaSessionId`, or else `address`; for a wrapper's worktree, the creating conversation's `claude:<session ID>` / `codex:<thread ID>`) and never changed once made. It is not requested again on each reload. Changing the model or effort setting does not remake existing titles; the new setting applies only to sessions that have no title yet.
- From the first line of `claude`'s output, quotes around the whole line and a leading title label (`Title:` or its Japanese forms) are removed, and the result is cut to 40 characters. Brackets that are part of the title (such as a trailing "(after the WSL2 move)") are kept.
- Failures (not signed in, timeout, empty output, and so on) are recorded too, and the same session is not retried for an hour.
- Titles are made one at a time, in order. Each run is cut off after 60 seconds. When it ends (timeout included), the whole `claude` process group is ended.
- `claude` runs as follows so that it does not mix with Orca or other sessions:
  - It runs in a fresh empty temporary folder each time, which is deleted afterwards.
  - `ORCA_*` and `CLAUDE*` are removed from the environment (`CLAUDE_CONFIG_DIR`, which points to the sign-in location, is kept). Even if VS Code was started from an Orca terminal, it does not connect to that Orca or Claude Code session.
  - `-p --no-session-persistence`: the conversation is not saved, so it does not remain as a resumable session.
  - `--restricted --tools ""`: user and project settings (hooks and plugins) are not read, and no tools are allowed.
  - `--strict-mcp-config --disable-slash-commands`: no MCP servers or skills are loaded.
  - `--system-prompt`: the prompt above replaces the default prompt.
  - `--bare` would restrict more, but it accepts only API keys and does not work with a signed-in account, so it is not used.
- The tooltip shows where the title came from (agent title, title made by Orca Build, or opening of the conversation), plus the task name, conversation name, worktree name, and branch.
- No title is made for a conversation that has 1. Nothing is written back to Orca. Transcripts and databases are only read.
- Results appear in "Orca Build" in the Output panel (seconds taken, reasons for failure).

## pstack wrappers

When the root of an Orca repository has a `.pstack-wrapper` file (`target_repo=<name>`), `<repository>/<name>` is treated as the real checkout, and the worktrees from its `git worktree list --porcelain` are listed under the repository the same way as AI sessions. The real checkout itself, `prunable` ones, and paths already shown as Orca sessions are left out. Nothing is registered in Orca.

- The row of the wrapper repository's own main checkout (main / master) is not shown even if it has agents. Agents running there work in the wrapper's worktrees, and those worktrees have their own rows. Main-checkout rows of other repositories are handled as described above.
- The title comes from the conversation that created the worktree with `git worktree add`, in the same order as "Session titles" above (agent title → title made by Orca Build → opening of the first request). If the creating conversation is not found, the folder name is used. Titles are never made from branches or commits.
- The tooltip shows the creating conversation (the agent, the first 8 characters of its ID, and the date), the original folder name, the branch (`detached HEAD (<short SHA>)` when detached), the path, and the first request.
  - Transcripts read: for Claude Code, conversations started at the wrapper root (`~/.claude/projects/<root path with non-alphanumerics replaced by ->/*.jsonl`, under `CLAUDE_CONFIG_DIR` if set); for Codex, sessions started at the root (`~/.codex/sessions/` and `archived_sessions/`, under `CODEX_HOME` if set). They are only read, never written.
  - To find where a worktree was added, only `cd`, `git -C`, `$HOME`, and `~` in commands are followed (including inside subshells, `{ }`, and `if` / `for`). A location set by any other variable is treated as unknown.
  - If several conversations ran `git worktree add` on the same path, the one that created the current worktree wins (the newest add before the worktree's `.git` was written, or the earliest add if that is unknown). A worktree removed and recreated at the same path does not get the previous conversation's title.
  - Transcripts are only appended to, so the read position is remembered per file and only the new part is read. A Codex transcript is read only after its first line confirms the conversation started in the wrapper, and the file list is reused for 30 seconds.
- Clicking and right-clicking work the same as for Orca sessions.
- No marker is shown. The row has only the title (or folder name) and the age. It is not counted in the marker at the right edge of a collapsed repository row either.
- The age comes from the last modified time (the newer of the worktree's git index, HEAD, and reflog, and the mtime of its files and folders).
- To stay light, the file scan skips `.git`, `node_modules`, `dist`, `build`, and the like, and stops at 4000 entries and depth 8 per run. The results of `git worktree list` and the scan are reused for 30 seconds (reloads every 5 seconds show the reused results).

For a repository without `.pstack-wrapper`, write "repository path → real checkout folder" in the `orcaBuild.wrappedRepos` setting:

```jsonc
"orcaBuild.wrappedRepos": {
  "~/workspace/kousaku-maron/foo-wrapped": "foo"   // The value is an absolute path or a path relative to the repository
}
```

## Works in Restricted Mode (untrusted folders)

When you open a session, a folder you have not trusted yet opens in VS Code's Restricted Mode. This extension declares `capabilities.untrustedWorkspaces.supported: true`, so it is not disabled in Restricted Mode and Orca Build stays in the sidebar. It does not read the contents of the opened folder, and it runs only `orca`, `git`, and `claude` as set in machine settings (`orcaBuild.orcaPath`, `orcaBuild.wrappedRepos`, `orcaBuild.claudePath`; workspace settings cannot change them), so running in Restricted Mode executes nothing from the opened folder. The diff base reads the opened folder's git, so it does not run until you trust the folder.

## Diff base (status bar)

Click `Diff: PR` in the status bar at the bottom to choose which diff drives the Explorer's colors and badges and the color bars next to editor lines (the QuickPick title is `Compare changes against`). The comparison is always "base → current working tree (including uncommitted changes and untracked files)"; you choose only the base. This feature's UI is English only.

| Choice | Base |
|---|---|
| Off | Nothing from this feature (only VS Code's built-in git decorations) |
| PR changes (default) | The fork point of the compared branch and the current HEAD (`git merge-base HEAD <branch>`). The compared branch is chosen in this order: (1) if the branch has a PR, `origin/<target>` from `baseRefName` of `gh pr view` (`PR base`). (2) Without a PR, the branch it was created from, from the first entry of the branch's reflog, "branch: Created from <ref>" (`branched from`; `origin/main` or a local branch; in a worktree, the shared `.git` reflog is read). If it was created from a local branch, the local branch is used, not its upstream (so the fork point does not shift when the parent branch has unpushed commits). (3) When that is unavailable (no reflog, created from HEAD or a SHA, or the source branch was deleted), `origin/HEAD` (or else `main` or `master`; `default branch`). The menu shows `vs origin/main (PR base)` and the tooltip `Comparing with origin/main (PR base). Click to change.` and the like |
| Unpushed | The fork point of the upstream and HEAD (`vs origin/<branch>`). On a branch with no upstream it shows `No upstream branch` and cannot be chosen |

- The choice is remembered per worktree (workspace folder) in `workspaceState`. A "from this commit" choice made in an earlier version reverts to PR changes. In a multi-root workspace, the active editor's folder (or else the first folder) is shown. The "Orca Build" section in the Explorer (see "Orca Build and Viewed in the Explorer" below) shows the same folder.
- Explorer: files changed since the base are colored with the same theme colors as built-in git (`gitDecoration.modifiedResourceForeground` and so on) and badged `M`, `A`, `D`, `R`, `U` (untracked), or `!` (conflict). Folders inherit them.
- Line color bars: a Quick Diff against the base's content (`orcabuild-base:` returns `git show <base>:<path>`). `Diff: PR` also appears in the Source Control view; clicking an item in the `Changes since origin/main` list opens the diff `<file name> (origin/main ↔ Working Tree)`.
- Updates: it recomputes on file saves, creations, and deletions, and on changes to git's HEAD, index, and refs. It never fetches on its own; to bring the target up to date, use `Fetch` (`git fetch`) in the menu.
- It runs only in trusted folders (a repository's config can make git run commands; same as the git extension).
- It needs git 2.31 or later (it uses `git rev-parse --path-format`). With older git, this feature does not appear.

It is shown on top of the built-in git decorations (user settings are not changed). Results tested on VS Code 1.149:

- Explorer: a file matched by both gets badges side by side like `M, A` (git first, this one second). Git's color wins. A file with no uncommitted changes gets only this feature's color and badge. The only way to hide the built-in side is to turn off `git.decorations.enabled`.
- Line color bars: both sets of bars overlap. The PR changes diff contains almost all uncommitted changes, so it looks nearly the same as this feature alone. The built-in side can be hidden per Quick Diff by right-clicking the line numbers → "Diff Decorations" (VS Code remembers it).

## Orca Build and Viewed in the Explorer

An "Orca Build" section (WebviewView `orcaBuild.changes`) appears in the Explorer (alongside Outline and Timeline). It is separate from Orca Build (Repositories) in the Activity Bar. Its UI is English only.

```
ORCA BUILD
 VIEWED
 ━━━━━━━━━━━━──────────
 3 / 11 viewed
 SEARCH IN CHANGES
 [needle            Aa .* ⊟]
 2 results in 2 files
 pr.txt                    1
   62 the needle sits on line 62
 base.txt                  1
   −2 old needle                     ← a deleted line (only with Include Deleted Lines)
```

- The base is not chosen in this section. Choose it with `Diff: …` in the status bar at the bottom ("Diff base" above); the section shows the diff from that base.
- Viewed: of the files changed since the base (deleted files included), the number marked Viewed (`3 / 11 viewed`) and a bar. When the base is unavailable, the reason (for example `This branch has no upstream branch.`). Not shown while loading.
- Search in Changes: see "Search in Changes" below.
- When the diff base in the status bar is Off, only `Diff is off. Turn it on in the status bar to review changes.` is shown, and VIEWED and SEARCH IN CHANGES disappear along with their headings. Switching back from Off restores both, and the search text and results remain (the search reruns against the restored base).
- When there is no git repository in a trusted folder, only `Open a trusted git repository folder to compare changes.` is shown.

Viewed is a mark you put on files you have finished looking at, like "Viewed" on a GitHub PR. Marks are kept per local worktree and never read from or written to GitHub. It works on branches without a PR too.

- Marking and unmarking: available only on files changed since the base.
  - Right-click a file in the Explorer: "Mark as Viewed (Orca Build)" / "Mark as Unviewed (Orca Build)"
  - The `Changes since …` list in the Source Control view: the blue ring (not viewed) / filled ring (viewed) at the right of the row, and the right-click menu. Files deleted in the diff can be marked too
  - The same icon at the top right of the editor (title bar)
  - Command Palette "Mark as Viewed (Orca Build)" / "Mark as Unviewed (Orca Build)" (for the active editor's file)
  - There is no keyboard shortcut
- How marks look: a `✓` badge in the Explorer and the Source Control view (side by side with git and diff-base badges, like `✓, M`; folders do not inherit it). In the Source Control view the row is dimmed and the tooltip says `Viewed`.
- Marks clear when the content changes: the sha256 of the file's content at marking time is remembered, and the mark is cleared automatically when the current content differs (AI edits and hand edits alike). Saving the same content again does not clear it. Deleting the file clears it. For a file deleted in the diff, the mark remembers that the file is absent, and clears if the file comes back. Marks on deleted files that drop out of the diff are discarded. Marks are checked each time the diff is recomputed (saves, file changes, git changes), when the folder is opened (to catch edits made while VS Code was closed), and when switching back from Off.
- Storage: per workspace folder (`workspaceState`, keyed by path relative to the repository). Nothing is written to the repository. PR changes and Unpushed share the same marks (marks on files not in the Unpushed diff are kept). While Off, no badges or commands appear (marks are kept and reappear when switched back).
- File content is read from the saved file on disk (unsaved edits do not count).

With GitHub Pull Requests installed, that extension's "Mark as Viewed" button also appears at the top right of the editor (that one is the GitHub PR's Viewed, separate from Orca Build's mark). To keep only Orca Build's button, right-click that button in the title bar and choose "Hide".

Menus are shown or hidden with context keys (`setContext`) holding the paths of changed files, such as `resourcePath in orcaBuild.viewed.unviewed`. The Source Control view uses each row's `contextValue` (`viewed` / `unviewed`). Verified on VS Code 1.149 that they appear in the Explorer's right-click menu, the Source Control view's row buttons and right-click menu, the editor title bar, and the Command Palette.

## Search in Changes

The third part of the "Orca Build" section in the Explorer. It searches, across all files, only the lines changed since the base. It is for finding particular names or patterns among the changes an AI wrote.

- Scope: added lines and rewritten (after) lines in the diff from the base to the current working tree (same as the Explorer colors: committed, uncommitted, and untracked files). That is the `+` lines of `git diff -U0 -M <base>` and every line of untracked files. Unchanged lines never appear.
- Buttons at the right of the input (the same codicons as VS Code's search):
  - `Aa` (Match Case): case-sensitive. Case-insensitive by default.
  - `.*` (Use Regular Expression): read as a JavaScript regular expression. If it is invalid, the reason is shown in red.
  - `⊟` (Include Deleted Lines, codicon `diff-removed`): also search deleted lines (lines before a rewrite, and lines of deleted files). A `−` precedes the line number, which is the line number in the base's file.
- Results: grouped by file (file name, folder, count). Each line shows the line number and the line, with matches highlighted. For long lines, only the text around the match is shown.
- Click a line (or press Enter; ↑↓ moves between lines):
  - Added line: opens the current file at that line and selects the match.
  - Deleted line: opens the diff `<file name> (origin/main ↔ Working Tree)` and selects that line on the left (base) side, scrolling it into view. When the whole file was deleted, opens the base's file at that line.
- It searches 250ms after you stop typing (Enter searches at once). The search text, buttons, and results remain when the section is closed and reopened, and the same search reruns when the diff is recomputed (saves, file changes, git changes).
- When unavailable: while the base is loading, `Waiting for the diff base…`; when the base is unavailable, `No diff base to search against.`; the input is disabled.
- To avoid freezing on large diffs:
  - Results stop at 1000 lines (`Showing first 1000 results.`).
  - The diff is read up to about 32 MB; beyond that, the rest is not read and `Diff too large: searched the first N files.` is shown.
  - Untracked files over 1 MB are not read, and `Skipped N untracked files over 1 MB.` is shown. Files containing NUL (binary) are skipped, as git does.
  - Changed lines are read only once per diff recomputation, and each keystroke's search runs over the lines already read. It yields to the extension host every 5000 lines, and a new search stops the old one.
  - On a diff rewriting 50,000 lines (100,000 changed lines), reading the diff took about 75ms and searching 2 to 18ms (measured on WSL2).

## Comments for AI

For attaching notes to editor lines and copying them all as Markdown to paste to an AI agent. This is separate from GitHub review comments and is never sent anywhere. Its UI is English only.

- Adding: on any line of a file in a git repository in a trusted folder, use the + in the gutter (next to the line numbers) (CommentController `orcaBuild.comments`, named "Comments for AI (Orca Build)"). Select several lines before pressing + to comment on that range. "Add Comment" in the input adds it, and "Cancel" cancels. It works even when `Diff: …` in the status bar is Off.
- One comment per thread, with no replies. Edit with the pencil at the top right of the comment ("Save" / "Cancel"), and delete with the trash can.
- Storage: in VS Code's `workspaceState`, per workspace folder (worktree). Nothing is written to the repository or GitHub. It remembers the path (relative to the repository root), body, creation time, line, and the content of that line and the 3 lines before and after at writing time.
- Following lines (the same idea as GitHub): it reads the file on disk and moves the comment to the place with the same line content whose surrounding lines match best (on a tie, the one nearer the original position). Short lines like `}` appear many times, so the same content at the original position alone is not enough to stay. When no match is found (the line was rewritten), none of the surrounding lines match (the area around it was rewritten), or the file was deleted, the comment becomes Outdated. Outdated never reverts.
- When it rereads: at startup, on save, when a file with comments changes on disk (AI agents write to disk directly, so only files with comments are checked every 250 ms; VS Code's FileSystemWatcher can miss folders created in quick succession inside a new folder on Linux), and right before copying. While the editor has unsaved changes, that file's comments are not made Outdated.
- How Outdated looks: it stays collapsed near the last known line (the last line if the file got shorter). The thread and comment are labeled `Outdated`, and under the body `This code changed after the comment was added; below is the code as it was then.` is shown with the code as written. Comments on deleted files remain and are included in copies.
- A speech-bubble icon at the top right of the editor (title bar) (tooltip "Comments for AI (Orca Build)"). Clicking it opens a menu. It acts on the active editor's folder. The commands also appear in the Command Palette as "Orca Build: …".
  - "Copy All Comments for AI": copies everything, Outdated included.
  - "Copy All Comments for AI (Excluding Outdated)": copies everything except Outdated.
  - "Delete Outdated Comments": shows the number of Outdated comments, confirms, then deletes only the Outdated comments. If there are none, it says so. Cannot be undone.
  - "Delete All Comments": shows the total and Outdated counts, confirms, then deletes everything, Outdated included. Cannot be undone.
- After copying, `Copied 3 comments for AI (1 outdated).` is shown, or `No comments for AI to copy.` when there are none.
- The "Orca Build" section in the Explorer shows the count, like `3 comments for AI · 1 outdated` (hidden at 0; shown even when Diff is Off).

The copied Markdown (ordered by path, then line; line numbers are 1-based lines in the current working tree; for Outdated, the last known line):

````markdown
# Comments for AI

Repository: acme/app
Branch: feature/x
Diff base: origin/main (PR base)

Line numbers are 1-based and refer to the working tree.

### src/a.ts:12-14

```ts
(code as written)
```

(body)

### src/b.ts:3 (Outdated)

This code changed after the comment was added; below is the code as it was then.

```ts
(code as written)
```

(body)
````

- `Repository` is the `owner/repo` of `git remote get-url origin` (or else the folder name). `Branch` is the branch name (the short commit SHA when detached). `Diff base` appears only when Diff is not Off and the base is available.
- Code fences are longer than any run of backticks inside them. The language is the file extension.

How the + appears when GitHub Pull Requests is installed and that file can also take its comments (VS Code should ask which kind of comment to add) has not been checked on a real screen yet.

## Actions

- Click a session: opens that worktree. By default it reopens in the current window (setting `orcaBuild.openIn`).
  - Clicking a worktree that is still in the previous list but no longer exists shows an error that the folder is missing and reloads. The row disappears once the new list arrives.
- Click a repository (folder) row: hides / shows the sessions under it (including pstack wrapper worktrees). Clicking anywhere on the row works. An open folder (codicon `folder-opened`) when expanded, a closed folder (codicon `folder`) when collapsed. No arrow is shown.
  - Collapsed repositories are remembered and stay collapsed across reloads and window reopens (including the reload when opening a worktree). They are saved in VS Code's `globalState` (keyed by repository path), so they are the same across windows. Everything starts expanded.
  - Even when collapsed, if there is a running or unread session inside, a small marker (the stronger of spinning or blue dot) appears at the right edge of the folder row. pstack wrapper worktrees are not counted.
- Keyboard: ↑↓ moves between rows, Home / End to the first / last. On a repository row, ← collapses, → expands (or moves to the first session if already expanded), and Enter / Space toggles. On a session row, Enter / Space opens, and ← moves to the parent repository row.
- Right-click: "Open in This Window", "Open in New Window", "Add Folder to Workspace" (adds it to a multi-root workspace). Works on repository rows too, opening the main checkout.
- ⟳ at the top right: reloads now.

URI to open: the extension passes `file://<worktree path>` to `vscode.openFolder`. While connected over a tunnel, the extension runs in the remote extension host (started with `--transformURIs`), and VS Code rewrites outgoing `file://` URIs to `vscode-remote://<authority><path>` for the current connection (for example `vscode-remote://tunnel+gaming-pc/home/...`). Incoming `vscode-remote://` URIs are rewritten to `file://`, so the extension never sees the authority. As a result, the window receives a `vscode-remote://` URI that carries over the current connection, and locally it opens as `file://`.

## Settings

| Setting | Default | Description |
|---|---|---|
| `orcaBuild.orcaPath` | `orca` | Path to the `orca` command. If left at the default and it is not on PATH, `~/.config/orca/cli/bin/orca` is tried too. If not found, the view shows guidance. Machine setting (set it in the "Remote" tab when remote) |
| `orcaBuild.wrappedRepos` | `{}` | "Repository path → real checkout folder" for repositories that hold the real checkout inside them, like a pstack wrapper. Not needed with `.pstack-wrapper`. Machine setting |
| `orcaBuild.generateTitles` | `true` | Make a short title with `claude` for conversations without a Claude Code or Codex title. While off, the opening of the conversation is shown. Machine setting |
| `orcaBuild.claudePath` | `claude` | Path to the `claude` command that makes titles. If left at the default and it is not on PATH, `~/.local/bin/claude` is tried too. Machine setting |
| `orcaBuild.titleModel` | `haiku` | Model that makes titles, passed as is to `claude --model` (an alias such as `haiku` or `sonnet`, or a full name). Machine setting |
| `orcaBuild.titleEffort` | `low` | `claude --effort` used to make titles: `low` / `medium` / `high` / `xhigh` / `max`. `default` passes none and lets claude decide. Machine setting |
| `orcaBuild.refreshIntervalSeconds` | `5` | How often, in seconds, to reload while the view is visible. `0` turns off auto-refresh |
| `orcaBuild.openIn` | `sameWindow` | Which window a click opens in: `sameWindow` / `newWindow` |

## Install on the gaming PC's VS Code server

1. Build the `.vsix` (on WSL):

   ```sh
   cd vscode-extensions/orca-build
   npm ci
   npm run package   # → orca-build.vsix
   ```

   You can also get it from the artifact (`orca-build-vsix`) of the `orca-build` GitHub Actions workflow. Dependabot auto-merges do not run the workflow on main, so for builds that include those updates, take the artifact from the PR.

2. Install it, either way:
   - In the MacBook's VS Code connected to the tunnel, go to the Extensions view's "…" → "Install from VSIX..." → choose `orca-build.vsix` on WSL. It installs on the remote side (the `SSH/Tunnel: …` section).
   - In a WSL terminal (such as the integrated terminal of VS Code connected to the tunnel):

     ```sh
     code --install-extension ./orca-build.vsix
     ```

     In a remote integrated terminal, `code` points to the remote VS Code server, so it installs there.

3. Reload the window ("Developer: Reload Window"). Orca Build appears in the Activity Bar.

To update, repeat the same steps to overwrite. To remove, Uninstall from the Extensions view.

If it says `orca` was not found, put the output of `which orca` on WSL in `orcaBuild.orcaPath`.

## Development

```sh
cd vscode-extensions/orca-build  # from the agent-toolkit root
npm ci
npm run typecheck          # Type check (src, unit tests, integration tests)
npm run lint               # ESLint
npm test                   # Unit tests (JSON parsing, row building, reloading, HTML CSP, URIs, CLI calls)
npm run test:integration   # Downloads VS Code and runs in the extension host (prefix with xvfb-run -a where there is no display)
npm run package            # Builds orca-build.vsix
```

The integration tests use a fake `orca` that outputs the JSON in `test/fixtures`, and never touch the real Orca.

Layout:

- `src/model.ts` — parses `orca`'s JSON, decides markers, builds the tree (no `vscode` dependency)
- `src/rows.ts` — builds the flat rows shown in the sidebar (no `vscode` dependency)
- `src/store.ts` — reloads `orca` and notifies only on change (no `vscode` dependency)
- `src/html.ts` — the webview HTML (CSP and nonce)
- `src/uri.ts` — builds the URI of the folder to open (no `vscode` dependency)
- `src/orca.ts` — runs the `orca` command
- `src/wrapper.ts` — lists pstack wrapper worktrees (no `vscode` dependency)
- `src/transcripts.ts` — finds, in Claude Code and Codex transcripts, the conversation that created a worktree and its first request (no `vscode` dependency)
- `src/titles.ts` — saves generated titles and queues their generation one at a time (no `vscode` dependency)
- `src/claude.ts` — runs the `claude` CLI once (no `vscode` dependency)
- `prompts/session-title.md` — the prompt that makes titles
- `src/collapsed.ts` — remembers collapsed repositories (no `vscode` dependency)
- `src/globalrecords.ts` — saves titles and collapsed repositories in `globalState` one entry per item, so nothing is lost if VS Code later restores an old value (no `vscode` dependency)
- `src/view.ts` — WebviewViewProvider
- `src/webview/main.ts` — draws rows inside the webview and handles mouse and keyboard (goes into dist together with `media/sidebar.css`)
- `src/search/diff.ts` — reads changed lines from `git diff -U0` and untracked files (no `vscode` dependency)
- `src/search/search.ts` — searches changed lines (no `vscode` dependency)
- `src/search/controller.ts` — Search in Changes' search text and results, rerunning on diff recomputation, opening in the editor
- `src/extension.ts` — activation, periodic refresh, commands

The webview uses a CSP of `default-src 'none'`, loads only the nonce-tagged `dist/webview.js` as script, and loads only styles and fonts from inside the extension (the bundled `@vscode/codicons`). No external CDN is used.
