# スキル

> [English (`README.md`)](./README.md) | **日本語 (`README.ja.md`)**

コーディングエージェント用のスキルです。このリポジトリの Claude Code 用 marketplace `agent-toolkit` に、プラグインにまとめて載せています。ここのフォルダ1つが1つのプラグインで、スキルは `skills/<プラグイン>/skills/<名前>/` にあります。開発用のスキルは、すべて `mstack` プラグインに入れます。ほかの用途のスキルは、隣に新しいプラグインのフォルダを作って入れます。

| プラグイン | スキル | すること |
|------------|--------|----------|
| `mstack` | [`capture`](./mstack/skills/capture/) | `/mstack:capture` で、動いているアプリの画面を、操作の動画、スクリーンショット、修正前後の比較にします。PR の作業中なら、自分で確かめてから、確認を待たずに PR の説明に付けます。「付けないで」と言えば、手元に残すだけにします。打ったときだけ動きます。 |
| `mstack` | [`pr-summary`](./mstack/skills/pr-summary/) | `/mstack:pr-summary` で、自分が出した open の PR を全部、何を待っているかで分け、積み上げは下から順に、1本ずつ1行の状況つきで並べます。今いるリポジトリか、`--repo OWNER/NAME` で指定したリポジトリを読み、GitHub には書きません。打ったときだけ動きます。 |

## 入れ方

`<owner>` を、このリポジトリがある GitHub のアカウント名に替えて実行します。

```bash
claude plugin marketplace add <owner>/agent-toolkit --scope user
claude plugin install mstack@agent-toolkit --scope user
```

新しいセッションを開き、`/mstack:capture` か `/mstack:pr-summary` と打ちます。

使う人に合わせて範囲を選び、2つのコマンドに同じ `--scope` を付けます。

| `--scope` | 使える人と場所 | 書かれる場所 |
|-----------|----------------|--------------|
| `user` | 自分。全部のリポジトリ | `~/.claude/settings.json` |
| `project` | そのリポジトリで作業する全員 | `.claude/settings.json`（コミットして共有する） |
| `local` | 自分。そのリポジトリだけ | `.claude/settings.local.json` |

`project` と `local` は、そのリポジトリの直下で実行します。`project` では、ほかの人も、clone ごとに同じ2つのコマンドを1回実行します。

このリポジトリが private の間は、読む権限がある GitHub のログインが要ります。`gh auth login` のあと、`gh auth setup-git` を実行します。

`/mstack:capture` には、Node.js 18 以上と、Google Chrome か Playwright の Chromium が要ります。Playwright がなければ、最初の実行で `~/.cache/agent-toolkit/capture` に入れるコマンドを表示します。動画を PR に付けるには `gh` 2.99.0 以上が要ります。

`/mstack:pr-summary` には、Node.js 18.11 以上と、そのリポジトリを読めるアカウントで `gh auth login` した `gh` が要ります。

## 更新のしかた

このリポジトリのコミットごとに、新しい版になります。入れたときと同じ範囲で取り込み、新しいセッションを開きます。

```bash
claude plugin marketplace update agent-toolkit
claude plugin update mstack@agent-toolkit --scope user
```

自動更新は、初めはオフです。オンにするには、`/plugin` を開き、**Marketplaces** から `agent-toolkit` を選び、自動更新（auto-update）を有効にします。

## 外し方

入れたときと同じ範囲で外します。`project` では `.claude/settings.json` から消えるので、それをコミットすると全員から外れます。

```bash
claude plugin uninstall mstack@agent-toolkit --scope user
claude plugin marketplace remove agent-toolkit --scope user
rm -rf ~/.cache/agent-toolkit/capture
```

## ほかのエージェント

スキルは Agent Skills の形式なので、Codex、Antigravity、Grok Build、OpenCode でも読めます。cursor.com にある Cursor のエージェントと CLI の説明は、今は Grok Build に移っています。このリポジトリを clone し、スキルのフォルダを、エージェントが読むフォルダにリンクします。

```bash
git clone https://github.com/<owner>/agent-toolkit.git ~/agent-toolkit
mkdir -p ~/.agents/skills
for s in capture pr-summary; do
  ln -s ~/agent-toolkit/skills/mstack/skills/$s ~/.agents/skills/$s
done
```

Codex、Grok Build、OpenCode は、どれも `~/.agents/skills/` を読みます。Antigravity では、代わりに `~/.gemini/config/skills/` にリンクします。1つのリポジトリの全員で使うなら、スキルのフォルダをそのリポジトリの `.agents/skills/` にコピーしてコミットします。リンクしたスキルが出てこなければ、フォルダをコピーします。上に書いた Node.js と `gh` は、ここでも要ります。

| エージェント | 自分。全部のリポジトリ | 1つのリポジトリ | 起動のしかた |
|--------------|------------------------|-----------------|--------------|
| [Codex](https://learn.chatgpt.com/docs/build-skills) | `~/.agents/skills/` | `.agents/skills/` | `$capture` |
| [Antigravity](https://antigravity.google/docs/skills) | `~/.gemini/config/skills/` | `.agents/skills/` | `/capture` |
| [Grok Build](https://docs.grok.com/build/agents-window/skills) | `~/.agents/skills/` | `.agents/skills/`（デスクトップアプリ）、`.grok/skills/`（`grok` CLI） | `/capture` |
| [OpenCode](https://opencode.ai/docs/skills/) | `~/.agents/skills/` | `.agents/skills/` | `@capture` |

更新するには、`git -C ~/agent-toolkit pull` を実行し、新しいセッションを開きます。フォルダをコピーした場合は、もう一度コピーします。

これらのエージェントは、スキルの中の `$ARGUMENTS` を置き換えません。`/pr-summary --repo OWNER/NAME` のように、したいことをスキル名と同じメッセージに書きます。Codex と Antigravity は `disable-model-invocation` を無視するので、依頼がスキルの説明に合えば、エージェントが自分でスキルを起動することがあります。Grok Build と OpenCode は、この設定に従います。

## アプリごとの設定

アプリの起動、ログインの代役、テスト用データは、そのアプリのリポジトリの `.agents/capture.md` に書きます。[`mstack/skills/capture/app-template.md`](./mstack/skills/capture/app-template.md) を写して使います。
