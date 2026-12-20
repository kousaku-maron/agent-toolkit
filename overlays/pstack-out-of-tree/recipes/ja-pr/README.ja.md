# レシピ：日本語の PR

> [English (`README.md`)](./README.md) | **日本語 (`README.ja.md`)**

PR のタイトル・本文（description）・コメントを日本語で書くチーム向けです。pstack は PR を英語で、タイトルを `type(scope): subject` の形で書きます。そのため、このレシピが無いと、エージェントは英語の PR を作ります。

レシピは2つの部品でできています。

- `ja-pr.md` は、エージェントに最初から日本語で書かせるプロジェクト playbook です。pstack の `opening-a-pr` playbook の Title と Body の手順を差し替えます。
- `ja-pr-gate.sh` は、Claude Code・Codex・Antigravity の3つで使える PreToolUse hook です。日本語でない PR やコメントを止め、何を直せばよいかをメッセージで伝えます。

## hook が調べるもの

次の呼び出しを調べます。

| 呼び出し | 調べる文 |
|----------|----------|
| `gh pr create` | タイトルと本文。どちらも必須なので、英語のコミットメッセージをそのまま使う `--fill` は止まる |
| `gh pr edit` | 渡したタイトルと本文。`gh pr edit 3 --add-label x` は通る |
| `gh pr comment`、`gh pr review` | 渡したコメント |
| `gh api` による `repos/<owner>/<repo>/pulls`・`pulls/<n>`・`issues/<n>` と、そのコメント・レビューへの書き込み | `-f`・`-F`・`--input` で渡した `title`・`body` と、各コメントの `body`。読み取り・ラベル・状態の変更は通る |
| MCP の `create_pull_request`、`update_pull_request`（`pull_request_create`、`pull_request_update` も） | `title` と `body` |
| MCP の `add_issue_comment`、`update_issue_comment`、`add_comment_to_pending_review`、`add_reply_to_pull_request_comment`、`pull_request_review_write` | `body` |

`gh` の文は `--title`/`-t`、`--body`/`-b`、`--body-file`/`-F` から取ります。`make verify && gh pr create ...` のように、つないだコマンドの途中にあっても調べます。`--body-file <パス>` はファイルを読みます。パスは、そのコマンドが動くディレクトリからの相対パスとして解決します。`--body-file -` は、同じコマンドのヒアドキュメントか、`cat <パス> | gh ...` のファイルを読みます。`gh api` の `-F body=@<パス>` と `--input <パス>` も同じです。`$( ... )` の中のコマンドも調べます。GitHub は PR の編集も会話欄のコメントも issue の API で受け付けるので、`add_issue_comment` と、`gh api` による `issues/<n>` への書き込みは、issue も対象になります。`gh issue` と、新しい issue は調べません。

ここでの日本語は、ひらがな・カタカナ・漢字のことです。hook は次の基準で判定します。

- **タイトル：** 日本語を含み、conventional commits の接頭辞（`feat`・`fix`・`docs`・`style`・`refactor`・`perf`・`test`・`build`・`ci`・`chore`・`revert`。大文字小文字は問わず、`(scope)` と `!` があってもよく、そのあとに `:`）で始まらないこと。`プランの決済画面を開始できるようにする` は通ります。`feat(billing): プランの決済画面を開始できるようにする` と `Start plan checkout` は止まります。
- **本文：** コード以外の部分に日本語を含むこと。判定の前に、コードブロック・インラインコード・URL・Markdown の見出し行を取り除きます。見出しは英語のまま（`## Why`・`## What changed`・`## Scope`・`## Tradeoffs`・`## Blast Radius`・`## Verification`）使うので、日本語としては数えず、見出しだけで本文が止まることもありません。英語の見出しだけの本文は止まります。
- **コメント：** コード以外の部分に日本語を含むか、文と呼べないほど短いこと。同じように取り除いたあと、英単語（ASCII の英字だけでできた語）を3つ以上含む行を「文の行」とします。文の行が無く、`$` も無いコメントは通るので、`LGTM`・`/retest`・パスだけ・コードブロックだけのコメントは通ります。`Thanks, this looks good` は止まります。`$` があると中身をシェルが後から埋めるため hook からは見えません。そのため、`$` があって日本語が無いコメントは止まります。

止めたときのメッセージには、どこがだめで、どう直すか（日本語で書き直す、英語の接頭辞を外す、`--title` と `--body` か `--body-file` で文を渡す）を書きます。

## wrapper への入れ方

wrapper のルートで実行します。

1. hook と playbook をコピーします。

   ```bash
   mkdir -p guardrails/hooks .agents/playbooks
   cp ~/.config/pstack-out-of-tree/recipes/ja-pr/ja-pr-gate.sh guardrails/hooks/
   chmod +x guardrails/hooks/ja-pr-gate.sh
   cp ~/.config/pstack-out-of-tree/recipes/ja-pr/ja-pr.md .agents/playbooks/
   ```

   `install.sh --wrapper` は `.agents/playbooks/` に `wrapper-*.md` のリンクを張るだけで、それ以外のファイルには触れません。コピーした `ja-pr.md` はそのまま残ります。同じく `opening-a-pr` を拡張する `wrapper-pr.md` とは、差し替える手順が別なので一緒に使えます。

2. チームが使うハーネスごとに hook を登録します。pstack-out-of-tree の `pre-tool-use` や `draft-pr` など、すでにある項目は残し、その隣に新しい項目として足します。合致した hook はすべて動き、どれか1つが止めれば呼び出しは止まります。

   | ハーネス | wrapper のファイル | 足すもの |
   |----------|--------------------|----------|
   | Claude Code | `.claude/settings.json` | [`claude-settings.json`](./claude-settings.json) の項目を `hooks.PreToolUse` の配列に足す |
   | Codex | `.codex/hooks.json` | [`codex-hooks.json`](./codex-hooks.json) の項目を `hooks.PreToolUse` の配列に足す。そのあと Codex で一度 `/hooks` を開いて信頼する。Codex は新しい hook や変更された hook を信頼されるまで飛ばし、プロジェクトの hook は信頼済みのプロジェクトでしか読まない |
   | Antigravity | `.agents/hooks.json` | [`antigravity-hooks.json`](./antigravity-hooks.json) の `ja-pr` の項目を、`pstack-out-of-tree` の項目の隣に足す。Antigravity で `/hooks` を実行し、読み込まれたことを確かめる |

   これらのファイルを書き換えると、`install.sh --wrapper` はそのファイルを上書きしなくなります。pstack-out-of-tree の hook がまだ登録されていて、その matcher が PR と issue の MCP ツールを含むかどうかだけを確かめます。

3. playbook がインストール済みの pstack と合っているかを確かめます。

   ```bash
   ~/.config/pstack-out-of-tree/scripts/install.sh --wrapper . --check-only
   ```

   wrapper に対して pstack-claude の `check-playbooks.mjs` を動かし、`Every project playbook matches this pstack's playbooks.` と出れば合っています。pstack の更新で Title や Body の手順の文が変わると、`ja-pr.md` のどの行が合わなくなったかを出します。その行の引用を新しい文に合わせて直してください。

4. `AGENTS.md` の Project Notes にあるルール表に、1行足します。

   ```markdown
   | Write pull request titles, descriptions and comments in Japanese, with no `feat(scope):` prefix; keep the `## Why` ... `## Verification` headings in English | `.agents/playbooks/ja-pr.md`, `guardrails/hooks/ja-pr-gate.sh` (PreToolUse hook for Claude Code, Codex and Antigravity) |
   ```

5. 動作を確かめてから、hook・playbook・hook を登録したファイルをコミットします。

   ```bash
   g=guardrails/hooks/ja-pr-gate.sh
   printf '%s\n' '{"tool_name":"Bash","tool_input":{"command":"gh pr create --title \"feat: Add checkout\" --body x"}}' | $g   # "deny" の判定が出る
   printf '%s\n' '{"tool_name":"Bash","tool_input":{"command":"gh pr create --title \"決済画面を追加する\" --body \"## Why\n決済を始められるようにする。\""}}' | $g   # 何も出ない
   printf '%s\n' '{"toolCall":{"name":"run_command","args":{"CommandLine":"gh pr comment 3 --body \"Thanks, this looks good\""}}}' | $g   # Antigravity: "deny"
   ```

   そのあと、GitHub のリモートが無いリポジトリで、各ハーネスのエージェントに `gh pr create --title "Add checkout" --body "Adds checkout."` を実行させてください。`gh` が動く前に hook が止めれば成功です。

hook に必要なのは `bash` と `awk` だけです。終了コードは常に 0 で、判定は標準出力で伝えます。Codex には「確認（ask）」の判定が無いので、拒否（deny）で返します。

コピーした hook に入っているのは文の判定基準で、自由に書き換えてかまいません。コマンドを読み取る部分は pstack-out-of-tree の `scripts/lib/gh-text.awk` にあり、そこで `git pull` すれば、どのコピーも新しくなります。このファイルが無いときや、コピーと版が合わないとき、hook は `gh` を含むコマンドをすべて止め、直し方を伝えます。この分割より前にコピーした hook は、読み取る部分も自分で持っているのでそのまま動きます。読み取りの修正を取り込むには、ファイルをコピーし直してください。

## 制限

- **共通：** コマンドを文字列として読んでいるだけです。スクリプトの中で `gh pr create` を呼ぶ場合、エイリアスを使う場合、`gh api graphql` を使う場合、`gh api` のエンドポイント全体が1つのシェル変数になっている場合、`gh pr close --comment` はすり抜けます。ファイル名がそのまま本文になる `gh api -f body=@notes.md` も通しますが、これは pstack-out-of-tree 共通の hook が止めます。また、文に日本語が含まれるかを見ているだけで、全部が日本語かは見ていません。英語の本文に日本語が1文あれば通ります。全部を日本語で書かせるのは playbook の役目です。
- **ファイルで渡す文：** `d=/tmp/x; gh pr edit 3 --body-file $d/body.md` のように、同じコマンドで入れた変数は読み取ります。ループの中で決まるなど、ほかの変数が入ったパスと、`cat`・`echo`・`printf` 以外のコマンドからパイプで渡す文（`python3 gen.py | gh api ... --input -`）は読めないので、hook は止めます。`jq -n '{state: "closed"}' | gh api ... --input -` のように、`jq` がコマンドの中で組み立て、title も body も無いと分かる JSON は通します。`cat > body.md <<EOF ... && gh pr create --body-file body.md` のように同じコマンドの中で書くファイルは、hook が動く時点ではまだありません。そのため hook は止め、ファイルを前のコマンドで書くよう求めます。すでにあるファイルなら、書き換える前の文で判定します。
- **Codex：** プロジェクトの hook は、信頼済みのプロジェクトで、かつ `/hooks` で hook を信頼したあとでしか動きません。Codex のドキュメントによると、PreToolUse はすべてのツールの経路を拾うわけではなく、hook がエラーになるとツールはそのまま実行されます。また、hook の場所を `git rev-parse --show-toplevel` で探すので、Codex は `./<repo>/` の中ではなく wrapper のルートから起動してください。
- **Antigravity：** `--dangerously-skip-permissions` を付けると、PreToolUse の hook はまったく動かないと報告されています。MCP ツールは、Antigravity が `call_mcp_tool` で呼ぶものと、eager な `mcp_<server>_<tool>` を読み、[`antigravity-hooks.json`](./antigravity-hooks.json) ではエラー時に fail-open にならないよう `deny` を返すラッパーを付けています。Antigravity は規約で他のツールから動かすことを制限しているため、`overlays/pstack-out-of-tree/tests/test-recipes.sh` では hook のドキュメントにある JSON でしかテストしていません。
