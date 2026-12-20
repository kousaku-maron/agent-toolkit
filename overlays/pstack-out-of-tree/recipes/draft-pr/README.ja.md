# レシピ：draft PR

> [English (`README.md`)](./README.md) | **日本語 (`README.ja.md`)**

PR を draft で作るチーム向けです。pstack は PR をレビュー可能な状態（Ready）で作ります。そのため、チェックが無いと、エージェントが `--draft` を付け忘れたときに Ready の PR ができてしまいます。

`draft-pr-gate.sh` は、Claude Code・Codex・Antigravity の3つで使える PreToolUse hook です。次のものを止めます。

- `--draft`（または `-d`）の無い `gh ... pr create` を含むシェルコマンド。`make verify && gh pr create --fill` のように、つないだコマンドの途中にあっても止めます。
- `"draft": true` を付けずに呼んだ MCP の PR 作成ツール（名前が `create_pull_request` か `pull_request_create` で終わるもの）。Antigravity の `call_mcp_tool` と eager な `mcp_<server>_<tool>` も対象です。

`gh api` で pulls のエンドポイントを直接呼ぶ場合は見えません。ハーネスごとの抜け穴は[制限](#制限)にまとめています。

## wrapper への入れ方

wrapper のルートで実行します。

1. hook をコピーします。

   ```bash
   mkdir -p guardrails/hooks
   cp ~/.config/pstack-out-of-tree/recipes/draft-pr/draft-pr-gate.sh guardrails/hooks/
   chmod +x guardrails/hooks/draft-pr-gate.sh
   ```

2. チームが使うハーネスごとに登録します。

   | ハーネス | wrapper のファイル | 足すもの |
   |----------|--------------------|----------|
   | Claude Code | `.claude/settings.json` | [`claude-settings.json`](./claude-settings.json) の `PreToolUse` の項目を `hooks` に足す。`WorktreeCreate` など、すでにある項目は残す |
   | Codex | `.codex/hooks.json` | [`codex-hooks.json`](./codex-hooks.json) をそのまま置く（ファイルが既にあれば `PreToolUse` の項目を足す）。そのあと Codex で一度 `/hooks` を開いて信頼する。Codex は新しい hook や変更された hook を信頼されるまで飛ばし、プロジェクトの hook は信頼済みのプロジェクトでしか読まない |
   | Antigravity | `.agents/hooks.json` | [`antigravity-hooks.json`](./antigravity-hooks.json) の `draft-pr` の項目を足す。Antigravity で `/hooks` を実行し、読み込まれたことを確かめる |

3. `AGENTS.md` の Project Notes にあるルール表に、1行足します。

   ```markdown
   | Open pull requests as drafts, including ones subagents open | `guardrails/hooks/draft-pr-gate.sh` (PreToolUse hook for Claude Code, Codex and Antigravity) |
   ```

4. 動作を確かめてから、hook と登録したファイルをコミットします。

   ```bash
   g=guardrails/hooks/draft-pr-gate.sh
   echo '{"tool_name":"Bash","tool_input":{"command":"gh pr create --fill"}}' | $g          # "deny" の判定が出る
   echo '{"tool_name":"Bash","tool_input":{"command":"gh pr create --draft --fill"}}' | $g  # 何も出ない
   echo '{"toolCall":{"name":"run_command","args":{"CommandLine":"gh pr create --fill"}}}' | $g   # Antigravity: "deny"
   ```

   そのあと、GitHub のリモートが無いリポジトリで、各ハーネスのエージェントに `gh pr create --title t --body b` を実行させてください。`gh` が動く前に hook が止めれば成功です。

hook に必要なのは `bash` と `awk` だけです。終了コードは常に 0 で、判定は標準出力で伝えます。呼び出しの読み取りにはインストール済みの `pstack-out-of-tree`（`PSTACK_OUT_OF_TREE_DIR` または `~/.config/pstack-out-of-tree`）の `scripts/lib/gh-text.awk` を使い、そのファイルが無いときは `gh` や PR 作成 MCP ツールの呼び出しを拒否します。

## 制限

- **共通：** コマンドを文字列として読んでいるだけです。スクリプトの中で `gh pr create` を呼ぶ場合や、エイリアスを使う場合はすり抜けます。
- **Codex：** プロジェクトの hook は、信頼済みのプロジェクトで、かつ `/hooks` で hook を信頼したあとでしか動きません。Codex のドキュメントによると、PreToolUse はすべてのツールの経路を拾うわけではなく、hook がエラーになるとツールはそのまま実行されます。また、hook の場所を `git rev-parse --show-toplevel` で探すので、Codex は `./<repo>/` の中ではなく wrapper のルートから起動してください。
- **Antigravity：** `--dangerously-skip-permissions` を付けると、PreToolUse の hook はまったく動かないと報告されています。`call_mcp_tool` と eager な `mcp_<server>_<tool>` の両方を読み、[`antigravity-hooks.json`](./antigravity-hooks.json) ではエラー時に fail-open にならないよう `deny` を返すラッパーを付けています。シェルコマンドの遮断はメンテナーが Antigravity CLI の実際のセッションを手で動かして確かめました。`gh pr create` も `true && gh pr create` も止まり、`--draft` 付きは通りました。ただし Antigravity は規約で他のツールから動かすことを制限しているため、`overlays/pstack-out-of-tree/tests/test-recipes.sh` では hook のドキュメントにある JSON でしかテストしていません。
