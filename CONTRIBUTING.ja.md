# コントリビュート

> [English (`CONTRIBUTING.md`)](./CONTRIBUTING.md) | **日本語 (`CONTRIBUTING.ja.md`)**

## 検査を実行する

ルールは [`AGENTS.md`](./AGENTS.md) にあります。PR を出す前に、ブランチの変更に必要な検査とテストを実行してください。

```bash
./dev/run-all.sh --changed
```

`origin/main` から分かれたあとの変更を、コミットしていないファイルと未追跡のファイルも含めて読み、選んだテストとその理由を表示してから実行します。選び方は、CI が PR で使うものと同じです（[CI](./dev/ci.ja.md#pr-で動くテスト)）。fetch はしません。手元の `origin/main` が古いときは、先に `git fetch origin main` を実行してください。`origin/main` と共通のコミットが見つからないときは、すべてを実行します。

すべての検査とテストを実行するには、次のコマンドを使います。

```bash
./dev/run-all.sh
```

`dev/` にある検査と、`dev/test-*.sh` にあるリポジトリ全体のテストと、`<部品>/tests/test-*.sh` にある各部品のテスト（たとえば `apps/pstack-out-of-tree/tests/` にあるフレームワークのテスト）が動きます。中継のテスト `apps/bot-network/tests/test-bot-network.sh` には Node.js 22.19 以上が要り、最初の実行で npm パッケージを入れます。`apps/vscode-extension-review-desk/` のビルドとテストは含みません。[そちらの npm のコマンド](./apps/vscode-extension-review-desk/README.ja.md#開発)を使ってください。CI では `.github/workflows/review-desk.yml` がすべての PR で動き、`apps/vscode-extension-review-desk/` が変わったときにこれらを実行して、`.vsix` を成果物として残します。

## `orca/` の中で読んでよいもの

Automation が読むのは、自分のフォルダと `orca/lib/` だけです。`orca/lib/` は `settings.py` のほかに Automation を読まず、Automation はほかの Automation のコードを読みません（[`AGENTS.md`](./AGENTS.md) のルール 15）。こうしておくと、ほかの bot を読まずに1つの bot を変えたり消したりでき、1つの bot のエラーがほかを壊すこともありません。

2つの Automation をつなぐときは、設定がパスを指す状態ファイルを使えます。moody-blues は、`crazy_diamond_outlook` を通して crazy-diamond の `outlook.json` をこの形で読みます。テストは bot に入らないので、どの部品を読んでもかまいません。2つの Automation にまたがるテストは `orca/automations/tests/` に置いてください。

Automation の設定項目（型、既定値、検証、Bot Config に出る日本語の文字）は、その Automation の `settings.py` に書きます（ルール 16）。`orca/lib/automation_settings.py` が `automations/*/settings.py` を一覧して読むので、Automation を足すときに `orca/lib/` と `orca/plugins/` を変えなくても、Bot Config に出ます。検査が許す Automation への道は、この一覧だけです。一覧には Automation の名前が出ないので、共通のコードはどの Automation も同じに扱います。また `settings.py` は、Automation が読まれるために書くファイルです。既定値や選択肢は Automation のスクリプトに置き、`settings.py` はそれを import します。import できないものは、2つがずれると `orca/automations/tests/test_bot_config_forms.py` が落ちます。

検査が見つけるものと見つけられないものは、`dev/lib/check-automation-deps.pl` の冒頭にあります。

## Automation を作る

```bash
./dev/new-automation.sh <名前>
```

`dev/automation-template/` をもとに、`orca/automations/<名前>/` を書きます（ルール 17）。できるのは、すべての検査に通り、何もしない Automation です。precheck は設定を読み、やることを見つけず、誰も起こしません。動くものを変えていく形になり、部品の書き忘れもなくなります。

ひな形にあるのは、どの Automation にもあるものだけです。README の絵は1つずつ描くものなので、入れていません。`scripts/state.py` も、コマンドが Automation の覚えることによって変わるので、入れていません。ひな形のファイルが Automation に欠けていると、`dev/check-repo.sh` が落ちます。設定を読むモジュールの名前は自由です。

書き換える文には `TODO(template)` が付いています。`dev/check-repo.sh` は、手元では知らせるだけで、CI では落ちます。`orca/automations/tests/test-new-automation.sh` は、Automation を1つ作って検査を動かします。ひな形が追いついていない変更は、ここで落ちます。

## PR を出したあと

CI は、PR ではその変更に当たるテストだけを、`main` ではすべてのテストを動かします。`main` で落ちると、issue「Tests fail on main」が開きます。

オーナーの PR は、止めるファイル（held file）に触れず、draft でもなければ、必須のチェックが通ったあとに GitHub が自動でマージします。自分でマージしたい PR には、出す前に `no-auto-merge` ラベルを付けてください。止めるファイルを変える PR は、人がマージします。

選び方の表、シャード、Auto-merge の条件は、[`dev/ci.ja.md`](./dev/ci.ja.md) にあります。
