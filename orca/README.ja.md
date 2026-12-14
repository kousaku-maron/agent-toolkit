# orca

> [English (`README.md`)](./README.md) | **日本語 (`README.ja.md`)**

Orca のボットの部品と、部品を組み合わせたボット。Automation は、ボットが時刻やイベントで動かす、使い回せる部品。ボットのテンプレートは、人格、スキル、Automation をまとめたもの。

| フォルダ | 中身 |
|---|---|
| [`automations/<名前>/`](./automations/) | 1 つの Automation。`automation.json`、`prompt.md`、`skills/`、`scripts/`、`tests/`、`config.example.yaml`、README の対 |
| [`bots/<名前>/`](./bots/) | 1 つのボットのテンプレート。`bot.json`、`SOUL.md`、`MEMORY.md`、自分だけの `skills/`、README の対。[テンプレートを入れる](./bots/README.ja.md#テンプレートを入れる) |
| [`lib/`](./lib/) | Automation が共有する Python と、Automation とボットに共通のただ 1 つのインストーラー `install.py` |

| Automation | すること |
|---|---|
| [`aerosmith`](./automations/aerosmith/README.ja.md) | Notion のボードで自分に割り当てられたチケットを取って進める |
| [`crazy-diamond`](./automations/crazy-diamond/README.ja.md) | 自分の open な PR を見張り、新しいコンフリクト、CI の失敗、コメントを worker に片付けさせる |
| [`harvest`](./automations/harvest/README.ja.md) | トラッカーのチケットと GitHub の issue・PR の食い違いを見つける |
| [`routine-healthcheck`](./automations/routine-healthcheck/README.ja.md) | 全ボットの Automation のトークンの無駄を調べる |
| [`transcript-healthcheck`](./automations/transcript-healthcheck/README.ja.md) | ボットのトランスクリプトからつまずきを探し、スキル、ボット、Automation を提案する |

## Automation を入れる

先に Orca でボットを作る。各 Automation の `install.sh` に、ボットのホームと、`orca bot list` に出るボットの名前を渡す。

```bash
orca/automations/<名前>/install.sh ~/.orca/bots/<bot> --bot "<ボットの名前>" --set timezone=Asia/Tokyo
```

1. `automation.json` を検査し、ボットを探し、`orca automations list` でそのボットに同じ名前の Automation があるかを見る。入力が足りない、ボットがない、同じ名前の Automation が 2 つある、のどれかなら、何も変えずに止まる。
2. `skills/` の各フォルダを `<bot home>/skills/<スキル>` に、`scripts/` を `<bot home>/scripts/<名前>` にリンクする。`<bot home>/config/<名前>.yaml` がなければ `config.example.yaml` をコピーする。自分のリンクでないファイルは置き換えない。
3. 同じ名前の Automation がなければ、`orca automations create --bot <bot> ... --disabled` で作る。precheck を手で確かめてから `orca automations edit <id> --enabled` で有効にする。
4. あれば、それを使い、何も変えない。`automation.json` と違う設定を 1 つずつ表示する。

もう一度実行しても何も変わらない。

| オプション | すること |
|---|---|
| `--set <入力>=<値>` | `timezone` や `schedule` などの入力を渡す。ターミナルで動かすと、既定値のない入力を聞く。それ以外では止まり、足すべき `--set` を示す |
| `--name "<名前>"` | `automation.json` の名前の代わりに、この名前のボットの Automation（手で作ったものなど）を使う。以後のインストールでも毎回渡す |
| `--update` | 使う Automation の設定のうち、`automation.json` と違うものを書き換える。渡さなかった入力は保存されている値のまま。有効・無効は変えない |
| `--dry-run` | リンク、コピー、作成、書き換えをするかを表示するだけで、何も変えない |

手で作った Automation にインストールが何をするかは、先に `--name "<その名前>" --dry-run` で確かめる。

## automation.json

```json
{
  "name": "harvest",
  "displayName": "Harvest",
  "trigger": {"schedule": "{schedule}"},
  "timezone": "{timezone}",
  "precheck": {"command": "{home}/scripts/harvest/automation-precheck.sh {home}", "timeoutSeconds": 300},
  "runsIn": "new",
  "resultsTo": "none",
  "inputs": {
    "schedule": {"description": "when the precheck runs", "default": "*/15 * * * *"},
    "timezone": {"description": "the IANA timezone the schedule is in, such as Asia/Tokyo"}
  }
}
```

| キー | 必須 | 意味 |
|---|---|---|
| `name` | はい | フォルダの名前 |
| `displayName` | はい | ボットでの Automation の名前。インストーラーはこの名前で既存の Automation を探す |
| `trigger` | はい | `schedule`（5 項目の cron 式か、`FREQ=DAILY;BYHOUR=9;BYMINUTE=0` のような RRULE。`hourly` などのプリセットは、Orca が RRULE に変えて保存し一致しなくなるので受け付けない）か `on`（`"github.pr_opened in={repository} from=me"` のようなイベントのルールの一覧）のどちらか 1 つ |
| `timezone` | いいえ | スケジュールの IANA タイムゾーン。なければ Orca はホストの時計を使う |
| `precheck` | いいえ | `command` と `timeoutSeconds`（Orca の既定は 60、最大 600） |
| `runsIn` | いいえ | `new`（既定）、`chat`、`chat:<id>` |
| `resultsTo` | いいえ | `chat`（既定）、`thread`、`none`、`channel:<チャンネル>` |
| `inputs` | いいえ | インストーラーが聞くもの。`description` と、あれば `default` |

横にある `prompt.md` が Automation のプロンプトになる。`displayName`、`trigger`、`timezone`、`precheck.command` には `{home}`（ボットのホーム）、`{bot}`（ボットの名前）、`{<入力>}` を書ける。`precheck.command` に入れる値はインストーラーがクォートする。入力はすべてどこかで使い、プレースホルダーはすべて入力か `{home}` か `{bot}` にする。このフォルダの `automation.json` は `orca/lib/tests/test_install.py` がすべて検査する。

## テスト

```bash
./orca/lib/tests/test-orca-lib.sh
```

インストーラーのテストは `lib/tests/fake_orca.py` を `orca` として `PATH` の先頭に置き、本物の Orca CLI は呼ばない。
