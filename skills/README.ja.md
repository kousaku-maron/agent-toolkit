# スキル

> [English (`README.md`)](./README.md) | **日本語 (`README.ja.md`)**

コーディングエージェント用のスキルです。1つずつが、このリポジトリの Claude Code 用 marketplace `agent-toolkit` に載ったプラグインです。

| スキル | すること |
|--------|----------|
| [`capture/`](./capture/) | `/capture` で、動いているアプリの画面を、操作の動画、スクリーンショット、修正前後の比較にします。PR の作業中なら、自分で確かめてから、確認を待たずに PR の説明に付けます。「付けないで」と言えば、手元に残すだけにします。打ったときだけ動きます。 |

## 入れ方

`<owner>` を、このリポジトリがある GitHub のアカウント名に替えて実行します。

```bash
claude plugin marketplace add <owner>/agent-toolkit --scope user
claude plugin install capture@agent-toolkit --scope user
```

新しいセッションを開き、`/capture` と打ちます。同じ名前のスキルがほかにあるときは、`/capture:capture` と打ちます。

使う人に合わせて範囲を選び、2つのコマンドに同じ `--scope` を付けます。

| `--scope` | 使える人と場所 | 書かれる場所 |
|-----------|----------------|--------------|
| `user` | 自分。全部のリポジトリ | `~/.claude/settings.json` |
| `project` | そのリポジトリで作業する全員 | `.claude/settings.json`（コミットして共有する） |
| `local` | 自分。そのリポジトリだけ | `.claude/settings.local.json` |

`project` と `local` は、そのリポジトリの直下で実行します。`project` では、ほかの人も、clone ごとに同じ2つのコマンドを1回実行します。

このリポジトリが private の間は、読む権限がある GitHub のログインが要ります。`gh auth login` のあと、`gh auth setup-git` を実行します。

`/capture` には、Node.js 18 以上と、Google Chrome か Playwright の Chromium が要ります。Playwright がなければ、最初の実行で `~/.cache/agent-toolkit/capture` に入れるコマンドを表示します。動画を PR に付けるには `gh` 2.99.0 以上が要ります。

ほかのエージェントでは、スキルのフォルダを、そのエージェントがスキルを読むフォルダにコピーします。エージェントが自分で起動しないようにする設定は、Claude Code で効きます。

## 更新のしかた

このリポジトリのコミットごとに、新しい版になります。入れたときと同じ範囲で取り込み、新しいセッションを開きます。

```bash
claude plugin marketplace update agent-toolkit
claude plugin update capture@agent-toolkit --scope user
```

自動更新は、初めはオフです。オンにするには、`/plugin` を開き、**Marketplaces** から `agent-toolkit` を選び、自動更新（auto-update）を有効にします。

## 外し方

入れたときと同じ範囲で外します。`project` では `.claude/settings.json` から消えるので、それをコミットすると全員から外れます。

```bash
claude plugin uninstall capture@agent-toolkit --scope user
claude plugin marketplace remove agent-toolkit --scope user
rm -rf ~/.cache/agent-toolkit/capture
```

## アプリごとの設定

アプリの起動、ログインの代役、テスト用データは、そのアプリのリポジトリの `.agents/capture.md` に書きます。[`capture/app-template.md`](./capture/app-template.md) を写して使います。
