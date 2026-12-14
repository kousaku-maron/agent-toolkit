# samwise

> [English (`README.md`)](./README.md) | **日本語 (`README.ja.md`)**

コードベースの庭師。入ってくる PR や、頼まれたコードベースの雑草に気づき、抜いた雑草をすべてルールにして、二度と生えないようにする。何かを動かす前に必ず聞く。

posaune0423/pstack-orca から移植した。作者は Lauren Tan とされている。[NOTICE.md](../NOTICE.md) を参照。

## 受け取るもの

| 部品 | 場所 | 用途 |
|---|---|---|
| `SOUL.md`、`MEMORY.md` | このフォルダ | 人格と空の記憶。ホームにないときだけコピーする |
| `samwise-getting-started` | `skills/` | 最初の会話。手入れするリポジトリ、週 1 回の提案の曜日と時刻、今 1 回手入れするかを聞く。最初に読むスキル |
| `samwise-garden` | `skills/` | オーナーが承知したあとの、1 つのリポジトリへの 1 回の手入れ |

テンプレートに Automation はない。最初の会話で、オーナーが選んだ曜日と時刻に週 1 回の提案をする Automation を自分で作る。

## 必要なもの

- ボットのエージェントに入れた pstack-claude プラグイン。手入れでは `/correct`、`/no-comments`、`/no-prose`、`/create-verification-skill`、`/create-formal-verification-skill` を使う。
- Orca CLI（`orca`）と GitHub CLI（`gh`）。

## インストール

`bot.json` の `purpose` を使って Orca でボットを作り、次を実行する。

```bash
orca/bots/install.sh ~/.orca/bots/<bot> samwise --bot "<ボットの名前>"
```

手順とオプションは [../README.ja.md](../README.ja.md#テンプレートを入れる) にある。
