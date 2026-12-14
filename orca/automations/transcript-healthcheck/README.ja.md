# transcript-healthcheck

> [English (`README.md`)](./README.md) | **日本語 (`README.ja.md`)**

Orca のボットが最近のボットのトランスクリプトからつまずき（同じ訂正、聞き直し、行き違い）を探し、その証拠からスキル、ボット、Automation を提案する Automation。結果はボットのチャットに伝え、提案するほどのことがなければ黙っている。

渡したタイムゾーンで平日の 8:44（`44 8 * * 1-5`）に動き、precheck はない。エージェントは `skills/transcript-healthcheck/SKILL.md` に従い、オーナーが提案を選ぶまで、ほかのボットを変えたり何かを作ったりしない。[dr eggbot](../../bots/dr-eggbot/README.ja.md) テンプレートの部品で、どのボットでも動かせる。

posaune0423/pstack-orca から MIT ライセンスで移植した。[NOTICE.md](../../bots/NOTICE.md) を参照。

## 必要なもの

- Orca CLI（`orca`）

## インストール

先に Orca でボットを作る。そのあと、ボットのホームと、`orca bot list` に出るボットの名前を渡して実行する。

```bash
orca/automations/transcript-healthcheck/install.sh ~/.orca/bots/<bot> --bot "<ボットの名前>" --set timezone=Asia/Tokyo
```

- `<bot home>/skills/transcript-healthcheck` に、このフォルダのスキルへのリンクを作る。
- `automation.json` と `prompt.md` から、Automation「transcript-healthcheck」を無効の状態でボットに登録する。`--set schedule=<cron>` で時刻を変えられる。
- 何度実行しても同じ結果になる。ボットに同じ名前の Automation があれば、新しく足さずにそれを使う。オプションは[インストーラー](../../README.ja.md#automation-を入れる)にある。

## Automation を有効にする

インストールが登録した Automation を有効にする。id はインストールが表示したもので、`orca automations list` でも見られる。

```bash
orca automations edit <id> --enabled
```
