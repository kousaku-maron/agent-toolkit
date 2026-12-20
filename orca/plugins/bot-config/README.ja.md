# Bot Config

> [English (`README.md`)](./README.md) | **日本語 (`README.ja.md`)**

[`orca/lib/bot_config_api.py`](../../lib/bot_config_api.py) と連携し、Orca デスクトップのサイドバーから Bot の `worker-models.yaml` と対象 Automation（`crazy-diamond` / `aerosmith`）の `worker_models` を確認・編集するプラグイン。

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

## ホストとスクリプトの自動解決

プラグインは `orca-plugin.json` に新しい capability を追加せずに、次の 2 系統からホストを検出する。

1. **Host API（`host-api`）**: `workspace.list()` の開いているワークスペースをホストごとにまとめ（空や `null` の `hostId` は `local` として扱う）、`project.list()` と突き合わせる。`terminal.create` には `workspaceId` が必要なため、開いているワークスペースがないホストは候補から外す。
2. **ペア済みリモート Orca サーバー（`cli-env`）**: `orca environment list --json` を実行し、各環境に対して `orca repo list --environment <id> --json` と `orca worktree ps --environment <id> --limit 50 --json` を並列実行する。各環境は `env:<id>` として登録され、表示名（`name`）が選択欄のラベルに使われる。`environment list` が失敗したときは警告を記録して `host-api` のホストだけを使う。一部の環境の取得に失敗しても、正常な環境はそのまま返す。

`orca` CLI バイナリは `ENOENT` の場合に次の順で探索する: `ORCA_CLI_COMMAND`（設定時）、`PATH` 上の `orca`、`/opt/homebrew/bin/orca`、`/usr/local/bin/orca`、`$HOME/.local/bin/orca`（`HOME` 設定時）、`/Applications/Orca.app/Contents/Resources/bin/orca`。

各ホストでの優先順位:
- **実行ワークスペース**: (1) 開いている `agent-toolkit` ワークスペース（`project`/`repo`、`name`/`displayName`、`projectId`/`repoId` で判定）、(2) 開いている Bot フォルダのワークスペース（`botHome: true`、`/.orca/bots/`、`\.orca\bots\`）、(3) そのホストで最初のワークスペース。
- **`bot_config_api.py` のパス**: (1) 設定の `apiScriptPath`、(2) 同じホストの `agent-toolkit` プロジェクト/repo のパス（`hiddenAt` が未設定または `null` の repo を優先）、(3) 同じホストの `agent-toolkit` ワークスペース/worktree のパス、(4) 実行時に `$HOME/.config/pstack-out-of-tree` の実体から親ディレクトリを遡って探すフォールバック。
- **初期選択ホスト**: (1) Bot フォルダとスクリプトパスを持つリモートホスト（`ssh:` / `env:`）、(2) Bot フォルダとスクリプトパスを持つローカルホスト、(3) Bot フォルダを持つホスト、(4) `agent-toolkit` を持つリモートホスト、(5) `agent-toolkit` を持つローカルホスト、(6) その他のホスト。

ホストが 1 つだけのときはサーバー選択欄を表示しない。2 つ以上あるときだけ **対象サーバー** の Select を表示して切り替えられる（`env:` ホストは環境名を表示）。

## 使い方

すべてのバックエンド呼び出しはキューで 1 本に直列化され、一時的なバックグラウンドターミナル経由で実行される（`terminal.create` → `terminal.read` → `finally` で必ず `terminal.close`）。`cli-env` ホストでは `orca terminal create --environment <id>` → `orca terminal read --environment <id> --limit 2000` → `finally` で `orca terminal close --environment <id> --tab` を実行する。ペイロードは UTF-8 Base64（`--payload-b64`）で渡し、応答は `--framed` 出力から ANSI エスケープと PTY の折り返しを除去してデコードする。

- **Worker モデルタブ**:
  - 全体既定（`_orca/worker-models.yaml`）を Select で編集する。`supportsEffort: true` の Agent はモデルと Effort の Select を表示し（選択中モデルの `efforts` が空なら Effort は非表示）、`supportsEffort: false`（`antigravity`）は展開済みのモデル Select のみ表示する。カタログ外の既存値は `(現在の値: <id>)` と警告バッジ付きで維持する。
  - Bot 個別上書き（`<bot>/config/worker-models.yaml`）を Switch で切り替える。オフのまま保存すると `deleteWhenEmpty: true` で個別ファイルを削除する。
  - 全 Bot の実効モデル（`agent / model / effort / source`）を一覧で確認する。
- **Automations タブ**:
  - Bot を選ぶと配下の `config/automations/*.yaml` を一覧表示する。
  - 対応 Automation（`crazy-diamond`、`aerosmith`）は `default` を編集でき、`crazy-diamond` は `by_event` も追加・編集・削除できる。非対応の Automation は読み取り専用で表示する。
- **保存前の diff 確認**:
  - **変更を確認** を押すと `preview` を実行し、対象ファイルと unified diff を表示する。
  - **保存する** を押すと SHA-256 楽観ロック付きで `save` を実行し、返却された最新 `snapshot` で画面を更新する。外部で変更されていた場合は競合通知を表示し、再読み込みを促す。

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
