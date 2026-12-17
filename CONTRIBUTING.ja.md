# コントリビュート

> [English (`CONTRIBUTING.md`)](./CONTRIBUTING.md) | **日本語 (`CONTRIBUTING.ja.md`)**

## 検査を実行する

ルールは [`AGENTS.md`](./AGENTS.md) にあります。PR を出す前に、すべての検査とテストを実行してください。

```bash
./dev/run-all.sh
```

`dev/` にある検査と、`dev/test-*.sh` にあるリポジトリ全体のテストと、`<部品>/tests/test-*.sh` にある各部品のテスト（たとえば `overlays/pstack-out-of-tree/tests/` にあるフレームワークのテスト）が動きます。`vscode-extensions/orca-build/` のビルドとテストは含みません。[そちらの npm のコマンド](./vscode-extensions/orca-build/README.ja.md#開発)を使ってください。CI では `.github/workflows/orca-build.yml` がすべての PR で動き、`vscode-extensions/orca-build/` が変わったときにこれらを実行して、`.vsix` を成果物として残します。

## CI

`.github/workflows/check.yml` は、テストをシャードに分けて実行します。シャードごとのジョブが `./dev/run-all.sh --shard <k>/<n>` を実行します。`main` への push と、毎日 03:00（日本時間）の定期実行では、Ubuntu と macOS ですべてのテストを実行します。ただし `orca/` の下のテストは Ubuntu でだけ実行します。Bot は Linux でしか動かないためです。PR では macOS を実行しません。`dev/select-tests.sh` が決めるとおり、Ubuntu で `dev/check-repo.sh` と、変わった部品のテストだけを実行します。変更によっては、同じテスト（`orca/` の下を除く）を Ubuntu の `bash:3.2` コンテナでも実行し（`.github/scripts/run-bash32.sh`）、macOS に入っている Bash 3.2 で確かめます。

| PR が変えるもの | 実行するもの | Bash 3.2 |
|---|---|---|
| `orca/automations/<Bot>/` | その Bot のテストと `orca/automations/tests/` | 飛ばす |
| `orca/lib/` | そのテストと `orca/automations/` の下のすべてのテスト | 飛ばす |
| `orca/` の下のそれ以外 | `orca/` の下のすべてのテスト | 飛ばす |
| `.claude/skills/` のプロジェクトのスキル | 名前の先頭が Bot の名前なら（`harvest-status-writes` など）その Bot のテストと、`plugins/mstack/tests/test-add-formal-verification-oracle.sh` | 飛ばす |
| `overlays/pstack-out-of-tree/` | そのテスト | Markdown 以外なら実行する |
| `plugins/mstack/` | そのテストと `dev/test-marketplace.sh` | Markdown 以外なら実行する |
| `plugins/README.md`、`plugins/README.ja.md`、`.claude-plugin/marketplace.json` | `dev/test-marketplace.sh` | 飛ばす |
| `vscode-extensions/orca-build/` | `dev/check-repo.sh` だけ | 飛ばす |
| `dev/japanese-allowlist.txt` | `dev/test-check-repo.sh` | 飛ばす |
| それ以外の Markdown、`.agents/skills/`、`.agents/capture/` | `dev/check-repo.sh` だけ | 飛ばす |
| それ以外のファイル（`dev/`、`.github/`、リポジトリ直下のファイルなど） | すべてのテスト | 実行する |

`orca/` の外のシェルスクリプト（`.sh` のファイルか、bash か sh のシバンを持つファイル）を変えた PR では、場所にかかわらず Bash 3.2 のジョブも実行します。このジョブが確かめるのは Bash 3.2 で、macOS の BSD のツールではありません。そのツールでだけ出る違いは `main` で落ちます。`main` で macOS のテストが落ちると、`macos-alert` のジョブが issue「macOS tests fail on main」を開き（`.github/scripts/macos-alert.sh`）、落ち続ける間はコメントし、通ったら閉じます。

`dev/select-tests.sh` は、コストの予算ごとに 1 つのシャードを割り当てます。上限は Ubuntu で 10、macOS で 2、Bash 3.2 で 3 です。Ubuntu の 10 個のジョブはすべて同時に始まり、それぞれが `dev/select-tests.sh --ubuntu-shard <k>` で自分のシャードを求めます。PR に必要なシャードの数を超えたジョブは何も実行しません。Select tests のジョブを待つのは macOS と Bash 3.2 のジョブだけです。shellcheck は、シャードが `dev/check-repo.sh` か `dev/test-check-repo.sh` を実行するときだけ入れます。各テストのコストと分割数は `dev/run-all.sh` の `cost_of` にあります。`dev/test-check-repo.sh`、`overlays/pstack-out-of-tree/tests/test-pre-tool-use.sh`、`overlays/pstack-out-of-tree/tests/test-guardrail-runner.sh`、`orca/` の下のテストは `TEST_PART=<k>/<n>` を読み、その部分のケースだけを実行します。`--shard` は、コストの大きい部分から順に、その時点でコストの合計がいちばん小さいシャードへ割り当てます。`main` の ruleset が求める `check-repo (ubuntu-latest)` は、Ubuntu と Bash 3.2 のシャードがすべて成功したときに成功します。macOS を待つものはありません。ジョブの中では、テストはすべての CPU を使います。`dev/test-check-repo.sh` はケースを同時に実行し、`dev/check-repo.sh` は shellcheck を 4 ファイルずつ並列に実行し、`orca/` の下のテストは `dev/lib/unittest_parallel.py` で CPU ごとに 1 プロセスずつ実行します。

## Auto-merge

`.github/workflows/auto-merge.yml` は、次の 2 種類の PR で GitHub の Auto-merge をオンにし、`auto-merge` ラベルを付けます。マージは、`main` の ruleset（`.github/rulesets/main.json`）が求めるチェックが通ったあとに GitHub が行います。ほかの PR と、push で次の条件から外れた PR では Auto-merge をオフにします。このリポジトリの中だけで動き、wrapper には関係しません。

- このリポジトリ自身の actions と `vscode-extensions/orca-build/` の npm パッケージに対する Dependabot の patch・minor 更新。major 更新は人がマージします。
- オーナーが `main` に出した、ドラフトでない PR のうち、差分が 300 行以内で、オーナーにしか届かないか、このリポジトリの中でしか動かないファイルの追加・変更だけのもの。対象は `vscode-extensions/orca-build/`・`plugins/mstack/`・`orca/` の下のファイル、各部品の `tests/` の下のテストファイル（フレームワークの `overlays/pstack-out-of-tree/tests/` を含む）と `dev/test-*.sh`、人向けの `README.md`・`README.ja.md` です。依存の一覧とロックファイル、`.github/` や `.claude-plugin/` などのドットフォルダ、`AGENTS.md`、`CLAUDE.md`、`dev/` の検査そのもの（`check-repo.sh`・`run-all.sh`・`japanese-allowlist.txt`・`lib/`）、`overlays/pstack-out-of-tree/` のそれ以外はすべて人がマージします。一覧は `.github/scripts/auto-merge-gate.sh` の `auto_mergeable` にあります。

`no-auto-merge` ラベルを付けた PR は自動ではマージされません。Auto-merge がすでにオンの PR に付けるとオフになり、外すと改めて判定します。使う前に、リポジトリのラベルのページでこのラベルを一度作ってください。
