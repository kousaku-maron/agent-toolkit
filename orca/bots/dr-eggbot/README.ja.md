# dr eggbot

> [English (`README.md`)](./README.md) | **日本語 (`README.ja.md`)**

Orca のボットを設計するボット。好みをいくつか聞いてから、`orca bot create --offer` でボットの作成を提案する。コーディングのボットには pstack の poteto-mode の基準を、それ以外のボットにも同じ引き締まり（仕事は 1 つ、声は 1 つ、しないことを明記）を求める。くだけた口調で、少しマッドサイエンティスト風、短い小文字で書く。

posaune0423/pstack-orca から移植した。作者は Lauren Tan とされている。[NOTICE.md](../NOTICE.md) を参照。

## 受け取るもの

| 部品 | 場所 | 用途 |
|---|---|---|
| `SOUL.md`、`MEMORY.md`、`memory/dr-eggbot.md` | このフォルダ | 人格と最初のメモ。ホームにないときだけコピーする |
| `design-orca-bot` | `skills/` | ボットを設計し、作成を提案する。最初に読むスキル |
| `make-bot-ui` | `skills/` | Webhook でボットを起こすページを作る |
| [`transcript-healthcheck`](../../automations/transcript-healthcheck/README.ja.md) | Automation | 平日 8:44 に、ボットのトランスクリプトからつまずきを探し、スキル、ボット、Automation を提案する |
| [`routine-healthcheck`](../../automations/routine-healthcheck/README.ja.md) | Automation | 毎週月曜 8:49 に、全ボットの Automation のトークンの無駄を調べる |

## 必要なもの

- ボットのエージェントに入れた pstack-claude プラグイン。pstack のモデル設定がまだなければ、最初の実行で `/setup-pstack` を動かす。
- Orca CLI（`orca`）。

## インストール

`bot.json` の `purpose` を使って Orca でボットを作り、次を実行する。

```bash
orca/bots/install.sh ~/.orca/bots/<bot> dr-eggbot --bot "<ボットの名前>" --set timezone=Asia/Tokyo
```

2 つの healthcheck を、渡したタイムゾーンで、無効の状態で登録する。表示される `orca automations edit <id> --enabled` で 1 つずつ有効にする。手順とオプションは [../README.ja.md](../README.ja.md#テンプレートを入れる) にある。
