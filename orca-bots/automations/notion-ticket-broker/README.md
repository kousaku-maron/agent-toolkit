# notion-ticket-broker

Notion のカンバンで自分に割り当てられたチケットを、Orca Bot が受け取って進める Automation。

- precheck（AI を使わない）が定期的にカンバンを見て、新しいチケットと、作業中のチケットの変化を探す。
- 見つかったときだけ Automation のエージェントが起き、`skills/notion-ticket-broker/SKILL.md` に従って、分類、確認、再現、修正、draft PR まで進める。
- 結論はチケットに1回だけコメントする。

Notion には Codex の Notion 連携で、モデルを動かさずに接続する（`../../lib/codex_connector`）。呼べるのは `notion.fetch`、`notion.query-data-sources`、`notion.notion-get-version-changes`、`notion.notion-create-comment` だけ。コメントは処理中のチケットに1回だけ書ける。

## 必要なもの

- Python 3（標準ライブラリだけを使う）
- Codex CLI。ボットが使う `CODEX_HOME` でログインし、Notion を連携しておく。
- Orca の CLI（`orca`）と、GitHub の CLI（`gh`）

## インストール

ボットのホームを渡して実行する。

```bash
orca-bots/automations/notion-ticket-broker/install.sh ~/.orca/bots/<bot>
```

- `<bot home>/skills/notion-ticket-broker` と `<bot home>/scripts/notion-ticket-broker` に、このフォルダへのリンクを作る。
- `<bot home>/config/notion-ticket-broker.yaml` がなければ、`config.example.yaml` をコピーする。
- 何度実行しても同じ結果になる。リンク以外のファイルがすでにある場所には書かない。

## 設定

`<bot home>/config/notion-ticket-broker.yaml` を書き換える。項目の意味は `config.example.yaml` のコメントにある。

Codex の連携の名前とワークスペースは、次のコマンドで確かめる。

```bash
cd ~/.orca/bots/<bot>
python3 scripts/notion-ticket-broker/notion_codex_adapter.py --home . raw links notion
```

確かめたら、precheck を手で実行する。

```bash
python3 scripts/notion-ticket-broker/precheck.py --home .
```

| 終了コード | 意味 |
|---|---|
| 0 | `state/notion-ticket-broker/pending.json` を書いた |
| 1 | やることがない、または実行中 |
| 10 | 設定の誤り |
| 11 | Codex の Notion 連携がない、名前かワークスペースが違う |
| 12 | データソースにプロパティがない、または型が違う |
| 13 | adapter か Codex の失敗 |

10 以上で止まったときは、理由が `state/notion-ticket-broker/stop.json` に残る。

## Automation に登録する

ボットのチャットで動く Automation を作る。precheck は Codex を数回起動するので、時間の上限を 120 秒にする。

```bash
orca automations create --bot <bot> --name "Notion のチケットを進める" \
  --trigger "*/30 * * * *" \
  --precheck "$HOME/.orca/bots/<bot>/scripts/notion-ticket-broker/automation-precheck.sh $HOME/.orca/bots/<bot>" \
  --precheck-timeout 120 \
  --prompt "/notion-ticket-broker"
```

`automation-precheck.sh` は、やることがあるときと、新しく止まったときだけエージェントを起こす。止まった理由はエージェントが1回だけオーナーに伝える。同じ理由で止まっている間は起こさない。

## adapter を差し替える

`adapter` に実行ファイルのパス（ボットのホームからの相対パスでもよい）を書くと、同梱の Codex 版の代わりに使う。`<adapter> --home DIR <op>` の形で呼び、入力は標準入力の JSON、結果は標準出力の JSON。

| op | 入力 | 結果 |
|---|---|---|
| `accounts` | なし | `{"accounts": [{"name", "workspace"}]}` |
| `schema` | なし | `{"properties": {名前: 型}}` |
| `query` | なし | `{"tickets": [チケット]}`（担当がオーナーで、除外しない状態のもの） |
| `get` | `{"ids": [...]}` | `{"tickets": [チケット + "in_data_source"]}`、ないページは `{"id", "missing": true}` |
| `fetch` | `{"id"}` | `{"text"}`（本文） |
| `history` | `{"id", "since"?}` | `{"text"}`（変更履歴） |
| `comment` | `{"id", "text"}` | `{"ok": true}` |

チケットは `{"id", "url", "title", "status", "assignees"}`。`id` は32桁の16進数、`assignees` はユーザーの UUID の配列。失敗は終了コード 1 と `{"error": {"kind", "message"}}`、断ったときは終了コード 3 と `kind: "refused"`。`kind: "account"` は precheck の 11、それ以外は 13 になる。

## テスト

```bash
./dev/test-notion-ticket-broker.sh
```

本物の Codex と Notion は使わない。`tests/fake_codex.py` が Codex の app-server の代わりをする。
