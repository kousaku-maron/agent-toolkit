# notion-ticket-broker

Notion のカンバンで自分に割り当てられたチケットを、Orca Bot が受け取って進める Automation。

- precheck（AI を使わない）が定期的にカンバンを見て、新しいチケットと、作業中のチケットの変化を探す。新しいチケットは全部拾って分類し、記録する。
- 見つかったときだけ Automation のエージェントが起き、`skills/notion-ticket-broker/SKILL.md` に従って、分類、確認、再現、修正、draft PR まで進める。
- 再現・修正の worker は同時に `max_parallel_workers` 個（既定 2）まで動かす。worker ごとに `/capture` がブラウザを立ち上げるので、マシンが重くならないように抑える。あふれたバグ・性能のチケットは「再現待ち」になり、worker が空いたら古い順に始める。
- Orca の item は、作業するチケットにだけ作る。要望は既定では聞かずに記録だけ残し、分類に迷うチケットの確認は1つの「確認待ち」item にまとめる。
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

確かめたら、基準線を記録する。

```bash
python3 scripts/notion-ticket-broker/precheck.py --home . --baseline
```

基準線は、今オーナーに割り当てられている対象チケットを全部「処理しないチケット」として記録する。ボットが拾うのは、このあとに現れたチケットだけになる。

- 基準線のチケットは、あとで担当やステータスが変わっても、新しいチケットとしては扱わない。
- `include` と `exclude` で外れていたチケットは基準線に入らない。あとで絞り込みに当たるようになったら、新しいチケットとして拾う。
- 何度実行してもよい。実行するたびに、まだ記録していない対象チケットを基準線に足す。記録済みのチケットは変えない。まとめて割り当てられたチケットを処理しないと決めたときにも使える。

基準線がなく、記録したチケットもないうちは、precheck は何も拾わずに終了コード 14 で止まる。

基準線を記録したら、precheck を手で実行する。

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
| 14 | 基準線がまだない（先に `--baseline` を実行する） |

10 以上で止まったときは、理由が `state/notion-ticket-broker/stop.json` に残る。

### 件数を抑える設定

| 設定 | 既定 | 意味 |
|---|---|---|
| `max_parallel_workers` | 2 | 同時に動かす再現・修正の worker の数。上限に達しているときのバグ・性能のチケットは「再現待ち」として記録し、worker が終わったら次の回に古い順に始める。`pending.json` の `workers` に、動いている数、待っている数、今始められる数が出る |
| `ask.feature_request.mode` | `skip` | `skip` は、要望と分類したチケットを `skipped` として記録するだけで、item も確認も Notion へのコメントも作らない。`digest` と `each` も選べる |
| `ask.unclear_category.mode` | `digest` | `digest` は、確認待ちのチケットに個別の item を作らず、1つの「確認待ち」item にまとめて聞く。`each` は、チケットごとに item を作って needs-you にする |
| `notion.include` | なし | プロパティ名ごとの値の一覧。書いたプロパティすべてで、一覧のどれかの値を持つチケットだけを拾う |
| `notion.exclude` | なし | プロパティ名ごとの値の一覧。どれかのプロパティで、一覧のどれかの値を持つチケットは拾わない |

`include` と `exclude` の値の `""` は空を表す。たとえば `exclude` に `Priority: [""]` を書くと、優先度が空のチケットを拾わない。プロパティ名がデータソースにないときは、precheck は終了コード 12 で止まる。

worker が終わらないまま止まったときは、`state.py mark <id> stopped` でそのチケットを止めると枠が空く。

エージェントが受け取ったのに、item も確認待ちも再現待ちもないまま作業中で残ったチケットは、終わらなかったものとして次の回にもう一度拾う。

ステータスが開発中やレビュー中で PR が付いているチケットは、オーナーに確認しない。ほかの人が直している、または既存の PR がある、という止める条件で扱う。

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
| `query` | なし | `{"tickets": [チケット]}`（担当がオーナーで、除外しない状態のもの。`include` と `exclude` は precheck が見る） |
| `get` | `{"ids": [...]}` | `{"tickets": [チケット + "in_data_source"]}`、ないページは `{"id", "missing": true}` |
| `fetch` | `{"id"}` | `{"text"}`（本文） |
| `history` | `{"id", "since"?}` | `{"text"}`（変更履歴） |
| `comment` | `{"id", "text"}` | `{"ok": true}` |

チケットは `{"id", "url", "title", "status", "assignees", "properties"}`。`id` は32桁の16進数、`assignees` はユーザーの UUID の配列。`properties` は `include` と `exclude` に書いたプロパティの値で、`{名前: [値]}`（空なら `[]`）。失敗は終了コード 1 と `{"error": {"kind", "message"}}`、断ったときは終了コード 3 と `kind: "refused"`。`kind: "account"` は precheck の 11、それ以外は 13 になる。

## テスト

```bash
./dev/test-notion-ticket-broker.sh
```

本物の Codex と Notion は使わない。`tests/fake_codex.py` が Codex の app-server の代わりをする。
