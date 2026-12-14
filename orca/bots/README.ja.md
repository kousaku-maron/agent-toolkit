# bots

> [English (`README.md`)](./README.md) | **日本語 (`README.ja.md`)**

ボットのテンプレート。テンプレートは部品を組み合わせたボットで、人格（`SOUL.md`）、最初の記憶（`MEMORY.md` と `memory/`）、そのボットだけが使うスキル、名前で選んだ [`../automations/`](../automations/) の Automation からなる。

| テンプレート | すること | 必要なもの |
|---|---|---|
| [`dr-eggbot`](./dr-eggbot/README.ja.md) | オーナーと一緒に Orca のボットを設計し、作成を提案する | pstack と、Automation の `transcript-healthcheck` と `routine-healthcheck` |
| [`samwise`](./samwise/README.ja.md) | コードベースの庭師。抜いた雑草をすべてルールにして、二度と生えないようにする | pstack |

どちらも posaune0423/pstack-orca から MIT ライセンスで移植したもので、作者は Lauren Tan とされている。元のコミット、ライセンス、移植したファイル、変えたところはすべて [NOTICE.md](./NOTICE.md) にある。

## テンプレートを入れる

1. ボットが動くエージェントに [pstack-claude](https://github.com/michael-denyer/pstack-claude) プラグインを入れる。テンプレートはそのスキルを使い、コピーはしない。
2. Orca でボットを作る。アプリからでも、どれかのボットのチャットで `orca bot create --offer --name "<名前>" --purpose "<目的>"` を使ってもよい。テンプレートの `bot.json` の `purpose` を貼れる。
3. ボットのホーム、テンプレート、`orca bot list` に出るボットの名前を渡してインストーラーを動かす。

   ```bash
   orca/bots/install.sh ~/.orca/bots/<bot> dr-eggbot --bot "<ボットの名前>" --set timezone=Asia/Tokyo
   ```

4. テンプレートの人格を置く。Orca は渡した目的から `SOUL.md` を書き、インストーラーはそれを置き換えない。代わりに、テンプレートの `SOUL.md` で上書きする `cp` コマンドを表示するので、2 つを見比べてから実行する。
5. 登録された Automation を、表示されたコマンド `orca automations edit <id> --enabled` で 1 つずつ有効にする。
6. ボットに話しかける。最初に読むスキルはテンプレートの `SOUL.md` に書いてある。

インストーラーは次のことをする。何度実行しても同じ結果になる。

- `bot.json` と、そこにある Automation をすべて検査し（同じスキルが 2 か所から来てはいけない）、ボットを探し、各 Automation の入力を決める。どれかが失敗したら、何も変えずに止まる。
- `SOUL.md`、`MEMORY.md`、`memory/` の下の各ファイルを、ホームにないものだけコピーする。あるものは置き換えない。ホームの `SOUL.md` がテンプレートのものと違えば、手順 4 の `cp` コマンドを表示する。
- テンプレートの各スキルを `<bot home>/skills/<スキル>` にリンクする。
- 各 Automation を [`../README.ja.md`](../README.ja.md#automation-を入れる) のとおりに入れる。スキルとスクリプトをリンクし、Automation を無効で登録するか、ボットに同じ名前のものがあればそれを使う。`timezone` のように複数の Automation が取る入力は、1 回渡すか 1 回聞くだけでよい。

`--update` と `--dry-run` は Automation 1 つのときと同じように使える。フォルダからテンプレートを取り込む Orca のコマンドはない。`orca bot create --template` が取るのは Orca に組み込みのテンプレートだけ。

## bot.json

```json
{
  "name": "dr-eggbot",
  "displayName": "dr eggbot",
  "purpose": "Designs high-quality Orca bots. ...",
  "requires": {"plugins": ["pstack"]},
  "gettingStarted": "design-orca-bot",
  "skills": ["design-orca-bot", "make-bot-ui"],
  "automations": ["transcript-healthcheck", "routine-healthcheck"],
  "source": {"repository": "https://github.com/posaune0423/pstack-orca", "commit": "<full SHA>",
             "path": "bots/dr-eggbot", "license": "MIT", "creator": "Lauren Tan"}
}
```

| キー | 必須 | 意味 |
|---|---|---|
| `name` | はい | フォルダの名前 |
| `displayName` | はい | Orca でボットに付ける名前 |
| `purpose` | はい | `orca bot create --offer --purpose` に渡す 1 段落 |
| `requires.plugins` | いいえ | ボットのエージェントに要るプラグイン。インストーラーは表示するだけで、入れはしない |
| `gettingStarted` | はい | ボットが最初に読むスキル。ボットのスキルか、その Automation のスキルのどれか |
| `skills` | いいえ | このテンプレートの `skills/` にあるフォルダ。それぞれに `SKILL.md` があり、`skills/` のフォルダはすべて書く |
| `automations` | いいえ | `../automations/` にあるフォルダの名前。インストーラーが聞くのは、これらの入力 |
| `source` | いいえ | 移植したテンプレートの出どころ。`repository`、`commit`（完全な SHA）、`path`、`license`、`creator` |

横に `SOUL.md` と `MEMORY.md` が要り、`memory/` はあってもなくてもよい。各テンプレートと、その `SOUL.md` がボットの受け取るスキルをすべて挙げていることは、`orca/lib/tests/test_install_bot.py` が検査する。

## テスト

```bash
./orca/lib/tests/test-orca-lib.sh
```

各テンプレートを `mktemp -d` のホームに入れ、`lib/tests/fake_orca.py` を `orca` として `PATH` の先頭に置く。本物の Orca CLI は呼ばない。
