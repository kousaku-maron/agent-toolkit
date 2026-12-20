# Recipe: draft pull requests

> **English (`README.md`)** | [日本語 (`README.ja.md`)](./README.ja.md)

For a team that opens pull requests as drafts. pstack opens them ready for review, so without a check an agent that forgets `--draft` opens a ready PR.

`draft-pr-gate.sh` is one PreToolUse hook for Claude Code, Codex and Antigravity. It blocks:

- a shell command with `gh ... pr create` and no `--draft` (or `-d`), anywhere in a chain such as `make verify && gh pr create --fill`;
- an MCP pull-request create tool (a name ending in `create_pull_request` or `pull_request_create`) called without `"draft": true`, including Antigravity `call_mcp_tool` and eager `mcp_<server>_<tool>` calls.

It does not see `gh api` calls to the pulls endpoint. Each harness also has its own gaps, listed under [Limits](#limits).

## Apply it to a wrapper

From the wrapper root:

1. Copy the hook:

   ```bash
   mkdir -p guardrails/hooks
   cp ~/.config/pstack-out-of-tree/recipes/draft-pr/draft-pr-gate.sh guardrails/hooks/
   chmod +x guardrails/hooks/draft-pr-gate.sh
   ```

2. Register it for each harness the team uses:

   | Harness | Wrapper file | What to add |
   |---------|--------------|-------------|
   | Claude Code | `.claude/settings.json` | The `PreToolUse` entry from [`claude-settings.json`](./claude-settings.json), added to `hooks` next to the entries already there, such as `WorktreeCreate` |
   | Codex | `.codex/hooks.json` | [`codex-hooks.json`](./codex-hooks.json) as is, or its `PreToolUse` entry if the file exists. Then open `/hooks` in Codex once and trust it: Codex skips a new or changed hook until you do, and loads project hooks only in a trusted project |
   | Antigravity | `.agents/hooks.json` | The `draft-pr` entry from [`antigravity-hooks.json`](./antigravity-hooks.json). Run `/hooks` in Antigravity to confirm it loaded |

3. Add a row to the rule table under Project Notes in `AGENTS.md`:

   ```markdown
   | Open pull requests as drafts, including ones subagents open | `guardrails/hooks/draft-pr-gate.sh` (PreToolUse hook for Claude Code, Codex and Antigravity) |
   ```

4. Check it, then commit the hook and the files you registered it in:

   ```bash
   g=guardrails/hooks/draft-pr-gate.sh
   echo '{"tool_name":"Bash","tool_input":{"command":"gh pr create --fill"}}' | $g          # prints a "deny" decision
   echo '{"tool_name":"Bash","tool_input":{"command":"gh pr create --draft --fill"}}' | $g  # prints nothing
   echo '{"toolCall":{"name":"run_command","args":{"CommandLine":"gh pr create --fill"}}}' | $g   # Antigravity: "deny"
   ```

   Then ask the agent in each harness to run `gh pr create --title t --body b` in a repository with no GitHub remote: the hook should block it before `gh` runs.

The hook needs only `bash` and `awk`, and always exits 0: the decision travels on stdout. It reads the call with `scripts/lib/gh-text.awk` from the installed `pstack-out-of-tree` (via `PSTACK_OUT_OF_TREE_DIR` or `~/.config/pstack-out-of-tree`), and denies calls that touch `gh` or PR-create MCP tools when that file is missing.

## Limits

- **All:** it reads the command as text. A script that calls `gh pr create` inside it, or an alias, gets past it.
- **Codex:** project hooks run only in a trusted project, after the hook is trusted in `/hooks`. Codex's docs say PreToolUse does not cover every tool path, and that a hook error lets the tool run. The command finds the hook through `git rev-parse --show-toplevel`, so launch Codex from the wrapper root, not from inside `./<repo>/`.
- **Antigravity:** PreToolUse hooks are reported not to run at all under `--dangerously-skip-permissions`. The gate reads MCP tools called through `call_mcp_tool` or as eager `mcp_<server>_<tool>` tools, and [`antigravity-hooks.json`](./antigravity-hooks.json) wraps failures so errors exit as `deny` instead of failing open. A maintainer checked shell blocking in a live Antigravity CLI session, run by hand: plain `gh pr create` and `true && gh pr create` were blocked, and `--draft` passed. Antigravity's terms limit driving it from other tools, so `overlays/pstack-out-of-tree/tests/test-recipes.sh` covers it only with the JSON from its hook docs.
