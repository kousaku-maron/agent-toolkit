# agent-toolkit

> [English (`README.md`)](./README.md) | **日本語 (`README.ja.md`)**

コーディングエージェント用の道具をまとめるリポジトリです。

| フォルダ | 中身 | 最初に読むところ |
|----------|------|------------------|
| [`pstack-out-of-tree/`](./pstack-out-of-tree/README.ja.md) | [michael-denyer/pstack-claude](https://github.com/michael-denyer/pstack-claude) を、チームのリポジトリにファイルを足さずに使うためのフレームワーク | [クイックスタート](./pstack-out-of-tree/README.ja.md#クイックスタート) |
| [`skills/`](./skills/README.ja.md) | `/capture` など、どのリポジトリからも使えるスキル | [入れ方](./skills/README.ja.md#入れ方) |

2つは別々に入れます。片方だけでも使えます。

## このリポジトリの開発

ルールは [`AGENTS.md`](./AGENTS.md) にあります。PR を出す前に、CI と同じコマンドですべての検査とテストを実行してください。

```bash
./dev/run-all.sh
```

`dev/` にあるリポジトリ全体とスキルの検査と、`pstack-out-of-tree/dev/` にあるフレームワークのテストが動きます。

`.github/workflows/dependabot-auto-merge.yml` は、このリポジトリ自身の actions に対する Dependabot の patch・minor 更新を、PR のほかのチェックがすべて通ったあとにマージします。major 更新は人がマージします。このリポジトリの中だけで動き、wrapper には関係しません。
