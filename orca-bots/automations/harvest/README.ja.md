# harvest

> [English (`README.md`)](./README.md) | **日本語 (`README.ja.md`)**

Orca Bot の Automation で、トラッカーのチケット（まずは Notion）と GitHub の issue・PR を結びつけ、食い違っているところ（ずれ）を見つけて知らせる。名前は、あちこちから物を集めてくる群れから取った。

- precheck（LLM なし）を定期的に動かす。範囲内の issue と PR を GitHub GraphQL の 1 回の呼び出しで読み、チケットをトラッカーの adapter で読み、issue・PR をそれぞれ高々 1 つのチケットに結びつけ、`existence`・`status`・`link` の 3 つのフィールドでずれを計算する。
- Automation のエージェントは新しいずれがあるときだけ起きる。`skills/harvest/SKILL.md` に従い、チケットのない item を AI で結びつけてみてから、残りをオーナーに知らせる。
- この版は読むだけ。チケット・issue・PR を変えることはない。ずれの種類ごとの action は `notify` か `ignore` だけ。

## 結びつき

結びつきは GitHub の issue・PR から 1 つのチケットへ向かう。1 つのチケットには複数付いてよい。タイトルは比べない。強い順に:

| `by` | 作り方 | 保存先 |
|---|---|---|
| `owner` | オーナーが bot に伝え、bot が `ledger.py link` を実行する（`none` は「この item にチケットはない」） | `decisions.json` |
| `ai` | エージェントが item とチケットを「はっきり同じ作業」と判断し、`ledger.py ai-link` を実行する | `decisions.json` |
| `url` | precheck が毎回 URL から見つける | `observed.json` |

precheck は、範囲内の issue・PR、チケットに結びついたもの、一覧のチケットが名前を挙げているものを、検索の外でも読む。URL の経路（強い順）: item の本文にチケットの URL がある。チケットの URL プロパティか本文に item の URL がある。adapter の `find_by_url` がチケットの中に item の URL を見つけた。issue を閉じる PR がそのチケットに結びついている。PR が閉じる issue がそのチケットに結びついている。設定した data source の行だけを数える。URL が 2 つのチケットを指すとき、またはオーナーの結びつきと食い違うときは `link_conflict` になる。

## ずれの種類

| 種類 | フィールド | 既定 | いつ |
|---|---|---|---|
| `ticket_missing` | existence | `notify` | 範囲内の開いた issue・PR にチケットがない（`masters.existence: github`） |
| `merged_without_ticket` | existence | `notify` | 範囲内の PR がチケットなしで landed になった（`ask_from` 以降） |
| `issue_missing` | existence | `ignore` | 範囲内のチケットに issue も PR もない（`masters.existence: tracker`） |
| `ticket_gone` | existence | `notify` | 結びついたチケットが消えた、または data source から出た |
| `status_mismatch` | status | `notify` | チケットのステータスが `status_map[<チケットの状態>].allowed` にない |
| `all_prs_closed` | status | `notify` | チケットの PR が全部マージされずに閉じ、ステータスが landed のものでない |
| `issue_left_open` | status | `notify` | landed の PR が閉じると書いた issue がまだ開いていて、ほかに閉じる予定の開いた PR もない |
| `pr_link_missing` | link | `notify` | チケットに結びついた（AI 以外で）開いた PR か landed の PR が、チケットの URL プロパティにも本文にもない |
| `link_ai_unconfirmed` | link | `notify` | エージェントが AI で結びつけた。違えば bot に伝える |
| `link_conflict` | link | `notify` | [結びつき](#結びつき) を参照 |

ずれ 1 つにつきエージェントを 1 回起こす。消えたずれがまた出たとき、`ignore` だった種類を `notify` に変えたときも、もう一度起こす。エージェントが途中で止まったら、60 分後の実行でそのイベントをもう一度出す。

### PR とチケットの状態

PR は `draft`、`open`、`closed`、`landed`（`landed_bases` に合うブランチにマージ）のどれか。ほかの PR のブランチにマージされた PR は、その PR の状態に従う（3 段まで）。その PR が先にマージされていた場合や、たどれない・循環する場合は `unknown`。

チケットの状態は結びついた item 全部から決める。開いた PR があれば `open_pr`、なければ draft があれば `draft`、なければ `unknown` があれば状態なし、なければ landed があれば `landed`、なければ PR があれば `all_closed`。PR がなく、開いた issue があれば `no_pr`、completed で閉じた issue があれば `landed`。AI の結びつきもここでは数える。

## 必要なもの

- Python 3（標準ライブラリだけ）
- GitHub CLI（`gh`）。自分のアカウントで `gh auth login` 済み
- 同梱の adapter を使うなら、Notion 連携のある Codex（`orca-bots/lib/codex_connector` を参照）
- Orca CLI（`orca`）

## インストール

```bash
orca-bots/automations/harvest/install.sh ~/.orca/bots/<bot>
```

- `<bot home>/skills/harvest` と `<bot home>/scripts/harvest` に、このフォルダへのリンクを作る。
- `<bot home>/config/harvest.yaml` がなければ `config.example.yaml` をコピーする。
- 何度実行しても結果は同じ。自分のリンク以外のファイルがある場所には書かない。

## 設定

`<bot home>/config/harvest.yaml` を編集する。各キーの説明は `config.example.yaml` のコメントにある。

| 設定 | 既定 | 意味 |
|---|---|---|
| `repositories.<OWNER/REPO>` | なし（必須） | `issues` と `prs` は範囲を決める検索修飾子（既定は `assignee:@me` と `author:@me`。`""` は読まない）。`exclude_prs` は見ない PR 番号。`window_days`（14）はその日数以内に閉じた issue、閉じた・マージされた PR を読む |
| `landed_bases` | `^main$` | マージされた PR が landed になるブランチの正規表現 |
| `follow_parent_pr` | `"true"` | ほかの PR のブランチにマージされた PR は、その PR の状態に従う |
| `tracker` | なし（必須） | adapter、Codex の連携、data source、プロパティ名。`url_properties` から GitHub のリンクを読む。`scope.exclude_statuses` のチケットは読まない |
| `masters` | `github`、`github_pr`、`github` | `existence`（`github` か `tracker`）、`status`、`link` のそれぞれで、どちらが正しいか |
| `status_map` | なし | チケットの状態（`no_pr`、`draft`、`open_pr`、`landed`、`all_closed`）ごとに許すステータス。`set_to` は書き込む後の版のために残している |
| `untracked_statuses` | なし | このステータスのチケットはステータスを見ない |
| `actions` | [ずれの種類](#ずれの種類) のとおり | 種類ごとに `notify` か `ignore`。この版では `ask`、`auto`、`skill:<name>` は exit code 10 で止まる |
| `ask_from` | なし | `merged_without_ticket`、`all_prs_closed`、`issue_left_open` はこの日より前の item を出さない |
| `state_dir` | `state/harvest` | 状態ファイルの置き場所（bot の home からの相対パス） |

precheck は設定にあるステータスを data source と照らし合わせ、ないものがあれば exit code 14 で止まる。

設定したら、precheck を一度手で動かす。

```bash
cd ~/.orca/bots/<bot>
python3 scripts/harvest/precheck.py --home . --dry-run   # ずれを全部表示し、何も書かない
python3 scripts/harvest/precheck.py --home .             # baseline
```

最初の本番の実行は、その時点のずれを全部「知らせ済み」として記録し、種類ごとの件数を表示し、誰も起こさない。それより後のずれだけがエージェントを起こす。

| Exit code | 意味 |
|---|---|
| 0 | `state/harvest/pending.json` を書いた |
| 1 | 何もない、処理中、または baseline を記録した |
| 2 | 使い方の誤り |
| 10 | 設定の誤り、または設定したリポジトリがない・読めない |
| 11 | `gh` が未ログイン |
| 12 | `gh` がない・失敗した、または GitHub がエラーを返した |
| 13 | トラッカーのアカウント: Codex に Notion 連携がない、名前かワークスペースが違う |
| 14 | data source に設定したプロパティかステータスがない、またはプロパティの型が違う |
| 15 | adapter か Codex が失敗した |
| 16 | それ以外。状態ファイルが壊れたときなど（traceback は stderr に出る） |

10 以上で止まったときは、理由が `state/harvest/stop.json` に残る。

## 1 回の実行のコスト

| 呼び出し | 回数 |
|---|---|
| GitHub GraphQL: 検索（開いた issue、最近閉じた issue、開いた PR、最近閉じた PR。各 100 件、新しい順）と、各リポジトリがあるかの確認 | 1 |
| GitHub GraphQL: 検索に出なかった issue・PR（結びついたもの、チケットが名前を挙げたもの、範囲内の item が閉じるもの）のうち、キャッシュでまだ閉じていないもの。1 回 50 件 | ふつうは 0 か 1。初回は 50 件ごとに 1 |
| GitHub GraphQL: マージされた PR の行き先のブランチ（積み重ねの 1 段ごと） | 0〜3 |
| トラッカー: `accounts`、`schema`、`list` | 3 |
| トラッカー: `get`（`list` に出ない結びつき先）、`find_by_url`（結びつきのない新しい item。見つからなければ翌日にもう一度）、`body`（PR のリンクを確かめるチケット。チケットが変わったら読み直す） | 0〜3 |

範囲内の issue・PR が 54〜80 件のリポジトリ 1 つで測ると、GraphQL 1 回で 4 ポイントだった。15 分ごとに動かしても 1 日 400 ポイント未満で、上限は 1 時間 5000。検索の結果が 100 件を超えると precheck が警告を出す。トラッカーの呼び出しは毎回 Codex を起動するので、precheck の制限時間は 120 秒にする。`last-run.json` に直近の実行の回数が残る。

## Automation の登録

```bash
orca automations create --bot <bot> --name "Harvest" \
  --trigger "*/15 * * * *" \
  --precheck-timeout 120 \
  --precheck "$HOME/.orca/bots/<bot>/scripts/harvest/automation-precheck.sh $HOME/.orca/bots/<bot>" \
  --prompt "/harvest"
```

`automation-precheck.sh` は、新しいずれがあるとき、または precheck が新しく止まったときだけエージェントを起こす。止まった理由はエージェントが 1 回だけ伝える。

## pending.json

```json
{
  "generated_at": "2026-12-14T01:00:00+00:00",
  "events": [
    {
      "key": "status_mismatch:3f2a...:open_pr:Not started",
      "kind": "status_mismatch",
      "field": "status",
      "action": "notify",
      "ticket": {"id": "3f2a...", "url": "...", "title": "Fix login timeout", "status": "Not started"},
      "items": [{"key": "example-org/example-app#34", "url": "...", "title": "...", "state": "OPEN",
                 "pr_state": "open", "base": "main"}],
      "links": {"example-org/example-app#34": {"ticket": "3f2a...", "by": "url", "route": "item_body"}},
      "ticket_state": "open_pr", "allowed": ["In progress", "In review", "Paused"], "set_to": "In review",
      "by_ai": false,
      "reason": "new"
    }
  ],
  "stats": {"github_calls": 1, "github_points": 4, "tracker_calls": 4}
}
```

`ticket_missing` と `merged_without_ticket` のイベントで、その本文ではまだ AI の結びつけを試していないものには `"ai_try": true` と本文の先頭 4000 字が付く。

## 状態ファイル

すべて `state/harvest/` にある。どのファイルも書き手は 1 つ。

| ファイル | 書き手 | 中身 |
|---|---|---|
| `decisions.json` | `ledger.py` だけ | オーナーの結びつきと `none`、AI の結びつき、オーナーが退けた AI の結びつき |
| `observed.json` | precheck だけ | URL の結びつき、issue・PR のキャッシュ、`find_by_url` の結果、チケット本文の GitHub URL、AI が試した item |
| `seen.json` | precheck だけ | 今あるずれと、それぞれを初めて見た時刻 |
| `pending.json` | precheck | エージェントを待っている 1 回分のイベント |
| `processing.json` | `state.py claim` | エージェントが処理中のイベント |
| `stop.json` | precheck | 止まった理由と、エージェントが伝えたか |
| `last-run.json` | precheck | 直近の実行の件数・API 回数・時間 |

## トラッカーの adapter

`tracker.adapter: notion-codex` は `scripts/notion_adapter.py` を使い、Codex 経由で Notion の読み取りツールだけを呼ぶ。ほかのトラッカーには、`--home DIR <op>` を受け取り、stdin で JSON を読み、stdout に JSON を書く実行ファイルを用意する。失敗したら exit 1 と `{"error": {"kind", "message"}}` を返す。`kind` が `account` なら precheck は 13、`schema` なら 14、それ以外なら 15 で止まる。op と形は `scripts/notion_adapter.py` の docstring にある。`schema` は、GitHub の本文からチケット ID を見つける `id` グループ付きの正規表現 `url_pattern` を返す。チケット ID は大文字小文字とハイフンを無視して比べる。

## テスト

```bash
./orca-bots/automations/harvest/tests/test-harvest.sh
```

GitHub も Notion も呼ばない。`gh` の代わりに `tests/fake_gh.py`、adapter の代わりに `tests/fake_tracker.py`、Codex の代わりにメモリ上のサーバーを使う。
