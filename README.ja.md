# dark-factory

> [English (`README.md`)](./README.md) | **日本語 (`README.ja.md`)**

[![check](https://github.com/kousaku-maron/dark-factory/actions/workflows/check.yml/badge.svg)](https://github.com/kousaku-maron/dark-factory/actions/workflows/check.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](./LICENSE)

**自分用のコーディングエージェントの設定で、チームのリポジトリを開発する。その設定はチームのコミットに入れない。**

## pstack-out-of-tree

[`apps/pstack-out-of-tree/`](./apps/pstack-out-of-tree/README.ja.md) は、[michael-denyer/pstack-claude](https://github.com/michael-denyer/pstack-claude) を、自分専用の wrapper リポジトリからチームのリポジトリに対して使うためのフレームワークです。チームのリポジトリは wrapper の中にふつうに clone し、wrapper の git はそれを無視します。

- **自分の設定は wrapper に置きます。** 自分の `AGENTS.md`、playbook、ハーネスのフック、自分で書くチェックは wrapper にあります。wrapper を作るときに、チームのリポジトリの clone には何も書き込みません。
- **出す前に guardrail runner が変更を確かめます。** チームのリポジトリのコミットか作業ツリーに、`.agents/`、`.claude/skills/`、`todo.md` などの wrapper やエージェントのファイルがあると失敗します。`./guardrails/` に足したチェックもここで動きます。
- **エージェントの間違いを、手元を出る前にゲートが止めます。** Claude Code と[ゲートが対応するほかのハーネス](./apps/pstack-out-of-tree/README.ja.md#claude-code-以外のハーネス)では、`git push` と `gh pr create` の前に guardrail runner を動かし、`gh pr merge`、MCP のマージツール、force push は人が認めるまで止めます。チームのリポジトリが Claude の attribution をオフにしているときは、それを含むコミットと PR の説明を拒否します。`gh pr new` の前には runner を動かさず、`gh api` でのマージは止めません。ゲートはコマンドを文字列として読むので、[ほかにもすり抜ける道があります](./apps/pstack-out-of-tree/README.ja.md#pr-と-issue-の文)。

### クイックスタート

git、Node.js、Claude Code が必要です。macOS、Linux、WSL2 で次を実行します。

1. pstack-claude を入れます。ほかのハーネスでは[それぞれの入れ方](./apps/pstack-out-of-tree/README.ja.md#claude-code-以外のハーネス)に従ってください。

   ```bash
   claude plugin marketplace add michael-denyer/pstack-claude
   claude plugin install pstack@pstack-claude
   ```

2. このリポジトリを clone して、オーバーレイを入れます。スクリプトは `~/.config/pstack-out-of-tree` をオーバーレイにリンクし、その playbook が pstack の playbook と合うかを確かめます。

   ```bash
   git clone https://github.com/kousaku-maron/dark-factory.git
   cd dark-factory
   ./apps/pstack-out-of-tree/scripts/install.sh
   ```

3. チームのリポジトリを包む wrapper を作り、wrapper からエージェントを起動します。

   ```bash
   ./apps/pstack-out-of-tree/scripts/init-wrapper.sh ~/work/wrap-my-app my-app --clone git@github.com:<org>/my-app.git
   cd ~/work/wrap-my-app
   claude
   ```

次に、wrapper の `AGENTS.md` の `## Project Notes` にチームの決まりごとを書きます。ほかのハーネス、wrapper のチェック、アップデートは [pstack-out-of-tree の README](./apps/pstack-out-of-tree/README.ja.md) にあります。

## このリポジトリのほかの部品

それぞれ別々に入れます。1つだけでも使えます。

| フォルダ | 中身 | 最初に読むところ |
|----------|------|------------------|
| [`orca/`](./orca/README.ja.md) | Orca のボットが時刻やイベントで動かす Automation と、それを登録するインストーラー | [Automation を入れる](./orca/README.ja.md#automation-を入れる) |
| [`plugins/mstack/`](./plugins/README.ja.md) | `/mstack:capture` など、どのリポジトリからも使えるスキル | [入れ方](./plugins/README.ja.md#入れ方) |
| [`apps/vscode-extension-review-desk/`](./apps/vscode-extension-review-desk/README.ja.md) | 自分の開いている PR を VS Code のサイドバーに並べ、その worktree を開く拡張機能 | [入れ方](./apps/vscode-extension-review-desk/README.ja.md#ゲーミング-pc-の-vs-code-サーバーに入れる) |
| [`apps/bot-network/`](./apps/bot-network/README.ja.md) | ベンダーの違う Bot が頼み事と返事をやり取りする、小さな Cloudflare Worker | [使い始める](./apps/bot-network/README.ja.md#使い始める) |

## 向いている人

- pstack などの playbook やスキルを、それを使っていないチームのリポジトリでも使いたい人。
- `AGENTS.md`、`.claude/`、playbook などのエージェント用ファイルをコミットすることにチームが合意しておらず、まだ頼みたくない人。
- push の前に、エージェントのファイルと attribution がチームの履歴に入らないかを確かめたい人。

このリポジトリそのものを開発するときは [CONTRIBUTING.ja.md](./CONTRIBUTING.ja.md) を読んでください。

## 参考にしているリポジトリ

- [posaune0423/pstack-orca](https://github.com/posaune0423/pstack-orca): pstack のスキルと、bot を設計する bot や healthcheck の Automation などの Orca bot テンプレートを、Orca 向けにまとめたリポジトリ。`orca/` に bot を書く前に、完成した bot の構成を見る手本になります。
