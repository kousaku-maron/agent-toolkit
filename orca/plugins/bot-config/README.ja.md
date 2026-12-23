# Bot Config

> [English (`README.md`)](./README.md) | **日本語 (`README.ja.md`)**

[`orca/lib/bot_config_api.py`](../../lib/bot_config_api.py) と連携し、Orca デスクトップの右サイドバーで選択中 Bot の `worker-models.yaml`、5 つの Automation（`harvest` / `crazy-diamond` / `aerosmith` / `hierophant-green` / `moody-blues`）の固有設定、対象 Automation（`crazy-diamond` / `aerosmith` / `moody-blues`）の `worker_models`、サーバー全体既定（`_orca/worker-models.yaml`）を確認・編集する HTML パネルプラグイン。ビルド不要・外部ネットワーク読み込みなしで動作し、Orca の `--orca-*` テーマ変数と `orca.on('theme', ...)` でライト/ダーク両テーマに追従する。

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

各ホストは検出した Bot ワークスペース（`workspaceId`、`displayName`、ディレクトリ名）を保持する。パネルは起動時に `workspace.readContext` を取得し、`orca.on('workspace.changed', ...)` を購読する。

- 左サイドバーで選択中のワークスペースが Bot ワークスペースと一致すると（`workspaceId`、`displayName`、またはキャッシュ済みスナップショットで照合）、その Bot が稼働しているホストと Bot を自動で表示する。同一ホスト内の Bot 切り替えはキャッシュ済みスナップショットを再利用し、再通信しない。
- Bot 以外のワークスペース（または未選択）のときは、Bot を持つホストを自動選択し（0 体のホストは除外）、ヘッダーカード内に Bot 切り替えセレクトを表示する。

`orca` CLI バイナリは `ENOENT` の場合に次の順で探索する: `ORCA_CLI_COMMAND`（設定時）、`PATH` 上の `orca`、`/opt/homebrew/bin/orca`、`/usr/local/bin/orca`、`$HOME/.local/bin/orca`（`HOME` 設定時）、`/Applications/Orca.app/Contents/Resources/bin/orca`。

各ホストでの優先順位:
- **実行ワークスペース**: (1) 開いている `agent-toolkit` ワークスペース（`project`/`repo`、`name`/`displayName`、`projectId`/`repoId` で判定）、(2) 開いている Bot フォルダのワークスペース（`botHome: true`、`/.orca/bots/`、`\.orca\bots\`）、(3) そのホストで最初のワークスペース。
- **`bot_config_api.py` のパス**: (1) 設定の `apiScriptPath`、(2) 同じホストの `agent-toolkit` プロジェクト/repo のパス（`hiddenAt` が未設定または `null` の repo を優先）、(3) 同じホストの `agent-toolkit` ワークスペース/worktree のパス、(4) 実行時に `$HOME/.config/pstack-out-of-tree` の実体から親ディレクトリを遡って探すフォールバック。
- **初期選択ホスト**: (1) Bot フォルダとスクリプトパスを持つリモートホスト（`ssh:` / `env:`）、(2) Bot フォルダとスクリプトパスを持つローカルホスト、(3) Bot フォルダを持つホスト、(4) `agent-toolkit` を持つリモートホスト、(5) `agent-toolkit` を持つローカルホスト、(6) その他のホスト。

## 使い方

すべてのバックエンド呼び出しはキューで 1 本に直列化され、一時的なバックグラウンドターミナル経由で実行される（`terminal.create` → `terminal.read` → `finally` で必ず `terminal.close`）。`cli-env` ホストでは `orca terminal create --environment <id>` → `orca terminal read --environment <id> --limit 2000`（`limited` 時は `oldestCursor` / `nextCursor` から `--cursor` でページング） → `finally` で `orca terminal close --environment <id> --tab` を実行する。ペイロードは UTF-8 Base64（`--payload-b64`）で渡し、応答は `--framed` の `gzip` 圧縮・76 文字折り返し Base64 出力から ANSI エスケープと PTY の折り返しを除去して展開・デコードする。`<<<ORCA_BOT_CONFIG_BEGIN>>>` 欠落のまま `<<<ORCA_BOT_CONFIG_END>>>` だけが届いた場合は 75 秒タイムアウトを待たずに即座にエラーで終了する。

パネルは Orca 本体の Bot 設定画面と同じグループ行デザインで、3 セクション構成となっている。

- **ヘッダーカード**: 選択中 Bot 名、Agent バッジ、稼働サーバー名、再読み込みボタン（読み込み中は回転表示）。Bot 以外のワークスペース選択時のみカード内に Bot 切り替えセレクトを表示する。
- **サーバー（`_orca/worker-models.yaml`）**: 設定済みの Agent だけを `Claude の Worker` / `Codex の Worker` / `Antigravity の Worker` として並べる。見出し右端の `+` で未設定 Agent を追加でき、行クリックでモーダル編集、ホバー時の `×` で即削除・保存する。0 件ならカードやダミー行を表示しない。
- **Bot（`<bot>/config/worker-models.yaml`）**: サーバーと同一の UI・操作感で、YAML に定義された Agent だけを表示する。`+` から追加して保存すると YAML を作成し、最後の 1 件をホバー `×` で削除すると `deleteWhenEmpty: true` で YAML ファイル自体を削除する。
- **Automations（`<bot>/config/automations/*.yaml`）**: Automation が 0 件ならセクション自体を非表示にする。既知の 5 Automation（`harvest`、`crazy-diamond`、`aerosmith`、`hierophant-green`、`moody-blues`）は Automation 名のサブヘッダー＋丸角グループカードに `settingsSchema` に基づく型別コントロール（即保存の真偽値トグルスイッチ、コンパクト選択モーダルを開く列挙値行〔`crazy-diamond` のアクションでは `skill:` に続けてスキル名も入力できる。保存済みの値が選べない値なら、選び直すまでそのまま残し、赤で示す〕、コンパクト編集モーダルを開く数値・文字列行〔YAML 未記載時は控えめな「既定」表示付き〕、`+` 追加モーダルとホバー `×` 削除を備えた文字列リスト行、`crazy-diamond` の `round_limits.comment.overrides` などアカウント別の数値上限マップ行〔行クリックで回数編集、ホバー `×` で削除、見出し右の `+` で正規化ログイン名と上限回数を追加するモーダル〕）を並べる。`crazy-diamond`、`aerosmith`、`moody-blues` の `worker_models`（`default`。`crazy-diamond` は `by_event` も）も同じカード内に並び、ヘッダー右の `+` から追加、行クリックでモデル選択モーダル編集、ホバー `×` で削除できる（全削除時は `worker_models` ブロックを除去する）。どのコントロールでも編集できない入れ子の設定（`harvest` の `hooks`、`crazy-diamond` の `replies`、`hierophant-green` の `slack.workspaces` など）は YAML ファイルで編集し、保存してもそのまま残る。その他の未知 Automation は読み取り専用の静かな行として表示する。
- **その場で開くセレクターモーダル**: 各行または `+` を押すとオーバーレイモーダルが開き、モデル名・ID 検索、選択中チェックマーク、カタログ外既存値の警告付き先頭固定、`supportsEffort: true` かつモデルの `efforts` が非空のときのみ表示されるセグメント式 Effort バー、`antigravity` のみの多段 `fallbacks`（追加・上下入替・削除、重複・主モデル自動除外）と切り替え残量セレクト（既定 `5%`、プリセット `10%` / `15%` / `20%` / `30%` / `50%`）を提供する。この % は、週と 5 時間の利用枠のうち少ないほうの残りを指し、下回ると次の候補に切り替わる。モーダルのセレクトの下にも同じ説明を出す。「保存」は SHA-256 楽観ロック付きで `save` を実行し、競合や検証エラーはモーダルを閉じずにインライン表示する。保存通信中は Esc やバックドロップクリックでの誤クローズを防ぐ。

## テスト

Node で純粋ロジックのテスト（`core.ts` / `domain.js` / `panel-state.js`）を実行する。

```bash
./orca/plugins/bot-config/tests/test-bot-config-plugin.sh
```

`orca/automations/` のすべての Automation が自分のカードを持ち、`config.example.yaml` の各キーに入力項目か、項目を置かない理由があることを確かめる。Automation や設定キーを足す PR でも、このテストが走る。

```bash
./orca/automations/tests/test-bot-config-forms.sh
```

Orca CLI でプラグインマニフェストと構成を検証する。

```bash
orca plugin validate orca/plugins/bot-config --json
```
