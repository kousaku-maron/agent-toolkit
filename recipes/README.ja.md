# レシピ

> [English (`README.md`)](./README.md) | **日本語 (`README.ja.md`)**

レシピは、一部のチームにだけある決まり（例：PR を draft で作る）を守らせるための、任意のガードレールです。全 wrapper 共通のルールではないので、`install.sh` はレシピを入れることも、更新することも、チェックすることもしません。

使うときは、各レシピの README の手順でファイルを wrapper にコピーし、その wrapper でコミットします。コピーした時点で、それはその wrapper のものです。自由に書き換えてかまいません。ここでの修正を取り込みたいときは、手で反映してください。

| レシピ | 守らせること | 対応ハーネス |
|--------|--------------|--------------|
| [`draft-pr/`](./draft-pr/README.ja.md) | PR を draft で作る | Claude Code・Codex・Antigravity（PreToolUse hook） |
| [`ja-pr/`](./ja-pr/README.ja.md) | PR のタイトル・本文・コメントを日本語で書く | Claude Code・Codex・Antigravity（PreToolUse hook）と、プロジェクト playbook |
| [`team-proposals/`](./team-proposals/README.ja.md) | ガードレールを足す・変える変更で `guardrails/team-proposals.md` に1行足す（チームへの提案か、個人用の行） | 全ハーネス（guardrail runner の Scope 2 チェック） |
