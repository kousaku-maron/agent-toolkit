# my-automation

> [English (`README.md`)](./README.md) | **日本語 (`README.ja.md`)**

TODO(template): この Automation がボットのオーナーのために何をするかを、1文で書く。

- precheck（LLM を使わない）が定期的に動き、やることを見つけたときだけエージェントを起こす。TODO(template): 何を探すかを書く。
- TODO(template): エージェントが見つけたものをどうするか、ボットの外に何を書くか、何をしないかを書く。

## 必要なもの

- Python 3（標準ライブラリのみ）
- Orca の CLI（`orca`）

## インストール

先に Orca でボットを作り、`orca bot list` に出るボットの名前とホームディレクトリを渡す。

```bash
orca/automations/my-automation/install.sh ~/.orca/bots/<bot> --bot "<ボットの名前>" --set timezone=Asia/Tokyo
```

Automation「My Automation」を無効の状態で登録する。何を書くかとオプションは[インストーラー](../../README.ja.md#automation-を入れる)を参照。

## 設定

`<bot home>/config/automations/my-automation.yaml` を編集するか、Bot Config を使う。

| 設定 | 既定 | 意味 |
|---|---|---|
| `repositories` | なし（必須） | 見る `OWNER/REPO` のリスト |

## Automation を有効にする

先に precheck を手で動かす。終了コードは、やることがあれば `0`、なければ `1`、設定が誤っていれば `10`。

```bash
~/.orca/bots/<bot>/scripts/my-automation/automation-precheck.sh ~/.orca/bots/<bot>
orca automations edit <id> --enabled
```

## テスト

```bash
./orca/automations/my-automation/tests/test-my-automation.sh
```
