# agent-toolkit

> [English (`README.md`)](./README.md) | **日本語 (`README.ja.md`)**

コーディングエージェント用の道具をまとめるリポジトリです。

| フォルダ | 中身 | 最初に読むところ |
|----------|------|------------------|
| [`overlays/pstack-out-of-tree/`](./overlays/pstack-out-of-tree/README.ja.md) | [michael-denyer/pstack-claude](https://github.com/michael-denyer/pstack-claude) を、チームのリポジトリにファイルを足さずに使うためのフレームワーク | [クイックスタート](./overlays/pstack-out-of-tree/README.ja.md#クイックスタート) |
| [`orca/`](./orca/README.ja.md) | Orca のボットが時刻やイベントで動かす Automation と、それを登録するインストーラー | [Automation を入れる](./orca/README.ja.md#automation-を入れる) |
| [`plugins/`](./plugins/README.ja.md) | `/mstack:capture` など、どのリポジトリからも使えるスキル | [入れ方](./plugins/README.ja.md#入れ方) |
| [`vscode-extensions/orca-build/`](./vscode-extensions/orca-build/README.ja.md) | Orca のリポジトリと AI セッションを VS Code のサイドバーに並べる拡張機能 | [入れ方](./vscode-extensions/orca-build/README.ja.md#ゲーミング-pc-の-vs-code-サーバーに入れる) |

それぞれ別々に入れます。1つだけでも使えます。

## このリポジトリの開発

ルールは [`AGENTS.md`](./AGENTS.md) にあります。PR を出す前に、CI と同じコマンドですべての検査とテストを実行してください。

```bash
./dev/run-all.sh
```

`dev/` にある検査と、`dev/test-*.sh` にあるリポジトリ全体のテストと、`<部品>/tests/test-*.sh` にある各部品のテスト（たとえば `overlays/pstack-out-of-tree/tests/` にあるフレームワークのテスト）が動きます。`vscode-extensions/orca-build/` のビルドとテストは含みません。[そちらの npm のコマンド](./vscode-extensions/orca-build/README.ja.md#開発)を使ってください。CI では `.github/workflows/orca-build.yml` がすべての PR で動き、`vscode-extensions/orca-build/` が変わったときにこれらを実行して、`.vsix` を成果物として残します。

`.github/workflows/auto-merge.yml` は、次の 2 種類の PR で GitHub の Auto-merge をオンにし、`auto-merge` ラベルを付けます。マージは、`main` の ruleset（`.github/rulesets/main.json`）が求めるチェックが通ったあとに GitHub が行います。ほかの PR と、push で次の条件から外れた PR では Auto-merge をオフにします。このリポジトリの中だけで動き、wrapper には関係しません。

- このリポジトリ自身の actions と `vscode-extensions/orca-build/` の npm パッケージに対する Dependabot の patch・minor 更新。major 更新は人がマージします。
- オーナーが `main` に出した、ドラフトでない PR のうち、差分が 300 行以内で、オーナーにしか届かないか、このリポジトリの中でしか動かないファイルの追加・変更だけのもの。対象は `vscode-extensions/orca-build/`・`plugins/mstack/`・`orca/` の下のファイル、各部品の `tests/` の下のテストファイル（フレームワークの `overlays/pstack-out-of-tree/tests/` を含む）と `dev/test-*.sh`、人向けの `README.md`・`README.ja.md` です。依存の一覧とロックファイル、`.github/` や `.claude-plugin/` などのドットフォルダ、`AGENTS.md`、`CLAUDE.md`、`dev/` の検査そのもの（`check-repo.sh`・`run-all.sh`・`japanese-allowlist.txt`・`lib/`）、`overlays/pstack-out-of-tree/` のそれ以外はすべて人がマージします。一覧は `.github/scripts/auto-merge-gate.sh` の `auto_mergeable` にあります。

`no-auto-merge` ラベルを付けた PR は自動ではマージされません。Auto-merge がすでにオンの PR に付けるとオフになり、外すと改めて判定します。使う前に、リポジトリのラベルのページでこのラベルを一度作ってください。

## 参考にしているリポジトリ

- [posaune0423/pstack-orca](https://github.com/posaune0423/pstack-orca): pstack のスキルと、bot を設計する bot や healthcheck の Automation などの Orca bot テンプレートを、Orca 向けにまとめたリポジトリ。`orca/` に bot を書く前に、完成した bot の構成を見る手本になります。
