# aerosmith

![レーダーで狙いを定めたプロペラ機が、光る 1 台のノートパソコンにチケットのカードをパラシュートで落としている](./assets/hero.webp)

> [English (`README.md`)](./README.md) | **日本語 (`README.ja.md`)**

Notion のカンバンで自分に割り当てられたチケットを、Orca Bot が受け取って進める Automation。

スタンドのエアロスミスが二酸化炭素レーダーで相手を見つけるように、自分のチケットを見つける。

- precheck（LLM を使わない）が定期的にカンバンを見て、新しいチケットと、作業中のチケットの変化を探す。新しいチケットには、ラベルを1つ付ける（[ラベル](#ラベル)）。
- やることがあるときだけ Automation のエージェントが起き、`skills/aerosmith/SKILL.md` に従って、ラベルの動きどおりに再現、修正、draft PR まで進める。
- 再現・修正の worker は同時に `max_parallel_workers` 個（既定 2）まで動かす。worker ごとに `/capture` がブラウザを立ち上げるので、マシンが重くならないように抑える。あふれたチケットは「再現待ち」になり、worker が空いたら古い順に始める。
- Orca の item は、worker を始めるチケットと precheck の停止にだけ作る。オーナーには分類を聞かない。
- worker の作業ごとに、チケットの本文の最後に見出しを1つ足し、再現・修正前後の画像や動画、PR のリンクを書く。元の本文は変えない。

Notion には Codex の Notion 連携で、モデルを動かさずに接続する（`../../lib/codex_connector`）。呼べるのは `notion.fetch`、`notion.query-data-sources`、`notion.notion-get-version-changes`、`notion.notion-update-page`、`notion.notion-create-file-upload` だけ。書き込みは、worker が動いている処理中のチケット1件の本文の最後への追記（`insert_content`）だけで、worker 1回につき1回まで。画像と動画（1つ 20 MiB まで、それ以外のファイルは断る）は `notion-create-file-upload` で Notion に上げて、追記の中に置く。ページやデータベースを動かすタグ（`<page>` など）を含む追記も断る。

## ラベル

新しいチケットには、設定の `labels` のどれか1つを付け、そのラベルの `action` で動きを決める。既定のラベルは4つ。

| ラベル | 意味 | action | 動き |
|---|---|---|---|
| `bug` | 不具合 | `fix` | 再現待ちに並べ、worker が `/capture` で2回再現し、直し、直ったことを確かめて PR を開く |
| `improvement` | 改善 | `improve` | 再現待ちに並べ、worker が今の動きを撮り、直し、直した後を撮って PR を開く |
| `feature` | 新機能 | `skip` | 記録だけ残す。item も Notion への書き込みも作らない |
| `verification` | 検証（コードを変えることが目的でないもの） | `skip` | 同上 |

ラベルの名前、説明、`action` は設定で変えられる。書き方は `config.example.yaml` のコメントにある。

`jev.enabled` を `true` にすると、precheck が Jev（typesafe の判定モデル）にラベルを選ばせる。`skip` のラベルのチケットは precheck が記録して終わるので、エージェントは起きない。Jev がエラーか時間切れのとき、または設定にないラベルを答えたときは、そのチケットとその回の残りのチケットを未分類のまま渡し、エージェントが同じラベルの中から1つ選ぶ。`jev.enabled` が `false`（既定）なら、エージェントがすべてのチケットのラベルを選ぶ。

Jev を有効にすると、チケットのタイトルと本文が typesafe に送られる。

API キーは `jev.api_key_file`（既定 `~/.config/typesafe/api-key`）に置く。有効なのにキーがなければ、precheck は終了コード 15 で止まる。

## 必要なもの

- Python 3（標準ライブラリだけを使う）
- Codex CLI。ボットが使う `CODEX_HOME` でログインし、Notion を連携しておく。
- Orca の CLI（`orca`）と、GitHub の CLI（`gh`）

## インストール

先に Orca でボットを作る。そのあと、ボットのホームと、`orca bot list` に出るボットの名前を渡して実行する。

```bash
orca/automations/aerosmith/install.sh ~/.orca/bots/<bot> --bot "<ボットの名前>" --set timezone=Asia/Tokyo
```

- このフォルダの `skills/aerosmith/SKILL.md` を読ませる `<bot home>/skills/aerosmith/SKILL.md` を書き、`<bot home>/scripts/aerosmith` にこのフォルダの `scripts/` へのリンクを作る。
- `<bot home>/config/aerosmith.yaml` がなければ、`config.example.yaml` をコピーする。
- `automation.json` と `prompt.md` から、Automation「Work Notion tickets」を無効の状態でボットに登録する。渡したタイムゾーンで 30 分ごとに動き、precheck の制限時間は 120 秒（precheck は Codex を数回起動する）、`--results-to none`。`--set schedule=<cron>` で時刻を変えられる。
- 何度実行しても同じ結果になる。リンク以外のファイルがすでにある場所には書かない。ボットに同じ名前の Automation があれば、新しく足さずにそれを使う。オプションは[インストーラー](../../README.ja.md#automation-を入れる)にある。

## 設定

`<bot home>/config/aerosmith.yaml` を書き換える。項目の意味は `config.example.yaml` のコメントにある。

Codex の連携の名前とワークスペースは、次のコマンドで確かめる。

```bash
cd ~/.orca/bots/<bot>
python3 scripts/aerosmith/notion_codex_adapter.py --home . raw links notion
```

確かめたら、基準線を記録する。

```bash
python3 scripts/aerosmith/precheck.py --home . --baseline
```

基準線は、今オーナーに割り当てられている対象チケットを全部「処理しないチケット」として記録する。ボットが拾うのは、このあとに現れたチケットだけになる。

- 基準線のチケットは、あとで担当やステータスが変わっても、新しいチケットとしては扱わない。
- `include` と `exclude` で外れていたチケットは基準線に入らない。あとで絞り込みに当たるようになったら、新しいチケットとして拾う。
- 何度実行してもよい。実行するたびに、まだ記録していない対象チケットを基準線に足す。記録済みのチケットは変えない。まとめて割り当てられたチケットを処理しないと決めたときにも使える。

基準線がなく、記録したチケットもないうちは、precheck は何も拾わずに終了コード 14 で止まる。

基準線を記録したら、precheck を手で実行する。

```bash
python3 scripts/aerosmith/precheck.py --home .
```

| 終了コード | 意味 |
|---|---|
| 0 | `state/aerosmith/pending.json` を書いた |
| 1 | やることがない、または実行中 |
| 10 | 設定の誤り |
| 11 | Codex の Notion 連携がない、名前かワークスペースが違う |
| 12 | データソースにプロパティがない、または型が違う |
| 13 | adapter か Codex の失敗。または Notion が返した分より多くのチケットがあると言ったのに、続きを読むカーソルを返さなかった |
| 14 | 基準線がまだない（先に `--baseline` を実行する） |
| 15 | `jev.enabled` が `true` なのに、`jev.api_key_file` に API キーが登録されていない |

10 以上で止まったときは、理由が `state/aerosmith/stop.json` に残る。

### 件数を抑える設定

| 設定 | 既定 | 意味 |
|---|---|---|
| `max_parallel_workers` | 2 | 同時に動かす再現・修正の worker の数。上限に達しているときの `fix` と `improve` のチケットは「再現待ち」として記録し、worker が終わったら次の回に古い順に始める。`pending.json` の `workers` に、動いている数、待っている数、今始められる数が出る |
| `notion.include` | なし | プロパティ名ごとの値の一覧。書いたプロパティすべてで、一覧のどれかの値を持つチケットだけを拾う |
| `notion.exclude` | なし | プロパティ名ごとの値の一覧。どれかのプロパティで、一覧のどれかの値を持つチケットは拾わない |

`include` と `exclude` の値の `""` は空を表す。たとえば `exclude` に `Priority: [""]` を書くと、優先度が空のチケットを拾わない。プロパティ名がデータソースにないときは、precheck は終了コード 12 で止まる。

worker が終わらないまま止まったときは、`state.py mark <id> stopped` でそのチケットを止めると枠が空く。

エージェントが受け取ったのに、item も再現待ちもないまま作業中で残ったチケットは、終わらなかったものとして次の回にもう一度拾う。

ステータスが開発中やレビュー中で PR が付いているチケットは、ほかの人が直している、または既存の PR がある、という止める条件で扱う。

## Automation を有効にする

[設定](#設定)のとおり precheck を手で動かせたら、インストールが登録した Automation を有効にする。id はインストールが表示したもので、`orca automations list` でも見られる。

```bash
orca automations edit <id> --enabled
```

`automation-precheck.sh` は、やることがあるときと、新しく止まったときだけエージェントを起こす。止まった理由はエージェントが1回だけ、`state/aerosmith/stop.json` にリンクした item に書く。終了コード 14（baseline がまだない）のときは、baseline を記録するかを聞く。同じ理由で止まっている間は起こさない。

`--results-to none` で実行結果を bot の home にもチャットにも残さないので、エージェントの最後のメッセージは誰にも届かない。エージェントはどの実行も `NO_REPLY` で終える。オーナーに伝えることは Orca の item にだけ書き、item はチケットごとに1つにする。item を足す前に `orca bot item list --link <チケットの URL>` で同じものの item を探すので、同じチケットについての次の実行も同じ item に書く。worker の結果は、PR のリンクとともにチケットの item へのコメントにする。オーナーの確認や判断が要るとき（worker が決められなかった問い、precheck の停止）は、item を質問と選択肢つきの Needs you にする。オーナーにすることがない実行は何も書かない。

## adapter を差し替える

`adapter` に実行ファイルのパス（ボットのホームからの相対パスでもよい）を書くと、同梱の Codex 版の代わりに使う。`<adapter> --home DIR <op>` の形で呼び、入力は標準入力の JSON、結果は標準出力の JSON。

| op | 入力 | 結果 |
|---|---|---|
| `accounts` | なし | `{"accounts": [{"name", "workspace"}]}` |
| `schema` | なし | `{"properties": {名前: 型}}` |
| `query` | なし | `{"tickets": [チケット]}`（担当がオーナーで、除外しない状態のもの。`include` と `exclude` は precheck が見る） |
| `get` | `{"ids": [...]}` | `{"tickets": [チケット + "in_data_source"]}`、ないページは `{"id", "missing": true}` |
| `fetch` | `{"id"}` | `{"text"}`（ページ全体） |
| `bodies` | `{"ids": [...]}` | `{"bodies": {id: 本文}}`（Jev に送る本文。`jev.enabled` のときだけ呼ぶ） |
| `history` | `{"id", "since"?}` | `{"text"}`（変更履歴） |
| `append` | `{"id", "heading", "text", "files"?}` | `{"ok": true, "files": 上げた数}`（本文の最後に見出しと文と画像・動画を足す） |

チケットは `{"id", "url", "title", "status", "assignees", "properties"}`。`id` は32桁の16進数、`assignees` はユーザーの UUID の配列。`properties` は `include` と `exclude` に書いたプロパティの値で、`{名前: [値]}`（空なら `[]`）。失敗は終了コード 1 と `{"error": {"kind", "message"}}`、断ったときは終了コード 3 と `kind: "refused"`。`kind: "account"` は precheck の 11、それ以外は 13 になる。

## テスト

```bash
./orca/automations/aerosmith/tests/test-aerosmith.sh
```

本物の Codex、Notion、Jev は使わない。`tests/fake_codex.py` が Codex の app-server の代わりをし、テストの中の小さな HTTP サーバーが Jev と Notion のアップロード先の代わりをする。
