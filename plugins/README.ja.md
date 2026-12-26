# スキル

> [English (`README.md`)](./README.md) | **日本語 (`README.ja.md`)**

コーディングエージェント用のスキルです。`mstack` プラグインにまとめて、このリポジトリの marketplace `dark-factory` に載せています。どのリポジトリからも使えます。

| スキル | すること |
|--------|----------|
| [`capture`](./mstack/skills/capture/) | 動いているアプリの画面を、操作の動画、スクリーンショット、修正前後の比較にする。PR の作業中なら、確認を待たずに PR の説明に付ける。「付けないで」と言えば、手元に残すだけにする |
| [`pr-summary`](./mstack/skills/pr-summary/) | 自分が出した open の PR を、何を待っているかで分け、1本ずつ1行の状況つきで並べる。GitHub には書かない |
| [`add-pr-supplements`](./mstack/skills/add-pr-supplements/) | 変更のきっかけと何をしたかを、レビュアー向けに PR の会話欄へ話題ごとに書く。既定では下書きを出すだけで、投稿は設定したときだけ |
| [`add-formal-verification-oracle`](./mstack/skills/add-formal-verification-oracle/) | pstack の `/create-formal-verification-skill` が書いた TLA+ のモデルを、実際のコードのテストの判定役にする。製品のコードとモデルは変えない |
| [`openai-image`](./mstack/skills/openai-image/) | OpenAI の画像 API で画像を作るか直し、PNG で保存する。上書きはしない |
| [`nano-banana`](./mstack/skills/nano-banana/) | Gemini API の Nano Banana のモデルで画像を作るか直し、PNG で保存する。上書きはしない |
| [`x-read`](./mstack/skills/x-read/) | X（旧 Twitter）の投稿、続きのスレッド、X の記事を、ログインなしで読んで Markdown で返す。公開ミラー API を通して読み、X には書き込まない |

`x-read` のほかのスキルは、名前を指定して呼んだときだけ動きます。`x-read` だけは、投稿の URL を貼ってその中身が要るときに、エージェントが自分で使います。

このフォルダの中の1つのフォルダが、1つのプラグインです。開発用のスキルは `mstack` に、ほかの用途のスキルは隣の新しいフォルダに入れます。[`orca/plugins/`](../orca/plugins/) は別のもので、Orca の画面に足すプラグインです。

## 入れ方

どのエージェントでも、そのエージェント自身のプラグインのコマンドで `mstack` を入れます。使うエージェントの節を開きます。

<details>
<summary><strong>Claude Code</strong></summary>

```bash
claude plugin marketplace add kousaku-maron/dark-factory --scope user
claude plugin install mstack@dark-factory --scope user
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
claude plugin marketplace update dark-factory
claude plugin update mstack@dark-factory --scope user
```

自動更新は、初めはオフです。オンにするには、`/plugin` を開き、**Marketplaces** から `dark-factory` を選び、自動更新（auto-update）を有効にします。

外すときは、入れたときと同じ範囲で実行します。`project` では `.claude/settings.json` から消えるので、それをコミットすると全員から外れます。

```bash
claude plugin uninstall mstack@dark-factory --scope user
claude plugin marketplace remove dark-factory --scope user
```

</details>

<details>
<summary><strong>Codex</strong></summary>

```bash
codex plugin marketplace add kousaku-maron/dark-factory
codex plugin add mstack@dark-factory
```

新しいセッションを開きます。`$` に続けて `$capture` のようにスキル名を打ち、出てきた候補を選ぶと `$mstack:capture` が入ります。`x-read` のほかのスキルは、`$` で呼んだときだけ動きます。

更新するには、次を実行し、新しいセッションを開きます。

```bash
codex plugin marketplace upgrade dark-factory
codex plugin add mstack@dark-factory
```

外すには、次を実行します。

```bash
codex plugin remove mstack@dark-factory
codex plugin marketplace remove dark-factory
```

</details>

<details>
<summary><strong>Antigravity</strong></summary>

```bash
git clone https://github.com/kousaku-maron/dark-factory.git ~/dark-factory
agy plugin install ~/dark-factory/plugins/mstack
```

新しいセッションを開き、`/capture` や `/openai-image` のように、`/` に続けてスキル名を打ちます。

更新するには、`git -C ~/dark-factory pull` と `agy plugin uninstall mstack` を実行し、`agy plugin install` の行をもう一度実行します。

外すには、`agy plugin uninstall mstack` を実行します。

</details>

<details>
<summary><strong>Grok Build</strong></summary>

```bash
git clone https://github.com/kousaku-maron/dark-factory.git ~/dark-factory
grok plugin install ~/dark-factory/plugins/mstack --trust
grok plugin enable mstack
```

新しいセッションを開き、`/capture` や `/openai-image` のように、`/` に続けてスキル名を打ちます。

更新するには、Grok Build を終了し、`git -C ~/dark-factory pull` と `grok plugin uninstall mstack --keep-data` を実行してから、入れ方の最後の2行をもう一度実行します。フォルダから入れたプラグインは、`grok plugin update` では新しくなりません。

外すには、`grok plugin uninstall mstack` を実行します。

</details>

<details>
<summary><strong>OpenCode</strong></summary>

OpenCode 2 で次を実行します。

```bash
opencode plugin add 'github:kousaku-maron/dark-factory#main::path:plugins/mstack'
```

新しいセッションを開き、メッセージの中で `@mstack-capture` や `@mstack-openai-image` のように、`@mstack-` に続けてスキル名を書きます。

OpenCode は、起動したときと24時間ごとに新しい版を確かめます。すぐに更新するには、`opencode plugin update 'github:kousaku-maron/dark-factory#main::path:plugins/mstack'` を実行します。

外すには、`opencode plugin remove 'github:kousaku-maron/dark-factory#main::path:plugins/mstack'` を実行します。

</details>

Claude Code 以外では、`$mstack:pr-summary --repo OWNER/NAME` のように、したいことをスキル名と同じメッセージに書きます。

## 必要なもの

`capture` には、Node.js 18 以上と、Google Chrome か Playwright の Chromium が要ります。Playwright がなければ、最初の実行で `~/.cache/mstack/capture` に入れるコマンドを表示します。動画を mp4 のファイルにまとめる [Mediabunny](./mstack/skills/capture/vendor/mediabunny/SOURCE.md)（MPL-2.0）は、スキルに同梱しています。動画を PR に付けるには `gh` 2.99.0 以上が要ります。`mstack` を外すときは、`rm -rf ~/.cache/mstack/capture` も実行します。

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

手元の記録も読みます。Claude Code（`~/.claude/projects/`）と Codex（`~/.codex/sessions/` と `~/.codex/archived_sessions/`）の、その PR に関わるセッションと、PR に結びついた Orca のアイテムです。変更の理由を探すためで、補足に引用はしません。理由が見つからない変更は、補足を書かずに一覧で出します。

何を補足にし、何を省くかは [`SKILL.md`](./mstack/skills/add-pr-supplements/SKILL.md) にあります。
