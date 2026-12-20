# Recipe: Japanese pull requests

> **English (`README.md`)** | [日本語 (`README.ja.md`)](./README.ja.md)

For a team that writes pull request titles, descriptions and comments in Japanese. pstack writes them in English with a `type(scope): subject` title, so without this recipe an agent opens an English pull request.

The recipe has two parts:

- `ja-pr.md` is a project playbook that tells the agent to write in Japanese from the start. It replaces the Title and Body steps of pstack's `opening-a-pr` playbook.
- `ja-pr-gate.sh` is one PreToolUse hook for Claude Code, Codex and Antigravity. It blocks a pull request or comment that is not in Japanese, and its message says what to fix.

## What the hook checks

It checks these calls:

| Call | Text it checks |
|------|----------------|
| `gh pr create` | Title and body. Both are required, so `--fill`, which copies English commit messages, is blocked |
| `gh pr edit` | The title and body you pass. `gh pr edit 3 --add-label x` passes |
| `gh pr comment`, `gh pr review` | The comment you pass |
| `gh api` writes to `repos/<owner>/<repo>/pulls`, `pulls/<n>`, `issues/<n>`, and their comments and reviews | `title`, `body` and each comment's `body`, from `-f`, `-F` or `--input`. A read, a label and a state change pass |
| MCP `create_pull_request`, `update_pull_request` (also `pull_request_create`, `pull_request_update`) | `title` and `body` |
| MCP `add_issue_comment`, `update_issue_comment`, `add_comment_to_pending_review`, `add_reply_to_pull_request_comment`, `pull_request_review_write` | `body` |

`gh` takes the text from `--title`/`-t`, `--body`/`-b` and `--body-file`/`-F`, anywhere in a chain such as `make verify && gh pr create ...`. With `--body-file <path>`, the hook reads the file, relative to the directory the command runs in. With `--body-file -`, it reads the here-document in the same command, or the file in `cat <path> | gh ...`. `gh api -F body=@<path>` and `--input <path>` work the same way. Commands inside `$( ... )` are checked too. `add_issue_comment` and `gh api` on `issues/<n>` also cover issues, because GitHub edits pull requests and posts their conversation comments through the issues API. `gh issue` and new issues are not checked.

Japanese means hiragana, katakana or kanji. The hook applies these rules:

- **Title:** contains Japanese, and does not start with a conventional-commits prefix (`feat`, `fix`, `docs`, `style`, `refactor`, `perf`, `test`, `build`, `ci`, `chore` or `revert`, in any case, with an optional `(scope)` and `!`, then `:`). `プランの決済画面を開始できるようにする` passes. `feat(billing): プランの決済画面を開始できるようにする` and `Start plan checkout` are blocked.
- **Description:** contains Japanese outside code. Before the check, the hook removes fenced code blocks, inline code, URLs and Markdown heading lines. The headings stay in English (`## Why`, `## What changed`, `## Scope`, `## Tradeoffs`, `## Blast Radius`, `## Verification`), so they never count as Japanese and never block a description by themselves. A description of only English headings is blocked.
- **Comment:** contains Japanese outside code, or is too short to be prose. After the same removal, a line with three or more English words (tokens made only of ASCII letters) is prose. A comment with no prose line and no `$` passes, so `LGTM`, `/retest`, a path or a code block pass. `Thanks, this looks good` is blocked. A `$` means the shell fills in text the hook cannot see, so a comment with `$` and no Japanese is blocked.

When it blocks, the message names the part that failed and the fix: rewrite it in Japanese, drop the English prefix, or pass the text with `--title` and `--body` or `--body-file`.

## Apply it to a wrapper

From the wrapper root:

1. Copy the hook and the playbook:

   ```bash
   mkdir -p guardrails/hooks .agents/playbooks
   cp ~/.config/pstack-out-of-tree/recipes/ja-pr/ja-pr-gate.sh guardrails/hooks/
   chmod +x guardrails/hooks/ja-pr-gate.sh
   cp ~/.config/pstack-out-of-tree/recipes/ja-pr/ja-pr.md .agents/playbooks/
   ```

   `install.sh --wrapper` links `wrapper-*.md` into `.agents/playbooks/` and leaves other files there alone, so the copied `ja-pr.md` stays. It works next to `wrapper-pr.md`, which also extends `opening-a-pr` but changes other steps.

2. Register the hook for each harness the team uses. Add it as a new entry next to the entries already there, such as the pstack-out-of-tree `pre-tool-use` entry and the `draft-pr` entry. Every matching hook runs, and any one of them can block the call.

   | Harness | Wrapper file | What to add |
   |---------|--------------|-------------|
   | Claude Code | `.claude/settings.json` | The entry from [`claude-settings.json`](./claude-settings.json), added to the `hooks.PreToolUse` array |
   | Codex | `.codex/hooks.json` | The entry from [`codex-hooks.json`](./codex-hooks.json), added to the `hooks.PreToolUse` array. Then open `/hooks` in Codex once and trust it: Codex skips a new or changed hook until you do, and loads project hooks only in a trusted project |
   | Antigravity | `.agents/hooks.json` | The `ja-pr` entry from [`antigravity-hooks.json`](./antigravity-hooks.json), next to the `pstack-out-of-tree` entry. Run `/hooks` in Antigravity to confirm it loaded |

   After you edit these files, `install.sh --wrapper` no longer replaces them. It only checks that they still register the pstack-out-of-tree hooks, with a matcher that covers the MCP pull request and issue tools.

3. Check the playbook against the installed pstack:

   ```bash
   ~/.config/pstack-out-of-tree/scripts/install.sh --wrapper . --check-only
   ```

   It runs pstack-claude's `check-playbooks.mjs` on the wrapper and prints `Every project playbook matches this pstack's playbooks.` If a pstack upgrade rewrites the Title or Body step, it names the line in `ja-pr.md` that no longer matches. Update that quote to the new wording.

4. Add a row to the rule table under Project Notes in `AGENTS.md`:

   ```markdown
   | Write pull request titles, descriptions and comments in Japanese, with no `feat(scope):` prefix; keep the `## Why` ... `## Verification` headings in English | `.agents/playbooks/ja-pr.md`, `guardrails/hooks/ja-pr-gate.sh` (PreToolUse hook for Claude Code, Codex and Antigravity) |
   ```

5. Check the hook, then commit the hook, the playbook and the files you registered the hook in:

   ```bash
   g=guardrails/hooks/ja-pr-gate.sh
   printf '%s\n' '{"tool_name":"Bash","tool_input":{"command":"gh pr create --title \"feat: Add checkout\" --body x"}}' | $g   # prints a "deny" decision
   printf '%s\n' '{"tool_name":"Bash","tool_input":{"command":"gh pr create --title \"決済画面を追加する\" --body \"## Why\n決済を始められるようにする。\""}}' | $g   # prints nothing
   printf '%s\n' '{"toolCall":{"name":"run_command","args":{"CommandLine":"gh pr comment 3 --body \"Thanks, this looks good\""}}}' | $g   # Antigravity: "deny"
   ```

   Then ask the agent in each harness to run `gh pr create --title "Add checkout" --body "Adds checkout."` in a repository with no GitHub remote: the hook should block it before `gh` runs.

The hook needs only `bash` and `awk`, and always exits 0: the decision travels on stdout. On Codex, which has no "ask" decision, it denies.

The copy holds the rules for the text, and those are yours to change. The code that reads commands stays in pstack-out-of-tree (`scripts/lib/gh-text.awk`), so `git pull` there updates it for every copy. When that file is missing or does not match the copy, the hook blocks every command that contains `gh` and says how to fix it. A copy made before this split carries its own reader and keeps working. Copy the file again to get reader fixes.

## Limits

- **All:** it reads the command as text. A script that calls `gh pr create` inside it, an alias, `gh api graphql`, a `gh api` endpoint that is one shell variable as a whole, or `gh pr close --comment` gets past it. So does `gh api -f body=@notes.md`, which posts the file name as the text: the common pstack-out-of-tree hook blocks that one. It checks that the text contains Japanese, not that all of it is Japanese, so an English description with one Japanese sentence passes; the playbook is what makes the agent write all of it in Japanese.
- **Text in a file:** the hook follows a variable that the same command sets, as in `d=/tmp/x; gh pr edit 3 --body-file $d/body.md`. It cannot read a path that holds any other variable, such as one set in a loop, or text piped from a command other than `cat`, `echo` and `printf` (`python3 gen.py | gh api ... --input -`), so it blocks them. JSON that `jq` builds in the command with neither a title nor a body, as in `jq -n '{state: "closed"}' | gh api ... --input -`, passes. A file the same command writes, as in `cat > body.md <<EOF ... && gh pr create --body-file body.md`, does not exist yet when the hook runs, so the hook blocks it and asks you to write the file in an earlier command. If the file is already there, the hook judges its old text.
- **Codex:** project hooks run only in a trusted project, after the hook is trusted in `/hooks`. Codex's docs say PreToolUse does not cover every tool path, and that a hook error lets the tool run. The command finds the hook through `git rev-parse --show-toplevel`, so launch Codex from the wrapper root, not from inside `./<repo>/`.
- **Antigravity:** PreToolUse hooks are reported not to run at all under `--dangerously-skip-permissions`. The gate reads MCP tools that Antigravity calls through `call_mcp_tool` or as eager `mcp_<server>_<tool>` tools, and [`antigravity-hooks.json`](./antigravity-hooks.json) wraps failures so errors exit as `deny` instead of failing open. Antigravity's terms limit driving it from other tools, so `overlays/pstack-out-of-tree/tests/test-recipes.sh` covers it only with the JSON from its hook docs.
