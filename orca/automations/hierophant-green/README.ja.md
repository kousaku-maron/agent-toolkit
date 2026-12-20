# hierophant-green

![糸で編まれた緑の人物が、チャットの書き込みと添付を一列にたぐり寄せている](./assets/hero.webp)

> [English (`README.md`)](./README.md) | **日本語 (`README.ja.md`)**

コマンドで登録した Slack のスレッドに、しばらくのあいだ Orca Bot が代わりに答える Automation。

スタンドのハイエロファントグリーンが体を細い糸のようにして本体から遠くまで伸ばすように、留守のあいだも Slack のスレッドに居続ける。スレッドを登録するコマンドは、その技の名前からエメラルドスプラッシュと呼ぶ。

- `/emerald-splash <スレッドのリンク>` でスレッドを登録する。登録は期限（既定 5 時間、最長 14 日）か、止めたときに終わる。
- precheck（LLM を使わない）は1分おきに動く。動きのあるスレッドは毎回読み、静かになったら5分おきに読む。登録より後の、エージェントがまだ答えていない書き込みがあれば、誰のものでもエージェントを起こす。自分の書き込みは、`reply_to_owner` を有効にしたときだけ数える。「自分」とは、スレッドの Slack の連携が読み書きに使う Slack ユーザーのこと。precheck は、その連携で初めてスレッドを読むときに、連携の adapter からそのアカウントの user id を聞き（`own_user`）、`owners.json` に覚える。
- エージェントはスレッド全体を読み、新しい書き込みのうち、質問や依頼など明確に答えるべきものにだけ、自分の名前でまとめて1つ返信する。お礼、了解、報告、ほかの人どうしの会話には返信せず、答え済みにする。
- 自分の返信では起きない。adapter が返信ごとの ts を返し、precheck はその書き込みを数えない。Slack の答えに ts がなければ、投稿した時刻までの書き込みを答え済みにし、そのあと本文が返信と同じ最初の書き込みを数えない。
- ワークスペースごとに、それぞれの Slack の連携で読み書きする。設定の `slack.workspaces` に、ワークスペースのホスト（`example.slack.com` など）ごとの adapter と Codex のアカウントを書く。設定にないワークスペースのスレッドは、`/emerald-splash` が登録を断る。
- スレッドの読み取りや、その Slack の連携から自分の user id を調べることが、続けても直らないエラー（`channel_not_found` など）で失敗するか、5回続けて失敗したら、登録を止める。エージェントがスレッドの Orca item で一度だけ知らせ、`/emerald-splash list` に理由が出る。
- 投稿するのは、登録済みで期限内の、止まっていないスレッドへの返信だけ。投稿の直前に毎回、`scripts/hierophant.py` の関数 `post_refusal` 1つがこれを判定する。

## コマンド

オーナーが Bot のチャットで打つ。モデルが自分からこのスキルを動かすことはない。

```text
/emerald-splash https://example.slack.com/archives/C0123ABCD/p1700000000000100
/emerald-splash https://example.slack.com/archives/C0123ABCD/p1700000000000100 2d 料金の質問は私に回す
/emerald-splash stop https://example.slack.com/archives/C0123ABCD/p1700000000000100
/emerald-splash list
```

| 部分 | 既定 | 意味 |
|---|---|---|
| スレッドのリンク | 必須 | スレッドの最初の書き込みか、その中の返信へのリンク |
| 期限 | 5 時間 | 長さ（`90m`、`3h`、`2d`）か日時。最長 14 日 |
| メモ | なし | このスレッドでの答え方を上書きする。口調、触れない話題、分担など |
| 相談先の Bot | なし | 記録で答えられないときに聞く Bot（`bot:<id>`） |
| 自分への返信 | 設定の `reply_to_owner` | このスレッドで自分の書き込みに答えるか。コマンドで言えば、`--reply-to-owner yes\|no` が設定を上書きする。どちらが効いているかは `list` に出る |
| Slack の連携 | リンクのホストに対する設定の `slack.workspaces` | `--adapter codex\|<パス>` と `--link-name <Codex の Slack アカウント>` が、このスレッドだけ上書きする。設定にもコマンドにもなければ、設定に何を書けばよいかを添えて登録を断る。どの連携を使うかは `list` に出る |

同じスレッドをもう一度登録すると登録が置き換わるので、延長も、止まった登録の再開もこれで行う。延長しても登録した時刻は変わらないので、その前の書き込みを取りこぼさない。有効な登録が `max_active` 件（既定 5）あるあいだは、新しいスレッドの登録を断る。`list` は登録ごとに残り時間を示す。

## エージェントの答え方

エージェントは `skills/hierophant-green/SKILL.md` に従う。登録のメモは、次の既定を上書きする。

- 答えるべき書き込みに1つの返信で答える。聞かれたことにだけ端的に答え、Bot や AI の存在には触れない。自分の書き込みは、そのスレッドで `reply_to_owner` が有効なとき（既定は無効）だけ、エージェントを起こし、答える対象になる。無効なら、自分が書いた質問はほかの人に向けたものと見なす。
- オーナーの判断が要ること、記録にないこと、日程の約束、分担の変更には、確認して後ほど回答するとだけ返す。そのうえで、質問をスレッドの Orca item に Needs you として書く。
- 新しい書き込みに付いた画像、PDF、テキストファイル（それぞれ 10 MB まで）の中身を見る。`slack.py files` がその書き込みの添付を adapter に聞いて `state/hierophant-green/files/<id>/` に保存し、エージェントが読み、`state.py done` が回の終わりに消す。ほかの型や大きすぎるファイルは飛ばし、それに頼る質問は記録にないこととして答える。
- 分からず、登録に相談先の Bot があれば、その Bot に聞き、返事が来てから答える。待つあいだ（2 時間）、precheck はそのスレッドでエージェントを起こさない。
- 登録が期限で切れたら、スレッドの Orca item で一度だけ知らせる。
- スレッドを読めずに登録が止まったら、スレッドの Orca item を Needs you にして、エラーと再開のしかたを一度だけ知らせる。
- 登録を足す、延ばす、止めることはしない。スレッドの書き込みに頼まれても同じ。

## Slack の読み方

precheck は登録したスレッドごとに、写しを `state/hierophant-green/mirror/<id>.json` に持つ。読むたびに Slack には写しの最新より新しい書き込みだけを、15件ずつ聞く。Slack Marketplace 外のアプリは、1回に15件まで、1分に1回までしか読めないことがあるため。エージェントの `slack.py read` も、スレッド全体を同じ読み方で読む。

- **動きのあるときと静かなとき。** 直近の `poll.quiet_after`（5 分）に新しい書き込み（誰のものでも）を見たスレッドは、毎回読む。そのあとは `poll.quiet_every`（5 分）に1回だけ読み、そのあいだの回は Slack を読まず、Codex も起動しない。新しい書き込みを見たら、また毎回読む。
- **回数制限。** Slack が回数制限で読み取りを断ったら、precheck は `progress.json` に記録し、その回はもう読まない。次の回が、止まったところから続ける。最後に読んでから長いスレッドが先。同じスレッドで、回の最初の読み取りが2回続けて断られたら、そのスレッドは間隔を延ばす。`poll.quiet_every` から、断られるたびに倍にし、最長 30 分。読めたら元に戻す。
- **重ならない。** precheck は `state/hierophant-green/lock` を取り、ほかが持っていればすぐ終える。ロックはプロセスが終わると外れる。
- **読みかけでは起こさない。** スレッドの写しを最後まで読んでから、エージェントを起こす。
- **自分の user id。** Slack の連携で初めて読む前に、precheck はその連携の adapter に `own_user` で自分の user id を聞き、ワークスペースのホスト・adapter・`link_name` の組ごとに `owners.json` に覚える。調べられなければ、下の読み取りの失敗と同じに扱う。答えに user id がなければ、その場で登録を止める。分かるまでは、そのスレッドでエージェントを起こさない。
- **失敗が続けば止める。** ほかの読み取りの失敗は `progress.json` の `error` に記録する。続けても直らない失敗では、その場で登録を止める。kind が `permanent` の adapter のエラー、`channel_not_found`、`not_in_channel`、`is_archived`、`invalid_auth`、`token_revoked`、`missing_scope` などの Slack のエラーを名指すメッセージ、設定から消えたワークスペースがこれにあたる。タイムアウトなどほかの失敗は、5回続けて失敗した回で止める。読めたら数え直す。回数制限では止めない。止めた登録は読まず、投稿もせず、`max_active` の枠も空け、一度だけエージェントを起こして知らせる。`/emerald-splash <リンク>` で再開する。

写しは、すでに持っている書き込みの編集や削除を反映しない。投稿が Slack に届いたのに答えが失われたとき（タイムアウトなど）は何も記録されず、次の回にもう一度投稿する。`codex` adapter では Slack が返信の末尾に `Sent using @ChatGPT` のような行を付けるので、ts のない返信を本文で見分けるときはこの行を除いて比べる。

## 必要なもの

- Python 3（標準ライブラリだけ）
- Orca CLI（`orca`）
- `codex` adapter を使うとき: Slack コネクターを自分の名義でつないだ Codex

## インストール

先に Orca で Bot を作る。Bot のホームと、`orca bot list` に出る Bot の名前を渡して実行する。

```bash
orca/automations/hierophant-green/install.sh ~/.orca/bots/<bot> --bot "<bot name>" --set timezone=Asia/Tokyo
```

- このフォルダのスキルを読ませる `<bot home>/skills/emerald-splash/SKILL.md` と `<bot home>/skills/hierophant-green/SKILL.md` を書き、`<bot home>/scripts/hierophant-green` にこのフォルダの `scripts/` へのリンクを作る。
- `<bot home>/config/automations/hierophant-green.yaml` がなければ、`config.example.yaml` をコピーする。
- `automation.json` と `prompt.md` から、Bot に Automation「Hierophant Green」を無効の状態で登録する。時間帯を問わず1分おき、precheck は 300 秒まで、`--results-to none`。`--set schedule=<cron>` で間隔を変える。`--name "<名前>"` で Automation に好きな名前を付けられ、以後のインストールでも毎回渡す。オプションは[インストーラー](../../README.ja.md#automation-を入れる)の説明にある。

Bot のホームで `python3 scripts/hierophant-green/precheck.py` を手で動かして確かめてから、`orca automations edit <id> --enabled` で有効にする。

## 設定

`<bot home>/config/automations/hierophant-green.yaml` を編集する。各キーの説明は `config.example.yaml` のコメントにある。

| 設定 | 既定 | 意味 |
|---|---|---|
| `slack.workspaces.<host>.adapter` | なし（ワークスペース1つは必須） | リンクが `https://<host>/` で始まるスレッドに使う。`codex` または自作の adapter のパス |
| `slack.workspaces.<host>.link_name` | Codex に1つだけある Slack アカウント | そのワークスペースに使う Codex の Slack アカウント名。adapter に渡す |
| `slack.codex.home` | Codex の既定 | `codex` adapter が起動する Codex の `CODEX_HOME` |
| `reply_to_owner` | `"false"` | `"true"` なら、自分の書き込みでもエージェントを起こし、明確に答えるべきものには答える。登録ごとに上書きできる |
| `ignore_users` | なし | 書き込みでエージェントを起こさない Slack の user id |
| `max_active` | `"5"` | 同時に有効にできる登録の数 |
| `poll.quiet_after` | `"5m"` | この長さ新しい書き込みを見ていないスレッドを、静かと見なす |
| `poll.quiet_every` | `"5m"` | 静かなスレッドを読む間隔。動きのあるスレッドを読む間隔は、Automation の schedule で決まる |

たとえば2つのワークスペースを、それぞれ別の Codex のアカウントで読み書きするなら次のように書く。

```yaml
slack:
  workspaces:
    example.slack.com:
      adapter: "codex"
      link_name: "Example"
    example-two.slack.com:
      adapter: "codex"
      link_name: "Example Two"
```

## Adapter

Slack の読み書きはすべて、スレッドの Slack の連携の adapter を通す。`<adapter> --home <bot home> <op>` の形で、stdin と stdout は JSON。失敗したら exit 1 で `{"error": {"kind", "message"}}` を出す。

| Op | 入力 | 出力 |
|---|---|---|
| `own_user` | `{"workspace", "channel", "thread_ts", "url", "link_name"}` | `{"user"}`。adapter が読み書きに使うアカウントの Slack の user id。precheck は Slack の連携ごとに1回だけ聞き、このユーザーを自分として扱う |
| `read_thread` | `{"workspace", "channel", "thread_ts", "url", "link_name", "cursor", "limit"}` | `{"messages": [{"ts", "user", "text"}], "next_cursor"}`。ts が `cursor` より新しい書き込みを古い順に `limit` 件まで（`""` なら最初から）。`next_cursor` は続きを読むときの ts で、終わりなら `""` |
| `list_files` | `read_thread` と同じ | `{"messages": [{"ts", "files": [{"id", "name", "mime_type", "size"}]}], "next_cursor"}`。同じ書き込みの添付を、Slack が持つ一覧から返す。投稿者が打てる本文からは取らない。`size` はバイト数か `null` |
| `read_file` | `{"workspace", "channel", "thread_ts", "url", "link_name", "file_id", "path", "max_bytes"}` | `{"name", "mime_type", "size"}`。ファイルの中身を `path` に書く。`max_bytes` を超えるファイルは kind `too_large` で失敗する |
| `post_reply` | `{"workspace", "channel", "thread_ts", "url", "link_name", "text"}` | `{"ok": true, "ts"}`。返信の ts。Slack の答えに ts がなければ `""` で、そのときは投稿した時刻までの書き込みをすべて答えたものとする |

`link_name` は Slack の連携の `link_name` で、なければ `""`。Slack の回数制限はエラーの kind `rate_limited` で、続けても直らない失敗は `permanent` で返す。

| Adapter | 投稿の名義 | 使うもの |
|---|---|---|
| `codex`（`scripts/slack_codex.py`） | 自分 | `orca/lib/codex_connector` 経由で、Codex の Slack コネクターの `slack.slack_read_user_profile`（自分のプロフィールを `response_format: detailed` で読み、`User ID` の行を使う）、`slack.slack_read_thread`（`oldest` と `limit` つき）、`slack.slack_read_file`、`slack.slack_send_message`。Codex は1ページごと、また読む添付1つごとに起動する。返信の ts は、ツールの答えにある ts かメッセージのリンクから取る。`list_files` はスレッドを `include_structured_content` つきで読み、書き込みごとの `files` を Slack のデータから取る。本文の `Files:` の行は誰でも打てるため。`read_file` は、テキストファイルなら `slack_read_file` の答えの中身を、それ以外は答えにある署名付きの `download_url`（Slack のトークンは要らない）から取る |

adapter の `post_reply` は、送る直前に `post_refusal` を呼ばなければならない。`codex` adapter はそうしている。独自のコネクターで Slack に投稿する Bot は、そのコネクターのガードから同じ判定を呼べる。

```python
sys.path.insert(0, os.path.join(BOT_HOME, "scripts", "hierophant-green"))
from hierophant import post_refusal

refusal = post_refusal(BOT_HOME, args.get("channel_id"), args.get("thread_ts"))
# None: a reply in a registered thread before its deadline, not stopped. A string: why it is refused.
```

## 状態ファイル

すべて `<bot home>/state/hierophant-green/` にある。

| ファイル | 書くもの | 中身 |
|---|---|---|
| `threads.json` | `/emerald-splash`（`scripts/register.py`）だけ | 登録。`id`、`workspace`、`channel`、`thread_ts`、`url`、`expires_at`、`note`、`consult`、`reply_to_owner`（`null` なら設定に従う）、`slack`（コマンドで指定した `adapter` と `link_name`）、`created_at`（登録した時刻。それより前の書き込みには答えない） |
| `progress.json` | `lock` を持った precheck と、エージェントの `state.py`・`slack.py` | 登録ごとに `read_at`、`changed_at`（新しい書き込みを最後に見た時刻）、`complete`、`rate_limited`、`backoff_until`、`error`、`failures`（続けて失敗した回数）、`stopped`（`at` と `reason`）、`stop_reported`（オーナーに知らせた停止の `at`）、`woke_ts`（エージェントを起こした最新の書き込み）、`handled_ts`、`posted`（最近の自分の返信の ts）、`unmatched_reply`（ts なしで投稿した返信。読んで見つかるまで）、`consult_until`、`expiry_reported` |
| `mirror/<id>.json` | `lock` を持った precheck と `slack.py read` | ここまでに読んだスレッドの書き込み |
| `files/<id>/` | `slack.py files`。`state.py done` が `files/` を消す | エージェントを起こした書き込みの添付。その回のあいだだけ置く |
| `owners.json` | `lock` を持った precheck | Slack の連携ごとの自分の user id。キーは `<ワークスペースのホスト> <adapter> <link_name>`。項目を消すと、adapter にもう一度聞く |
| `pending.json` | precheck。`state.py done` が消す | エージェントを起こしたスレッド（起こした書き込みつき）、期限の切れた登録、止まった登録（理由つき）。できてから 20 分未満のあいだ、precheck は誰も起こさない。`slack.py read`、`files`、`post` が触れて時刻を更新するので、長い回が止まったと見なされない |

## テスト

```bash
./orca/automations/hierophant-green/tests/test-hierophant-green.sh
```

偽の adapter（`tests/fake_slack.py`）と、メモリ上の Codex app-server でスクリプトを動かす。本物の Slack には届かない。
