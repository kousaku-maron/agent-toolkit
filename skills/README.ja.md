# スキル

> [English (`README.md`)](./README.md) | **日本語 (`README.ja.md`)**

どのリポジトリからも使える個人用スキルです。`pstack-out-of-tree` とは別物です。`scripts/install.sh` はスキルを入れません。スキルを入れても、hook、ルール、playbook は付いてきません。

| スキル | すること |
|--------|----------|
| [`capture/`](./capture/) | `/capture` で、画面の操作か、バグ修正の前後の比較を動画に撮ります。OK を出した動画だけを PR に付けます。打ったときだけ動きます。 |

## 入れ方

このリポジトリの直下で実行します。Claude Code 用のリンクを作るので、`git pull` で更新されます。

```bash
mkdir -p ~/.claude/skills
ln -sfn "$PWD/skills/capture" ~/.claude/skills/capture
```

`/capture` には、Node.js 18 以上と、Google Chrome か Playwright の Chromium が要ります。Playwright がなければ、最初の実行で `~/.cache/agent-toolkit/capture` に入れるコマンドを表示します。動画を PR に付けるには `gh` 2.99.0 以上が要ります。

## 外し方

```bash
rm ~/.claude/skills/capture
rm -rf ~/.cache/agent-toolkit/capture
```

## アプリごとの設定

起動、ログインの代役、テスト用データは、そのアプリのリポジトリか wrapper の `.agents/capture.md` に書きます。[`capture/app-template.md`](./capture/app-template.md) を写して使います。
