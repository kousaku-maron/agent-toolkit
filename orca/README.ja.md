# orca

> [English (`README.md`)](./README.md) | **日本語 (`README.ja.md`)**

Orca のボットの部品。Automation は、ボットが時刻やイベントで動かす、使い回せる部品。

| フォルダ | 中身 |
|---|---|
| [`automations/<名前>/`](./automations/) | 1 つの Automation。`automation.json`、`prompt.md`、`skills/`、`scripts/`、`tests/`、`config.example.yaml`、README の対 |
| [`lib/`](./lib/) | Automation が共有する Python と、ただ 1 つのインストーラー `install.py` |
| [`plugins/bot-config/`](./plugins/bot-config/README.ja.md) | `bot_config_api.py` と連携し、Bot と Automation の worker モデル設定を編集する Orca デスクトップ用サイドバープラグイン |

| Automation | すること |
|---|---|
| [`aerosmith`](./automations/aerosmith/README.ja.md) | Notion のボードで自分に割り当てられたチケットを取って進める |
| [`crazy-diamond`](./automations/crazy-diamond/README.ja.md) | 自分の open な PR を見張り、新しいコンフリクト、CI の失敗、コメントを worker に片付けさせる |
| [`harvest`](./automations/harvest/README.ja.md) | トラッカーのチケットと GitHub の issue・PR の食い違いを見つけ、許した場合はチケットのステータスを直す |
| [`hierophant-green`](./automations/hierophant-green/README.ja.md) | コマンドで登録した Slack のスレッドの新しい書き込みに、期限まで代わりに答える |
| [`moody-blues`](./automations/moody-blues/README.ja.md) | 自分の open な PR を、コードを変えないよう指示した別コンテキストの worker に検証させ、証明できた破綻を不変な証跡として残す |

## Automation を入れる

先に Orca でボットを作る。各 Automation の `install.sh` に、ボットのホームと、`orca bot list` に出るボットの名前を渡す。

```bash
orca/automations/<名前>/install.sh ~/.orca/bots/<bot> --bot "<ボットの名前>" --set timezone=Asia/Tokyo
```

1. `automation.json` を検査し、ボットを探し、`orca automations list` でそのボットに同じ名前の Automation があるかを見る。入力が足りない、ボットがない、同じ名前の Automation が 2 つある、のどれかなら、何も変えずに止まる。
2. `skills/` の各フォルダについて、`<bot home>/skills/<スキル>/SKILL.md` を本物のフォルダの中の本物のファイルとして書く。Orca が Bot に出すのはそういうスキルだけで、リンクは出さないため。このファイルはスキルの frontmatter を持ち、本文はこのチェックアウトにあるスキルの `SKILL.md` を読むようエージェントに伝える。スキルの本文の更新は pull だけで届く。`description` など frontmatter を変えたときは、`install.sh` をもう一度実行して書き直す。`scripts/` は `<bot home>/scripts/<名前>` にリンクする。`<bot home>/config/automations/<名前>.yaml` がなければ `config.example.yaml` をコピーする。自分で書いたりリンクしたりしたものでないファイルは置き換えない。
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

## worker のモデル設定

`orca/lib/worker_model.py` は 1 つの coding agent について worker のモデルと reasoning effort を解決する。

`<bots_root>/_orca/worker-models.yaml` と `<bot_home>/config/worker-models.yaml` のトップレベルに coding agent の ID を並べる。`agents:` のような外側のキーは付けない。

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

各エントリに書けるキーは `model`、`effort`、`fallbacks`、`min_remaining_percent`。`model` は必須で、空でない文字列にする。`effort` は省略できる。渡さないときは `effort` の行ごと省く。`effort:` や空文字は検証エラーになる。`yaml_subset.py` は裸の語を文字列として読むため、`effort: null` とは書かない。

`fallbacks` と `min_remaining_percent` は `antigravity` でのみ使える。`fallbacks` は空でない重複なしのモデル ID のリスト（ブロック `- item` またはインライン `[a, b]`）で、`model` と同じ値は書けない。`min_remaining_percent` には `fallbacks` が必須で、`0`〜`100` の整数にする（既定は `5`）。`fallbacks` があり、`model` が既知のクォータグループ（`gemini-*` → `Gemini Models`、`claude-*` / `gpt-*` → `Claude and GPT models`）に属するとき、`worker_model.py` は `agy usage --json`（`AGY_CLI_COMMAND` で差し替え可、タイムアウト 20 秒、1 プロセスで最大 1 回）を呼ぶ。各グループには週と 5 時間の利用枠があり、`min_remaining_percent` は残りが少ないほうと比べる。つまり、週と 5 時間のどちらかの残りがこの値を下回ると、次の候補に切り替わる。`[model, *fallbacks]` を順に見て、残量が `min_remaining_percent` 以上ある最初か、既知グループに属さない最初の候補を選ぶ。すべての既知候補がしきい値未満なら、残量が最も高い候補（同率は先頭側）を選ぶ。CLI 不在・失敗・タイムアウト・不正な JSON・primary グループの欠落は fail-open で `model` を保ち、グループが欠けたフォールバック候補は飛ばす。どちらも理由を stderr に 1 行出し、標準出力の形式は変えない。フォールバックに切り替えたとき、`--format json` には `"fallback_used": true` と `"primary_model"` が加わる。

解決は次の順で見て、最初に見つかった層を返す。

1. 呼び出し元の override（`override`）
2. `<bot_home>/config/worker-models.yaml`（`bot`）
3. `<bots_root>/_orca/worker-models.yaml`（`global`）
4. agent ID だけ、`model` と `effort` は未設定（`default`）

勝った層が `model`、`effort`、`fallbacks`、`min_remaining_percent` をひとまとめで置き換える。下の層の項目は引き継がない。存在する YAML ファイルは毎回すべて読み込んで検証するため、上の層が一致していても下の層が壊れていればエラーになる。ファイルがない、空、またはコメントだけのときは読み飛ばす。

```bash
python3 orca/lib/worker_model.py --home <bot_home> --format shell
```

| オプション | 既定 | 意味 |
|---|---|---|
| `--home DIR` | `.` | ボットのホームディレクトリ |
| `--bots-root DIR` | `ORCA_BOTS_ROOT`、なければ `--home` の親ディレクトリ | `_orca/worker-models.yaml` を持つディレクトリ |
| `--agent ID` | `<home>/bot.json` の `agent` | coding agent の ID |
| `--override-model ID` | なし | 上書きするモデル ID |
| `--override-effort LEVEL` | なし | 上書きする reasoning effort。`--override-model` が必須 |
| `--no-quota-check` | off | `agy usage --json` を呼ばず primary モデルをそのまま使う |
| `--format shell\|args\|json` | `shell` | シェル用にクォートした引数、1 行 1 引数、JSON のどれかで出す |

Python からは `resolve_worker_model` と `format_worker_start_args` を使う。

```python
from worker_model import format_worker_start_args, resolve_worker_model

resolved = resolve_worker_model("claude", bot_home="<bot_home>")
args = format_worker_start_args(resolved)
```

## PR Artifacts

`orca/lib/pr_artifact.py` は拡張機能なしで標準の `gh` CLI から GitHub Pull Request Artifacts に Markdown レポートを公開・更新する共通ヘルパー。

```python
from pr_artifact import publish_pr_artifact

publish_pr_artifact(
    "example-org/example-app",
    42,
    "verification-report",
    "# Verification Report\n",
    commit_oid="0123456789abcdef0123456789abcdef01234567",
)
```

`repo`（`.`/`..` を含まない `OWNER/REPO`）、`pr_number`（正の `int`、`bool` 不可）、`identifier`（`^[A-Za-z0-9._-]+$`、`.`/`..` 不可、ASCII 数字のみ不可）、非空の `body`、任意の `commit_oid`（7〜64 桁の hex を小文字化し、`None` のときはペイロードから省略）を検証する。`gh api --method PUT /repos/{owner}/{repo}/pulls/{pull_number}/artifacts/{identifier} --input -` に標準入力で `{"type": "generic", "body": ...}` を渡し、検証エラー・非 0 終了・タイムアウト・バイナリ不在時は `PrArtifactError` を送出する。`read_pr_artifact(repo, pr_number, identifier, commit_oid)` は、そのコミットに公開した本文を返し、なければ `None` を返す。Markdown 表のセルをエスケープする `escape_md_cell` も提供する。2 つのレポートの日本語の文は `orca/lib/verification_text.py` にある。`orca/lib/verification_artifacts.py` は、保存した検証の証跡を読み、指摘に両方で同じ番号を付ける。`moody-blues`（`verification-report`）と `crazy-diamond`（`verification-triage`）は `publish_pr_artifact: true` のときだけこれを呼ぶ。

## Bot 設定 API

`orca/lib/bot_config_api.py` は、グローバル・Bot 個別・Automation（`crazy-diamond`、`aerosmith`、`moody-blues`）の worker モデル設定と、5 つの Automation（`harvest`、`crazy-diamond`、`aerosmith`、`hierophant-green`、`moody-blues`）の固有設定を読み取り、差分プレビューし、アトミックに保存する JSON CLI。`worker_model.py`、`yaml_subset.py`、各 Automation の設定パーサーを再利用する。

```bash
python3 orca/lib/bot_config_api.py snapshot --bots-root <bots_root> [--orca-cmd <cmd>] [--skip-catalog] [--framed]
python3 orca/lib/bot_config_api.py preview --bots-root <bots_root> [--payload-file <path> | --payload-b64 <base64>] [--skip-catalog] [--framed]
python3 orca/lib/bot_config_api.py save --bots-root <bots_root> [--orca-cmd <cmd>] [--payload-file <path> | --payload-b64 <base64>] [--skip-catalog] [--framed]
```

| サブコマンド | すること |
|---|---|
| `snapshot` | `_orca/worker-models.yaml`、`bot.json` を持つ各 Bot、`config/automations/*.yaml`（既知 4 Automation の `settings`・`settingsExplicitKeys`・`settingsSchema`・`settingsError` を含む）、解決結果（`effective`。`agy usage` は呼ばない）、`orca agent models --agent <id> --json` のカタログを返す。`antigravity` は `supportsEffort: false` として各 effort を `<model>-<effort>` に展開し、設定された `fallbacks` と `minRemainingPercent` を各エントリと `effective` に含める（未設定時は省略）。 |
| `preview` | 入力ペイロードを検証し、ファイルを書き換えずに unified diff を返す。 |
| `save` | 入力ペイロードを検証し、同一ディレクトリ内の一時ファイルへ `fsync` してから `os.replace` で保存する（削除時は `unlink`）。保存後に最新の snapshot を返す。 |

`--framed` を付けると、コンパクトな UTF-8 JSON を `gzip`（`compresslevel=6, mtime=0`）で圧縮し、76 文字ごとに改行した Base64 にして `<<<ORCA_BOT_CONFIG_BEGIN>>>` と `<<<ORCA_BOT_CONFIG_END>>>` の行で囲んで出力する。`preview` と `save` のペイロードは `--payload-file`、`--payload-b64`、または stdin で渡す。

| `target.kind` | 対象パス | ペイロード項目 |
|---|---|---|
| `global_worker_models` | `<bots_root>/_orca/worker-models.yaml` | `expectedSha256`、`agents` |
| `bot_worker_models` | `<bots_root>/<botDir>/config/worker-models.yaml` | `expectedSha256`、`agents`、任意の `deleteWhenEmpty` |
| `automation_worker_models` | `<bots_root>/<botDir>/config/automations/<automation>.yaml` | `expectedSha256`、`workerModels` |
| `automation_settings` | `<bots_root>/<botDir>/config/automations/<automation>.yaml` | `expectedSha256`、`patch` |

すべての編集で `expectedSha256`（不在を期待するときは `null`）が必須になる。現在の SHA-256 と食い違うと `ok: false` と `code: "conflict"` を返して何も書かない。JSON ペイロードでは `antigravity` のエントリに `fallbacks`（`model` と異なる重複なし・空でない文字列配列、解除は `null`）と `minRemainingPercent`（`fallbacks` 必須の `0`〜`100` の整数、解除は `null`）を受け付け、YAML にはブロック形式の `fallbacks:` と `min_remaining_percent:` で書く。パストラバーサル、`--bots-root` の外へ出るシンボリックリンク、`antigravity` への `effort` 指定、他エージェントへの `fallbacks` や `minRemainingPercent` 指定、YAML やパーサーのエラーは `ok: false` と `code: "validation_error"` を返して何も書かない。`automation_worker_models` の編集はトップレベルの `worker_models:` ブロックだけを更新・挿入・削除し、他のキーとコメントを保つ。`automation_settings` の編集は `patch` に指定されたドット区切りキーだけを更新し（`crazy-diamond` の `round_limits` と `int_map` 型の `round_limits.comment.overrides` を含み、ログイン名は小文字化・末尾 `[bot]` 除去で正規化し、空マップは末尾コメントがない限りキーを削除する。`crazy-diamond` の `verifier_artifacts_dir` と、`moody-blues` の `path_globs` と `crazy_diamond_outlook` も、空にすると同じ形でキーを削除する）、コメント・未知キー・複雑なブロック・`worker_models:` を保持したまま、書き込み前に対象 Automation の実パーサーで YAML 全体を検証する。

## テスト

```bash
./orca/lib/tests/test-orca-lib.sh
```

インストーラーのテストは `lib/tests/fake_orca.py` を `orca` として `PATH` の先頭に置き、本物の Orca CLI は呼ばない。
