# pstack-out-of-tree

> **English (`README.md`)** | [日本語 (`README.ja.md`)](./README.ja.md)

`pstack-out-of-tree` is an out-of-tree wrapper and overlay framework for running [michael-denyer/pstack-claude](https://github.com/michael-denyer/pstack-claude) against team-managed repositories with **zero team-repo pollution**.

Instead of forking `pstack` (550+ files), `pstack-out-of-tree` stays tiny and layers cleanly on top of `pstack-claude` using per-wrapper **Project Playbooks** (`<wrapped_target_repo>/.agents/playbooks/`) and a private **Wrapper Repository (`<wrapped_target_repo>`)** around each product repo. It works across **Claude Code**, **Codex**, **Antigravity (`agy`)**, and other `AGENTS.md`-compatible harnesses ([what each one supports](#harnesses-other-than-claude-code)), and intentionally leaves `pstack-claude`'s own model and `session hook` configuration untouched.

---

## Architecture (3 Layers)

| Layer | Repository / Location | Purpose |
| :--- | :--- | :--- |
| **1. Engine** | [`michael-denyer/pstack-claude`](https://github.com/michael-denyer/pstack-claude) (installed directly as a plugin) | `poteto-mode`, 22 playbooks, 24 principles, `deslop`, `thermos`, `watch-pr`, `SessionStart` routing hook, `/setup-pstack` |
| **2. Overlay & Framework** | **`pstack-out-of-tree`** (in this repo) | Cross-repo playbook extensions (`playbooks/`), wrapper scaffolding (`wrapper-template/`), and generic out-of-tree gates (`scripts/`) |
| **3. Product Wrapper** | `<wrapped_target_repo>/` (one private repo per product) | Repo-specific `AGENTS.md` (+ 1-line `CLAUDE.md` bridge), `.agents/playbooks/` symlinks, `.claude/skills/verify/`, 4-scope `./guardrails/` rules & exceptions, `./worktrees/`, and gitignored `./<repo>/` |

---

## Quick Start

### 1. Install `pstack-claude` in your harness

In Claude Code:
```text
/plugin marketplace add michael-denyer/pstack-claude
/plugin install pstack@pstack-claude
```

*(For Codex, Antigravity, Pi, Copilot, etc., follow the install commands in [`michael-denyer/pstack-claude`](https://github.com/michael-denyer/pstack-claude). [Harnesses Other Than Claude Code](#harnesses-other-than-claude-code) shows what a wrapper gets in each.)*

### 2. Install this overlay (macOS / Linux / Windows (WSL2))

From the root of your `dark-factory` checkout, run:

```bash
./apps/pstack-out-of-tree/scripts/install.sh
```

This does only two things (it never modifies `~/.claude/pstack-models.md` or other runtime configs):
- Links `~/.config/pstack-out-of-tree` → the `apps/pstack-out-of-tree/` folder of this checkout
- Runs `pstack-claude`'s `check-playbooks.mjs` (when installed in Claude Code, Codex or OpenCode, or through `npx open-pstack`) to verify every `playbooks/wrapper-*.md` anchor matches upstream.

### 3. Wrap a team repository

From the same folder, run:

```bash
./apps/pstack-out-of-tree/scripts/init-wrapper.sh ~/Workspace/wrap-my-app my-app --clone git@github.com:<org>/my-app.git
cd ~/Workspace/wrap-my-app
claude   # or codex / your preferred AGENTS.md-compatible harness
```

Each wrapper gets its own gitignored `.agents/playbooks/wrapper-*.md` symlinks, so non-wrapper repositories never see wrapper playbooks. When cloning an existing wrapper repo on another machine, re-link its playbooks once:

```bash
~/.config/pstack-out-of-tree/scripts/install.sh --wrapper .
```

Always launch your coding agent from `<wrapped_target_repo>/` (never from inside `./<repo>/` or `./worktrees/<task>`).

---

## Harnesses Other Than Claude Code

A wrapper works through four parts, and each harness supports a different set of them:

- **pstack's skills.** Only `pstack-claude`'s `poteto-mode` reads the wrapper playbooks in `.agents/playbooks/`. The pstack in Grok Build's own marketplace (Lauren Tan's original) does not read them, so install `pstack-claude` there too.
- **The wrapper's `AGENTS.md`.** Every harness below reads it from the wrapper root.
- **Harness hooks** that `install.sh --wrapper` registers: the PreToolUse gate (it runs the guardrail runner before `git push` and `gh pr create`, checks pull request text, and asks before `gh pr merge`, MCP merge tools, and force pushes; it does not run the runner for the alias `gh pr new`, or stop a merge through `gh api` or GraphQL) and Claude Code's `WorktreeCreate` hook.
- **The git hook** (`core.hooksPath`) that stops `git worktree add` of the wrapper. Git runs it, so it works under every harness.

| Harness | Install `pstack-claude` | PreToolUse gate | Playbook check in `install.sh` |
| :--- | :--- | :--- | :--- |
| Claude Code | `/plugin install pstack@pstack-claude` | Yes, plus `WorktreeCreate` | Yes |
| Codex | `codex plugin marketplace add michael-denyer/pstack-claude`, then `codex plugin add pstack@pstack-claude` | Yes, after you trust `.codex/hooks.json` in `/hooks`. Codex hooks cannot ask, so the gate denies merges and force pushes | Yes |
| Antigravity (`agy`) | `npx open-pstack --only agy` | Yes, for shell commands, MCP tools, and `invoke_subagent` (`Workspace: "share"` or `"branch"` from the wrapper root): `.agents/hooks.json` matches `run_command`, `call_mcp_tool` (how Antigravity calls MCP tools by default), eager MCP tools whose names hold `pull_request`, `issue` or `pending_review`, and `invoke_subagent` | Yes |
| Grok Build (formerly Cursor) | Terminal UI: `npx open-pstack --only grok`. Desktop app: `npx open-pstack --only skills` (links into `~/.agents/skills`) | Yes, after you trust the project's hooks (`/hooks-trust`): the terminal UI runs the gate from `.claude/settings.json` for shell commands and MCP tools, with that entry's 600-second timeout instead of Grok's 5-second default. The desktop app reads the same entry; its shell tool is covered, its MCP tools are not checked | Yes |
| OpenCode 2 | `opencode plugin add 'github:michael-denyer/pstack-claude#main'` | Yes, through the plugin `.opencode/plugins/pstack-out-of-tree.js`, for shell commands and MCP tools, also inside Code Mode. An OpenCode plugin cannot ask, so the gate denies merges and force pushes | Yes |

Where the gate does not run, nothing runs the guardrail runner for you and nothing asks before merges or force pushes. Run `./scripts/guardrail-runner.sh --target <repo-or-worktree>` before every commit, as `AGENTS.md` asks. Its "Ask a human first" rule is then text only. Automatic `poteto-mode` routing also differs per harness, so see [Recommended `session hook` Setup](#recommended-session-hook-setup-optional) and invoke `poteto-mode` by name where it does not route.

`install.sh` finds the checker in Claude Code's plugins, Codex's plugin cache (`$CODEX_HOME/plugins/cache/`), OpenCode's package cache (`~/.cache/opencode/npm/`) and open-pstack's copy, in that order.

To update pstack outside Claude Code, run `codex plugin marketplace upgrade pstack-claude` (Codex, whose docs name no other update command), `opencode plugin update 'github:michael-denyer/pstack-claude#main'` (OpenCode), or `npm update -g open-pstack` and rerun `open-pstack` (the rest), then check the playbooks again.

---

## Recommended `session hook` Setup (Optional)

`pstack-out-of-tree` does not override `pstack-claude`'s default `session hook` or model configuration—configure those with `pstack-claude`'s own `/setup-pstack` (or `$setup-pstack` on Codex).

If you only want automatic `poteto-mode` routing in specific repositories while keeping ordinary repos as plain sessions:

1. **Global sheet → `session hook: off`**
   - Run `/pstack:setup-pstack` (user sheet) and turn the session hook **off** (`~/.claude/pstack-models.md`, `~/.codex/pstack-models.md`, or `~/.gemini/config/pstack-models.md`). Ordinary repos stay untouched unless you explicitly invoke `poteto-mode`.
2. **Per-repository sheet → `session hook: on` (Claude Code / Pi)**
   - In runtimes that support repository-level override sheets (Claude Code, Pi), run `/pstack:setup-pstack` → **project sheet** with `session hook: on` inside each `<wrapped_target_repo>` (and any repo you always develop with `pstack`).
   - This repository (`dark-factory`) already commits this project sheet (`.claude/pstack-models.md`, `session hook: on`), so Claude Code sessions in it always run with poteto-mode. It is the only sheet this repository ships (AGENTS.md rule 3). Codex and Antigravity still read only their global sheet, so invoke poteto-mode explicitly when developing this repository there.
   - Because `CLAUDE.md` already contains `@AGENTS.md`, `setup-pstack` safely appends `@.claude/pstack-models.md` without shadowing `AGENTS.md`.
3. **Global-only runtimes (Codex / Antigravity)**
   - These runtimes read only their global `pstack-models.md`. Keep `session hook: off` globally and invoke `$poteto-mode` / `/poteto-mode` explicitly when working in a wrapper (or leave it `on` globally—wrapper playbooks still stay isolated inside each wrapper's `.agents/playbooks/`).

---

## Upgrading `pstack-out-of-tree`

```bash
git -C ~/.config/pstack-out-of-tree pull
~/.config/pstack-out-of-tree/scripts/install.sh --wrapper <wrapped_target_repo>   # once per existing wrapper
```

Rerunning `install.sh --wrapper` syncs the wrapper's `scripts/` shims, rewrites the managed block at the top of the wrapper's `AGENTS.md` from `wrapper-template/AGENTS.md` (your `## Project Notes` below it are never touched), makes the wrapper's `CLAUDE.md` import `@AGENTS.md` because Claude Code reads only `CLAUDE.md` (a `CLAUDE.md` without that import is reported, not rewritten), registers the harness hooks, and blocks worktrees of the wrapper repository itself (product worktrees come from `./<repo>/`). The hooks live in the wrapper's `.claude/settings.json` (a Claude Code `WorktreeCreate` hook that stops Agent worktree isolation, which runs `git worktree add` with git hooks disabled) and in `.claude/settings.json`, `.codex/hooks.json`, `.agents/hooks.json` and `.opencode/plugins/pstack-out-of-tree.js` (a PreToolUse gate for Claude Code, Codex, Antigravity and OpenCode 2 that runs the guardrail runner before `git push` and `gh pr create`, stops `gh pr` commands aimed at the wrapper, and asks a human before `gh pr merge`, MCP merge tools, and force pushes). A hook file you already edited is reported, not rewritten: add the entries, or set the matcher, from the same file under `wrapper-template/` by hand. Codex runs the gate only after you trust it in `/hooks`, and again whenever the file changes. The wrapper's `core.hooksPath` points at `scripts/git-hooks/` to stop a plain `git worktree add`. A shim or managed block you edited locally, or a regular file where a playbook link goes, is kept unless you pass `--force`, which backs it up as `*.bak`. When it leaves any file or setting alone, `install.sh` still does the rest and verifies the playbooks, then lists each one on a `SKIP:` line and exits non-zero. Commit the resulting changes in each wrapper.

The gate runs the runner against the base of the pull request: the `--base` (or `-B`) that `gh pr create` names, or else the base of the branch's open pull request that `gh pr view` reports, as `origin/<base>`. When `origin/<base>` is missing, the gate fetches that one branch from `origin`. With no pull request, no `gh`, a `gh` error, or a base that `origin` lacks, the runner picks its default base (`origin/HEAD`, `main`, `master`). A branch cut from a release branch or stacked on another pull request then sees only its own changes, not the base's.

### Pull request and issue text

The gate denies a pull request or issue title, description or comment that goes to the team's repository and mentions what only the wrapper holds: `guardrail-runner`, `wrapper の ...`, `wrapper artifacts/`, or an `artifacts/<name>` that exists in the wrapper and not in the team's repository. Teammates cannot open any of it. It reads `gh pr` and `gh issue` (`create`, `edit`, `comment`), `gh pr review`, `gh api` writes to the pull request, issue, comment and review endpoints, and MCP tools whose names contain `pull_request`, `issue` or `pending_review`. Text for the wrapper's own repository or another one passes. When the repository is in a shell variable, the gate takes it for the team's repository, and its message asks for a literal `owner/name` if it is another one. It also denies `gh api -f body=@notes.md`, which posts the file name as the text: `-F` reads the file.

When the team's repository turns Claude's attribution off in its `.claude/settings.json` (`attribution`, or the older `includeCoAuthoredBy: false`), the gate enforces that, because Claude Code reads only the settings of the wrapper it starts in. It denies a `git commit` message and a pull request description that hold a `Co-Authored-By: Claude ... <noreply@anthropic.com>` or `Generated with Claude Code` line, and a `git push` of such commits that no remote has yet. `commit`, `pr` and `sessionUrl` (the `Claude-Session:` link) count separately. It reads the file of the repository or worktree the command works on, every time. A missing key, a custom text and a file that is not valid JSON change nothing, as in Claude Code.

Limits: the gate reads the command as text before it runs.

- It does not see text sent by a script or an alias, through `gh api graphql`, or to a `gh api` endpoint that is one shell variable as a whole.
- It does not check `gh pr close --comment`, `gh issue close --comment` or `gh pr merge --body`.
- It passes text it cannot read: a body file that a script or an in-place edit in the same command changes, a path or body in a variable set in a loop or a branch, and text piped from a command other than `cat`, `echo` and `printf`. It follows variables the same command sets and files it writes with a here-document, `echo` or `printf`.
- It sees a signed commit message from an editor, a script or a heredoc it cannot follow only at `git push`. A push is judged by the commits as they are before the whole command runs, so a script that commits followed by `&& git push` can slip through, and `git commit --amend && git push` is denied until the push runs as a command of its own. It does not read `.claude/settings.local.json`, the commit messages that `gh pr create --fill` copies, or commits that MCP tools make.
- `wrapper の` also catches prose about a UI wrapper. Name the component instead, as in `` `CardWrapper` の``.

## Writing Wrapper Checks

Put executable checks under the wrapper's `./guardrails/scope{1..4}*/`; `./scripts/guardrail-runner.sh --help` lists the environment they get. A check can source `"$GUARDRAIL_HELPERS"` (shipped with this repository, so `git pull` updates it) for these helpers:

- `guardrail_finding <rule> <path> <key> <message>`: reports one finding and returns 0 when an exception in `./guardrails/exceptions.yaml` covers it, 1 otherwise. On a violation it prints the message and the key. Build the key from the finding's content, not its line number (for example the offending line's text), so it stays the same when lines move. An exception covers the finding when its `rule` and `path` match exactly and it has `reason`, `approved_by`, and an unexpired `expires`. An entry without `match` covers the whole file. An entry with `match:` and `max:` (always together; `max` is an integer of 1 or more) covers only findings whose key contains `match` (case-sensitive plain text, no wildcards or regular expressions), and at most `max` of them; one more fails the runner. After all checks, the runner warns about an entry with `match` that covered nothing while its path is in the diff (with `--scope all` only), so a stale entry gets noticed without failing other branches that share `exceptions.yaml`.
- `guardrail_excepted <rule> <path>`: succeeds for an exact entry without `match` in `./guardrails/exceptions.yaml` with `reason`, `approved_by`, and an unexpired `expires`, the same rules as the built-in `cleanliness-gate` exceptions.
- `guardrail_ratchet <name> <count> [<violations-file>]`: the Scope 4 ratchet. It fails when the count exceeds the baseline for the merge base, and lists the new violations when you pass a file. A count of 0 always passes (Strict 0). With no baseline it fails until a human runs `--update-baseline`, which records the current count.
- `guardrail_diff_matches [--added|--removed] [--path <pathspec>]... <ERE>`: returns 0 when a line of the diff from the merge base (untracked files included) matches the extended regular expression, 1 when none does, and 2 when `git` fails. Use it instead of `git diff | grep -q`, which under `set -o pipefail` turns a match into "no match" when `grep` exits early.

A check exits 0 to pass and 75 when it could not run on this machine (no toolchain, no Docker). The runner counts 75 as `not checked`, apart from passes and requires skips, and prints a WARN with the check's last lines. `--fail-unchecked` or `GUARDRAIL_FAIL_UNCHECKED=1` makes it a failure. Without either, the gate lets `git push` and `gh pr create` through when a check was `not checked`, and does not show the WARN. Any other exit code fails. The runner prints each check's duration and appends it to `./artifacts/guardrail-timings.tsv`. For checks on Go code, including wrapper tests run with `go test -overlay`, read [`docs/wrapper-checks-go.md`](./docs/wrapper-checks-go.md).

A check that needs product code not yet on every branch (for example a test of a feature still on its branch) can wait for it. Add a `requires` entry to `exceptions.yaml` with the check's file name without the extension as `rule`, `- file: "<path>"` and `- grep: { path: "<path>", text: "<fixed text>" }` items (all must hold; both `grep` values double-quoted, no wildcards), and `reason`, `approved_by`, `expires`. Until the target holds every item, the runner skips the check and counts it in its summary (`N skipped by requires`). An item that the merge base has but the target lacks fails the check instead, since the branch deleted or renamed it. A malformed, incomplete, or expired entry fails the run. Once every item is present the check runs. When every item is in the merge base too, the feature has merged, so the runner warns that the entry is unused: remove it then. On the feature branch itself (and PRs stacked on it) the check runs without that warning, because branches cut from main still need the entry.

New wrappers get one disabled example of each, `guardrails/scope1-diff/example-no-raw-sql.sh` and `guardrails/scope4-invariants/example-todo-ratchet.sh`: `chmod +x` one to turn it on. Copy the `match:` example in the template's `exceptions.yaml` to allow one finding instead of a whole file. Examples belong to the wrapper, so `install.sh --wrapper` does not sync them.

## Recipes

[`recipes/`](./recipes/) holds optional guardrails for conventions only some teams have, such as opening pull requests as drafts ([`recipes/draft-pr/`](./recipes/draft-pr/)). They are not common wrapper rules, so `install.sh` never installs them: copy one into a wrapper as its README says, and it belongs to that wrapper from then on.

## Upgrading `pstack-claude`

From the root of your `dark-factory` checkout, run:

```bash
claude plugin update pstack@pstack-claude
./apps/pstack-out-of-tree/scripts/install.sh --check-only
```

If an upstream playbook wording changes, `check-playbooks.mjs` fails loudly with the exact unanchored line so you can update the matching `playbooks/wrapper-*.md` file without guessing.

When `--check-only` finds no `check-playbooks.mjs`, or the wrapper you pass with `--wrapper` has no playbooks, it checks nothing. It then says on stderr what is missing and what to run, and exits 1.

See [`CUSTOMIZATION_POLICY.md`](./CUSTOMIZATION_POLICY.md) for the governing constraints (A–D) and parallel worktree rules.
