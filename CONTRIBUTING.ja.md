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

Automation が読むのは、自分のフォルダと `orca/lib/` だけです。`orca/lib/` は Automation を読まず、Automation はほかの Automation のコードを読みません（[`AGENTS.md`](./AGENTS.md) のルール 15）。こうしておくと、ほかの bot を読まずに1つの bot を変えたり消したりでき、1つの bot のエラーがほかを壊すこともありません。

2つの Automation をつなぐときは、設定がパスを指す状態ファイルを使えます。moody-blues は、`crazy_diamond_outlook` を通して crazy-diamond の `outlook.json` をこの形で読みます。テストは bot に入らないので、どの部品を読んでもかまいません。2つの Automation にまたがるテストは `orca/automations/tests/` に置いてください。

`dev/check-repo.sh` の `AUTOMATION_DEPS` には、検査を入れる前からあった読み込みが、理由と行数つきで載っています。実際の行がその数より多くても少なくても、検査は落ちます。検査が見つけるものと見つけられないものは、`dev/lib/check-automation-deps.pl` の冒頭にあります。

## PR を出したあと

CI は、PR ではその変更に当たるテストだけを、`main` ではすべてのテストを動かします。`main` で落ちると、issue「Tests fail on main」が開きます。

オーナーの PR は、止めるファイル（held file）に触れず、draft でもなければ、必須のチェックが通ったあとに GitHub が自動でマージします。自分でマージしたい PR には、出す前に `no-auto-merge` ラベルを付けてください。止めるファイルを変える PR は、人がマージします。

選び方の表、シャード、Auto-merge の条件は、[`dev/ci.ja.md`](./dev/ci.ja.md) にあります。
