# dark-factory

> [English (`README.md`)](./README.md) | **日本語 (`README.ja.md`)**

[![check](https://github.com/kousaku-maron/dark-factory/actions/workflows/check.yml/badge.svg)](https://github.com/kousaku-maron/dark-factory/actions/workflows/check.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](./LICENSE)

**AI がチケットから PR を作り、検証して直す。人は届いた PR を見て、マージするかを決める。**

工場の中では、Orca のボットが、時刻が来るたびに自分のチケットと PR を見て、することがあれば AI の worker を起こします。人はラインの中で作業しません。のぞき窓から PR を調べ、ボットが聞いてきたことに答え、出荷するものを選びます。

部品は1つずつ入れて使えます。入れた直後の Automation は、すべて止まっています。

## 流れ

```mermaid
flowchart LR
  ticket[("チケット<br/>Notion")]
  ship(["人<br/>判断とマージ"])
  subgraph line["作業ライン（AI）"]
    direction LR
    aero["aerosmith<br/>PR を作る"]
    pr["自分の open な PR"]
    moody["moody-blues<br/>検証する"]
    crazy["crazy-diamond<br/>直して push する"]
    harvest["harvest<br/>チケットと PR を<br/>突き合わせる"]
  end
  ticket --> aero -->|draft PR| pr
  pr --> moody -.->|設定すると<br/>指摘を渡す| crazy
  pr -->|CI の失敗<br/>コメント<br/>コンフリクト| crazy -->|push| pr
  ticket <--> harvest
  pr --- harvest
  pr -->|のぞき窓| ship
  aero & moody & crazy & harvest -.->|Needs you| ship
  ship ==>|マージ| main[("main")]
```

点線の「Needs you」は、ボットが判断を求めて、Orca の item を人に回すところです。moody-blues の指摘を crazy-diamond に渡すには、crazy-diamond の [`verifier_artifacts_dir`](./orca/automations/crazy-diamond/README.ja.md#設定) に、moody-blues が検証結果を置くフォルダを書きます。

## 部品

**作業ライン**: Orca のボットに入れる Automation です。

| 部品 | すること | 外に書くもの |
|---|---|---|
| [`aerosmith`](./orca/automations/aerosmith/README.ja.md) | 自分に割り当てられた Notion のチケットから draft PR を作る | GitHub のブランチと PR、チケット本文への追記 |
| [`moody-blues`](./orca/automations/moody-blues/README.ja.md) | 自分の open な PR を別の AI に検証させ、結果を残す | 既定では何も書かない。設定すると PR にレポート |
| [`crazy-diamond`](./orca/automations/crazy-diamond/README.ja.md) | コンフリクト、CI の失敗、コメントを直して push する | PR と、その上に積んだ自分の PR のブランチ、返信の下書き、リアクション。設定するとコメントとレポート |
| [`harvest`](./orca/automations/harvest/README.ja.md) | チケットと issue・PR の食い違いを見つける | 許したときだけ、チケットのステータスとリンク |

**のぞき窓と操作盤**: 人が PR を調べ、設定を変える道具です。

| 部品 | すること |
|---|---|
| [Review Desk](./apps/vscode-extension-review-desk/README.ja.md) | そのマシンに worktree がある自分の open な PR を並べ、VS Code で開いて調べ、AI に渡す直しのメモを書く。返信とマージは GitHub でする |
| [`mstack`](./plugins/README.ja.md) の `capture`、`pr-summary`、`add-pr-supplements` | 画面の証拠を撮る、自分の PR を状況つきで並べる、レビュアー向けの補足を書く |
| [`bot-config`](./orca/plugins/bot-config/README.ja.md) | worker のモデル（全ボット共通か、ボットごと）と、Automation の設定を、Orca の画面で直す |

**人が AI と作業するとき**: [`pstack-out-of-tree`](#pstack-out-of-tree) は、pstack の設定を置いていないリポジトリでも、pstack を使えるようにします。

**ほかの道具**: ラインとはつながっていません。

| 部品 | すること |
|---|---|
| [`hierophant-green`](./orca/automations/hierophant-green/README.ja.md) | 登録した Slack のスレッドに、期限まで自分の名前で答える。投稿の前に確認はない |
| [`bot-network`](./apps/bot-network/README.ja.md) | ベンダーの違う Bot が頼み事と返事をやり取りする、小さな Cloudflare Worker |
| [`mstack`](./plugins/README.ja.md) の `openai-image`、`nano-banana`、`x-read`、`add-formal-verification-oracle` | 画像を作る、X の投稿を読む、TLA+ のモデルをテストの判定役にする |

## 人が決めること

- **マージ。** どの Automation にも、PR をマージするコードはありません。aerosmith、moody-blues、crazy-diamond の worker には、指示でも禁じています。ただし、指示は機械の鍵ではありません。確実に止めるには、GitHub の ruleset を使います。
- **draft を ready にすること。** aerosmith は PR を draft で開きます。crazy-diamond には、ready にすることと、レビューのスレッドを解決済みにすることを禁じています。
- **Needs you で届く質問。**
  - `aerosmith`: 目的が分からないチケットと、開いている PR に足すかどうか。
  - `moody-blues`: 検証が `fail` のとき、直すか、そのまま受け入れるか。
  - `crazy-diamond`: 方針を決めるコメント、直す回数の上限、止まった worker。`blocking` の指摘を見送れるのは人だけです。
  - `harvest`: 食い違いのうち、自動で直すと決めていないもの。

次のことは、有効にすると聞かずに進みます。draft PR を作る、自分の PR のブランチに push する、チケットに追記する、人の同意のコメントにリアクションを付ける。

## 動かし始める

必要なものは、Linux か WSL2、Orca とそこで作ったボット、`gh auth login` した `gh`、Python 3 です。Notion を読む aerosmith と harvest には、Notion をつないだ Codex も要ります。moody-blues の検証には [pstack](https://github.com/michael-denyer/pstack-claude) が、aerosmith の worker が画面を記録するには [`mstack`](./plugins/README.ja.md#入れ方) の `capture` が要ります。

先にこのリポジトリを clone します。

```bash
git clone https://github.com/kousaku-maron/dark-factory.git
```

外に書くものが少ない順に入れると、動きを確かめながら進められます。

1. `moody-blues`: 既定では GitHub に何も書きません。
2. `crazy-diamond`: PR のブランチに push します。
3. `harvest`: 設定の例は、ステータスを書く前に聞くようになっています。
4. `aerosmith`: PR を作ります。

それぞれ [`install.sh` で入れ](./orca/README.ja.md#automation-を入れる)、precheck を手で動かして確かめてから有効にします。最初の実行は、今あるチケットや PR を記録するだけです。aerosmith だけは、[最初の記録](./orca/automations/aerosmith/README.ja.md#設定)を自分で作るまで進みません。

## pstack-out-of-tree

[`pstack-out-of-tree`](./apps/pstack-out-of-tree/README.ja.md) は、[pstack](https://github.com/michael-denyer/pstack-claude) の設定を置いていないリポジトリでも、pstack を使えるようにします。自分専用の wrapper リポジトリを作り、その中に対象のリポジトリを clone します。`AGENTS.md`、playbook、フック、自分のチェックは wrapper に置くので、対象のリポジトリのコミットには入りません。

2つのものからできています。

- **共通で呼ばれる本体。** ゲート、guardrail runner、playbook です。1つの checkout に置き、すべての wrapper が `~/.config/pstack-out-of-tree` のリンクから同じものを使います。pull すれば、すべての wrapper に届きます。
- **コピーされる雛形。** `wrapper-template/` は、wrapper を作るときに写され、その後は wrapper のファイルになります。雛形の変更は、`install.sh --wrapper` をもう一度動かすと、管理している部分にだけ届きます。

ゲートは、`git push` と `gh pr create` の前にチェックを動かします。`gh pr merge`、MCP のマージツール、force push の前には、人に確認します。コマンドを文字列として読むので、[すり抜ける道があります](./apps/pstack-out-of-tree/README.ja.md#pr-と-issue-の文)。たとえば、`gh api` でのマージは止めません。

効くのは、wrapper の中で起動したエージェントだけです。Automation は、既定では wrapper の外で worker を起こすので、その worker には効きません。

入れるには、git と Node.js と、このリポジトリの clone が要ります。入れ方は[クイックスタート](./apps/pstack-out-of-tree/README.ja.md#クイックスタート)にあります。

## 開発と参考

このリポジトリそのものを開発するときは、[CONTRIBUTING.ja.md](./CONTRIBUTING.ja.md) を読んでください。

[posaune0423/pstack-orca](https://github.com/posaune0423/pstack-orca) は、pstack のスキルと Orca の bot のテンプレートを、Orca 向けにまとめたリポジトリです。`orca/` に bot を書く前に、完成した bot の構成を見る手本になります。
