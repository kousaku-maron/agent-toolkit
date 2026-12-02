# レシピ: ガードレールごとに team-proposals.md へ書く

> [English (`README.md`)](./README.md) | **日本語 (`README.ja.md`)**

`guardrails/team-proposals.md` の更新が止まっている wrapper 向けです。wrapper のルール4は「チームが持つべき変更は team-proposals.md へ」と書いていますが、ガードレールを足したときにそれを求めるものがありません。そのため新しいチェックが `./guardrails/` にたまり、チームに届きません。

`team-proposals.sh` は guardrail runner の Scope 2 チェックです。wrapper の差分がガードレールを足すか変えていて、`guardrails/team-proposals.md` に行が増えていなければ落とします。runner を通るすべての経路（bot の worker、手で動かす Claude Code・Codex、`/correct`）で効きます。

## チェックの中身

見るのは target リポジトリではなく wrapper リポジトリの差分です。wrapper の `origin/HEAD`・`origin/main`・`origin/master`・`main`・`master`（先に見つかったもの）との merge base から作業ツリーまでの変更で、未追跡のファイルも含みます。リモートに push する wrapper では、まだ push していない変更すべてです。リモートがなく `main` に直接コミットする wrapper では、まだコミットしていない変更です。

| 差分の中身 | 結果 |
|------------|------|
| `guardrails/` 配下で足した・変えたファイルがない | 通る |
| `guardrails/team-proposals.md`・`guardrails/exceptions.yaml`・このチェック自身だけ | 通る |
| ガードレールを消しただけ | 通る |
| ガードレール（checks、hooks、lint ルール、overlay テストなど `guardrails/` 配下のファイル）を足した・変えた。`team-proposals.md` に表の行か `- personal:` の行が増えた | 通る |
| ガードレールを足した・変えた。`team-proposals.md` にどちらも増えていない | 落ちる。変わったガードレールと直し方を2通り表示する |
| wrapper がそれ自体の git リポジトリでない、またはまだコミットがない | exit 75（未チェック） |

`team-proposals.md` の空行や表の区切り行は数えません。消した行の数を差し引いて数えるので、行の書き換え（Status の変更など）は新しい行になりません。求めるのは変更ごとに1行で、ガードレールごとに1行ではありません。提案が PR 中か、取り込み済みか、見送りかは Status 列を更新する側の担当で、このチェックは見ません。

## 行の書き方

そのガードレールをチームが持つべきか決めて、`guardrails/team-proposals.md` に次のどちらかを足します。

- **チーム向け:** 表に1行足す。

  ```markdown
  | 2026-12-02 | ハンドラに debug 出力が残る | チームの lint 設定に no-console ルールを足す | proposed |
  ```

- **個人用（チームには出さない）:** ファイル末尾の `## Personal (not for the team)` 見出しの下に、ガードレールのパスと wrapper に置く理由を1行で書く。

  ```markdown
  ## Personal (not for the team)

  - personal: guardrails/scope1-diff/no-debug.sh: この出力を残すのはエージェントだけ
  ```

落ちたときは、今日の日付入りで両方の書き方を表示します。

```text
FAIL: [team-proposals] These guardrails changed, and guardrails/team-proposals.md has no new line:
  - guardrails/scope1-diff/no-debug.sh
Decide whether the team should own each one, then add to guardrails/team-proposals.md either
  a table row:  | 2026-12-02 | <mistake class> | <clean change in the team repo> | proposed |
  or, under '## Personal (not for the team)':  - personal: <guardrail path>: <why it stays in the wrapper>
```

## wrapper に入れる

wrapper のルートで次を行います。

1. チェックをコピーする。

   ```bash
   mkdir -p guardrails/scope2-cochange
   cp ~/.config/pstack-out-of-tree/recipes/team-proposals/team-proposals.sh guardrails/scope2-cochange/
   chmod +x guardrails/scope2-cochange/team-proposals.sh
   ```

2. `guardrails/team-proposals.md` の末尾に個人用の節を足し、個人用の行をどこに書くかエージェントに見えるようにする。

   ```markdown
   ## Personal (not for the team)

   Guardrails that stay in this wrapper, one line each: `- personal: <path>: <why>`.
   ```

3. `AGENTS.md` の Project Notes にあるルール表に1行足す。

   ```markdown
   | A change that adds or edits a guardrail adds a row to `guardrails/team-proposals.md`, or a `- personal:` line when the team should not own it | `guardrails/scope2-cochange/team-proposals.sh` |
   ```

4. wrapper に1つ以上コミットがある状態で動きを確かめてから、チェック・`team-proposals.md`・`AGENTS.md` をコミットする。

   ```bash
   ./scripts/guardrail-runner.sh --scope 2                      # 通る（チェックは自分自身のファイルを数えない）
   touch guardrails/scope1-diff/try.sh
   ./scripts/guardrail-runner.sh --scope 2                      # 落ちて guardrails/scope1-diff/try.sh を表示する
   rm guardrails/scope1-diff/try.sh
   ```

止めるときは、ファイルを消すか実行権を外します。runner は実行権のないファイルを飛ばします。

## 限界

- わかるのは `team-proposals.md` に行が増えたことだけです。その行が変わったガードレールについてのものか、チーム向けの行がよい提案かはわかりません。そこはエージェントとレビュアーの判断です。
- チェックを入れる前にたまった分は見つけません。足りない行は一度だけ手で足してください。
- リモートに push したガードレールや、リモートのない wrapper で `main` にコミットしたガードレールは merge base に入るので、その後の実行では見えません。それより前の実行で止めます。
