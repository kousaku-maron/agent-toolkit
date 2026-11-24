# レシピ：draft PR

> [English (`README.md`)](./README.md) | **日本語 (`README.ja.md`)**

PR を draft で作るチーム向けです。pstack は PR をレビュー可能な状態（Ready）で作ります。そのため、チェックが無いと、エージェントが `--draft` を付け忘れたときに Ready の PR ができてしまいます。

`draft-pr-gate.sh` は Claude Code の PreToolUse hook です。次のものを止めます。

- `--draft`（または `-d`）の無い `gh ... pr create` を含む Bash コマンド。`make verify && gh pr create --fill` のように、つないだコマンドの途中にあっても止めます。
- `"draft": true` を付けずに呼んだ MCP の PR 作成ツール（名前が `create_pull_request` か `pull_request_create` で終わるもの）。

`gh api` で pulls のエンドポイントを直接呼ぶ場合は見えません。また、Codex と Antigravity は Claude Code の hook を動かしません。これらに対しては、Project Notes に書いた1行だけがルールです。

## wrapper への入れ方

wrapper のルートで実行します。

1. hook をコピーします。

   ```bash
   mkdir -p guardrails/hooks
   cp ~/.config/pstack-out-of-tree/recipes/draft-pr/draft-pr-gate.sh guardrails/hooks/
   chmod +x guardrails/hooks/draft-pr-gate.sh
   ```

2. 登録します。[`settings.json`](./settings.json) の `PreToolUse` の項目を、wrapper の `.claude/settings.json` の `hooks` に足してください。`WorktreeCreate` など、すでにある項目は残します。

3. `AGENTS.md` の Project Notes にあるルール表に、1行足します。

   ```markdown
   | Open pull requests as drafts, including ones subagents open | `guardrails/hooks/draft-pr-gate.sh` (Claude Code PreToolUse hook in `.claude/settings.json`) |
   ```

4. 動作を確かめてから、3つのファイルをコミットします。

   ```bash
   echo '{"tool_name":"Bash","tool_input":{"command":"gh pr create --fill"}}' | guardrails/hooks/draft-pr-gate.sh; echo "exit $?"   # exit 2
   echo '{"tool_name":"Bash","tool_input":{"command":"gh pr create --draft --fill"}}' | guardrails/hooks/draft-pr-gate.sh; echo "exit $?"   # exit 0
   ```

hook に必要なのは `bash` と `awk` だけです。
