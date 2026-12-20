# Bot Config

> [English (`README.md`)](./README.md) | **日本語 (`README.ja.md`)**

[`orca/lib/bot_config_api.py`](../../lib/bot_config_api.py) と連携し、Orca デスクトップの右サイドバーで選択中 Bot の `worker-models.yaml`、対象 Automation（`crazy-diamond` / `aerosmith`）の `worker_models`、サーバー全体既定（`_orca/worker-models.yaml`）を確認・編集するインスペクタープラグイン。

## インストールと承認

まずマニフェストと構成を検証する。

```bash
orca plugin validate orca/plugins/bot-config --json
```

Orca デスクトップアプリに開発用プラグインとして読み込む。

```bash
orca plugin dev load orca/plugins/bot-config --json
```

このプラグインは `execution: "trusted-worker"` で、`workspace:read`、`terminal:send`、`terminal:read`、`settings:own` を要求する。初回読み込みは `approval_required`（終了コード `3`）で止まるため、`error.data` に出た権限を確認してから `--approve <fingerprint>` 付きで再実行する。

承認後にサイドバーパネルを開く。

```bash
orca plugin open local.bot-config --panel main
```

エディタ用の型定義を生成する場合（`.orca/` は Git 管理外）。

```bash
orca plugin types orca/plugins/bot-config
```

## 設定

Settings → Plugins → Bot Config から設定できる。

| キー | 既定値 | 意味 |
|---|---|---|
| `apiScriptPath` | `""` | 対象ホスト上の `bot_config_api.py` パスの上書き。空なら自動解決する。 |
| `botsRoot` | `""` | 対象ホスト上の `--bots-root` 上書き。空なら `~/.orca/bots` を使う。 |

## ホストと Bot の自動連動

プラグインは `orca-plugin.json` に新しい capability を追加せずに、次の 2 系統からホストを検出する。

1. **Host API（`host-api`）**: `workspace.list()` の開いているワークスペースをホストごとにまとめ（空や `null` の `hostId` は `local` として扱う）、`project.list()` と突き合わせる。`terminal.create` には `workspaceId` が必要なため、開いているワークスペースがないホストは候補から外す。
2. **ペア済みリモート Orca サーバー（`cli-env`）**: `orca environment list --json` を実行し、各環境に対して `orca repo list --environment <id> --json` と `orca worktree ps --environment <id> --limit 50 --json` を並列実行する。各環境は `env:<id>` として登録され、表示名（`name`）が使われる。`environment list` が失敗したときは警告を記録して `host-api` のホストだけを使う。一部の環境の取得に失敗しても、正常な環境はそのまま返す。

各ホストは検出した Bot ワークスペース（`workspaceId`、`displayName`、ディレクトリ名）を保持する。パネルは起動時に `workspace.readContext` を取得し、`workspace.changed` を購読する。

- 左サイドバーで選択中のワークスペースが Bot ワークスペースと一致すると（`workspaceId`、`displayName`、またはキャッシュ済みスナップショットで照合）、その Bot が稼働しているホストと Bot を自動で表示する。同一ホスト内の Bot 切り替えはキャッシュ済みスナップショットを再利用し、再通信しない。
- Bot 以外のワークスペース（または未選択）のときは、Bot を持つホストを自動選択し（0 体のホストは除外）、ヘッダー直下に Bot 切り替え用の `Select` を表示する。

`orca` CLI バイナリは `ENOENT` の場合に次の順で探索する: `ORCA_CLI_COMMAND`（設定時）、`PATH` 上の `orca`、`/opt/homebrew/bin/orca`、`/usr/local/bin/orca`、`$HOME/.local/bin/orca`（`HOME` 設定時）、`/Applications/Orca.app/Contents/Resources/bin/orca`。

各ホストでの優先順位:
- **実行ワークスペース**: (1) 開いている `agent-toolkit` ワークスペース（`project`/`repo`、`name`/`displayName`、`projectId`/`repoId` で判定）、(2) 開いている Bot フォルダのワークスペース（`botHome: true`、`/.orca/bots/`、`\.orca\bots\`）、(3) そのホストで最初のワークスペース。
- **`bot_config_api.py` のパス**: (1) 設定の `apiScriptPath`、(2) 同じホストの `agent-toolkit` プロジェクト/repo のパス（`hiddenAt` が未設定または `null` の repo を優先）、(3) 同じホストの `agent-toolkit` ワークスペース/worktree のパス、(4) 実行時に `$HOME/.config/pstack-out-of-tree` の実体から親ディレクトリを遡って探すフォールバック。
- **初期選択ホスト**: (1) Bot フォルダとスクリプトパスを持つリモートホスト（`ssh:` / `env:`）、(2) Bot フォルダとスクリプトパスを持つローカルホスト、(3) Bot フォルダを持つホスト、(4) `agent-toolkit` を持つリモートホスト、(5) `agent-toolkit` を持つローカルホスト、(6) その他のホスト。

## 使い方

すべてのバックエンド呼び出しはキューで 1 本に直列化され、一時的なバックグラウンドターミナル経由で実行される（`terminal.create` → `terminal.read` → `finally` で必ず `terminal.close`）。`cli-env` ホストでは `orca terminal create --environment <id>` → `orca terminal read --environment <id> --limit 2000` → `finally` で `orca terminal close --environment <id> --tab` を実行する。ペイロードは UTF-8 Base64（`--payload-b64`）で渡し、応答は `--framed` 出力から ANSI エスケープと PTY の折り返しを除去してデコードする。

パネルは区切り線を用いた縦 1 画面レイアウトで構成される。

- **ヘッダー**: 選択中 Bot 名、Agent バッジ、稼働ホスト名、再読み込みボタン（更新中は小さなスピナーを表示）。Bot 以外のワークスペース選択時のみ直下に Bot 切り替え `Select` を表示する。
- **既定 Worker**: 実効モデル、継承元バッジ（`Bot 上書き` / `全体既定` / `Agent 既定`）、および設定時のフォールバック要約を表示する。スイッチを ON にすると上書き入力欄（`supportsEffort: true` の Agent は Effort も表示）が現れる。`antigravity` ではクォータ残量に応じた多段 `fallbacks`（追加・置換・並び替え・削除）と切り替え残量（既定 `5%`、プリセット `10%` / `15%` / `20%` / `30%` / `50%`）も編集できる。フォールバックが空のときは `fallbacks` と切り替え残量をペイロードから省略し、主モデルを変更すると一致するフォールバックを自動で除外する。カタログ外の既存値は警告バッジ付きで維持する。OFF のまま保存すると `deleteWhenEmpty: true` で個別設定ファイルを削除する。
- **Automations**（0 件なら非表示）: `config/automations/*.yaml` を縦に並べる。対応 Automation（`crazy-diamond`、`aerosmith`）は継承選択肢付きの `default` モデル `Select` を持ち、`crazy-diamond` は `by_event` の行の追加・編集・削除に対応する。`antigravity` では `default`（継承時を除く）と `by_event` の両方で `fallbacks` と切り替え残量を編集でき、実効既定にフォールバックがある場合はヘッダーにも要約を表示する。非対応の Automation は「モデル設定なし」の 1 行で表示する。
- **サーバー全体既定**（既定で折りたたみ）: 見出しに現在の設定（フォールバックと切り替え残量を含む）を 1 行要約で表示する。開いたときだけ `_orca/worker-models.yaml` の各 Agent を追加・編集・削除でき、`antigravity` のフォールバックも編集できる。
- **差分確認と保存**: 未保存の変更がある対象にだけ「リセット」「変更を確認」ボタンを表示する。「変更を確認」で `preview` を実行し、`CodeView` に unified diff を表示する。「保存する」で SHA-256 楽観ロック付きの `save` を実行し、返却された最新 `snapshot` で画面を更新する。外部変更による競合時は Callout に再読み込みボタンを表示する。

## テスト

pure logic のテストを Node で直接実行する。

```bash
./orca/plugins/bot-config/tests/test-bot-config-plugin.sh
```

declarative plugin のテストランタイムを含むホストでは Orca の検査コマンドを実行できる。

```bash
orca plugin validate orca/plugins/bot-config --json
orca plugin test orca/plugins/bot-config --json
orca plugin check orca/plugins/bot-config --json
```
