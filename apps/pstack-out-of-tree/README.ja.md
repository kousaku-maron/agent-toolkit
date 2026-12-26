# pstack-out-of-tree

> [English (`README.md`)](./README.md) | **日本語 (`README.ja.md`)**

`pstack-out-of-tree` は、[michael-denyer/pstack-claude](https://github.com/michael-denyer/pstack-claude) を**チーム管理リポジトリを一切汚さず（out-of-tree）**に運用するための、ラッパー＆オーバーレイ基盤です。

`pstack` 本体（550ファイル超）を fork する代わりに、`pstack-out-of-tree` は最小限の構成に留め、案件ラッパー内限定の **Project Playbooks**（`<wrapped_target_repo>/.agents/playbooks/`）と個人用 **Wrapper Repository（`<wrapped_target_repo>`）** でチームリポジトリの外側から制御します。**Claude Code / Codex / Antigravity (`agy`)** など `AGENTS.md` 対応ハーネスで共通運用でき（[ハーネスごとの対応](#claude-code-以外のハーネス)）、`pstack-claude` 本体のモデル設定や `session hook` 初期設定は意図的に書き換えません。

---

## 3層アーキテクチャ

| 層 | リポジトリ / 配置場所 | 役割 |
| :--- | :--- | :--- |
| **1. エンジン本体** | [`michael-denyer/pstack-claude`](https://github.com/michael-denyer/pstack-claude)（プラグインとして直接導入） | `poteto-mode`、22 playbooks、24 principles、`deslop`、`thermos`、`watch-pr`、`SessionStart` ルーティング hook、`/setup-pstack` |
| **2. オーバーレイ＆共通基盤** | **`pstack-out-of-tree`**（このリポジトリの中） | 全案件共通の playbook 拡張（`playbooks/`）、ラッパー雛形（`wrapper-template/`）、汎用 out-of-tree ゲート（`scripts/`） |
| **3. 案件別ラッパー** | `<wrapped_target_repo>/`（案件ごとの個人 Private repo） | 案件固有の `AGENTS.md`（＋1行の `CLAUDE.md` ブリッジ）、`.agents/playbooks/` リンク、`.claude/skills/verify/`、4スコープ `./guardrails/` ルール＆例外、`./worktrees/`、および gitignore された `./<repo>/` |

---

## クイックスタート

### 1. 利用するハーネスに `pstack-claude` をインストール

Claude Code の場合：
```text
/plugin marketplace add michael-denyer/pstack-claude
/plugin install pstack@pstack-claude
```

（※ Codex / Antigravity / Pi / Copilot 等の導入コマンドは [`michael-denyer/pstack-claude`](https://github.com/michael-denyer/pstack-claude) を参照してください。各ハーネスでラッパーの何が効くかは [Claude Code 以外のハーネス](#claude-code-以外のハーネス) にあります）

### 2. このオーバーレイをセットアップ（macOS / Linux / Windows (WSL2) 共通）

`dark-factory` の checkout の直下で実行します。

```bash
./apps/pstack-out-of-tree/scripts/install.sh
```

行うのは次の2点だけです（`~/.claude/pstack-models.md` 等のランタイム設定は一切変更しません）：
- `~/.config/pstack-out-of-tree` → この checkout の `apps/pstack-out-of-tree/` へのシンボリックリンクを作成
- `pstack-claude` が導入済み（Claude Code・Codex・OpenCode のプラグイン、または `npx open-pstack`）なら `check-playbooks.mjs` を実行し、`playbooks/wrapper-*.md` の全アンカー文言が上流と一致しているか検証

### 3. チームリポジトリをラップして使い始める

同じ場所で実行します。

```bash
./apps/pstack-out-of-tree/scripts/init-wrapper.sh ~/Workspace/wrap-my-app my-app --clone git@github.com:<org>/my-app.git
cd ~/Workspace/wrap-my-app
claude   # または codex など AGENTS.md 対応ハーネス
```

各ラッパーには gitignore 対象の `.agents/playbooks/wrapper-*.md` シンボリックリンクが自動生成されるため、非ラッパーの普段のリポジトリへラッパールールが漏れることはありません。既存ラッパーを別マシンに clone した直後は、1回だけ以下を実行して playbook リンクを張り直します：

```bash
~/.config/pstack-out-of-tree/scripts/install.sh --wrapper .
```

コーディングエージェントは**常に `<wrapped_target_repo>/` 直下から起動**してください（`./<repo>/` や `./worktrees/<task>` の中からは起動しない）。

---

## Claude Code 以外のハーネス

ラッパーは次の4つで動きます。ハーネスごとに効くものが違います。

- **pstack のスキル。** ラッパーの `.agents/playbooks/` を読むのは `pstack-claude` の `poteto-mode` だけです。Grok Build のマーケットプレイスにある pstack（Lauren Tan の元版）は読まないので、Grok Build でも `pstack-claude` を入れます。
- **ラッパーの `AGENTS.md`。** 下の表のハーネスはすべて、ラッパー直下の `AGENTS.md` を読みます。
- **`install.sh --wrapper` が登録するハーネスの hook。** PreToolUse ゲート（`git push` と `gh pr create` の前にガードレールランナーを走らせ、プルリクエストの文面を確かめ、`gh pr merge`、MCP のマージツール、force push の前に人に聞く。別名の `gh pr new` ではランナーを走らせず、`gh api` や GraphQL でのマージは止めない）と、Claude Code の `WorktreeCreate` hook です。
- **git hook**（`core.hooksPath`）。ラッパー自体の `git worktree add` を止めます。git が動かすので、どのハーネスでも効きます。

| ハーネス | `pstack-claude` の入れ方 | PreToolUse ゲート | `install.sh` の playbook 検証 |
| :--- | :--- | :--- | :--- |
| Claude Code | `/plugin install pstack@pstack-claude` | 効く。`WorktreeCreate` も効く | 効く |
| Codex | `codex plugin marketplace add michael-denyer/pstack-claude` のあと `codex plugin add pstack@pstack-claude` | `/hooks` で `.codex/hooks.json` を信頼すると効く。Codex の hook は人に聞けないので、マージと force push は拒否する | 効く |
| Antigravity (`agy`) | `npx open-pstack --only agy` | 効く。シェルコマンド・MCP ツール・`invoke_subagent`（ラッパー直下での `Workspace: "share"` / `"branch"`）が対象。`.agents/hooks.json` は `run_command`、`call_mcp_tool`（Antigravity が既定で MCP ツールを呼ぶ形）、名前に `pull_request`・`issue`・`pending_review` を含む eager な MCP ツール、`invoke_subagent` に一致する | 効く |
| Grok Build（旧 Cursor） | ターミナル UI: `npx open-pstack --only grok`。デスクトップアプリ: `npx open-pstack --only skills`（`~/.agents/skills` にリンク） | プロジェクトの hook を信頼すると（`/hooks-trust`）効く。ターミナル UI は `.claude/settings.json` のゲートを、シェルコマンドと MCP ツールで動かす。タイムアウトは Grok の既定の5秒ではなく、その項目の600秒になる。デスクトップアプリも同じ項目を読み、シェルは確かめるが、MCP ツールは確かめない | 効く |
| OpenCode 2 | `opencode plugin add 'github:michael-denyer/pstack-claude#main'` | 効く。プラグイン `.opencode/plugins/pstack-out-of-tree.js` が、シェルコマンドと MCP ツール（Code Mode の中も）を確かめる。OpenCode のプラグインは人に聞けないので、マージと force push は拒否する | 効く |

ゲートが効かないハーネスでは、ガードレールランナーを代わりに走らせるものも、マージや force push の前に聞くものもありません。`AGENTS.md` のとおり、コミットの前に毎回 `./scripts/guardrail-runner.sh --target <repo-or-worktree>` を実行してください。「人に先に聞く」のルールは文章だけになります。`poteto-mode` の自動起動もハーネスごとに違うので、[おすすめの `session hook` 設定](#おすすめの-session-hook-設定任意) を見て、自動で起動しないハーネスでは名前で呼んでください。

`install.sh` は検証スクリプトを、Claude Code のプラグイン、Codex のプラグインキャッシュ（`$CODEX_HOME/plugins/cache/`）、OpenCode のパッケージキャッシュ（`~/.cache/opencode/npm/`）、open-pstack のコピーの順に探します。

Claude Code 以外での pstack の更新は、Codex が `codex plugin marketplace upgrade pstack-claude`（Codex のドキュメントにある更新コマンドはこれだけ）、OpenCode が `opencode plugin update 'github:michael-denyer/pstack-claude#main'`、ほかは `npm update -g open-pstack` のあと `open-pstack` をもう一度実行します。そのあと playbook をもう一度検証します。

---

## おすすめの `session hook` 設定（任意）

`pstack-out-of-tree` は `pstack-claude` 本来のモデル設定や `session hook` 設定を上書きしません（各ランタイムの `/setup-pstack` 等で管理します）。

「普段のリポジトリでは素のセッションのまま使い、`pstack` / `pstack-out-of-tree` で管理するディレクトリだけ自動で `poteto-mode` を起動させたい」場合、以下の設定がおすすめです：

1. **グローバル設定は `session hook: off` にする**
   - `/pstack:setup-pstack`（ユーザー設定）等でグローバルの `session hook` を **`off`** にします（Claude Code: `~/.claude/pstack-models.md`、Codex: `~/.codex/pstack-models.md`、Antigravity: `~/.gemini/config/pstack-models.md`）。普段の repo では自動発動せず、使いたいときだけ手動で `poteto-mode` を呼べます。
2. **リポジトリ単位の設定に対応したランタイム（Claude Code / Pi）では、対象ディレクトリだけ `session hook: on` にする**
   - `<wrapped_target_repo>` や `pstack` で常時開発したいリポジトリの中で `/pstack:setup-pstack` を実行し、**project sheet（`.claude/pstack-models.md`）に `session hook: on`** を設定します。
   - このリポジトリ（`dark-factory`）はこの project sheet（`.claude/pstack-models.md`、`session hook: on`）をコミット済みなので、ここでの Claude Code セッションでは常に poteto-mode が効きます。このリポジトリが同梱するシートはこれだけです（AGENTS.md ルール3）。Codex / Antigravity はグローバルのシートしか読まないため、このリポジトリの開発でも poteto-mode を明示的に呼んでください。
   - `CLAUDE.md` にあらかじめ `@AGENTS.md` が入っているため、`setup-pstack` が `@.claude/pstack-models.md` を追記しても `AGENTS.md` が無視されることなく安全に併用できます。
3. **グローバル設定のみのランタイム（Codex / Antigravity）の場合**
   - リポジトリ単位の `pstack-models.md` が仕様上無いため、グローバルを `off` にしてラッパー作業時だけ `$poteto-mode` / `/poteto-mode` を明示呼び出しするか、グローバルを `on` にして運用します（`wrapper-*.md` は各ラッパー内 `.agents/playbooks/` に隔離されているので、グローバル `on` でも非ラッパー repo にラッパールールは漏れません）。

---

## `pstack-out-of-tree` のアップデート手順

```bash
git -C ~/.config/pstack-out-of-tree pull
~/.config/pstack-out-of-tree/scripts/install.sh --wrapper <wrapped_target_repo>   # 既存の wrapper ごとに1回
```

`install.sh --wrapper` を再実行すると、wrapper の `scripts/` の中継スクリプトを最新化し、wrapper の `AGENTS.md` 冒頭の管理ブロックを `wrapper-template/AGENTS.md` から書き直し（その下の `## Project Notes` は触りません）、Claude Code は `CLAUDE.md` しか読まないため wrapper の `CLAUDE.md` が `@AGENTS.md` を読み込むようにし（読み込んでいない `CLAUDE.md` は書き換えずに知らせます）、ハーネスの hook を登録し、wrapper の repo 自体の worktree を作れないようにします（作業用の worktree は `./<repo>/` から作ります）。Claude Code の Agent の worktree 分離は git hook を切って `git worktree add` を実行するため、wrapper の `.claude/settings.json` の Claude Code `WorktreeCreate` hook で止めます。また `.claude/settings.json`・`.codex/hooks.json`・`.agents/hooks.json`・`.opencode/plugins/pstack-out-of-tree.js` に Claude Code・Codex・Antigravity・OpenCode 2 共通の PreToolUse ゲートを登録します。このゲートは `git push` と `gh pr create` の前に guardrail runner を走らせ、wrapper に向いた `gh pr` コマンドを止め、`gh pr merge`、MCP のマージツール、force push の前に人に確認させます。手で編集済みの hook ファイルは書き換えずに知らせるので、`wrapper-template/` の同じファイルを見て、項目を足すか matcher を直してください。Codex では `/hooks` で信頼するまでゲートは動かず、ファイルが変わるたびに信頼し直す必要があります。手で打つ `git worktree add` は、wrapper の `core.hooksPath` を `scripts/git-hooks/` に向けて止めます。手元で編集した中継スクリプトや管理ブロックと、playbook のリンクを置く場所にある通常ファイルは、`--force` を付けない限り上書きしません（`--force` 時は `*.bak` に退避）。書き換えなかったファイルや設定があっても、`install.sh` は残りを処理して playbook を検証し、最後にそれぞれを `SKIP:` の行で並べて 0 以外の終了コードで終わります。更新が済んだら、各 wrapper で変更をコミットしてください。

ゲートは runner を PR の base と比べさせます。`gh pr create` に `--base`（`-B`）があればそれを、なければ `gh pr view` が返すブランチの開いている PR の base を、`origin/<base>` として渡します。`origin/<base>` が手元に無ければ、そのブランチだけを `origin` から fetch します。PR が無い、`gh` が無いか失敗した、`origin` にもその base が無いときは、runner がいつもの base（`origin/HEAD`・`main`・`master`）を選びます。これで、リリースブランチから切ったブランチや別の PR の上に積んだブランチでも、base 側の変更ではなく自分の変更だけが見られます。

### PR と issue の文

ゲートは、チームの repo に送る PR や issue のタイトル・本文・コメントが、wrapper にしか無いものに触れていると止めます。対象は `guardrail-runner`、`wrapper の ...`、`wrapper artifacts/`、そして wrapper にあってチームの repo には無い `artifacts/<名前>` です。どれもチームの人は開けません。調べるのは `gh pr` と `gh issue` の `create`・`edit`・`comment`、`gh pr review`、`gh api` による PR・issue・コメント・レビューへの書き込み、名前に `pull_request`・`issue`・`pending_review` を含む MCP ツールです。wrapper 自身の repo や別の repo に送る文は通します。宛先の repo がシェル変数に入っているときは、チームの repo 宛てとみなして止め、別の repo なら `owner/name` をそのまま書くよう伝えます。また、`gh api -f body=@notes.md` はファイル名がそのまま本文になるので止めます。ファイルを読むのは `-F` です。

チームの repo が `.claude/settings.json` で Claude の署名を切っているとき（`attribution`、または古い `includeCoAuthoredBy: false`）は、ゲートがそれを守らせます。Claude Code は起動した wrapper の設定しか読まないためです。`Co-Authored-By: Claude ... <noreply@anthropic.com>` や `Generated with Claude Code` の行がある `git commit` のメッセージと PR の説明文、そしてその行が残ったままリモートにまだ無い commit の `git push` を止めます。`commit`・`pr`・`sessionUrl`（`Claude-Session:` のリンク）は別々に判定します。設定は、操作する repo か worktree のファイルを毎回読みます。設定が無いとき、独自の文を指定しているとき、JSON として壊れているときは、Claude Code と同じく何も変えません。

制限：ゲートは、実行前のコマンドを文字列として読んでいるだけです。

- スクリプトやエイリアスの中から送る文、`gh api graphql` で送る文、エンドポイント全体が1つのシェル変数になっている `gh api` は見えません。
- `gh pr close --comment`、`gh issue close --comment`、`gh pr merge --body` は調べません。
- 読めない文は通します。同じコマンドの中でスクリプトや上書き編集が書き換える本文ファイル、ループや条件分岐の中で決まる変数に入ったパスや本文、`cat`・`echo`・`printf` 以外のコマンドからパイプで渡す文です。同じコマンドで入れた変数と、ヒアドキュメント・`echo`・`printf` で書いたファイルは読みます。
- エディタやスクリプトなど、ゲートが読めない方法で書いた commit の署名は、`git push` のときにだけ見つかります。push はコマンド全体が動く前の commit で判定します。そのため、同じコマンドの中で署名付きの commit を作って push すると見つからず、`git commit --amend && git push` は push を別のコマンドに分けるまで止まります。`.claude/settings.local.json`、`gh pr create --fill` が写す commit メッセージ、MCP ツールが作る commit は見ません。
- 画面部品の wrapper について書いた文も `wrapper の` に当たります。`` `CardWrapper` の`` のように部品の名前で書いてください。

## wrapper のチェックを書く

wrapper の `./guardrails/scope{1..4}*/` に実行可能なチェックを置きます。渡される環境変数は `./scripts/guardrail-runner.sh --help` にあります。チェックは `"$GUARDRAIL_HELPERS"` を source すると次のヘルパーを使えます（このリポジトリに入っているので `git pull` で更新されます）。

- `guardrail_finding <rule> <path> <key> <message>`：指摘を1件報告し、`./guardrails/exceptions.yaml` の例外に当たれば 0、当たらなければ 1 を返します。違反のときは message と key を表示します。key は行番号ではなく指摘の内容（例: 違反した行の本文）から作り、行がずれても変わらないようにします。例外に当たる条件は、`rule` と `path` が完全一致し、`reason`・`approved_by`・期限内の `expires` がそろっていることです。`match` のない例外はファイル全体に効きます。`match:` と `max:`（必ずセット、`max` は1以上の整数）を書いた例外は、key が `match` を含む指摘（大文字小文字を区別する部分一致。ワイルドカードや正規表現は使えません）だけに、最大 `max` 件まで効きます。それを超えると runner が失敗します。全チェックのあと、path が今回の差分にあるのにどの指摘にも当たらなかった `match` つき例外を runner が WARN で知らせます（`--scope all` のときだけ）。`exceptions.yaml` は全ブランチで共有されるので、失敗にはしません。
- `guardrail_excepted <rule> <path>`：`./guardrails/exceptions.yaml` に rule と path が完全一致し、`match` がなく、`reason`・`approved_by`・期限内の `expires` がそろった項目があれば成功します。組み込みの `cleanliness-gate` の例外と同じ基準です。
- `guardrail_ratchet <name> <count> [<違反リストのファイル>]`：Scope 4 のラチェットです。merge-base ごとの baseline より件数が増えると失敗し、ファイルを渡すと増えた違反を表示します。件数 0 は常に成功します（Strict 0）。baseline が無いと、人が `--update-baseline` で今の件数を記録するまで失敗します。
- `guardrail_diff_matches [--added|--removed] [--path <pathspec>]... <ERE>`：merge-base からの差分（未追跡のファイルを含む）の行に拡張正規表現が当たれば 0、当たらなければ 1、`git` が失敗すれば 2 を返します。`git diff | grep -q` の代わりに使ってください。`set -o pipefail` の下では `grep` が早く終わると一致が『一致なし』に化けます。

チェックは通れば 0、このマシンでは走らせられなかったとき（ツールチェーンや Docker がない）は 75 で終わります。runner は 75 を `not checked` として PASS とも requires の SKIP とも別に数え、チェックの出力の最後の数行と一緒に WARN を出します。`--fail-unchecked` か `GUARDRAIL_FAIL_UNCHECKED=1` で FAIL になります。どちらも付けなければ、ゲートは `not checked` のチェックがあっても `git push` と `gh pr create` を通し、WARN も見せません。それ以外の終了コードは FAIL です。runner は各チェックの所要時間を表示し、`./artifacts/guardrail-timings.tsv` に追記します。Go のコードに対するチェック（`go test -overlay` で走らせる wrapper のテストを含む）は [`docs/wrapper-checks-go.ja.md`](./docs/wrapper-checks-go.ja.md) を読んでください。

まだ全ブランチに入っていない製品コードを前提にするチェック（例: ブランチ上の機能のテスト）は、その前提を待てます。`exceptions.yaml` に `requires` のエントリを書きます。`rule` はチェックのファイル名から拡張子を除いたもの、項目は `- file: "<path>"` と `- grep: { path: "<path>", text: "<固定文字列>" }`（すべてそろう必要があります。`grep` の2つの値はダブルクォートで囲み、ワイルドカードは使えません）、それに `reason`・`approved_by`・`expires` を書きます。対象にすべての項目がそろうまで runner はそのチェックを SKIP し、要約に件数（`N skipped by requires`）を出します。merge-base にはあるのに対象にない項目は、このブランチが消したか名前を変えたので、SKIP せず FAIL にします。書式の誤り・項目の不足・期限切れのエントリは runner を失敗させます。すべての項目がそろうとチェックは通常どおり動きます。項目が merge-base にもすべてそろったら機能はマージ済みなので、runner がエントリは未使用だと WARN で知らせます。そのとき削除してください。機能ブランチ自身（とその上に積んだPR）では WARN を出さずに動かします。main 起点の他のブランチはまだそのエントリを必要とするからです。

新しい wrapper には無効な見本が1つずつ入ります（`guardrails/scope1-diff/example-no-raw-sql.sh` と `guardrails/scope4-invariants/example-todo-ratchet.sh`）。`chmod +x` で有効になります。ファイル全体ではなく指摘1件だけを許すときは、テンプレートの `exceptions.yaml` にある `match:` の例を写してください。見本は wrapper のものなので `install.sh --wrapper` は同期しません。

## レシピ

[`recipes/`](./recipes/README.ja.md) には、一部のチームにだけある決まり（例：PR を draft で作る、[`recipes/draft-pr/`](./recipes/draft-pr/README.ja.md)）を守らせる任意のガードレールを置いています。全 wrapper 共通のルールではないので、`install.sh` は入れません。使う wrapper に README の手順でコピーすると、それ以降はその wrapper のものになります。

## `pstack-claude` のアップデート手順

`dark-factory` の checkout の直下で実行します。

```bash
claude plugin update pstack@pstack-claude
./apps/pstack-out-of-tree/scripts/install.sh --check-only
```

上流の playbook 文言が変わっていた場合、`check-playbooks.mjs` がアンカー不一致の行を明示してエラー終了するので、該当する `playbooks/wrapper-*.md` だけ修正すれば安全に追従できます。

`check-playbooks.mjs` が見つからないときや、`--wrapper` で渡した wrapper に playbook が1つもないとき、`--check-only` は何も検証できません。そのときは、足りないものと次に実行するコマンドを stderr に出し、終了コード 1 で終わります。

設計方針（制約 A〜D・4スコープガードレール・並列 worktree 時の共有状態ルール）の詳細は [`CUSTOMIZATION_POLICY.md`](./CUSTOMIZATION_POLICY.md) を参照してください。
