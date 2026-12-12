# agent-toolkit

> [English (`README.md`)](./README.md) | **日本語 (`README.ja.md`)**

コーディングエージェント用の道具をまとめるリポジトリです。

| フォルダ | 中身 | 最初に読むところ |
|----------|------|------------------|
| [`pstack-out-of-tree/`](./pstack-out-of-tree/README.ja.md) | [michael-denyer/pstack-claude](https://github.com/michael-denyer/pstack-claude) を、チームのリポジトリにファイルを足さずに使うためのフレームワーク | [クイックスタート](./pstack-out-of-tree/README.ja.md#クイックスタート) |
| [`skills/`](./skills/README.ja.md) | `/mstack:capture` など、どのリポジトリからも使えるスキル | [入れ方](./skills/README.ja.md#入れ方) |
| [`orca-build/`](./orca-build/README.md) | Orca のリポジトリと AI セッションを VS Code のサイドバーに並べる拡張機能 | [入れ方](./orca-build/README.md#ゲーミング-pc-の-vs-code-サーバーに入れる) |

それぞれ別々に入れます。1つだけでも使えます。

## このリポジトリの開発

ルールは [`AGENTS.md`](./AGENTS.md) にあります。PR を出す前に、CI と同じコマンドですべての検査とテストを実行してください。

```bash
./dev/run-all.sh
```

`dev/` にあるリポジトリ全体とスキルの検査と、`pstack-out-of-tree/dev/` にあるフレームワークのテストが動きます。`orca-build/` のビルドとテストは含みません。[そちらの npm のコマンド](./orca-build/README.md#開発)を使ってください。CI では、`orca-build/` が変わったときに `.github/workflows/orca-build.yml` が実行し、`.vsix` を成果物として残します。

`.github/workflows/dependabot-auto-merge.yml` は、このリポジトリ自身の actions と `orca-build/` の npm パッケージに対する Dependabot の patch・minor 更新を、PR のほかのチェックがすべて通ったあとにマージします。major 更新は人がマージします。このリポジトリの中だけで動き、wrapper には関係しません。
