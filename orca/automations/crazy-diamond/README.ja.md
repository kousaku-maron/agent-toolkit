# crazy-diamond

![ピンクの装甲の人物が赤い失敗のチェックを拳で砕き、緑の成功のチェックが現れている](./assets/hero.webp)

> [English (`README.md`)](./README.md) | **日本語 (`README.ja.md`)**

自分の open な PR を Orca Bot が見張り、起きたことを worker に片付けさせる Automation。

スタンドのクレイジー・ダイヤモンドが壊れたものを直すように、壊れた PR を直す。

- precheck（LLM を使わない）が定期的に GitHub の GraphQL を1回だけ呼ぶ。設定したリポジトリにある自分の open な PR について、4種類の変化を探す。新しいコンフリクト、head コミットでまだ伝えていない CI 失敗、新しいコメントか編集されたコメント、および（`verifier_artifacts_dir` 設定時）head コミットの verifier artifact にある `blocking` 指摘か、まだ判断していない `suggestion` 指摘。
- 変化があるときだけ Automation のエージェントが起き、`skills/crazy-diamond/SKILL.md` に従って、変化をその PR の worker に渡す。worker は PR ごとに1つ。
- 積み重なった PR は下から順に直す。同じスタックにない PR は並行して直す。[どの PR から始めるか](#どの-pr-から始めるか)を見る。worker は同時に `max_parallel_workers` 個（既定 4）まで動かす。worker が動いている PR の変化は、その worker に渡す。
- worker は PR 自身の head ブランチ（または変更を連鎖取り込みする自分の open なスタック PR の head ブランチ）にだけ push し、force-push はしない。返信は既定では下書きにし、自分で送るか、[PR の item で認める](#オーナーが決めた後)。ただし、人の同意やお礼だけのコメントには、すぐ thumbs-up のリアクションを付ける。config の `replies` で、一部の返信を普通のコメントとして投稿させられる。レビューの Submit、承認、変更依頼、スレッドの解決はせず、PR を開く、ready にする、マージする、閉じることもしない。
- worker は、変化のあとの次の precheck で始める。誰かが hold している PR では始めない。CI 失敗だけは、その head で実行中のチェックがなくなるまで最長 6 時間待ち、1つの worker が全部の失敗をまとめて受け取る。ほかの人が PR に push したことに気づいた worker は、その上に重ねずに止まり、残りの作業は次の worker が新しい head でやり直す。[crazy-diamond を PR から遠ざける](#crazy-diamond-を-pr-から遠ざける)を見る。

## アクション

変化の種類ごとに、設定の `actions` でアクションを決める。

| 種類 | 既定のアクション | 動き |
|---|---|---|
| `conflict` | `fix` | worker がベースブランチを PR にマージし（rebase ではなく merge）、チェックを走らせて push する。そのあと、上に積み上がった自分の open なスタック PR へ下から 1 本ずつ連鎖取り込みし、push ごとに CI を確認する。分岐、循環、hold、ほかの作業との重なり、新しい実装コードや設計の判断が要る衝突に当たったら止めて報告する |
| `ci_failed` | `fix` | worker が、落ちたジョブを PR とベースブランチの前の実行と比べる。PR の差分とつながる原因だけを直して push する（コミットを積んだ場合は上のスタック PR にも連鎖取り込みする）。ベースでも出ている失敗と、原因が分からない失敗は、比べた実行のリンクを付けて報告だけする |
| `comment` | `triage_fix` | worker が小さくはっきりした指摘を直し、各コメントに [返信](#返信) の設定どおりに答える（既定では pending レビューへの下書きで、同意だけのコメントには thumbs-up のリアクションを付ける）。コミットを積んだ場合は上のスタック PR にも連鎖取り込みする |
| `verifier` | `triage_fix` | `verifier_artifacts_dir` が設定され、`<owner>__<repo>__<number>__<head_sha>.json` が `schema_version: 1`、`repo`/`pr_number`/`target_sha` 一致、対応の残る指摘 1 件以上を満たすとき、1 つの worker がその指摘をまとめて受け取る。対応の残る指摘とは、`verdict: "fail"` で `failure_path` が空でなく抑制もされていない `severity: "blocking"` 指摘と、`verdict` を問わず、まだ誰も判断していない `severity: "suggestion"` 指摘のこと。worker は `blocking` 指摘を直す。`suggestion` 指摘は、直す・[証拠](#suggestion-指摘の見送り)を付けて見送る・オーナーに聞くのどれにするかを worker が 1 件ずつ決める。チェックを走らせ、force-push や PR コメント投稿をせずに 1 回で push し、判断結果を `verifier-triage.jsonl` に記録する（コミットを積んだ場合は上のスタック PR にも連鎖取り込みする）。オーナーの判断が要る指摘は、Needs you の[質問](#オーナーへの質問)にする |

どの種類にも、その種類の既定のアクションか、次の3つのどれかを書ける。それ以外の値を書くと、precheck が終了コード 10 で止まる。

- `notify`: エージェントが変化を PR の Orca item に Needs you として書くだけで、worker は始めない。`verifier` でこうなるのは `blocking` 指摘があるときだけで、`suggestion` だけのときは知らせない。
- `ignore`: precheck が変化を記録するだけで、誰も起こさない。
- `skill:<name>`: worker が、[返信](#返信) を含む同じ決まりの下で、そのプロジェクトのスキルを変化に対して動かす。`ci_failed` では、`fix` と同じく先に前の実行と比べる。

AI レビュアーのコメントの扱い、CI の再実行、レビュアーの割り当てのような、プロジェクト固有の動きは、プロジェクトのスキルに書いてアクションを `skill:<name>` にする。プロジェクト固有の動きは組み込んでいない。

## 返信

config の `replies` で、どのコメントが worker を起こすかと、worker がどう答えるかを決める。コメントの書き手は2つに分ける。`machine`（GitHub の Bot アカウント。`github-actions` や `name[bot]`）と `human`（それ以外）。

それぞれに `include` と `exclude` を書ける。どちらもコメント本文と照らす文字列のリスト。本文が `include` のどれかを含み（`include` がなければすべて）、`exclude` のどれも含まないコメントだけを数える。行コメントは、属するレビューの本文でも照らすので、レビューにだけ目印を書く AI レビュアーの行コメントも数える。数えないコメントは記録だけして、誰も起こさない。

worker は数えたコメント1件に返信をちょうど1件書く。スレッドのコメントならそのスレッドへの返信、それ以外は会話欄のコメント。`machine` も `human` も同じ。

1件のコメントに複数の指摘が入っていることがある。worker は指摘ごとに答えを1つの種類に分け、書き手の分類が種類ごとの動きを決める。

| 種類 | いつ | `machine` の既定 | `human` の既定 |
|---|---|---|---|
| `fixed` | 指摘を直した | `draft` | `draft` |
| `wont_fix` | 何も変えなかった。理由も書く | `draft` | `draft` |
| `wont_fix_allowed` | 何も変えなかった。指摘した人が、この PR では直さなくてよいと書いている。[直さなくてよいと書いてあるとき](#直さなくてよいと書いてあるとき)を参照 | `wont_fix` と同じ | `wont_fix` と同じ |
| `needs_owner` | オーナーの判断が要る | `draft` | `draft` |
| `agree` | 同意やお礼だけのコメント | `none` | `react` |

返信には指摘ごとに1行を書く。直したこととコミット、直さないことと理由、オーナーへの確認のどれか。返信全体をどうするかは、コメントの中でいちばん慎重な指摘の種類の値で決まる。慎重な順は `needs_owner`、`wont_fix`、`wont_fix_allowed`、`fixed`、`agree`。たとえば下の例の `machine` の設定では、直した指摘2つと `needs_owner` の指摘1つが入ったコメントには返信が1件だけ付き、それは pending レビューへの下書きになる。

| 値 | worker がすること |
|---|---|
| `post` | 普通のコメントとして投稿する。レビュースレッドへの返信か、それ以外は会話欄のコメント。行コメントや Submit したレビューにはしない。オーナーの pending レビューにオーナーの書いたものがある間は、横にスレッドへの返信を投稿できないので、そこに下書きし、そう報告する |
| `draft` | スレッドへの返信は pending レビューに下書きする。会話欄のコメントやレビューへの返信は worker の報告に書き、オーナーが投稿する |
| `react` | thumbs-up のリアクションだけ。文章は書かない |
| `none` | 何もしない |

`overrides` で、ログイン名か GitHub のチーム（`org/team`）ごとに値を変えられる。上から順に、書き手に最初に当たったものを使う。チームの確認は、人の新しいコメントがあり `org/team` の上書きがある実行で GraphQL を1回呼ぶ。レート制限は約1ポイントで、`gh` に `read:org` のスコープが要る。存在しないか読めないチームでは precheck が終了コード 10 で止まる。GitHub の Bot アカウントはチームに入らないので、そのコメントでは確認しない。

```yaml
replies:
  machine:
    include: ["<!-- example-ai-review -->"]   # この目印を書く AI レビュアーだけ
    fixed: post
    wont_fix: post
    needs_owner: draft
    agree: none
  human:
    exclude: ["[no-bot]"]
    fixed: post
    wont_fix: draft
    wont_fix_allowed: post   # 指摘した人が直さなくてよいと書いていれば投稿する
    needs_owner: draft
    agree: react
  overrides:
    example-org/core-team:   # このチームの人には、直したことも直さないことも投稿する
      wont_fix: post
    carol:                   # carol にはリアクションしない
      agree: none
```

### 直さなくてよいと書いてあるとき

指摘した人が、この PR では直さなくてよいと一緒に書いていることがある。そのときの「直さない」返信をどうするかは、`wont_fix_allowed` で決める。

- `post`: 下の確認がすべて通れば、オーナーに聞かずに投稿する。
- `draft`: いつも先にオーナーに聞く。
- 書かない: 同じ場所（`machine`、`human`、`overrides` の1つの項目）の `wont_fix` の値を使う。`overrides` の項目がどちらも書いていなければ、分類の値のまま。

ほかの値は書けない。worker はまず、直さなくてよいという文がないものとして指摘を仕分ける。だから、書き間違いやテストの抜けは直し、使う人やデータに害のあるバグはオーナーに聞く。その文が本当に許しているかを読むのも worker。残りは、投稿の直前に crazy-diamond が GitHub を読み直して確かめる。

- すぐ直す指摘にしなかった理由を、worker が残している。
- 直さなくてよいという文が、同じスレッドに、指摘した人の言葉で、文の途中で切らずにある。ほかの人の言葉、引用の行（`>`）、条件を落とした文は数えない。
- worker が読んだ後に、指摘した人がそこに何も書かず、直さず、消していない。
- 別の PR や後の時期に回すという文なら、その作業を持つ open の Orca item が別にあり、元のコメントを名指ししている。

どれかが通らないときと、GitHub か Orca を読めないときは、投稿しない。返信は下書きのまま残り、PR の item に届く質問に、通らなかった理由が付く。確認を切る設定はない。その指摘か、同じスレッドのほかのコメントについてオーナーに一度聞いた後は、オーナーの答えだけが投稿を決める。同じコメントについての質問に答えがない間も、「直さなくてよい」だけでは投稿しない。

こうして投稿した返信ごとに、PR の item にコメントが付く。指摘した人の言葉、すぐ直す指摘にしなかった理由、後の作業を持つ item、リンクが入る。

### オーナーが決めた後

コメントの指摘に1つでもオーナーの判断待ちがある間、返信は下書きのまま。判断が要る指摘ごとに、PR の item に質問が届く。質問には、直さないと決めたときに投稿する文面が付く。全部を決めた後は、次のようになる。

- **直すと決めた**: worker が直し、返信は `fixed` の値に従う。`post` なら投稿し、`draft` なら自分で送る下書きのまま残す。
- **直さないと決めた**: 見せた返信を投稿するかどうかは、選択肢に書いてある。投稿するほうを選ぶと、`wont_fix` が `draft` でも投稿する。`draft` は「オーナーが見る前は投稿しない」の意味だから。worker が自分で直さないと決めて下書きした返信も、同じように聞く。
- **自分の言葉で答えた**: 直さない理由の下書きを、それだけで投稿することはない。`wont_fix` がどの値でも同じ。下書きのまま残し、もう一度聞く。
- **選択肢を選んだ後に、何かを書き足した**: 選んだことの取り消しかもしれないので、はっきりするまで投稿しない。
- **認めた後に文面が変わった**: もう一度聞く。

1件のコメントに指摘が複数あるときは、どれも投稿してよいときだけ投稿する。`fixed: draft` の指摘が一緒にあれば、直さない返信を認めても、返信全体が下書きのまま残る。`fixed: none` なら何も書かない。`replies` は書くときの値を使うので、値を変えると、前に下書きした返信にも効く。

下書きを投稿するときは、先に crazy-diamond の下書きを消す。オーナーが書いたものは、消さず、変えず、送らない。pending レビューにオーナーのコメントや本文、オーナーが直した下書きがあれば、何も動かさずに知らせる。GitHub で消した下書きは、投稿すると決まった返信でなければ、書き直さない。指摘した人の「直さなくてよい」だけでは、投稿すると決まったことにならない。

返信の文面と、投稿の根拠にしたオーナーの答えは、`state/crazy-diamond/replies.json` に残る。返信がどこまで進んだかを見るときと、書けなかった返信をやり直すときは、次を動かす。

```bash
python3 scripts/crazy-diamond/replies.py --home . list --repo example-org/example-app --pr 42
python3 scripts/crazy-diamond/replies.py --home . settle --repo example-org/example-app --pr 42
```

**残った返信。** 決まった返信が6時間たっても GitHub にないときと、下書きを残したまま PR がマージされるか閉じたときは、PR の item で知らせる。同じ返信について知らせるのは、PR が open の間に1回と、閉じた後に1回だけ。マージした PR と閉じた PR には、オーナーが言わない限り投稿しない。

どの返信にも、下書きにも、末尾に見えない `<!-- crazy-diamond reply:<comment id> -->` の目印を付ける。同じ目印の返信が PR にすでにあれば書かないので、やり直した worker が二重に投稿することはない。自分のコメントは worker を起こさないので、worker の投稿も起こさない。PR の Orca item には投稿した返信のリンクを並べ、Needs you にするのは下書きと質問があるときだけ。

## ラウンド上限

設定の `round_limits` で、1 つの PR に対してコミットを push する worker の実行回数に上限を設ける。上限に達すると、そのバケットの worker 起動を止め、PR の Orca item でオーナーに知らせる（GitHub の PR には投稿しない）。

```yaml
round_limits:
  conflict: 10
  ci_failed: 10
  comment:
    machine: 5
    human: 10
    overrides:
      alice: 2
      review-bot: 3
  verifier: 2
  total: 20
```

省いた項目は `conflict: 10`、`ci_failed: 10`、`comment.machine: 5`、`comment.human: 10`、`verifier: 2`、`total: 20`、上書きなしになる。各値は 1 以上の整数。`overrides` のキーは GitHub のログイン名（小文字化し末尾の `[bot]` を外す）で、正規化後に重複するキーはエラーにする。

- **数え方:** PR の head コミットが動いた worker 実行（`end_head_sha != start_head_sha`）だけを数える。push せずに終わった実行はどのバケットも増やさず、`last_worker_head_sha` だけを更新する。1 つの worker が複数種類のイベントをまとめて処理した場合、重複を除いた各バケットを +1 し、`total` を +1 する。`state.py done` に `--head-sha` を渡さなかった場合は `pending_round` として保存し、次の precheck で確定する。
- **独立した author 別の上限:** `comment.overrides` に書いた書き手のコメントは `comment.override:<login>` だけに数え、`comment.human` や `comment.machine` には数えない。同じ実行で、上限に達した書き手のコメントと別の書き手のコメント（や CI 失敗）が重なると、上限に達した書き手のコメントだけを保留して `limit_reached` で知らせ、残りのイベントはそのまま worker を起動する。
- **上限到達時の動き:** 止められたイベントは `seen.json` に記録しないまま残し、リセットされるまでバケットごとに 1 回だけ `limit_reached` イベント（`action: "notify"`、`worker_model` と `worker_start_args` なし）を出す。`total` に達するとその PR の worker を起動する全イベントを止め、`state.py next` でもスキップする。すでに待ち行列に入っていた変化はそのまま残り、同じイベントで知らせる。`notify` と `ignore` のアクションには上限をかけず、除外・hold 中の PR には `limit_reached` を出さない。
- **verifier の `suggestion` 指摘:** `suggestion` だけを扱った回も、`blocking` を直した回と同じ `verifier` の上限に数える。`verifier` か `total` の上限で待っているのが `suggestion` だけのときは、自分に知らせず、`limit_reached` も出さない。precheck が 1 件につき 1 回だけ `verifier-triage.jsonl` に `not_triaged` と記録する。PR がそのコミットのままなら、手動でリセットすると worker を起こす。コミットが進んだあとは、検証が同じ指摘をもう一度出したときだけ起こす。上限で `blocking` 指摘が出たときは、これまでどおり知らせる。
- **外部 push による自動リセット:** その PR で worker が実行中でないときに、precheck が `last_worker_head_sha` と違う `head_sha` を見つけたら、全カウント・`limit_notified`・`last_worker_head_sha` を自動でリセットする。コメントだけではリセットしない。[ほかの人の push](#crazy-diamond-を-pr-から遠ざける)で worker が止まった回数は、ラウンドとは別に数え、push ではリセットしない。
- **手動リセット:**

```bash
python3 scripts/crazy-diamond/state.py --home . reset-rounds example-org/example-app#42
python3 scripts/crazy-diamond/state.py --home . reset-rounds example-org/example-app#42 --bucket comment.override:alice
```

全体リセットは全カウント、`limit_notified`、`last_worker_head_sha` を消す。`--bucket <bucket>`（`conflict`、`ci_failed`、`comment.machine`、`comment.human`、`comment.override:<login>`、`verifier`、`total`）を付けると、そのバケットのカウントと `limit_notified` だけを消し、ほかのバケットと `last_worker_head_sha` を残す。何度実行しても安全（冪等）。

## verifier のトリアージ

verifier の証跡 Artifact は書き換えない。指摘ごとの判断結果は追記専用ログ `state/crazy-diamond/verifier-triage.jsonl` に `(repo, pr_number, fingerprint)` をキーとして記録する。

各行には `severity`（`blocking`、`suggestion`、証跡から分からなければ `null`）、`disposition`（`fixed`、`needs_human`、`wontfix`、`false_positive`、`follow_up`、`not_triaged`）、`actor`（`worker`、`owner`、`precheck`）、`reason`、任意の `detail`、`artifact`（ベースネームのみ）、`target_sha`、任意の `commit_sha`（`fixed` では必須）を記録する。worker の `wontfix` には [`grounds`](#suggestion-指摘の見送り)、`follow_up` には [`item`](#別の-pr-で直す指摘) も付く。`reason` はレポートで指摘の下に見える文なので、`record-round` と `record-triage` は 110 文字を超えるものを拒否する。名前や細かい条件は `detail` に書く。レポートでは折りたたむ。`fingerprint` は正規化した `skill`、`file`、`summary` のハッシュで、`line`、`target_sha`、`id`、`failure_path` は含めない。

`severity` は、`record-triage` がその PR と `target_sha` の証跡 Artifact から調べる。だから worker が指摘の重さを書き換えることはできない。同じ指摘が両方の重さで載っていれば `blocking` とみなす。

- **`blocking` 指摘:** `precheck.py` で抑制するのは、`actor: "owner"` かつ `disposition` が `wontfix`、`false_positive`、`follow_up` のどれかの行だけ。`blocking` か重さの分からない指摘に、worker はこれらを記録できず、[オーナーに聞く](#オーナーへの質問)。`suggestion` としての行は、同じ指摘があとで `blocking` として出てきたときには抑制しない。
- **`suggestion` 指摘:** worker は、直すか、オーナーに聞く。オーナーの承認なしに見送ることもできるが、[証拠](#suggestion-指摘の見送り)が要る。めったに起きないことや、直すのが大がかりなことは、見送る理由にならない。別の PR に回せるのはオーナーだけ。worker でもオーナーでも、`not_triaged` 以外を記録したら、その指摘が同じ PR で worker を起こすことはもうない。オーナーが質問に、動きを変えるほうの選択肢で答えると、エージェントがその指摘のための worker を始める。この worker の push は外部からの push とみなすので、ラウンドの回数はリセットされる。
- **AI が決めた決めごと:** 指摘を直すために、worker はオーナーに聞かずに仕様の決めごとを変えてよい。変えてよいのは、AI が決めたことが記録で分かり、人が決めた記録も同意した記録もないものだけ。どの決めごとをどう変えたかは、その指摘の記録に書く。人が決めたか同意した決めごとのとき、誰が決めたか分からないとき、設計（保存する項目を増やすなど）や PR の範囲が変わるときは、今までどおりオーナーに聞く。
- **`not_triaged`:** worker が `suggestion` を見る前に [ラウンド上限](#ラウンド上限) に達したとき、precheck が `actor: "precheck"` で書く。判断済みには数えない。

不正・偽造された行は警告を出して飛ばすため、指摘を誤って抑制しない。

```bash
python3 scripts/crazy-diamond/state.py --home . record-triage \
  --repo example-org/example-app --pr 42 --target-sha abc123 \
  --artifact example-org__example-app__42__abc123.json \
  --fingerprint 0123456789abcdef01234567 \
  --disposition wontfix --actor owner --reason "This screen goes away next week"

python3 scripts/crazy-diamond/state.py --home . list-triage \
  --repo example-org/example-app --pr 42
```

`--fingerprint` の代わりに `--file <path> --summary <text>`（任意で `--skill <name>`）を渡すと、指摘のフィールドから fingerprint を計算する。

### suggestion 指摘の見送り

worker の `wontfix` には `grounds` が要る。`skills/crazy-diamond/SKILL.md` の仕分けのどの手順で見送れたかと、その証拠を書く。`record-round` では記録の欄に書く。`record-triage` では、同じオブジェクトを書いたファイルを `--grounds-file <json>` で渡す。オーナーの `wontfix` には付けない。

| `step` | どんなとき | 欄 |
|---|---|---|
| `not_wrong` | 動きがどこも間違わない | `seen`（見たこと）。`users`、`operators`、`other_code`（利用者、運営、ほかのコードから見た動き）。`team_rules`（確かめた決まりのファイル）。`fix_places` の `{"now", "later", "why"}`（今直すときと後で直すときに触る場所の数） |
| `leaves_no_trace` | 動きは間違うが、後始末の要るものを残さずに戻る | `seen`。`returns` は `by_itself`（放っておいても戻る）か `by_release`（直したコードを出せば戻る）。`run` の `{"command", "output_file", "wrong", "right"}`（実際に動かしたものと、その出力のうち、間違っていたときの 1 行と、その後で正しくなったときの 1 行） |

次のどれかなら、どちらのコマンドも拒否し、何も書かない。

- `grounds` がない。欄が足りない。知らない欄がある。ほかの記録に付いている
- `seen` が 110 文字を超える。10 文字に満たない文がある。2 つの欄、または欄と `reason` が同じ文
- `fix_places.later` が `fix_places.now` より多い
- `team_rules` にファイルのパスでないものか、同じパスが 2 つある
- `run.output_file` が読めないか空。`wrong` と `right` が、その中の別々の行の全体と一致しない。最後の `right` より後に、また `wrong` が出ている

`output_file` は、今いるディレクトリからの相対パスで書ける。コマンドは 1 回読むだけで、パスは保存しない。`grounds` のない前からの `wontfix` の行は、そのまま有効。

### 別の PR で直す指摘

`follow_up` はオーナーだけの判断で、ふつうは、それを選択肢に入れた質問への答えになる。指摘が片付くのは、その作業を持つ open な Orca item ができてから。だから `answer-question` でも `record-triage --actor owner` でも、`--disposition follow_up` には `--item <番号>` が要る。

```bash
python3 scripts/crazy-diamond/state.py --home . answer-question \
  --repo example-org/example-app --pr 42 --question Q1 --option C --disposition follow_up --item 123
```

コマンドは `orca bot item show` で item を読み、番号とタイトルを `item` として保存する。Orca に聞けないとき、item がないとき、閉じているとき、この PR にリンクしているとき（PR 自身の item なので、PR と一緒に閉じる）、本文にもコメントにも fingerprint の出てこない指摘があるときは、拒否して何も書かない。Orca に聞くのはこの 2 つのコマンドだけで、precheck とレポートは保存したものを使う。このときは答えも記録しないので、質問は答え待ちのまま残る。指摘ごとに答えが違うときは、答えだけを先に記録する。item を記録するまで、その指摘はレポートに「答えた後の記録がまだない」と出る。

### オーナーへの質問

オーナーの判断が要る指摘を、worker は自分で決めずに質問する。1 つの質問に複数の指摘をまとめられる。質問は追記専用ログ `state/crazy-diamond/verifier-questions.jsonl` に、PR ごとに `Q1`、`Q2` と番号を付けて記録する。

- **`record-round`:** worker は 1 ラウンド分をまとめて 1 回で記録する。中身は `questions`、`records`（`fixed`、`wontfix`、`false_positive`）、`not_landed`（push が通らなかった修正）。指摘が漏れているか 2 か所にある、`wontfix` に[証拠](#suggestion-指摘の見送り)がない、質問の必須の欄が欠けている（実際に起きるか、どんなときかと、それが事実か、推測か、確かめていないかを書く `happens` など）、選択肢が 2 つ未満、おすすめがちょうど 1 つでない、質問の見える部分が 2,000 文字を超える、その PR の答え待ちの質問が 4 つを超える、のどれかなら拒否し、何も書かない。質問に入れた指摘には `needs_human` を記録する。`--dry-run` は、オーナーに見える文面を出すだけで記録しない。
- **`needs-you`:** その PR の答え待ちの質問の文面をファイルに書き、`orca bot item set` に渡す `--comment-file`、`--ask`、`--option`、`--recommended` を出力する。文面には、質問、実際に起きるか、起きることの例、今の影響、選択肢、おすすめが見える。関係するルール、それを誰が決めたか、技術の細部は、その下に折りたたむ。Orca の上限の 8,000 文字を超えるときは、折りたたみの部分を省く。
- **`answer-question`:** オーナーの答えを記録する。`--disposition` に `wontfix`、`false_positive`、[`follow_up`](#別の-pr-で直す指摘) のどれかを付けると、質問に入れたすべての指摘について、オーナーの判断としても記録する。聞いていたものがなくなった質問をエージェントが閉じるときは、`--actor worker` を付ける。レポートでは、オーナーの答えとして出さない。
- **`list-questions`:** 質問を状態つきで出す。状態は `open`（答え待ち）、`answered`（答えた）、`settled`（どの指摘も聞き直されたか別の形で決まり、答えが要らなくなった）。

`record-triage` は `needs_human` を受け付けない。オーナーの判断を待つ指摘は、必ず質問を通す。

```bash
python3 scripts/crazy-diamond/state.py --home . record-round \
  --repo example-org/example-app --pr 42 --target-sha abc123 --input-file round.json --dry-run

python3 scripts/crazy-diamond/state.py --home . needs-you \
  --repo example-org/example-app --pr 42 --comment-file question.md

python3 scripts/crazy-diamond/state.py --home . answer-question \
  --repo example-org/example-app --pr 42 --question Q1 --option B
```

質問の欄は `skills/crazy-diamond/SKILL.md` の「Asking the owner」にある。

### 公開するレポート

`publish_pr_artifact: true` のとき、`record-round`、`answer-question`、`record-triage` は先に `state.lock` 下でログへ追記し、ロックを外してから `orca/lib/pr_artifact.py` 経由で `PUT /repos/{owner}/{repo}/pulls/{pr_number}/artifacts/verification-triage` を `gh api` で呼び出し、レポートを公開する。レポートは日本語で書く（`orca/lib/verification_text.py`）。順に、決めてほしいことの有無と扱いごとの件数、答え待ちの質問、答えた質問と決まったこと、ほかの指摘を載せる。ほかの指摘は 1 件ずつ、どう扱ったか、誰の判断か、理由を書き、最後の検証で見た結果と並べる。worker が見送った指摘には、どの手順で見送れたかと worker が見たことも出し、残りの証拠は折りたたむ。別の PR で直す指摘には、item の番号とタイトルを出す。`verification-report` の過去の指摘は[見つけたときの内容](../moody-blues/README.ja.md#過去の指摘)なので、指摘ごとに直ったかどうかは、このレポートだけに出る。前の検証の指摘は、質問に入っていても、この形で載せる。オーナーが質問に答えた後に worker が直したものは、オーナーの判断とする。場所と、最新の記録と違う前の記録は、折りたたむ。どの質問にも入っていない `needs_human` の記録は、答え待ちの質問と並べて、理由つきで載せる。指摘の番号は `verification-report` と同じ（[番号の付け方](../moody-blues/README.ja.md#指摘の番号)）。`verifier_artifacts_dir` が設定されている場合、指摘の見出し（`title`。なければ `summary`）と `` `file:line` `` は同じ `(repo, pr_number)` の有効な `schema_version: 1` 証跡 JSON から引き、`(target_sha, fingerprint)` 一致を優先して見つからない場合（未設定・削除済み・破損・シンボリックリンク逸脱等）は `` `fingerprint` `` にフォールバックする。`commit_oid` は `commit_sha` が 40 桁 hex ならそれ、なければ `target_sha` が 40 桁 hex ならそれを使い、どちらも違えば省略する。公開に失敗しても JSONL は壊さず、stderr に警告を出して JSON 出力へ `"pr_artifact_published": false` と `"pr_artifact_error"` を含め、終了コード `0` で終わる。成功時は `"pr_artifact_published": true` を含める。`false` のときは `gh` を呼ばない。

worker が対応する指摘のないコミットでは、worker が起きないので、何も記録されない。こうしたコミットのレポートは、precheck がエージェントなしで、記録済みのログから公開する（`scripts/standing_triage.py`）。公開するのは、PR の最新の証跡が head コミットのもので、その証跡に過去の指摘があるとき（すべて直っていてもよい）か、指摘があって worker を待つものがないとき（precheck が `not_triaged` を記録したときも含む）。過去の指摘は、新しい指摘に対応する worker を待たない。対応の回数の上限では worker が起きず、その後どうなったかはこのレポートだけに出るため。新しい指摘は、扱いの記録がないものとして載る。残っている指摘があり、そのすべてがそのコミットで記録済みなら、記録のコマンドが公開しているので触らない。指摘は、その回の検証で直っていたか、その回は確かめておらず最後に確かめた回で直っていたとき以外、残っているとみなす。扱いの記録がない指摘は、そう書く。どのログから作ったかを `triage-reports.json` に覚えるので、ログが変わるまで次の実行は何もしない。GitHub に同じ文のレポートがあれば送らない。記録のコマンドが公開した後の実行では、GitHub ともう一度比べる。遅れた古いレポートが最後に届くことがあるため。公開に使うのは、1 回の実行で全部の PR を合わせて 10 秒まで。PR の順は毎回変え、失敗した分と入りきらなかった分は後の実行でやり直す。Automation を止めている間などに手で出すときは、次を動かす。こちらは必ず GitHub と比べ、長くて 1 分かかる。

```bash
python3 scripts/crazy-diamond/state.py --home . publish-triage --repo example-org/example-app --pr 42
```

`result`（`published`、`current`、`nothing`、`failed` のどれか）と `why` を出力する。何度動かしてもよい。

## worker のモデル設定

設定の `worker_models` で、各 worker に渡すモデルと推論の強さ（`effort`）を上書きできる。セクション全体を省くと、ボット、全体設定、またはエージェントの既定を引き継ぐ。

- `default` はエージェント ID（`claude` や `antigravity` など）から `{ model, effort }` への対応。`effort` は省ける。
- `by_event` はイベントの種類（`conflict`、`ci_failed`、`comment`、`verifier`）から同じ `<agent>: { model, effort }` への対応。
- 1つの PR で複数の種類のイベントが重なるとき（すでに queued のイベントも含む）、すべての種類が同じ選択になるときだけ `by_event` を使う。違う選択が混ざるときは `default`（`default` にそのエージェントがなければ下の階層）に戻る。

解決の順はセット単位の置き換え（下の階層から `effort` を引き継がない）。

1. `config/automations/crazy-diamond.yaml` の `worker_models`
2. `<bot home>/config/worker-models.yaml`
3. `<bots_root>/_orca/worker-models.yaml`（`ORCA_BOTS_ROOT` があればそれ、なければ `<bot home>` の親ディレクトリ）
4. エージェントの既定（`--model` も `--effort` も付けない）

`<bot home>/bot.json` がなく `--agent` も渡さないときは、`worker_model` と `worker_start_args` は付けない。

```yaml
worker_models:
  default:
    claude:
      model: claude-sonnet-5-6
      effort: high
    antigravity:
      model: gemini-helium-xhigh
  by_event:
    ci_failed:
      claude:
        model: claude-sonnet-5-6
        effort: high
      antigravity:
        model: gemini-helium-xhigh
    conflict:
      claude:
        model: claude-sonnet-5-6
        effort: high
      antigravity:
        model: gemini-helium-xhigh
```

## 必要なもの

- Python 3（標準ライブラリだけを使う）
- GitHub の CLI（`gh`）。`gh auth login` で自分としてログインしておく。
- Orca の CLI（`orca`）

## インストール

先に Orca でボットを作る。そのあと、ボットのホームと、`orca bot list` に出るボットの名前を渡して実行する。

```bash
orca/automations/crazy-diamond/install.sh ~/.orca/bots/<bot> --bot "<ボットの名前>" --set timezone=Asia/Tokyo
```

- このフォルダの `skills/crazy-diamond/SKILL.md` を読ませる `<bot home>/skills/crazy-diamond/SKILL.md` を書き、`<bot home>/scripts/crazy-diamond` にこのフォルダの `scripts/` へのリンクを作る。
- `<bot home>/config/automations/crazy-diamond.yaml` がなければ、`config.example.yaml` をコピーする。
- `automation.json` と `prompt.md` から、Automation「Watch my PRs」を無効の状態でボットに登録する。渡したタイムゾーンで 1 分ごとに動き、precheck の制限時間は 60 秒、`--results-to none`。`--set schedule=<cron>` で時刻を変えられる。
- 何度実行しても同じ結果になる。リンク以外のファイルがすでにある場所には書かない。ボットに同じ名前の Automation があれば、新しく足さずにそれを使う。オプションは[インストーラー](../../README.ja.md#automation-を入れる)にある。

## 設定

`<bot home>/config/automations/crazy-diamond.yaml` を編集する。各キーの説明は `config.example.yaml` のコメントにある。

| 設定 | 既定 | 意味 |
|---|---|---|
| `repositories` | なし（必須） | 自分の open な PR を見張るリポジトリ（`OWNER/REPO`）。存在しないか読めないリポジトリがあると、precheck は終了コード 10 で止まる |
| `exclude.labels` | なし | このラベルのどれかが付いた PR は誰も起こさない |
| `exclude.branches` | なし | head ブランチがこの glob（`release/*` など）のどれかに合う PR は誰も起こさない |
| `exclude.drafts` | `"false"` | `"true"` にすると draft の PR は誰も起こさない |
| `comment_authors` | 自分以外の全員 | このログインのコメントだけを数える。`name[bot]` は `name` と同じで、大文字小文字は区別しない。自分のコメントは数えない |
| `replies` | 下書き。人の同意だけのコメントには thumbs-up | どのコメントを数え、worker がどう答えるか。[返信](#返信) を見る |
| `actions` | [アクション](#アクション)のとおり | 変化の種類ごとのアクション |
| `verifier_artifacts_dir` | 未設定（無効） | verifier の証跡 Artifact JSON（`<owner>__<repo>__<number>__<head_sha>.json`）を読むディレクトリ（ボットのホームからの相対パス。例: `state/verifications`） |
| `publish_pr_artifact` | `false` | `true` にすると、`state.py` の `record-round`・`answer-question`・`record-triage` と precheck（PR の head に過去の指摘があるときか、指摘があって worker を待つものがないとき）が Markdown の `verification-triage` レポートを `gh api` で GitHub Pull Request Artifacts に公開する |
| `round_limits` | `10 / 10 / 5 / 10 / 2 / 20` | PR ごとの worker の push 回数上限。達すると item で知らせる。[ラウンド上限](#ラウンド上限) を見る |
| `worker_models` | 引き継ぎ | worker に渡すモデルと `effort` の上書き（全体またはイベント種類ごと）。[worker のモデル設定](#worker-のモデル設定) を見る |
| `max_parallel_workers` | 4 | 同時に動かす worker の数。安全弁。[どの PR から始めるか](#どの-pr-から始めるか) を見る |
| `state_dir` | `state/crazy-diamond` | 状態ファイルの置き場所。ボットのホームからの相対パス |

除外した PR も追い続ける。変化は記録し、誰も起こさないので、あとで除外を外しても過去の変化は流れない。

次に precheck を一度手で実行する。

```bash
cd ~/.orca/bots/<bot>
python3 scripts/crazy-diamond/precheck.py --home .
```

最初の実行は、今の PR の状態（コンフリクト、失敗しているチェック、コメント）をベースラインとして記録し、誰も起こさない。それより後の変化がエージェントを起こす。あとから初めて見た PR（リポジトリを設定に足したときや、更新の新しい20件に初めて入ったとき）は、前からあるコンフリクト、CI の失敗、コメントも新しい変化として数える。

| 終了コード | 意味 |
|---|---|
| 0 | `state/crazy-diamond/pending.json` を書いた |
| 1 | やることがない、実行中のものがある、またはベースラインを記録した |
| 2 | 使い方の誤り |
| 10 | 設定の誤り、または設定したリポジトリか `replies` のチームが存在しないか読めない |
| 11 | `gh` がログインしていない |
| 12 | `gh` がないか失敗した、または GitHub がエラーを返した |

10 以上で止まったときは、理由が `state/crazy-diamond/stop.json` に残る。

## どの PR から始めるか

待っている PR に worker が付く時期は、2つの別々の判断で決まる。`state.py show` は、待っている PR ごとの答えを `waiting` に出す。

**始めてよいか。** その PR と、同じスタックの PR の状態だけで決まる。同じリポジトリで、PR A の head ブランチが PR B のベースブランチなら、B は A の上に積まれている。hold 中の PR と、ラウンド上限に達した PR は始めない。下の PR（何段下でも）に crazy-diamond の作業がまだ来る間も始めない。

| 下の PR の状態 | 上の PR |
|---|---|
| worker を待っている（空き枠を待つ間と、ほかの人の push のあとで次の precheck を待つ間も含む） | 待つ。最長 6 時間 |
| worker が動いている | 待つ。最長 6 時間 |
| まだどのエージェントも受け取っていない変化か verifier の指摘がある | 待つ |
| チェックの1つが失敗し、ほかのチェックがまだ実行中 | 待つ。最長 6 時間 |
| コンフリクトがあるかを GitHub がまだ調べている | 待つ。最長 6 時間 |
| hold 中 | 進む |
| ラウンド上限に達した | 進む |
| 残っているのが、オーナーの答えか `notify` の変化だけ | 進む |
| `exclude` に当たる。または、変化のアクションが `ignore` | 進む |
| CI が実行中で、まだ失敗がない。または、失敗したが worker が報告済み | 進む |
| worker が続けて 3 回失われた。または、ラウンド上限で 1 回失われた | 進む |
| マージ済み、閉じている、または検索で返る 20 件に入っていない | 進む |

上の PR で worker が動いている間は、下の PR も最長 6 時間待つ。下の修正はそのブランチにも取り込むので、1つのブランチに worker が2つ入らないようにするため。その間、下の PR より上にある PR は新しく始めないので、次は下の PR の番になる。1つの head ブランチから別々のベースに出した2つの PR も、同じ理由で、互いの worker が終わるのを待つ。

単独の PR、別々のスタック、同じベースブランチから分かれた PR は、互いに待たない。輪になって積まれた PR も互いに待たない。fork からの PR は、どの PR の下にもないものとして扱う。

**枠が空いているか。** `max_parallel_workers` は、PC の負荷と利用枠を守る安全弁で、順番を決めるものではない。始めてよいのに枠がない PR は、待ち行列に残る。worker が終わると古い順に始め、あとから来た変化が追い越すことはない。

## 報告なしで終わった worker

`workers.json` で動いていることになっている worker について、precheck は 5 分ごとに Orca に聞く。worker が終わっていて、10 分たっても誰も `state.py done` を実行していなければ、枠を空け、その PR を同じイベントのまま元の順番で待ち行列に戻す。dispatch を記録する前にエージェントの実行が落ちた PR は 15 分後に、Orca が何も答えないまま 6 時間たった worker も、同じように戻す。エージェントが先に気づいたときは、`--head-sha` を付けずに `state.py done --run` を実行し、次の precheck が同じように戻す。続けて 3 回失われた PR と、ラウンド上限で失われた PR は待ち行列から外し、エージェントが一度だけ、その PR の Orca item を Needs you にする。新しい変化が来れば、失われた worker が持っていた変化も合わせて、また試す。

Orca が動いていると答える worker は、どれだけ長く動いていても、端末で答えを待っていても、枠を持ち続ける。止めるには `orca orchestration worker-stop` を使う。

worker を始めるたびに、別の `run` の id が付く。worker は最初に、その id で `state.py started` を実行する。失敗したら、その PR には別の worker がいるので、何も変えない。

## crazy-diamond を PR から遠ざける

ほかの人が作業している PR に crazy-diamond を入れないようにするのが hold。hold がなければ、push の 1 分後に worker が始まることもある。その worker は、次の push に気づいたところで止まる。

**hold（一時停止）。** 自分の PR で作業を始める人やほかの worker は、その PR を hold できる。hold はボットのホームの `state/crazy-diamond/holds.json` にだけあり、GitHub ではほかの人に見えない。hold の間、対象の PR では worker を始めず、precheck は変化をあとに回す。その間に解消したコンフリクトは誰も起こさない。hold は1つのリポジトリと、PR 番号か PR の head ブランチの glob を指し、必ず終わりの時刻を持つ。

```bash
cd ~/.orca/bots/<bot>
python3 scripts/crazy-diamond/state.py --home . hold example-org/example-app 42 --for 2h
python3 scripts/crazy-diamond/state.py --home . hold example-org/example-app 'feature-x/*' --for 90m
# ... PR 42 と feature-x/* の PR での作業 ...
python3 scripts/crazy-diamond/state.py --home . release example-org/example-app 42
python3 scripts/crazy-diamond/state.py --home . release example-org/example-app 'feature-x/*'
```

- `--for` は分、時間、日（`30m`、`2h`、`1d`）で、省けない。同じ対象をもう一度 hold すると、終わりの時刻を新しくする。
- 対象の PR のどれかで crazy-diamond の worker がもう動いていると、`hold` は終了コード 3 でその PR を並べる。hold は記録される。その worker の報告を待ち、作業を始める前にもう一度 `hold` を実行する。
- `repositories` にないリポジトリや、`--for` がないか読めないときは、`hold` は終了コード 2 で終わる。
- `release` されないまま終わりの時刻を過ぎた hold は外れ、エージェントが `state/crazy-diamond/holds.json` にリンクした item で一度だけ知らせる。そのあとの PR はふだんどおり扱うので、残っているコンフリクトには worker が付く。

ほかの worker に自分の PR の作業を任せるときは、spec に2つの手順を書く。最初に、ボットのホームを `--home` にして hold する。最後に、作業が失敗したときも release する。`python3 scripts/crazy-diamond/state.py --home . show` で hold を見られる。

**それでも誰かが push したとき。** worker は、何かを変える前に PR の head ブランチを自分が始めたときのコミットと比べ、push の直前にも毎回、土台にしたコミットと比べる。ほかの人が push していたら、自分の push していない作業を取り消し、止まって報告する。pull して push し直すことも、force-push もしない。エージェントは `state.py done --moved` を実行し、そのあとで PR を読んだ最初の precheck が、まだ残っている変化と一緒に、PR を元の順番で待ち行列に戻す。

| 止まった worker が持っていた変化 | 新しい head では |
|---|---|
| コメント | もう一度 worker を始める。答え終えたコメントは飛ばす |
| コンフリクト | もう一度 worker を始める。GitHub がマージできると答えたら始めない |
| CI 失敗と verifier の指摘 | 新しい head についてのものだけ、もう一度 worker を始める。古いコミットのものは捨てる。新しいコミットには、それ自身のチェックと検証がある |

何も残っていないか、PR が `exclude` に当たるようになっていれば、PR は待ち行列から外れ、下の回数も数え直しになる。例外は、`exclude` に当たらず、前の worker が[報告なしで終わった](#報告なしで終わった-worker) PR。その worker の push をまだ上の PR に取り込んでいないかもしれないので、変化を残す。push で止まった worker が 3 回続くと、途中で新しい変化が来ていても、PR を待ち行列から外し、エージェントがその PR の Orca item を Needs you にする。

## 1回の呼び出しで読むもの

1回の実行は GraphQL の呼び出し1回で、レート制限のポイントを約 7 使う。毎分動かすと、1時間 5000 ポイントのうち約 420 を使う。検索に出なくなった PR があると、その回だけ、閉じたかどうかを確かめる小さな呼び出しを1回足す。閉じた PR やマージした PR は状態から消し、誰も起こさない。ただし[返信が残っていれば](#オーナーが決めた後)知らせる。それも同じ呼び出しで読む。決まった返信が open な PR で書かれないままのときは、小さな呼び出しを1回だけ足す。

| 対象 | 上限 |
|---|---|
| open な PR | 最近更新された 20 件（もっとあるときは precheck が警告を出す） |
| head コミットのチェックとステータス | 100 |
| PR のコメント | 新しい 30 件 |
| レビュー | 新しい 30 件 |
| レビュースレッド | 新しい 30 件、それぞれ新しいコメント 10 件 |

新しいコメントは必ず新しい側にあるので、取りこぼすのは2回の実行の間に上限より多く届いたときだけ。キャンセルされたチェックは失敗に数えない。本文のあるレビューだけをコメントとして数える。行コメントがレビューの本文で `replies` の文字列に当たるのは、そのレビューが新しい 30 件に入っている間だけ。

## Automation を有効にする

[設定](#設定)のとおり precheck を手で動かせたら、インストールが登録した Automation を有効にする。id はインストールが表示したもので、`orca automations list` でも見られる。

```bash
orca automations edit <id> --enabled
```

`automation-precheck.sh` がエージェントを起こすのは、変化があるとき、待っている PR のために worker の枠が空いたとき、hold の期限が切れたとき、返信が残っていたとき、precheck が新しく止まったときだけ。エージェントは止まった理由を一度だけ、`state/crazy-diamond/stop.json` にリンクした item に書く。同じ理由で止まっている間は起こさない。

`--results-to none` で実行結果を bot の home にもチャットにも残さないので、エージェントの最後のメッセージは誰にも届かない。エージェントはどの実行も `NO_REPLY` で終える。オーナーに伝えることは Orca の item にだけ書き、item はPRごとに1つにする。item を足す前に `orca bot item list --link <PR の URL>` で同じものの item を探すので、同じPRについての次の実行も同じ item に書く。worker の結果は PR の item へのコメントにし、PR が open の間 item は Waiting のまま残す。オーナーの確認や判断が要るとき（下書きした返信を送る、設計の判断が要るマージ、`notify` の変化、precheck の停止）は、item を質問と選択肢つきの Needs you にする。オーナーにすることがない実行は何も書かない。

## pending.json

precheck は変化ごとに1つのイベントを書く。`workers` は、いま始めてよい worker の数をエージェントに伝える。

```json
{
  "generated_at": "2026-12-14T01:02:03+00:00",
  "events": [
    {
      "key": "example-org/example-app#12:ci_failed:abc123:test",
      "kind": "ci_failed",
      "action": "fix",
      "pr": {"key": "example-org/example-app#12", "repo": "example-org/example-app", "number": 12,
             "url": "...", "title": "...", "head_ref": "feature/x", "base_ref": "main",
             "head_sha": "abc123", "base_sha": "def456", "is_draft": false},
      "detail": {"sha": "abc123", "failed": [{"name": "test", "url": "..."}], "new": ["test"]}
    }
  ],
  "workers": {"running": 1, "queued": 0, "max": 4, "startable": 0}
}
```

期限が切れた hold は、`"kind": "hold_expired"`、`"action": "notify"` で、`pr` がなく、`"hold": {"repo", "target", "until", "held_at"}` を持つイベントになる。ラウンド上限に達した通知は、`"kind": "limit_reached"`、`"action": "notify"`、`pr`、`"detail": {"bucket", "count", "limit", "head_sha", "blocked_kinds", "blocked_comments"?}` を持つイベントになる。worker が続けて 3 回、またはラウンド上限で失われた PR は、`"kind": "worker_lost"`、`"action": "notify"`、`pr`、`"detail": {"lost": [{"dispatch", "at", "why"}], "kinds"}` を持つイベントになる。残った返信は、`"kind": "replies_left"`、`"action": "notify"`、`key`・`repo`・`number`・`url` だけの `pr`、`"detail": {"state", "replies": [{"note", "comment", "url", "step", "to_post"}]}` を持つイベントになる。

`<bot home>/bot.json` があるか `--agent` を渡したとき、worker を起こす各イベント（`pr` があり `action` が `notify` 以外のもの）には、`worker_model`（`{"agent", "model", "effort", "source"}`）と `worker_start_args`（`["--agent", "claude", "--model", "...", "--effort", "..."]` のようなリスト）も入る。`hold_expired` と `notify` のイベントには入らない。`state.py next` も同じ2つの項目を出力するが、`workers.json` には保存しない。

`ci_failed` の `failed` は、その head で失敗した全部のチェック。`new` は、そのうちまだどのイベントにも入っていないものの名前。チェックが実行中の間、失敗はほかのチェックを待つので、1つのイベントに全部が入る。その head でチェックの実行を最初に見てから 6 時間たってもまだ実行中のチェックがあれば、それを待たずに失敗を伝え、そのあとの失敗はすぐに伝える。実行中の worker が始めたときとは違う head（worker 自身の push など）の失敗は、その worker が終わるまで待つ。worker が直すのは、自分が始めたときの head だけだから。`ci_failed: notify` のときは、worker を待たない。

`detail` は `conflict` では `{}`、`verifier` では `{"sha", "artifact", "verdict", "blocking": [{"fingerprint", "file", "line", "summary", "failure_path"}], "suggestions": [...]}`（`artifact` はボットのホームからの相対パス、`verdict` は証跡の値そのまま、`suggestions` の各項目のキーは `blocking` と同じ）、`comment` では `{"comments": [{"id", "type", "author", "class", "replies", "url", "updated_at", "edited", "thread_id"?, "path"?}]}`。`type` は `issue_comment`、`review`、`review_comment` のどれか。`class` は `machine` か `human`。`replies` は `{"needs_owner", "wont_fix", "fixed", "agree"}` で、それぞれ `post`、`draft`、`react`、`none` のどれか。`overrides` を当てた後の値。コメントの本文は写さない。worker が `gh` で読む。

## 状態ファイル

すべて `state/crazy-diamond/` にある。

| ファイル | 書くもの | 中身 |
|---|---|---|
| `seen.json` | precheck だけ | open な PR ごとの、最後の mergeable の状態、head コミットで伝えた CI 失敗、見たコメント、処理済みの verifier artifact SHA |
| `heads.json` | precheck だけ | open な PR ごとの head コミット、ベースブランチ、ベースのコミット、head ブランチ、`exclude` に当たるか、その head でチェックが途切れずに実行中になった時刻（`checks_since`）、コンフリクトがあるかを GitHub が答えなくなった時刻（`unknown_since`）、そのコンフリクトで worker を始めるか（`may_conflict`）、worker を始める変化が hold の終わりを待っているか（`held_change`）、`due`。`due` は、チェックが実行中で、失敗すれば worker を始めるときに `ci`、もう失敗があって待っているときに `ci_failed`。precheck は `workers.json` と `pending.json` より先に書く |
| `holds.json` | `state.py hold` と `release`。期限が切れた hold は `route` が外す | hold と、それぞれの終わりの時刻 |
| `workers.json` | `state.py`。失われた worker と、ほかの人の push で止まった worker の PR は、precheck が待ち行列に戻す | worker のある PR ごとに1件。`queued`、`running`、`moved`（ほかの人が push し、新しい head をまだどの precheck も読んでいない）のどれか、そのイベント、item、`run` と dispatch、`start_head_sha`、Orca に聞いた時刻、失われた worker、`moved` に続けて push で止まった worker |
| `rounds.json` | `state.py` と precheck | PR ごとのバケット別 push 回数、`total`、`last_worker_head_sha`、`limit_notified`、未確定の `pending_round` |
| `pending.json` | precheck | 1回分のイベント。エージェントを待つ |
| `processing.json` | `state.py claim` | エージェントが扱っているイベント。渡し終えたものには `routed` が付く。落ちた実行の残りは、precheck が次の実行に渡す |
| `stop.json` | precheck | 止まった理由と、エージェントが伝えたかどうか |
| `verifier-questions.jsonl` | `state.py` の `record-round` と `answer-question` | オーナーへの質問と答え（追記専用） |
| `verifier-triage.jsonl` | `state.py` の `record-round`・`answer-question`・`record-triage`。`not_triaged` の行は precheck | verifier 指摘の判断結果（追記専用）。`precheck.py` では、オーナー承認済みの `wontfix`、`false_positive`、`follow_up` が該当する `blocking` 指摘を抑制し、`not_triaged` 以外のどの行も該当する `suggestion` 指摘を止める |
| `triage-reports.json` | precheck と `state.py publish-triage` | PR ごとに、worker なしで最後に公開したレポートのコミットと、もとにしたログのハッシュ |
| `replies.json` | `replies.py`（`replies.lock` の下で） | PR とコメントごとの、指摘と返信の文面、それについてのオーナーの答えと元の Orca のイベント、GitHub にあるもの |
| `reply-notices.json` | precheck と `state.py route` | 残っていないかを調べた返信と、オーナーに知らせた返信 |
| `outlook.json` | precheck。ほかのファイルを変える `state.py` のコマンドも書き直す | [moody-blues](../moody-blues/README.ja.md) が読む。このファイルのために最後に GitHub を読んだ precheck の開始時刻（`written_at`）、open な PR ごとの head コミットと、crazy-diamond がこのあと自分で行うこと（`work`。なければ `null`）と、実行中のチェックが失敗したら worker を始めるか（`ci`）、今は仕事がなくても後で始まる PR だけ、その時刻（`work_from`）、PR ごとの、見送ったかオーナーに質問した指摘（`decided`） |
| `state.lock` | `state.py` と precheck | `workers.json`、`holds.json`、`rounds.json`、`verifier-questions.jsonl`、`verifier-triage.jsonl`、`triage-reports.json`、`reply-notices.json`、`outlook.json` の更新を直列化するロック |

worker が終わったら、`python3 scripts/crazy-diamond/state.py --home . done <OWNER/REPO#N> --run <run> --head-sha <ending head sha>` で結果を記録して枠を空ける。`--head-sha` を省くのは、worker が報告せずに終わったときだけ。その PR は、次の precheck が待ち行列に戻す。手で枠を空けて記録を消すときは、両方を省く。

ほかの人が PR 自身の head ブランチに push したために worker が止まったときは、`--run` と `--head-sha` に `--moved` を足す。次の precheck が PR を待ち行列に戻すときは `"retry": true` を出す。続けて 3 回目のときは `"retry": false` と、`moved` に止まった記録、`kinds` に残っている変化の種類を出し、記録を消す。

### moody-blues が読むもの

`outlook.json` には、crazy-diamond がこのあと PR ごとに自分で行うことを書く。[moody-blues](../moody-blues/README.ja.md) は、スタックを下から検証するためにこれを読む。まだ仕事のある PR を、仕事がないと書いてはいけない。そのために、次のようにする。

- ほかのファイルを変えている間は、このファイルを消しておく。途中で強制終了されるとファイルがないままになり、moody-blues は待つ。
- ファイルを新しく作るのは、GitHub を最後まで読めた precheck だけ。ほかのファイルをすべて書いてから作る。
- このファイルの中身に関わる記録を変えるコマンドは、最初にファイルを消し、最後に書き直す。書き直すのは、もともとファイルがあったときだけ。
- コマンドは `written_at` を変えない。precheck が動かなくなれば、ファイルの古さで分かる。90 分を過ぎると、moody-blues は待つ。
- エージェントの実行中に始まった precheck と、GitHub を読めなかった precheck は、ファイルに触らない。エージェントの実行が precheck を止めるのは最大 75 分なので、それだけでは古くなりすぎない。
- `work_from` は、今は `"work": null` の PR に、どのファイルも変わらないまま仕事が始まる時刻。今あるのは、扱う変化が待っている PR の hold が終わる時刻だけ。hold の間に来た変化も含む。この時刻を過ぎたら、moody-blues はその PR を仕事のある PR として扱う。
- 残っている隙間が 1 つある。ラウンド上限に達している間に来た変化は、`reset-rounds` の後、次の precheck まで出ない。

## テスト

```bash
./orca/automations/crazy-diamond/tests/test-crazy-diamond.sh
```

GitHub も Orca も呼ばない。`PATH` の先頭に置いた `tests/fake_gh.py` と `tests/fake_orca.py` が `gh` と `orca` の代わりをする。
