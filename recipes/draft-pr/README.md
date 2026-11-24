# Recipe: draft pull requests

> **English (`README.md`)** | [日本語 (`README.ja.md`)](./README.ja.md)

For a team that opens pull requests as drafts. pstack opens them ready for review, so without a check an agent that forgets `--draft` opens a ready PR.

`draft-pr-gate.sh` is a Claude Code PreToolUse hook. It blocks:

- a Bash command with `gh ... pr create` and no `--draft` (or `-d`), anywhere in a chain such as `make verify && gh pr create --fill`;
- an MCP pull-request create tool (a name ending in `create_pull_request` or `pull_request_create`) called without `"draft": true`.

It does not see `gh api` calls to the pulls endpoint, and Codex and Antigravity do not run Claude Code hooks: for those, the Project Notes line is the only rule.

## Apply it to a wrapper

From the wrapper root:

1. Copy the hook:

   ```bash
   mkdir -p guardrails/hooks
   cp ~/.config/pstack-out-of-tree/recipes/draft-pr/draft-pr-gate.sh guardrails/hooks/
   chmod +x guardrails/hooks/draft-pr-gate.sh
   ```

2. Register it: add the `PreToolUse` entry from [`settings.json`](./settings.json) to the `hooks` of the wrapper's `.claude/settings.json`. Keep the entries already there, such as `WorktreeCreate`.

3. Add a row to the rule table under Project Notes in `AGENTS.md`:

   ```markdown
   | Open pull requests as drafts, including ones subagents open | `guardrails/hooks/draft-pr-gate.sh` (Claude Code PreToolUse hook in `.claude/settings.json`) |
   ```

4. Check it, then commit the three files:

   ```bash
   echo '{"tool_name":"Bash","tool_input":{"command":"gh pr create --fill"}}' | guardrails/hooks/draft-pr-gate.sh; echo "exit $?"   # exit 2
   echo '{"tool_name":"Bash","tool_input":{"command":"gh pr create --draft --fill"}}' | guardrails/hooks/draft-pr-gate.sh; echo "exit $?"   # exit 0
   ```

The hook needs only `bash` and `awk`.
