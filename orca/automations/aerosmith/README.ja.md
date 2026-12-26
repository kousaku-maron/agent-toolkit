# aerosmith

![レーダーで狙いを定めたプロペラ機が、光る 1 台のノートパソコンにチケットのカードをパラシュートで落としている](./assets/hero.webp)

> [English (`README.md`)](./README.md) | **日本語 (`README.ja.md`)**

Notion のカンバンで自分に割り当てられたチケットの作業を、Orca Bot が受け取って進める Automation。

スタンドのエアロスミスが二酸化炭素レーダーで相手を見つけるように、自分のチケットを見つける。

- precheck（LLM を使わない）が定期的に、自分のチケットの一覧を最終更新日時つきで全部読む。本文を読むのは、新しいチケットと、前回から編集されたチケットだけ。本文か URL プロパティに書かれた、設定のリポジトリの GitHub issue を1つずつタスクにする。新しいチケットには、本文のタスクも1つ作る。既存のチケットにあとから足された作業（PR のマージ時に紐づけた issue など）も、同じように見つける。
- やることがあるときだけ Automation のエージェントが起き、`skills/aerosmith/SKILL.md` に従う。タスクごとにラベルを1つと、目的（その原因になった PR。[目的](#目的)）を付け、同じ目的の開いたタスクを作業束にまとめ、作業束ごとに worker が1つの PR で片付ける。再現、修正、前後の記録は、タスクのラベルどおりに進める。
- 作業束の worker は同時に `max_parallel_workers` 個（既定 2）まで動かす。worker ごとに `/capture` がブラウザを立ち上げるので、マシンが重くならないように抑える。あふれた作業束は待ちになり、worker が空いたら古い順に始める。
- worker は作業束ごとに draft PR を1つ開く。開いている PR に足すときは、そのブランチに commit を積み、PR の説明に足す。マージも force-push もせず、チケットのステータスも変えない。
- PR の説明には、その PR で全部直した issue ごとに `Closes #N` を書く。PR が既定の枝に入ると、その issue が閉じる。worker が報告すると `state.py done` が GitHub で紐づきを確かめ、足りない行はエージェントが足す。
- Orca の item は、作業束を始めるチケット、オーナーに聞くことがあるチケット、precheck の停止にだけ作る。たとえば、タスクの目的を決められないとき、目的の PR がマージされずに閉じたとき、ほかの人の PR か、設定が聞くように言う PR に足す前に聞く。オーナーにはタスクの分類を聞かない。
- worker が片付けた作業束ごとに、その作業束のタスクを持つチケットそれぞれの本文の最後に見出しを1つ足し、その作業束のタスク、前後の画像や動画、PR のリンクを書く。元の本文は変えない。

Notion には Codex の Notion 連携で、モデルを動かさずに接続する（`../../lib/codex_connector`）。呼べるのは `notion.fetch`、`notion.query-data-sources`、`notion.notion-get-version-changes`、`notion.notion-update-page`、`notion.notion-create-file-upload` だけ。書き込みは、worker が動いている作業束にタスクを持つチケットの本文の最後への追記（`insert_content`）だけで、その作業束の1回の実行につき、チケットごとに1回まで。画像と動画（1つ 20 MiB まで、それ以外のファイルは断る）は `notion-create-file-upload` で Notion に上げて、追記の中に置く。ページやデータベースを動かすタグ（`<page>` など）を含む追記も断る。

## チケット、タスク、作業束

| 単位 | 中身 | ID |
|---|---|---|
| チケット | 人が追う Notion のページ。aerosmith はタスクの入れ物として持つ | ページの32桁の16進数 |
| タスク | 作業1つ。チケットの本文、または本文か `notion.url_properties` のプロパティに書かれた `repository` の issue 1つ | `<ticket>#body`、または `OWNER/REPO#N`（小文字） |
| 目的 | タスクの原因になった PR（目的の PR）。それがなければ、タスクのチケット。本文のタスクの目的はそのチケット | `pr#N`、またはチケットの ID |
| 作業束 | 同じ目的のタスクのうち、worker 1つが1つの PR で片付けるものの集まり。複数のチケットのタスクを持てる | `<goal>-b<n>` |

- 同じ issue を複数のチケットが書いていても、タスクは1つ。最初に書いたチケットが持つ。ほかのリポジトリの issue と PR の URL はタスクにしない。
- 作業束に入る前に閉じた issue は `closed` になり、作業しない。作業束に入ったあとに閉じた issue は、待っている間に閉じても worker に渡る。
- `state.py route` は、目的に開いた作業束がなければ、その目的の開いたタスクを新しい作業束に入れる。まだ始まっていない待ちの作業束があれば、そこに入れる。目的の作業束が動いている間や PR が開いている間は、設定の `merge` が PR の状態ごとに、新しいタスクをそこへ入れるか、先にオーナーに聞くかを決める（[開いている PR への合流](#開いている-pr-への合流)）。その PR がマージされるか閉じられたあとは、新しいタスクは新しい作業束と新しい PR になる。
- 目的がまだ決まらないタスクは、エージェントがオーナーに聞く間、待つ（`awaiting_target`）。待つのはそのタスクだけ。
- precheck は作業束の PR を追う。マージされたら、そのタスクはマージ済みになる。マージされずに閉じられたら、そのタスクは止まり、エージェントがチケットの item で知らせる。`state.py reopen-task <task>` でもう一度開ける。
- worker は、PR に入れたタスクを報告する。PR があるときは、報告に出なかったタスクを開き直し、あとの作業束に回す。2回出なかったタスクは止める。PR がないときは、作業束とそのタスクを止める。報告で `left` に挙げたタスクだけは開き直す。worker が目的が違うと報告したタスク（報告の `retarget`）は、目的を空にして開き直し、エージェントがオーナーに聞く。
- オーナーの担当から外れたチケットや、`notion.exclude_statuses` のステータスのチケットには手を出さない。そのタスクにラベルも付けず、作業束にも入れない。

precheck はこれを `state/aerosmith/state.json` に持つ。基準線がこのファイルを作る。

### 目的

issue は目的の PR ごとに直す。同じ変更の後追いの issue は1本の PR にまとまり、同じチケットのほかの作業とは分かれる。

| 目的 | タスクの入れ先 |
|---|---|
| 開いている目的の PR | その PR 自身（`join_target`）。[開いている PR への合流](#開いている-pr-への合流)と同じく、その状態の `merge` に従う。`gh` のユーザー以外が書いた PR なら、エージェントは必ず先に聞く |
| マージ済みの目的の PR | 目的の PR が入った枝を base にした新しい PR。その枝がまだあればその枝、消えていれば、その枝を head にしていた PR の base を積み上げの下へたどった枝、たどれなければ既定の枝。目的の PR の上に積んだ PR には入れない |
| マージされずに閉じられた目的の PR | どこにも入れない。エージェントがオーナーに別の目的を聞く |
| チケット | 既定の枝を base にした新しい PR。チケットごとに1つの作業束 |

目的は次の順で決める。

1. precheck（LLM を使わない）が issue ごとに候補を集める。issue の本文とコメントに書かれた PR（`#N`、`OWNER/REPO#N`、URL）と、issue に言及した PR（タイムラインの cross-reference）。issue を閉じる PR（closing の書き方と Development の紐づけ）と aerosmith 自身の PR は外す。
2. エージェントが候補を読み、原因になった1本を選ぶ（`--source candidates`）。
3. 原因になった候補がなければ、エージェントが issue に書かれたファイルの git の履歴から、それを変えた PR をたどる（`--source inferred`）。目的の PR がないと決めることもある（チケットが目的になる）。
4. 決められなければ、チケットの item でオーナーに聞く（`--source owner`）。

worker は直す前に `git blame` で目的を確かめ、PR 本文に目的の PR とエージェントの根拠を書く。

「有効化の前に直す」のような期限は、マージの順番で守る。issue にそう書かれていれば、エージェントは先にマージすべき相手の PR（`before`）を記録する。worker は PR 本文の冒頭にそれを書き、相手の PR が先にマージされたら、エージェントがチケットの item で1回だけ知らせる（`order_broken`）。

migration のように危険の種類が違う直しも同じ PR に入れ、別のコミットにする。

### 開いている PR への合流

| 目的の開いた作業束の PR、または開いている目的の PR の状態 | 既定 | `auto` | `ask` |
|---|---|---|---|
| `draft`（PR がまだない動いている作業束も含む） | `auto` | worker が動いていれば、エージェントがタスクを渡す。worker が終わっていれば、作業束を待ちに戻し、新しい worker が同じ PR にタスクを足す | エージェントがチケットの item で、その PR に入れるか新しい PR にするかを聞く |
| `review`（開いていて draft でなく、承認前） | `ask` | 同上 | 同上 |
| `approved` | `ask` | 同上 | 同上 |

`auto` は `gh` のユーザーが書いた PR にだけ効く。ほかの人の PR なら、エージェントは聞く。エージェントは PR ごとに1回だけ聞き、答えを `state.py answer <goal> merge|new` で記録する。次の回の route がそれに従う。開いている目的の PR への `new` は、その PR の head の枝を base にした新しい PR になる。答えを待つ間、その目的のためには起きない。先に PR がマージされるか閉じられたら、タスクは新しい作業束になる。

### 変化の見つけ方

1. 毎回、自分のチケットを全部（100件ごとに1回）、`last_edited_time` 型の列の値（ミリ秒）つきで読む。
2. 最終更新日時が記録と同じチケットは、それ以上読まない。aerosmith が最後に追記した直後に記録した時刻と同じチケットも読まない。
3. それ以外のチケットは本文を読む。issue は本文全体と URL プロパティから拾い、まだタスクでないものをタスクにする。
4. チケットの fingerprint（aerosmith 自身の節を除いた本文と、URL プロパティ）は、あとの回のために記録する。ステータスや担当の編集だけではタスクは増えない。

## ラベル

タスクには、設定の `labels` のどれか1つを付け、そのラベルの `action` で動きを決める。既定のラベルは4つ。

| ラベル | 意味 | action | 動き |
|---|---|---|---|
| `bug` | 不具合 | `fix` | タスクを作業束に入れられる状態にする。worker が `/capture` で2回再現し、直し、直ったことを確かめて、作業束の PR に入れる |
| `improvement` | 改善 | `improve` | タスクを作業束に入れられる状態にする。worker が今の動きを撮り、直し、直した後を撮って、作業束の PR に入れる |
| `feature` | 新機能 | `skip` | 記録だけ残す。item も Notion への書き込みも作らない |
| `verification` | 検証（コードを変えることが目的でないもの） | `skip` | 同上 |

ラベルの名前、説明、`action` は設定で変えられる。書き方は `config.example.yaml` のコメントにある。

`jev.enabled` を `true` にすると、precheck が Jev（typesafe の判定モデル）に、新しいチケットの本文のタスクのラベルを選ばせる。`skip` のラベルのタスクは記録して終わるので、そのためにエージェントは起きない。Jev がエラーか時間切れのとき、または設定にないラベルを答えたときは、そのタスクとその回の残りの本文のタスクを未分類のまま残し、エージェントが同じラベルの中から1つ選ぶ。issue のタスクと、`jev.enabled` が `false`（既定）のときのすべてのタスクは、エージェントがラベルを選ぶ。

Jev を有効にすると、新しいチケットのタイトルと本文が typesafe に送られる。

API キーは `jev.api_key_file`（既定 `~/.config/typesafe/api-key`）に置く。有効なのにキーがなければ、precheck は終了コード 15 で止まる。

## 必要なもの

- Python 3（標準ライブラリだけを使う）
- Codex CLI。ボットが使う `CODEX_HOME` でログインし、Notion を連携しておく。
- Orca の CLI（`orca`）と、オーナーでログインした GitHub の CLI（`gh`）。precheck が `gh` で issue とそのコメント・タイムライン、PR、枝を読む。作者が `gh` のユーザーの PR をオーナーの PR とみなす。worker はオーナーの名前で push し、PR を開き、その説明を書き換える。`post_fix_comments` を有効にすると、`state.py done` がオーナーの名前で PR にコメントする。
- チケットのデータベースに「最終更新日時」（`last_edited_time` 型）の列。どのビューでも非表示でよい。ないと precheck は終了コード 16 で止まり、エージェントが1回だけ、列を足すようオーナーに頼む。

## インストール

先に Orca でボットを作る。そのあと、ボットのホームと、`orca bot list` に出るボットの名前を渡して実行する。

```bash
orca/automations/aerosmith/install.sh ~/.orca/bots/<bot> --bot "<ボットの名前>" --set timezone=Asia/Tokyo
```

- このフォルダの `skills/aerosmith/SKILL.md` を読ませる `<bot home>/skills/aerosmith/SKILL.md` を書き、`<bot home>/scripts/aerosmith` にこのフォルダの `scripts/` へのリンクを作る。
- `<bot home>/config/automations/aerosmith.yaml` がなければ、`config.example.yaml` をコピーする。
- `automation.json` と `prompt.md` から、Automation「Work Notion tickets」を無効の状態でボットに登録する。渡したタイムゾーンで 30 分ごとに動き、precheck の制限時間は 120 秒（precheck は Codex を数回起動する）、`--results-to none`。`--set schedule=<cron>` で時刻を変えられる。
- 何度実行しても同じ結果になる。リンク以外のファイルがすでにある場所には書かない。ボットに同じ名前の Automation があれば、新しく足さずにそれを使う。オプションは[インストーラー](../../README.ja.md#automation-を入れる)にある。

## 設定

`<bot home>/config/automations/aerosmith.yaml` を書き換える。項目の意味は `config.example.yaml` のコメントにある。

Codex の連携の名前とワークスペースは、次のコマンドで確かめる。

```bash
cd ~/.orca/bots/<bot>
python3 scripts/aerosmith/notion_codex_adapter.py --home . raw links notion
```

確かめたら、基準線を記録する。

```bash
python3 scripts/aerosmith/precheck.py --home . --baseline
```

基準線は、今オーナーに割り当てられている対象チケットを、その本文と書かれた issue ごと「処理しない」として記録する。ボットが作業するのは、このあとに現れたチケットと、このあとにどれかのチケットへ足された issue だけになる。

- 基準線のチケットの本文と、基準線のときに書かれていた issue には作業しない。あとから足された issue には作業する。
- `include` と `exclude` で外れていたチケットは基準線に入らない。あとで絞り込みに当たるようになったら、新しいチケットとして拾う。
- 何度実行してもよい。実行するたびに、まだ記録していない対象チケットを足す。記録済みのチケットは変えない。まとめて割り当てられたチケットを処理しないと決めたときにも使える。
- 記録するチケットの本文を全部読むので、手で実行する。Automation の 120 秒より長くかかることがある。

`state.json` がないうちは、precheck は何も拾わずに終了コード 14 で止まる。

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
| 13 | adapter か Codex か `gh` の失敗。または Notion が返した分より多くのチケットがあると言ったのに、続きを読むカーソルを返さなかった |
| 14 | 基準線がまだない（先に `--baseline` を実行する） |
| 15 | `jev.enabled` が `true` なのに、`jev.api_key_file` に API キーが登録されていない |
| 16 | データソースに `last_edited_time` 型の列がない。列を足せば、precheck はひとりでに動き出す |

10 以上で止まったときは、理由が `state/aerosmith/stop.json` に残る。止まっている間、precheck は `state.json` に何も書かず、新しい作業も始めない。ただし `state.py next` は停止を見ない。動いていた worker が終わると、エージェントは待っている次の作業束を始める。

### 設定

| 設定 | 既定 | 意味 |
|---|---|---|
| `merge.draft`、`merge.review`、`merge.approved` | `auto`、`ask`、`ask` | 新しいタスクを、目的の開いた作業束か開いている目的の PR にそのまま入れる（`auto`）か、オーナーの答えのあとに入れる（`ask`）か。PR の状態ごとに決める（[開いている PR への合流](#開いている-pr-への合流)） |
| `post_fix_comments` | `false` | すでに開いていた PR に作業束が足したとき、直した issue ごとに1回、直した行へのリンクと理由を PR にコメントする。PR を新しく開いた回には付けない |
| `max_parallel_workers` | 2 | 同時に動かす作業束の worker の数。上限に達している間は、作業束は待ちになり、worker が終わったら次の回に古い順に始める。`pending.json` の `workers` に、動いている数、待っている数、今始められる数が出る |
| `notion.url_properties` | なし | 本文のほかに、issue の URL を読むプロパティ |
| `notion.include` | なし | プロパティ名ごとの値の一覧。書いたプロパティすべてで、一覧のどれかの値を持つチケットだけを拾う |
| `notion.exclude` | なし | プロパティ名ごとの値の一覧。どれかのプロパティで、一覧のどれかの値を持つチケットは拾わない |
| `worker_models` | なし | 作業束 worker 用の任意設定。`default` の下でエージェント ID ごとに `model` と任意の `effort` を指定する（[worker のモデル設定](#worker-のモデル設定)） |

`include` と `exclude` の値の `""` は空を表す。たとえば `exclude` に `Priority: [""]` を書くと、優先度が空のチケットを拾わない。プロパティ名がデータソースにないときは、precheck は終了コード 12 で止まる。

worker が報告しないまま止まったときは、`state.py stop <bundle> '<理由>'` でその作業束を止めると枠が空く。

## worker のモデル設定

`worker_models` は、`pending.json` と `state.py next` の `worker_model` と `worker_start_args` を通じて `orca orchestration worker-start` に渡すモデルと任意の推論 effort を決める。`worker_models` の直下で使えるキーは `default` だけ。

```yaml
worker_models:
  default:
    claude:
      model: claude-opus-5-6
      effort: high
    antigravity:
      model: gemini-helium-xhigh
```

選んだエージェントの設定は、組単位の置き換え（`effort` を層をまたいで合成しない）で次の順に決める。

1. `<bot home>/config/automations/aerosmith.yaml` の `worker_models.default.<agent>`
2. `<bot home>/config/worker-models.yaml`
3. `<bots_root>/_orca/worker-models.yaml`（`ORCA_BOTS_ROOT` があればその値、なければ `<bot home>` の親ディレクトリ）
4. エージェントの既定値（`--model` も `--effort` も付けない）

`worker_models` やエージェントの項目を省略すると、下の層を引き継ぐ。上の `antigravity` のように `effort` を使わないモデルでは `effort` を省略する。`precheck.py` と `state.py next` は `--agent <agent>` でエージェントを指定または上書きできる。指定しないときは `<bot home>/bot.json` を読む。`<bot home>/bot.json` がなく `--agent` も渡していないときは、`worker_model` と `worker_start_args` を JSON 出力に含めない。

## Automation を有効にする

[設定](#設定)のとおり precheck を手で動かせたら、インストールが登録した Automation を有効にする。id はインストールが表示したもので、`orca automations list` でも見られる。

```bash
orca automations edit <id> --enabled
```

`automation-precheck.sh` は、やることがあるときと、新しく止まったときだけエージェントを起こす。止まった理由はエージェントが1回だけ、`state/aerosmith/stop.json` にリンクした item に書く。終了コード 14（基準線がまだない）のときは、基準線を記録するかを聞く。終了コード 16 のときは、最終更新日時の列を足すよう頼む。同じ理由で止まっている間は起こさない。

`--results-to none` で実行結果を bot の home にもチャットにも残さないので、エージェントの最後のメッセージは誰にも届かない。エージェントはどの実行も `NO_REPLY` で終える。オーナーに伝えることは Orca の item にだけ書き、item はチケットごとに1つにする。item を足す前に `orca bot item list --link <チケットの URL>` で同じものの item を探すので、同じチケットについての次の実行も同じ item に書く。worker の結果は、PR のリンクとともにチケットの item へのコメントにする。オーナーの確認や判断が要るとき（worker が決められなかった問い、precheck の停止）は、item を質問と選択肢つきの Needs you にする。オーナーにすることがない実行は何も書かない。

## adapter を差し替える

`adapter` に実行ファイルのパス（ボットのホームからの相対パスでもよい）を書くと、同梱の Codex 版の代わりに使う。`<adapter> --home DIR <op>` の形で呼び、入力は標準入力の JSON、結果は標準出力の JSON。

| op | 入力 | 結果 |
|---|---|---|
| `accounts` | なし | `{"accounts": [{"name", "workspace"}]}` |
| `schema` | なし | `{"properties": {名前: 型}}` |
| `query` | `{"edited_property"}` | `{"tickets": [チケット]}`（担当がオーナーで、除外しない状態のもの全部。`include` と `exclude` は precheck が見る） |
| `get` | `{"ids": [...]}` | `{"tickets": [チケット + "in_data_source"]}`、ないページは `{"id", "missing": true}` |
| `fetch` | `{"id"}` | `{"text"}`（ページ全体） |
| `bodies` | `{"ids": [...]}` | `{"bodies": {id: 本文}}` |
| `history` | `{"id", "since"?}` | `{"text"}`（変更履歴） |
| `append` | `{"id", "heading", "text", "files"?, "bundle"?}` | `{"ok": true, "files": 上げた数}`（本文の最後に見出しと文と画像・動画を足し、そのあとのチケットの最終更新日時をチケットの `own_writes` に記録する） |

チケットは `{"id", "url", "title", "status", "assignees", "properties", "edited_at", "urls"}`。`id` は32桁の16進数、`assignees` はユーザーの UUID の配列。`properties` は `include` と `exclude` に書いたプロパティの値で、`{名前: [値]}`（空なら `[]`）。`edited_at` は最終更新日時（ISO 8601、ミリ秒）、`urls` は `notion.url_properties` の値。失敗は終了コード 1 と `{"error": {"kind", "message"}}`、断ったときは終了コード 3 と `kind: "refused"`。`kind: "account"` は precheck の 11、それ以外は 13 になる。

## テスト

```bash
./orca/automations/aerosmith/tests/test-aerosmith.sh
```

本物の Codex、Notion、GitHub、Jev は使わない。`tests/fake_codex.py` が Codex の app-server の代わりを、`tests/fake_gh.py` が `gh` の代わりをし、テストの中の小さな HTTP サーバーが Jev と Notion のアップロード先の代わりをする。
