# orca

> [English (`README.md`)](./README.md) | **日本語 (`README.ja.md`)**

Orca のボットに入れる部品。ボットの持ち主が、Automation を選び、入れて、有効にするときに読む。

| Automation | すること | 動く間隔の既定 |
|---|---|---|
| [`aerosmith`](./automations/aerosmith/README.ja.md) | 自分に割り当てられた Notion のチケットから draft PR を作る | 30分 |
| [`moody-blues`](./automations/moody-blues/README.ja.md) | 自分の open な PR を、コードを変えないよう指示した別コンテキストの worker に検証させ、証明できた破綻を証跡として残す | 1分 |
| [`crazy-diamond`](./automations/crazy-diamond/README.ja.md) | 自分の open な PR を見張り、新しいコンフリクト、CI の失敗、コメントを worker に片付けさせる | 1分 |
| [`harvest`](./automations/harvest/README.ja.md) | チケットと GitHub の issue・PR の食い違いを見つけ、許した場合はチケットのステータスを直す | 15分 |
| [`hierophant-green`](./automations/hierophant-green/README.ja.md) | 登録した Slack のスレッドの、答えるべき書き込みに、期限まで代わりに答える | 1分 |

どれも、まず LLM を使わない precheck が動く。エージェントが起きるのは、することがあるときだけ。

ほかのフォルダ:

- [`plugins/bot-config/`](./plugins/bot-config/README.ja.md): worker のモデルと Automation の設定を、Orca の画面で直すプラグイン。
- [`lib/`](./lib/): Automation が共有する Python と、インストーラーの `install.py`。使い方は各ファイルの先頭にある。

## Automation を入れる

1. Orca でボットを作る。
2. その Automation の README の「必要なもの」をそろえる。
3. この checkout の直下で `install.sh` を動かす。ボットのホームと、`orca bot list` に出るボットの名前を渡す。

   ```bash
   orca/automations/<名前>/install.sh ~/.orca/bots/<bot> --bot "<ボットの名前>" --set timezone=Asia/Tokyo
   ```

4. `~/.orca/bots/<bot>/config/automations/<名前>.yaml` を自分の値に直す。
5. precheck を手で動かし、止まらないことを確かめる。Automation ごとのコマンドと、最初の記録の作り方は、その README にある。
6. 有効にする。`<id>` は `orca automations list` に出る。

   ```bash
   orca automations edit <id> --enabled
   ```

`install.sh` は次のことをする。何度動かしても結果は同じになる。

- ボットに `skills/<スキル>/SKILL.md` を書く。Orca がボットに出すのは本物のファイルだけなので、リンクにはしない。中身は、この checkout のスキルを読むようエージェントに伝える。
- `scripts/<名前>` を、この checkout の `scripts/` へのリンクにする。
- 設定ファイルがなければ、`config.example.yaml` をコピーする。
- Automation を無効の状態で作る。同じ名前のものがあれば、それを使い、`automation.json` と違う設定を表示する。

自分で書いたファイルは置き換えない。入力が足りない、ボットがない、同じ名前の Automation が2つある、のどれかなら、何も変えずに止まる。

| オプション | すること |
|---|---|
| `--set <入力>=<値>` | `timezone` や `schedule` などの入力を渡す。ターミナルでは、既定値のない入力を聞く。それ以外では止まり、足すべき `--set` を示す |
| `--name "<名前>"` | この名前の Automation（手で作ったものなど）を使う。以後のインストールでも毎回渡す |
| `--update` | 使う Automation の設定のうち、`automation.json` と違うものを書き換える。渡さなかった入力は保存されている値のまま。有効・無効は変えない |
| `--dry-run` | 何をするかを表示するだけで、何も変えない |

## 結果の受け取り方

Automation の実行は、伝えることを Orca の item にだけ書く。チャットには何も届かない。判断が要るときは、item が Needs you になる。答えは item に書く。

`aerosmith`、`moody-blues`、`crazy-diamond`、`harvest` は、precheck が設定や接続の誤りで止まったときも、item で1回知らせる。precheck の終了コードは、`0` ならエージェントを起こす、`1` ならすることがない、`10` 以上なら誤りで止まった、という意味。

## worker のモデル設定

worker のモデルは、次の順で見て、最初に見つかった設定を使う。

1. Automation の設定ファイルの `worker_models`（`aerosmith`、`moody-blues`、`crazy-diamond` だけ）
2. `~/.orca/bots/<bot>/config/worker-models.yaml`
3. `~/.orca/bots/_orca/worker-models.yaml`（すべてのボット）
4. どれにもなければ、ボットの agent の既定のモデル

2 と 3 のファイルには、coding agent の ID を並べる。

```yaml
antigravity:
  model: gemini-helium-xhigh
  fallbacks:
    - claude-opus-5-5-high
    - claude-sonnet-5-5-high
  min_remaining_percent: 5

claude:
  model: claude-opus-5-6
  effort: high
```

- 見つかった設定をひとまとめで使う。下の順の設定から項目を足すことはない。
- `model` は必須。`effort` は、渡さないなら行ごと省く。
- `fallbacks` と `min_remaining_percent`（既定 `5`）は `antigravity` だけで使える。週と5時間の利用枠のうち、少ないほうの残りがこの % を下回ると、次の候補に切り替わる。どの候補も下回るときは、残りがいちばん多いものを使う。残りを読めないときは `model` のまま動く。
- どれか1つのファイルが壊れていると、使わない順のものでもエラーになる。

ボットで実際に使われるモデルを確かめる。1 の設定は入らない。

```bash
python3 orca/lib/worker_model.py --home ~/.orca/bots/<bot>
```

## 更新と外し方

この checkout を pull すると、スキルの本文とスクリプトはそのまま新しくなる。スキルの `description` が変わったときは、`install.sh` をもう一度動かす。`prompt.md` か `automation.json` が変わったときは、`--update` を付けて動かす。

止めるときは `orca automations edit <id> --disabled`、外すときは `orca automations remove <id>` を動かす。ボットのホームの設定と状態のファイルは残る。

## Automation を作る

`orca/automations/<名前>/` に、`automation.json`、`prompt.md`、`install.sh`、`skills/`、`scripts/`、`tests/`、`config.example.yaml`、README の組を置く。`prompt.md` が Automation のプロンプトになる。設定を [Bot Config パネル](./plugins/bot-config/README.ja.md)に出すには、ほかの Automation と同じ形の `settings.py` を足す。

| `automation.json` のキー | 必須 | 意味 |
|---|---|---|
| `name` | はい | フォルダの名前 |
| `displayName` | はい | ボットでの Automation の名前。インストーラーはこの名前で既存の Automation を探す |
| `trigger` | はい | `schedule`（5項目の cron 式か、`FREQ=DAILY;BYHOUR=9;BYMINUTE=0` のような RRULE）か `on`（`"github.pr_opened in={repository} from=me"` のようなイベントのルールの一覧）のどちらか1つ。`hourly` などのプリセットは受け付けない |
| `timezone` | いいえ | スケジュールの IANA タイムゾーン。なければ Orca はホストの時計を使う |
| `precheck` | いいえ | `command` と `timeoutSeconds`（Orca の既定は60、最大600） |
| `runsIn` | いいえ | `new`（既定）、`chat`、`chat:<id>` |
| `resultsTo` | いいえ | `chat`（既定）、`thread`、`none`、`channel:<チャンネル>` |
| `inputs` | いいえ | インストーラーが聞くもの。`description` と、あれば `default` |

`displayName`、`trigger`、`timezone`、`precheck.command` には、`{home}`（ボットのホーム）、`{bot}`（ボットの名前）、`{<入力>}` を書ける。入力はすべてどこかで使い、プレースホルダーはすべて入力か `{home}` か `{bot}` にする。例は [`harvest/automation.json`](./automations/harvest/automation.json)。

テストは `./orca/lib/tests/test-orca-lib.sh` で動かす。すべての `automation.json` を検査し、本物の Orca は呼ばない。
