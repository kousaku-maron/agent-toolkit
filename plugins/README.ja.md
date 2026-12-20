# スキル

> [English (`README.md`)](./README.md) | **日本語 (`README.ja.md`)**

コーディングエージェント用のスキルです。このリポジトリのプラグイン marketplace `agent-toolkit` に、プラグインにまとめて載せています。ここのフォルダ1つが1つのプラグインで、スキルは `plugins/<プラグイン>/skills/<名前>/` にあります。開発用のスキルは、すべて `mstack` プラグインに入れます。ほかの用途のスキルは、隣に新しいプラグインのフォルダを作って入れます。

| プラグイン | スキル | すること |
|------------|--------|----------|
| `mstack` | [`capture`](./mstack/skills/capture/) | 動いているアプリの画面を、操作の動画、スクリーンショット、修正前後の比較にします。PR の作業中なら、自分で確かめてから、確認を待たずに PR の説明に付けます。「付けないで」と言えば、手元に残すだけにします。 |
| `mstack` | [`pr-summary`](./mstack/skills/pr-summary/) | 自分が出した open の PR を全部、何を待っているかで分け、積み上げは下から順に、1本ずつ1行の状況つきで並べます。今いるリポジトリか、`--repo OWNER/NAME` で指定したリポジトリを読み、GitHub には書きません。 |
| `mstack` | [`add-pr-supplements`](./mstack/skills/add-pr-supplements/) | PR の会話欄に、レビュアー向けの補足コメントを話題ごとに書きます。変更のきっかけと何をしたかを伝えます。前回の補足より後のコミットだけを扱い、PR にすでにある説明は繰り返しません。差分、コミット、コメントに加えて、見つかればそのブランチの Claude Code と Codex のセッションと、PR に結びついた Orca のアイテムを読みます。既定では下書きを出すだけで、プロジェクトの設定にあるときだけ投稿します。 |
| `mstack` | [`add-formal-verification-oracle`](./mstack/skills/add-formal-verification-oracle/) | pstack の `/create-formal-verification-skill` が書いた TLA+ のモデルを、実際のコードの判定役（テストオラクル）にします。コードをランダムな手順で動かし、1手ずつモデルの言葉で記録して、同じ手順がモデルでも起こりうるかを TLC に判定させるテストを書きます。わざと壊したコードでそのテストが落ちることも確かめ、差分をコードのバグ・古いモデル・記録の誤りに分け、モデルの反例をコードのテストに落とします。製品のコードとモデルは変えません。 |
| `mstack` | [`openai-image`](./mstack/skills/openai-image/) | OpenAI の画像 API で、文章から画像を作るか、手元の画像を直して、PNG で保存します。ファイルを上書きすることはありません。 |
| `mstack` | [`nano-banana`](./mstack/skills/nano-banana/) | Gemini API の Nano Banana のモデルで、文章から画像を作るか、手元の画像を直して、PNG で保存します。ファイルを上書きすることはありません。 |
| `mstack` | [`x-read`](./mstack/skills/x-read/) | X（旧 Twitter）の投稿と、その後に続く同じ人のスレッド、X の記事の全文を、ログインも API キーもなしで読み、Markdown で返します。返信は求められたときだけ読みます。[x-post-reader](https://github.com/escape9th/x-post-reader)（MIT）と同じく公開ミラー API を通して読み、X に書き込むことはありません。 |

`x-read` のほかの `mstack` のスキルは、名前を指定して呼んだときだけ動きます。エージェントが自分で起動することはありません。`x-read` だけは、投稿の URL を貼ってその中身が要るときに、エージェントが自分で使います。使うときと使わないときは [`SKILL.md`](./mstack/skills/x-read/SKILL.md) にあります。

## 入れ方

どのエージェントでも、そのエージェント自身のプラグインのコマンドで `mstack` を入れます。使うエージェントの節を開きます。

<details>
<summary><strong>Claude Code</strong></summary>

```bash
claude plugin marketplace add kousaku-maron/agent-toolkit --scope user
claude plugin install mstack@agent-toolkit --scope user
```

新しいセッションを開き、`/mstack:capture` や `/mstack:openai-image` のように、`/mstack:` に続けてスキル名を打ちます。

使う人に合わせて範囲を選び、2つのコマンドに同じ `--scope` を付けます。

| `--scope` | 使える人と場所 | 書かれる場所 |
|-----------|----------------|--------------|
| `user` | 自分。全部のリポジトリ | `~/.claude/settings.json` |
| `project` | そのリポジトリで作業する全員 | `.claude/settings.json`（コミットして共有する） |
| `local` | 自分。そのリポジトリだけ | `.claude/settings.local.json` |

`project` と `local` は、そのリポジトリの直下で実行します。`project` では、ほかの人も、clone ごとに同じ2つのコマンドを1回実行します。

このリポジトリのコミットごとに、新しい版になります。更新するには、入れたときと同じ範囲で次を実行し、新しいセッションを開きます。

```bash
claude plugin marketplace update agent-toolkit
claude plugin update mstack@agent-toolkit --scope user
```

自動更新は、初めはオフです。オンにするには、`/plugin` を開き、**Marketplaces** から `agent-toolkit` を選び、自動更新（auto-update）を有効にします。

外すときは、入れたときと同じ範囲で実行します。`project` では `.claude/settings.json` から消えるので、それをコミットすると全員から外れます。

```bash
claude plugin uninstall mstack@agent-toolkit --scope user
claude plugin marketplace remove agent-toolkit --scope user
```

</details>

<details>
<summary><strong>Codex</strong></summary>

```bash
codex plugin marketplace add kousaku-maron/agent-toolkit
codex plugin add mstack@agent-toolkit
```

新しいセッションを開きます。`$` に続けて `$capture` のようにスキル名を打ち、出てきた候補を選ぶと `$mstack:capture` が入ります。`x-read` のほかのスキルは、`$` で呼んだときだけ動きます。

更新するには、次を実行し、新しいセッションを開きます。

```bash
codex plugin marketplace upgrade agent-toolkit
codex plugin add mstack@agent-toolkit
```

外すには、次を実行します。

```bash
codex plugin remove mstack@agent-toolkit
codex plugin marketplace remove agent-toolkit
```

</details>

<details>
<summary><strong>Antigravity</strong></summary>

```bash
git clone https://github.com/kousaku-maron/agent-toolkit.git ~/agent-toolkit
agy plugin install ~/agent-toolkit/plugins/mstack
```

新しいセッションを開き、`/capture` や `/openai-image` のように、`/` に続けてスキル名を打ちます。

更新するには、`git -C ~/agent-toolkit pull` と `agy plugin uninstall mstack` を実行し、`agy plugin install` の行をもう一度実行します。

外すには、`agy plugin uninstall mstack` を実行します。

</details>

<details>
<summary><strong>Grok Build</strong></summary>

```bash
git clone https://github.com/kousaku-maron/agent-toolkit.git ~/agent-toolkit
grok plugin install ~/agent-toolkit/plugins/mstack --trust
grok plugin enable mstack
```

新しいセッションを開き、`/capture` や `/openai-image` のように、`/` に続けてスキル名を打ちます。

更新するには、Grok Build を終了し、`git -C ~/agent-toolkit pull` と `grok plugin uninstall mstack --keep-data` を実行してから、入れ方の最後の2行をもう一度実行します。フォルダから入れたプラグインは、`grok plugin update` では新しくなりません。

外すには、`grok plugin uninstall mstack` を実行します。

</details>

<details>
<summary><strong>OpenCode</strong></summary>

OpenCode 2 で次を実行します。

```bash
opencode plugin add 'github:kousaku-maron/agent-toolkit#main::path:plugins/mstack'
```

新しいセッションを開き、メッセージの中で `@mstack-capture` や `@mstack-openai-image` のように、`@mstack-` に続けてスキル名を書きます。

OpenCode は、起動したときと24時間ごとに新しい版を確かめます。すぐに更新するには、`opencode plugin update 'github:kousaku-maron/agent-toolkit#main::path:plugins/mstack'` を実行します。

外すには、`opencode plugin remove 'github:kousaku-maron/agent-toolkit#main::path:plugins/mstack'` を実行します。

</details>

Claude Code 以外では、`$mstack:pr-summary --repo OWNER/NAME` のように、したいことをスキル名と同じメッセージに書きます。

## 必要なもの

`capture` には、Node.js 18 以上と、Google Chrome か Playwright の Chromium が要ります。Playwright がなければ、最初の実行で `~/.cache/agent-toolkit/capture` に入れるコマンドを表示します。動画を mp4 のファイルにまとめる [Mediabunny](./mstack/skills/capture/vendor/mediabunny/SOURCE.md)（MPL-2.0）は、スキルに同梱しています。動画を PR に付けるには `gh` 2.99.0 以上が要ります。`mstack` を外すときは、`rm -rf ~/.cache/agent-toolkit/capture` も実行します。

`pr-summary` には、Node.js 18.11 以上と、そのリポジトリを読めるアカウントで `gh auth login` した `gh` が要ります。

`add-pr-supplements` には、Node.js 18.11 以上と、そのリポジトリを読めるアカウントで `gh auth login` した `gh` が要ります。投稿するなら、そのアカウントがコメントを書ける必要があります。Orca のアイテムは、`orca` コマンドが動くときだけ読みます。

`add-formal-verification-oracle` には、`/create-formal-verification-skill` が TLA+ のモデルで書いたスキルと、その中の TLC を動かすコマンドと、`java`（JDK 11 以上）が要ります。書いたテストは、そのリポジトリのテストのコマンドで動きます。

`openai-image` と `nano-banana` には、Node.js 18.11 以上と API キーが要ります。`openai-image` は `OPENAI_API_KEY` かファイル `~/.config/mstack/openai-api-key` から、`nano-banana` は `GEMINI_API_KEY` か `~/.config/mstack/gemini-api-key` からキーを読みます。キーをファイルに置くときは、`chmod 600` で自分だけが読めるようにします。実行するたびに、API の提供元がキーのアカウントに料金を請求します。

`x-read` には、Node.js 18.3 以上と、読むのに使う公開ミラー API に届くネットワークが要ります。

## アプリごとの設定

アプリの起動、ログインの代役、テスト用データは、そのアプリのリポジトリの `.agents/capture.md` に書きます。[`mstack/skills/capture/app-template.md`](./mstack/skills/capture/app-template.md) を写して使います。

## PR の補足の設定

`add-pr-supplements` は、プロジェクトの書き方の決まりを、エージェントを起動したフォルダのルートの `.agents/pr-supplements.md` か、`--config` で渡したファイルから読みます。pstack-out-of-tree の wrapper では、エージェントは wrapper のルートで起動するので、ファイルは wrapper に置きます。ファイルがなければ、PR と同じ言語で下書きを出します。

frontmatter には `mode` だけを書きます。`draft`（既定）は下書きを会話に出すだけで、GitHub には何も書きません。`post` は `gh` で投稿します。言語、口調、書き出し、避ける話題などは本文に書きます。架空のチームの例です。

```markdown
---
mode: draft
---

- 日本語の、です・ます調で書く。
- なぜ変えたかから書き、そのあと何をしたかを書く。
- 言い切りを和らげる。「すべて直した」ではなく、変更のねらいを書く。
- 社内のデプロイツールには触れない。レビュアーは使っていない。
```

どのプロジェクトでも、スキルはきっかけを先に、何をしたかを後に書き、きっかけにはリンクを付けます。きっかけは変更より前にあったものだけを使い、「以前は」と書くのは base のブランチにあったことだけです。PR にすでに説明がある話題は書きませんが、数えるのは、レビュアーが会話欄を上から読んで目に入る説明だけです。本文の折りたたみ（`<details>`）の中、解決済みか古くなった行コメントのスレッド、非表示にされたコメントにしかない説明は、設定ファイルの本文で変えない限り数えません。コードのコメントは、すでにある説明としては数えませんが、理由を探すときには読みます。補足に書く事実は、どれも記録か head のコードで確かめたものだけです。どの記録にも理由がない変更には補足を書かず、何が分からないかを添えて下書きとは別に一覧で出します。この一覧は投稿しません。

### どこまで書いたかの見分け方

補足の1行目は、head のコミットに固定したリンクだけです。自分の `gh` のアカウントが会話欄に書いた、1行目がこのリンクだけのコメントのうち最新のものが前回の補足で、次はそのコミットの後から書きます。rebase でそのコミットがなくなったときは、PR 全体をもう一度見て、前の補足で説明したことは書きません。ほかの目印は付けません。

### エージェントのセッション

ユーザーかエージェントの発言に PR の URL が出てくるセッション（ツールの出力にだけ出てくるものは数えません）と、そのリポジトリの clone（か、clone を中に持つ wrapper）で、PR のブランチで動いたかブランチ名が出てくるセッションから、ユーザーとエージェントの発言を読みます。

- Claude Code: `~/.claude/projects/*/*.jsonl`（`CLAUDE_CONFIG_DIR` があればその下）
- Codex: `~/.codex/sessions/` と `~/.codex/archived_sessions/` の下の `rollout-*.jsonl`（`CODEX_HOME` があればその下）。圧縮したもの（`.zst`）は読みません。

各セッションからは、PR、そのブランチ、変更したファイルのどれかが出てくる発言と、その前後 3 件ずつの発言を写します。どれも出てこないセッションからは、ユーザーの発言だけを写します。`add-pr-supplements` を起動したか、`supplements.mjs` を実行したか、その出力が出てくるターン（ユーザーの発言から次の発言まで）は、変更ではなく補足の話なので写しません。変更の理由が見つからないと決める前に、スキルは `supplements.mjs around` で、ツールの出力も含めたセッションの全文から、変更したファイルを探します。

Grok Build、OpenCode、Antigravity のセッションは読みません。発言の保存の形が、公式の資料に書かれていないためです。
