# review-desk

> **English (`README.md`)** | [日本語 (`README.ja.md`)](./README.ja.md)

An extension that lists your open pull requests in the VS Code sidebar and opens the worktree of each one.

Open "Review Desk" in the Activity Bar to see the open PRs you authored whose branch is checked out in a worktree on this machine, grouped by GitHub repository. Click a PR to open its worktree's folder in VS Code.

The Pull Requests view, its notifications, and the settings descriptions are in Japanese (the text lives in `src/ui-text.ts` and `package.json`).

It is a workspace extension (`extensionKind: ["workspace"]`) meant to be installed on a VS Code server running on a gaming PC (WSL) and used from a MacBook over Remote Tunnels. It is not published to the Marketplace.

## Screen

A flat list (WebviewView) modeled on the Repositories list in the left sidebar of Grok Build (formerly Cursor's Cloud Agent).

```
REVIEW DESK: PULL REQUESTS                   ⟳
 🗀  dark-factory
 ⎇   Show PRs in the sidebar                ← the worktree open in this window is selected
 ⎇   Fix the tunnel restart                 (a draft: gray icon)
 🗀  sample-app
 ⎇   Prepare the payment tests
```

- Repository row: an outline folder icon (codicon `folder`) and the GitHub repository's name. The tooltip shows `owner/name` (with the host for GitHub Enterprise). A repository appears only while it has a PR to show. Repositories come in the order of their first worktree in Orca's order (`orca repo list --json`, then each repository's worktrees).
- PR row: an icon that changes shape and color with the state (codicon `git-pull-request` in green when open, `git-pull-request-draft` in gray when a draft; GitHub's colors, only the icon is colored) and the PR's title. Newest PR first. The row shows no PR number and no GitHub icon. The tooltip shows the title, the number and state, the branch, and the worktree's path.
- Which PRs: open PRs, drafts included, authored by the user `gh` is signed in as, whose head branch is checked out in a worktree on this machine. Not shown: PRs you were asked to review, merged and closed PRs, and PRs whose branch no worktree has. AI sessions without a PR are not shown either (see them in Orca).
- Which worktrees: the local git worktrees in `orca worktree ps --json`, main checkouts included (bot homes, archived ones, and ones on another host are left out), and the worktrees of pstack wrappers (see "pstack wrappers" below).
- Matching: a worktree's GitHub repository is the one `gh repo view` picks in its folder. A PR belongs to the worktree when the PR's repository (or, for a PR from a fork, its head repository) is that repository and the PR's head branch is the worktree's branch. Git checks a branch out in only one worktree of a clone, so this is unique. A PR reached from two places (a wrapper worktree whose team repository is also registered in Orca, or two clones) shows once, at the first in Orca's order.
- Until the first load finishes, a spinning icon and a loading message are shown, along with VS Code's progress bar at the top of the view. Reloading with ⟳ at the top right also shows the progress bar (automatic reloads do not).
- Right after opening, the last list that loaded completely appears at once, then is replaced when Orca and GitHub have answered. The previous list is kept in `last-list.json` in the extension's `globalStorage` folder (`globalState` is not used, because every save notifies all windows).
- If loading fails, a red message with an error icon is shown, along with a hint to reload with ⟳ at the top right. When `gh` is missing or a GitHub query fails, the reason is shown under the list, and the last PRs found stay.
- With nothing to show, the view says there is no open PR of yours with a worktree on this machine.
- Colors, fonts, and sizes follow VS Code's theme variables (`--vscode-*`). It is readable in light themes too.

## How PRs are found

- One `gh api graphql` query per GitHub host asks for the signed-in user's open PRs (`viewer.pullRequests(states: OPEN)`, the newest 100).
- A worktree's repository comes from `gh repo view`, asked once per remote setup (the output of `git config --get-regexp '^(remote|url)\.'`). Folders that are not GitHub repositories are skipped silently.
- A host is asked again every 5 minutes, and at once when a worktree shows a repository and branch it was not asked with (a new worktree, or a branch switch). ⟳ asks again at once. Nothing is asked while the view is hidden. Orca is reread every 5 seconds (`reviewDesk.refreshIntervalSeconds`).
- Results are kept in memory only. Nothing is written to GitHub or Orca.

## pstack wrappers

When the root of an Orca repository has a `.pstack-wrapper` file (`target_repo=<name>`), `<repository>/<name>` is treated as the real checkout, and the worktrees from its `git worktree list --porcelain` (the checkout itself included, `prunable` ones left out) count as worktrees of that repository. Nothing is registered in Orca. If the team repository's clone is registered in Orca as well, each PR still shows once.

For a repository without `.pstack-wrapper`, write "repository path → real checkout folder" in the `reviewDesk.wrappedRepos` setting:

```jsonc
"reviewDesk.wrappedRepos": {
  "~/workspace/kousaku-maron/foo-wrapped": "foo"   // The value is an absolute path or a path relative to the repository
}
```

## Works in Restricted Mode (untrusted folders)

When you open a worktree, a folder you have not trusted yet opens in VS Code's Restricted Mode. This extension declares `capabilities.untrustedWorkspaces.supported: true`, so it is not disabled in Restricted Mode and Review Desk stays in the sidebar. It does not read the contents of the opened folder, and it runs only `orca` as set in machine settings (`reviewDesk.orcaPath`; workspace settings cannot change it), `git`, and `gh`, so running in Restricted Mode executes nothing from the opened folder. The diff base reads the opened folder's git, so it does not run until you trust the folder.

## Diff base (status bar)

Click `Diff: PR` in the status bar at the bottom to choose which diff drives the Explorer's colors and badges and the color bars next to editor lines (the QuickPick title is `Compare changes against`). The comparison is always "base → current working tree (including uncommitted changes and untracked files)"; you choose only the base. This feature's UI is English only.

| Choice | Base |
|---|---|
| Off | Nothing from this feature (only VS Code's built-in git decorations) |
| PR changes (default) | The fork point of the compared branch and the current HEAD (`git merge-base HEAD <branch>`). The compared branch is chosen in this order: (1) if the branch has a PR, `origin/<target>` from `baseRefName` of `gh pr view` (`PR base`). (2) Without a PR, the branch it was created from, from the first entry of the branch's reflog, "branch: Created from <ref>" (`branched from`; `origin/main` or a local branch; in a worktree, the shared `.git` reflog is read). If it was created from a local branch, the local branch is used, not its upstream (so the fork point does not shift when the parent branch has unpushed commits). (3) When that is unavailable (no reflog, created from HEAD or a SHA, or the source branch was deleted), `origin/HEAD` (or else `main` or `master`; `default branch`). The menu shows `vs origin/main (PR base)` and the tooltip `Comparing with origin/main (PR base). Click to change.` and the like |
| Unpushed | The fork point of the upstream and HEAD (`vs origin/<branch>`). On a branch with no upstream it shows `No upstream branch` and cannot be chosen |

- The choice is remembered per worktree (workspace folder) in `workspaceState`. A "from this commit" choice made in an earlier version reverts to PR changes. In a multi-root workspace, the active editor's folder (or else the first folder) is shown. The "Review Desk" section in the Explorer (see "Review Desk and Viewed in the Explorer" below) shows the same folder.
- Explorer: files changed since the base are colored with the same theme colors as built-in git (`gitDecoration.modifiedResourceForeground` and so on) and badged `M`, `A`, `D`, `R`, `U` (untracked), or `!` (conflict). Folders inherit them.
- Line color bars: a Quick Diff against the base's content (`reviewdesk-base:` returns `git show <base>:<path>`). `Diff: PR` also appears in the Source Control view; clicking an item in the `Changes since origin/main` list opens the diff `<file name> (origin/main ↔ Working Tree)`.
- Updates: it recomputes on file saves, creations, and deletions, and on changes to git's HEAD, index, and refs. It never fetches on its own; to bring the target up to date, use `Fetch` (`git fetch`) in the menu.
- It runs only in trusted folders (a repository's config can make git run commands; same as the git extension).
- It needs git 2.31 or later (it uses `git rev-parse --path-format`). With older git, this feature does not appear.

It is shown on top of the built-in git decorations (user settings are not changed). Results tested on VS Code 1.149:

- Explorer: a file matched by both gets badges side by side like `M, A` (git first, this one second). Git's color wins. A file with no uncommitted changes gets only this feature's color and badge. The only way to hide the built-in side is to turn off `git.decorations.enabled`.
- Line color bars: both sets of bars overlap. The PR changes diff contains almost all uncommitted changes, so it looks nearly the same as this feature alone. The built-in side can be hidden per Quick Diff by right-clicking the line numbers → "Diff Decorations" (VS Code remembers it).

## Review Desk and Viewed in the Explorer

An "Review Desk" section (WebviewView `reviewDesk.changes`) appears in the Explorer (alongside Outline and Timeline). It is separate from Review Desk (Repositories) in the Activity Bar. Its UI is English only.

```
REVIEW DESK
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
  - Right-click a file in the Explorer: "Mark as Viewed (Review Desk)" / "Mark as Unviewed (Review Desk)"
  - The `Changes since …` list in the Source Control view: the blue ring (not viewed) / filled ring (viewed) at the right of the row, and the right-click menu. Files deleted in the diff can be marked too
  - The same icon at the top right of the editor (title bar)
  - Command Palette "Mark as Viewed (Review Desk)" / "Mark as Unviewed (Review Desk)" (for the active editor's file)
  - There is no keyboard shortcut
- How marks look: a `✓` badge in the Explorer and the Source Control view (side by side with git and diff-base badges, like `✓, M`; folders do not inherit it). In the Source Control view the row is dimmed and the tooltip says `Viewed`.
- Marks clear when the content changes: the sha256 of the file's content at marking time is remembered, and the mark is cleared automatically when the current content differs (AI edits and hand edits alike). Saving the same content again does not clear it. Deleting the file clears it. For a file deleted in the diff, the mark remembers that the file is absent, and clears if the file comes back. Marks on deleted files that drop out of the diff are discarded. Marks are checked each time the diff is recomputed (saves, file changes, git changes), when the folder is opened (to catch edits made while VS Code was closed), and when switching back from Off.
- Storage: per workspace folder (`workspaceState`, keyed by path relative to the repository). Nothing is written to the repository. PR changes and Unpushed share the same marks (marks on files not in the Unpushed diff are kept). While Off, no badges or commands appear (marks are kept and reappear when switched back).
- File content is read from the saved file on disk (unsaved edits do not count).

With GitHub Pull Requests installed, that extension's "Mark as Viewed" button also appears at the top right of the editor (that one is the GitHub PR's Viewed, separate from Review Desk's mark). To keep only Review Desk's button, right-click that button in the title bar and choose "Hide".

Menus are shown or hidden with context keys (`setContext`) holding the paths of changed files, such as `resourcePath in reviewDesk.viewed.unviewed`. The Source Control view uses each row's `contextValue` (`viewed` / `unviewed`). Verified on VS Code 1.149 that they appear in the Explorer's right-click menu, the Source Control view's row buttons and right-click menu, the editor title bar, and the Command Palette.

## Search in Changes

The third part of the "Review Desk" section in the Explorer. It searches, across all files, only the lines changed since the base. It is for finding particular names or patterns among the changes an AI wrote.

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

- Adding: on any line of a file in a git repository in a trusted folder, use the + in the gutter (next to the line numbers) (CommentController `reviewDesk.comments`, named "Comments for AI (Review Desk)"). Select several lines before pressing + to comment on that range. "Add Comment" in the input adds it, and "Cancel" cancels. It works even when `Diff: …` in the status bar is Off.
- One comment per thread, with no replies. Edit with the pencil at the top right of the comment ("Save" / "Cancel"), and delete with the trash can.
- Storage: in VS Code's `workspaceState`, per workspace folder (worktree). Nothing is written to the repository or GitHub. It remembers the path (relative to the repository root), body, creation time, line, and the content of that line and the 3 lines before and after at writing time.
- Following lines (the same idea as GitHub): it reads the file on disk and moves the comment to the place with the same line content whose surrounding lines match best (on a tie, the one nearer the original position). Short lines like `}` appear many times, so the same content at the original position alone is not enough to stay. When no match is found (the line was rewritten), none of the surrounding lines match (the area around it was rewritten), or the file was deleted, the comment becomes Outdated. Outdated never reverts.
- When it rereads: at startup, on save, when a file with comments changes on disk (AI agents write to disk directly, so only files with comments are checked every 250 ms; VS Code's FileSystemWatcher can miss folders created in quick succession inside a new folder on Linux), and right before copying. While the editor has unsaved changes, that file's comments are not made Outdated.
- How Outdated looks: it stays collapsed near the last known line (the last line if the file got shorter). The thread and comment are labeled `Outdated`, and under the body `This code changed after the comment was added; below is the code as it was then.` is shown with the code as written. Comments on deleted files remain and are included in copies.
- A speech-bubble icon at the top right of the editor (title bar) (tooltip "Comments for AI (Review Desk)"). Clicking it opens a menu. It acts on the active editor's folder. The commands also appear in the Command Palette as "Review Desk: …".
  - "Copy All Comments for AI": copies everything, Outdated included.
  - "Copy All Comments for AI (Excluding Outdated)": copies everything except Outdated.
  - "Delete Outdated Comments": shows the number of Outdated comments, confirms, then deletes only the Outdated comments. If there are none, it says so. Cannot be undone.
  - "Delete All Comments": shows the total and Outdated counts, confirms, then deletes everything, Outdated included. Cannot be undone.
- After copying, `Copied 3 comments for AI (1 outdated).` is shown, or `No comments for AI to copy.` when there are none.
- The "Review Desk" section in the Explorer shows the count, like `3 comments for AI · 1 outdated` (hidden at 0; shown even when Diff is Off).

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

- Click a PR: opens its worktree. By default it reopens in the current window (setting `reviewDesk.openIn`).
  - Clicking a worktree that is still in the previous list but no longer exists shows an error that the folder is missing and reloads. The row disappears once the new list arrives.
- Click a repository (folder) row: hides / shows the PRs under it. Clicking anywhere on the row works. An open folder (codicon `folder-opened`) when expanded, a closed folder (codicon `folder`) when collapsed. No arrow is shown.
  - Collapsed repositories are remembered and stay collapsed across reloads and window reopens (including the reload when opening a worktree). They are saved in VS Code's `globalState` (keyed by `host/owner/name`), so they are the same across windows. Everything starts expanded.
- Keyboard: ↑↓ moves between rows, Home / End to the first / last. On a repository row, ← collapses, → expands (or moves to the first PR if already expanded), and Enter / Space toggles. On a PR row, Enter / Space opens, and ← moves to the parent repository row.
- Right-click a PR: "Open in This Window", "Open in New Window", "Add Folder to Workspace" (adds it to a multi-root workspace), and "Open Pull Request in Browser".
- ⟳ at the top right: rereads Orca and asks GitHub again now.

URI to open: the extension passes `file://<worktree path>` to `vscode.openFolder`. While connected over a tunnel, the extension runs in the remote extension host (started with `--transformURIs`), and VS Code rewrites outgoing `file://` URIs to `vscode-remote://<authority><path>` for the current connection (for example `vscode-remote://tunnel+gaming-pc/home/...`). Incoming `vscode-remote://` URIs are rewritten to `file://`, so the extension never sees the authority. As a result, the window receives a `vscode-remote://` URI that carries over the current connection, and locally it opens as `file://`.

## Settings

| Setting | Default | Description |
|---|---|---|
| `reviewDesk.orcaPath` | `orca` | Path to the `orca` command. If left at the default and it is not on PATH, `~/.config/orca/cli/bin/orca` is tried too. If not found, the view shows guidance. Machine setting (set it in the "Remote" tab when remote) |
| `reviewDesk.wrappedRepos` | `{}` | "Repository path → real checkout folder" for repositories that hold the real checkout inside them, like a pstack wrapper. Not needed with `.pstack-wrapper`. Machine setting |
| `reviewDesk.refreshIntervalSeconds` | `5` | How often, in seconds, to reread Orca while the view is visible. `0` turns off auto-refresh. GitHub is asked every 5 minutes, and at once for a new worktree or branch |
| `reviewDesk.openIn` | `sameWindow` | Which window a click on a PR opens its worktree in: `sameWindow` / `newWindow` |

## Install on the gaming PC's VS Code server

1. Build the `.vsix` (on WSL):

   ```sh
   cd apps/vscode-extension-review-desk
   npm ci
   npm run package   # → review-desk.vsix
   ```

   You can also get it from the artifact (`review-desk-vsix`) of the `review-desk` GitHub Actions workflow. Dependabot auto-merges do not run the workflow on main, so for builds that include those updates, take the artifact from the PR.

2. Install it, either way:
   - In the MacBook's VS Code connected to the tunnel, go to the Extensions view's "…" → "Install from VSIX..." → choose `review-desk.vsix` on WSL. It installs on the remote side (the `SSH/Tunnel: …` section).
   - In a WSL terminal (such as the integrated terminal of VS Code connected to the tunnel):

     ```sh
     code --install-extension ./review-desk.vsix
     ```

     In a remote integrated terminal, `code` points to the remote VS Code server, so it installs there.

3. Reload the window ("Developer: Reload Window"). Review Desk appears in the Activity Bar.

To update, repeat the same steps to overwrite. To remove, Uninstall from the Extensions view.

If it says `orca` was not found, put the output of `which orca` on WSL in `reviewDesk.orcaPath`.

## Development

```sh
cd apps/vscode-extension-review-desk  # from the dark-factory root
npm ci
npm run typecheck          # Type check (src, unit tests, integration tests)
npm run lint               # ESLint
npm test                   # Unit tests (JSON parsing, PR lookups and matching, row building, reloading, HTML CSP, URIs, CLI calls)
npm run test:integration   # Downloads VS Code and runs in the extension host (prefix with xvfb-run -a where there is no display)
npm run package            # Builds review-desk.vsix
```

The integration tests use a fake `orca` that outputs the JSON in `test/fixtures` and a fake `gh`, and never touch the real Orca or GitHub.

Layout:

- `src/model.ts` — parses `orca`'s JSON into repositories and worktrees (no `vscode` dependency)
- `src/pr.ts` — asks `gh` for the user's open PRs and each worktree's GitHub repository (no `vscode` dependency)
- `src/list.ts` — joins the worktrees and the PRs into the list (no `vscode` dependency)
- `src/rows.ts` — builds the flat rows shown in the sidebar (no `vscode` dependency)
- `src/store.ts` — reloads `orca` and notifies only on change (no `vscode` dependency)
- `src/savedlist.ts` — keeps the last complete list in a file (no `vscode` dependency)
- `src/html.ts` — the webview HTML (CSP and nonce)
- `src/uri.ts` — builds the URI of the folder to open (no `vscode` dependency)
- `src/orca.ts` — runs the `orca` command
- `src/wrapper.ts` — lists pstack wrapper worktrees (no `vscode` dependency)
- `src/collapsed.ts` — remembers collapsed repositories (no `vscode` dependency)
- `src/globalrecords.ts` — saves collapsed repositories in `globalState` one entry per item, so nothing is lost if VS Code later restores an old value (no `vscode` dependency)
- `src/view.ts` — WebviewViewProvider
- `src/webview/main.ts` — draws rows inside the webview and handles mouse and keyboard (goes into dist together with `media/sidebar.css`)
- `src/search/diff.ts` — reads changed lines from `git diff -U0` and untracked files (no `vscode` dependency)
- `src/search/search.ts` — searches changed lines (no `vscode` dependency)
- `src/search/controller.ts` — Search in Changes' search text and results, rerunning on diff recomputation, opening in the editor
- `src/extension.ts` — activation, periodic refresh, commands

The webview uses a CSP of `default-src 'none'`, loads only the nonce-tagged `dist/webview.js` as script, and loads only styles and fonts from inside the extension (the bundled `@vscode/codicons`). No external CDN is used.
