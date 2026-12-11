# スキル

> [English (`README.md`)](./README.md) | **日本語 (`README.ja.md`)**

コーディングエージェント用のスキルです。一度入れれば、どのリポジトリでも使えます。

| スキル | すること |
|--------|----------|
| [`capture/`](./capture/) | `/capture` で、動いているアプリの画面を、操作の動画、スクリーンショット、修正前後の比較にします。PR の作業中なら、自分で確かめてから、確認を待たずに PR の説明に付けます。「付けないで」と言えば、手元に残すだけにします。打ったときだけ動きます。 |

## 入れ方

このリポジトリの直下で実行します。Claude Code のスキルのフォルダにリンクを作るので、`git pull` で更新されます。ほかのエージェントでは、そのエージェントがスキルを読むフォルダにリンクを作ってください。エージェントが自分で起動しないようにする設定は、Claude Code で効きます。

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

アプリの起動、ログインの代役、テスト用データは、そのアプリのリポジトリの `.agents/capture.md` に書きます。[`capture/app-template.md`](./capture/app-template.md) を写して使います。
