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
| `workspaceName` | `agent-toolkit` | `orca/lib/bot_config_api.py` を実行するワークスペース名またはプロジェクト名。複数一致したときはパネル上で切り替えられる。 |
| `botsRoot` | `""` | 対象ホスト上の `--bots-root` 上書き。空なら `~/.orca/bots` を使う。 |

## 使い方

すべてのバックエンド呼び出しはキューで 1 本に直列化され、一時的なバックグラウンドターミナル経由で実行される（`terminal.create` → `terminal.read` → `finally` で必ず `terminal.close`）。ペイロードは UTF-8 Base64（`--payload-b64`）で渡し、応答は `--framed` 出力から ANSI エスケープと PTY の折り返しを除去してデコードする。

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
