# pstack-out-of-tree

> [English (`README.md`)](./README.md) | **日本語 (`README.ja.md`)**

[michael-denyer/pstack-claude](https://github.com/michael-denyer/pstack-claude) を**チーム管理リポジトリを一切汚さず（out-of-tree）**に運用するための、ラッパー＆オーバーレイ基盤です。

`pstack` 本体（550ファイル超）を fork する代わりに、このリポジトリは最小限の構成に留め、案件ラッパー内限定の **Project Playbooks**（`<wrapped_target_repo>/.agents/playbooks/`）と個人用 **Wrapper Repository（`<wrapped_target_repo>`）** でチームリポジトリの外側から制御します。ラッパー外の普段のリポジトリには一切干渉しません（グローバルは `session hook: off`、ラッパー内だけ `session hook: on`）。

---

## 3層アーキテクチャ

| 層 | リポジトリ / 配置場所 | 役割 |
| :--- | :--- | :--- |
| **1. エンジン本体** | [`michael-denyer/pstack-claude`](https://github.com/michael-denyer/pstack-claude)（Claude Code プラグインとして直接導入） | `poteto-mode`、22 playbooks、24 principles、`deslop`、`thermos`、`watch-pr`、`SessionStart` ルーティング hook |
| **2. オーバーレイ＆共通基盤** | **`pstack-out-of-tree`**（このリポジトリ） | 全案件共通の playbook 拡張（`playbooks/`）、モデル既定表（`config/`）、ラッパー雛形（`wrapper-template/`）、汎用 out-of-tree ゲート（`scripts/`） |
| **3. 案件別ラッパー** | `<wrapped_target_repo>/`（案件ごとの個人 Private repo） | 案件固有の `AGENTS.md`（＋2行の `CLAUDE.md` ブリッジ）、`.claude/skills/verify/`、4スコープ `./guardrails/` ルール＆例外、`./worktrees/`、および gitignore された `./<repo>/` |

---

## クイックスタート

### 1. Claude Code に `pstack-claude` をインストール

```text
/plugin marketplace add michael-denyer/pstack-claude
/plugin install pstack@pstack-claude
```

### 2. このオーバーレイをセットアップ（MacBook / Windows WSL2 共通）

```bash
./scripts/install.sh
```

実行すると以下が構成されます：
- `~/.config/pstack-out-of-tree` → このリポジトリへのシンボリックリンク
- `~/.claude/pstack-models.md`（未作成の場合のみ `config/pstack-models.md` から初期生成。既定 `session hook: off` のため、普段の非ラッパー repo は素の Claude Code のまま動き、使いたいときだけ `/pstack:poteto-mode` で起動できます）
- `pstack-claude` が導入済みなら `check-playbooks.mjs` を実行し、全 playbook のアンカー文言が上流と一致しているか検証

### 3. チームリポジトリをラップして使い始める

```bash
./scripts/init-wrapper.sh ~/Workspace/wrap-my-app my-app --clone git@github.com:<org>/my-app.git
cd ~/Workspace/wrap-my-app
claude
```

各ラッパーには専用の `.claude/pstack-models.md`（`session hook: on`）と `.agents/playbooks/wrapper-*.md` シンボリックリンク（gitignore 対象）が配置されるため、**ラッパー内だけで `pstack` ＋ `pstack-out-of-tree` が自動稼働**します。既存ラッパーを別マシン（自宅 Windows WSL2 等）に clone した直後は、1回だけ以下を実行して playbook リンクを張り直します：

```bash
~/.config/pstack-out-of-tree/scripts/install.sh --wrapper .
```

Claude Code は**常に `<wrapped_target_repo>/` 直下から起動**してください（`./<repo>/` や `./worktrees/<task>` の中からは起動しない）。

---

## `pstack-claude` のアップデート手順

```bash
claude plugin update pstack@pstack-claude
./scripts/install.sh --check-only
```

上流の playbook 文言が変わっていた場合、`check-playbooks.mjs` がアンカー不一致の行を明示してエラー終了するので、該当する `playbooks/wrapper-*.md` だけ修正すれば安全に追従できます。

設計方針（制約 A〜D・4スコープガードレール・並列 worktree 時の共有状態ルール）の詳細は [`CUSTOMIZATION_POLICY.md`](./CUSTOMIZATION_POLICY.md) を参照してください。
