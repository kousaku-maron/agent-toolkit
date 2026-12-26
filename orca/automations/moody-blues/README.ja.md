# moody-blues

![紫の装甲の人物が並んだ差分のカードを扇状に広げ、赤い亀裂の入った 1 枚を指さしている](./assets/hero.webp)

> [English (`README.md`)](./README.md) | **日本語 (`README.ja.md`)**

自分の open な PR を Orca Bot が別コンテキストの worker に検証させ、証明できた指摘を不変な JSON 証跡として保存する Automation。worker には、コードを変えず、push も投稿もしないように指示する。指示だけで、環境に書き込みの制限はない。

スタンドのムーディー・ブルースが現場を再生して真実を暴くように、PR の変更を別コンテキストで検証し、見落とした破綻を証跡として残す。

- precheck（LLM を使わない）が、解決された Coding Agent の環境に有効な `pstack` スキルが実在することを確認したうえで、定期的に GitHub の GraphQL を 1 回呼び、設定したリポジトリにある自分の open な PR を取得する。
- 初回実行時（`seen.json` がないとき）は、現在 open な PR のうち更新の新しい20件までの `head_sha` を baseline として記録し、誰も起こさない。以降は新規 PR と新しいコミット（`head_sha` の変化）だけが検証対象になる。
- baseline の `seen.json`、`exclude`、`require_ci_green`、任意の `path_globs`、および現在の `head_sha` の証跡ファイルがすでにあるかどうかで対象を絞る。
- 積み重なった PR は下から順に検証する。同じスタックにない PR は並行して検証する。[次に検証する PR](#次に検証する-pr) を見る。
- 新しい head がベースブランチを取り込んだだけで、PR 自身の差分が 1 バイトも変わっていなければ、precheck が worker なしで前回の結果を引き継ぐ。[結果の引き継ぎ](#結果の引き継ぎ) を見る。
- 対象になった PR を、有効にした `pstack` の検証スキル（`interrogate`、`blast-radius`、`thermos`）を使って別コンテキストの worker で検証する。
- ワーカーはファイル編集、コミット、push、PR コメント、レビュー送信、ラベル変更、close/merge を一切しない。
- 結果は `artifacts_dir`（既定 `state/verifications/`）に不変な `1 PR x 1 SHA = 1 JSON` ファイルとして残る。新しいコミット（`head_sha`）が積まれると、自動で再検証の対象になる。初回は `full` モードで全体検証し、2 回目以降のコミットは直近の検証済み証跡 SHA が祖先であれば `incremental` モードで差分検証する。

## 必要なもの

- Python 3（標準ライブラリのみ）
- GitHub の CLI（`gh`）。`gh auth login` で自分としてログインしておく。
- Orca の CLI（`orca`）

## インストール

先に Orca でボットを作り、`orca bot list` に出るボットの名前とホームディレクトリを渡す。

```bash
orca/automations/moody-blues/install.sh ~/.orca/bots/<bot> --bot "<ボットの名前>" --set timezone=Asia/Tokyo
```

- このフォルダの `skills/moody-blues/SKILL.md` を参照する `<bot home>/skills/moody-blues/SKILL.md` を書き、`<bot home>/scripts/moody-blues` をこのフォルダの `scripts/` にリンクする。
- `<bot home>/config/automations/moody-blues.yaml` がなければ `config.example.yaml` をコピーする。
- `automation.json` と `prompt.md` から Automation「Moody Blues」を無効状態で登録する。`--set schedule=<cron>` でスケジュールを変えられる。
- 何度実行しても同じ結果になる。オプション一覧は[インストーラー](../../README.ja.md#automation-を入れる)を参照。

## 設定

`<bot home>/config/automations/moody-blues.yaml` を編集する。

| 設定 | 既定 | 意味 |
|---|---|---|
| `repositories` | なし（必須） | 検証対象にする `OWNER/REPO` の非空リスト |
| `path_globs` | 省略（全 PR が対象） | 任意の glob リスト。変更ファイルのどれかが 1 つでも一致した PR だけを対象にする |
| `exclude.labels` | なし | 指定したラベルを持つ PR を除外する |
| `exclude.branches` | なし | head ブランチが指定した glob に一致する PR を除外する |
| `exclude.drafts` | `"false"` | `"true"` にすると draft PR を除外する |
| `checks` | `interrogate: true`、ほか `false` | 有効にするスキル（`interrogate`、`blast_radius`、`thermos`）。最低 1 つは `true` が必須。`checks` を書いた場合は省略したキーを `false` とみなす |
| `require_ci_green` | `true` | 最新コミットのチェックがすべて通った PR だけを検証する |
| `max_parallel_workers` | `4` | 同時に動かす検証ワーカー数（`1` 以上）。安全弁。[次に検証する PR](#次に検証する-pr) を見る |
| `state_dir` | `state/moody-blues` | ボットホームからの相対パスでの状態ディレクトリ |
| `artifacts_dir` | `state/verifications` | ボットホームからの相対パスでの不変証跡 JSON 保存先 |
| `crazy_diamond_outlook` | 未設定（moody-blues だけで動く） | 同じ PR を扱う [crazy-diamond](../crazy-diamond/README.ja.md#moody-blues-が読むもの) の `outlook.json` のパス。ボットホームからの相対パス（例: `state/crazy-diamond/outlook.json`）。[次に検証する PR](#次に検証する-pr) を見る |
| `publish_pr_artifact` | `false` | `true` にすると、`state.py write-artifact` が Markdown の `verification-report` を `gh api` で GitHub Pull Request Artifacts に公開する |
| `worker_models` | 引き継ぎ | 任意の `default` 専用モデル上書き（`aerosmith` と同じ形式） |

### CI green 判定ルール

`require_ci_green` が `true` のとき、`ci == "green"` の PR だけが選ばれる。

- **チェック 0 件は green ではない:** コミットなし、`statusCheckRollup` なし、または context が `0` 件の PR は `ci_status` が `"none"` を返すため、`require_ci_green: true` ではスキップされる。
- `CheckRun`: `status != "COMPLETED"` は `"pending"`。`conclusion` が `{"SUCCESS", "NEUTRAL", "SKIPPED"}` なら green、それ以外（`CANCELLED` や `FAILURE` を含む）は失敗。
- `StatusContext`: `state == "SUCCESS"` は green、`{"PENDING", "EXPECTED"}` は `"pending"`、それ以外は失敗。
- `rollup.state`: どれかが pending か `rollup.state` が `PENDING`/`EXPECTED` なら `"pending"`。どれかが失敗か `rollup.state` が `FAILURE`/`ERROR`（または値があり `SUCCESS` 以外）なら `"failed"`。それ以外は `"green"`。

`require_ci_green: false` にすると `"none"`・`"pending"`・`"failed"` の PR も対象になる。

### `path_globs` の動き

`**/`、`/**`、`**`、`*`、`?`、`[...]` をサポートする。

- `**/migrations/**` は `migrations/001.sql` と `apps/api/migrations/sub/001.sql` の両方に一致する。
- `apps/api/notmigrations/001.sql` や `apps/api/migrations.sql` には一致しない。
- 変更ファイルが 100 件を超える PR（`files.totalCount > len(files.nodes)`）では、`precheck.py` が `gh api --paginate --slurp repos/<repo>/pulls/<number>/files` で全件を取得して判定する。

### worker のモデル設定

`worker_models` は `aerosmith` と同じく `default` のみを受け付ける（`by_event` は不可）。

```yaml
worker_models:
  default:
    claude:
      model: claude-opus-5-6
      effort: high
    antigravity:
      model: gemini-helium-high
```

解決順は `orca/lib/worker_model.py` に従う（`config/automations/moody-blues.yaml` → `<bot home>/config/worker-models.yaml` → `<bots_root>/_orca/worker-models.yaml` → agent 既定）。`<bot home>/bot.json` がなく `--agent` も渡さないときは `worker_model` と `worker_start_args` を省く。

## 次に検証する PR

PR に worker が付く時期は、2 つの別々の判断で決まる。`state.py show` は、直近の precheck の時点での PR ごとの答えを、`heads` の `waiting` に出す。

**始めてよいか。** その PR と、同じスタックの PR の状態だけで決まる。同じリポジトリで、PR A の head ブランチが PR B のベースブランチなら、B は A の上に積まれている。A が変わると、その変更は B にも取り込まれるので、B の検証は古くなる。そこで、下の PR（何段下でも）が人を待たずにこれから変わる見込みの間は、上の PR を待たせる。待つのは、下の PR の head が同じまま続けて 6 時間まで。

| 下の PR の状態 | 上の PR |
|---|---|
| CI が実行中。または、新しい head にまだ CI が 1 つもなく、見つけてから 10 秒以内 | 待つ |
| 検証中。または、これから検証される | 待つ |
| crazy-diamond が、その PR か、新しい head か、保存したばかりの指摘をまだ見ていないか、指摘、コメント、コンフリクト、CI の失敗をこれから扱うか、直している最中 | 待つ |
| CI が実行中で、失敗すれば crazy-diamond が直す | 待つ |
| `crazy_diamond_outlook` を設定してあるのに、[読めない](#crazy-diamond-の状態が読めないとき) | 6 時間を過ぎても待つ |
| 検証済みで、残っているのがオーナーの答えだけ | 進む |
| CI が失敗していて、誰も直さない。または、CI がない | 進む |
| `exclude` に当たる（`drafts: "true"` のときの draft も）、`path_globs` に合わない、または baseline にある | 進む |
| crazy-diamond で hold 中、ラウンド上限に達した、または除外されている | 進む |
| `work_from` の時刻を過ぎた。`outlook.json` が書かれた後でも、この時刻から crazy-diamond の仕事がある | 待つ |
| マージ済み、閉じている、ほかの人の PR、別のリポジトリ、または検索で返る 20 件に入っていない | 進む |
| そのほかの待つ状態が、head が同じまま続けて 6 時間を過ぎた | 進む |

crazy-diamond の状態は、`crazy_diamond_outlook` に書いたファイルから読む。crazy-diamond のプログラムは何も動かさない。設定がなければ、crazy-diamond のために待つ PR はない。単独の PR、別々のスタック、同じベースブランチから分かれた PR は、互いに待たない。輪になって積まれた PR も互いに待たない。fork からの PR は、どの PR の下にもないものとして扱う。

**枠が空いているか。** `max_parallel_workers` は、PC の負荷と利用枠を守る安全弁で、順番を決めるものではない。始めてよいのに枠がない PR は、列に残る。worker が 1 つ終われば、ほかの worker を待たずに、次の precheck がいちばん長く待った PR を始める。1 つの PR に worker が 2 つ付くことはない。

### crazy-diamond の状態が読めないとき

`crazy_diamond_outlook` を設定してあるのに、ファイルがない、JSON でない、形が違う、または crazy-diamond の precheck が 90 分を過ぎても書いていないとき。crazy-diamond がこのあと何をするか分からないので、次のようにする。

- 下に open な PR がある PR は、ファイルが読めるようになるまで待つ。理由は `waiting` に出る。ほかの PR はいつもどおり検証する。
- 前の指摘について誰かの判断があるときだけ[引き継げる](#結果の引き継ぎ) PR も待つ。worker も始めない。
- 少しの間読めなかっただけなら、待つ時間の 6 時間は数え直さない。30 分読めなかったら、crazy-diamond を待つ時間は最初から数え直す。
- 続けて 30 分読めなければ、エージェントが `state/moody-blues/outlook_unreadable.json` に紐づく item を Needs you にする。知らせるのは、読めなくなるたびに 1 回だけ。crazy-diamond をまた動かすか、設定を消して moody-blues だけで動かす。

### 結果を出さずに終わった worker

`workers.json` で動いていることになっている worker について、precheck は 5 分ごとに Orca に聞く。worker が終わっていて、10 分たっても誰も `state.py done` を実行していなければ、枠を空け、その PR を列の最後に戻す。dispatch を記録する前にエージェントが落ちた PR は 15 分後に、Orca が何も答えない worker は 6 時間後に、同じように戻す。証跡が保存されていれば、枠はすぐ空く。Orca が動いていると答える worker は、どれだけ長く動いていても枠を持ち続ける。止めるには `orca orchestration worker-stop` を使う。同じ head で worker が 2 回失敗すると、3 回目は 30 分待ってから始める。そのあとも、失敗するたびに 30 分ずつ長く待つ。

worker を始めるたびに、別の `run` の id が付く。worker は最初に、その id で `state.py started` を実行する。失敗したら、その PR には別の worker がいるので、何も書かない。`write-artifact --run` も、もうその PR の worker でない `run` を拒否する。

### 結果の引き継ぎ

ベースブランチを取り込んだ PR は、head は新しくなるが、新しく検証するものはない。次のすべてを満たすとき、precheck がその head の証跡を自分で保存する。worker も枠も使わない。

- 前回の証跡に `base_sha` があり、その `target_sha` が新しい head の祖先である。
- PR 自身の差分（GitHub の `<base>...<head>`）が、2 つの head で 1 バイトも違わない。行番号も含む。差分のファイル数は、PR のファイル数と同じである。
- 前回の head でまだ残っているかもしれない指摘のすべてについて、crazy-diamond の記録にある最新の判断が、見送りか、オーナーへの質問である。古い回の指摘で、その後どの回も解決を確かめていないものも含む。`fixed`（直した）は、検証しないと分からないので、判断に数えない。提案への判断は、同じ指摘が `blocking` で挙がったときには使わない。crazy-diamond がなければ、こうした指摘のある PR は引き継がない。crazy-diamond の状態が読めない間は、この条件だけが分からない PR は待つ。

それ以外は、GitHub が答えないときも含めて、worker がその head を検証する。理由は `heads.json` の `needs_worker` に残る。保存する証跡は、クリーンなベースブランチマージのときに worker が書くもの（`"skills_run": []`）と同じで、過去の指摘はすべて `not_checked` になる。公開の仕方も同じ。1 回の実行で比べるのは 15 秒までで、残りは次の実行に回す。

## 検証証跡（Artifacts）

完了した検証ごとに、次の不変ファイルを 1 つ書く。

```text
<artifacts_dir>/<owner>__<repo>__<pr_number>__<sha>.json
```

`repo` は `.` や `..` を含まない `OWNER/REPO`、`pr_number` は正の整数、`target_sha` は `^[0-9a-fA-F]{7,64}$`（保存時は小文字に正規化）でなければならない。`artifact_path` は実パスを解決し、パストラバーサルとシンボリックリンクを拒否する。

```json
{
  "schema_version": 1,
  "repo": "example-org/example-app",
  "pr_number": 42,
  "pr_title": "Sign in with an account of another service",
  "target_sha": "abc1234",
  "base_sha": "9876543",
  "created_at": "2026-12-21T10:00:00Z",
  "review_mode": "incremental",
  "previous_sha": "0123456",
  "skills_run": ["interrogate"],
  "verdict": "fail",
  "production_impact": "None. Sign-in is still switched off.",
  "before_release": "Does sign-in work with the real account service?",
  "spec": {
    "purpose": "People can sign in with an account they already have.",
    "example": {
      "situation": "Someone opens the app for the first time on May 1.",
      "steps": ["They choose the other service and agree there.", "The app opens, and they are signed in."]
    },
    "note": null,
    "exceptions": [{"when": "The link is older than 10 minutes", "what": "The app asks them to start again", "money_loss": null}],
    "decisions": [
      {
        "id": "S1",
        "summary": "A sign-in link works for 10 minutes.",
        "topic": "How long a token works",
        "value": "10 minutes",
        "reason": "Twice the slowest sign-in measured",
        "source": {"kind": "design", "ref": "Design page, section 2", "url": "https://example.com/design", "date": "2026-12-01"}
      }
    ]
  },
  "checked": [{"by": "verifier", "text": "A link older than 10 minutes is refused"}],
  "unchecked": ["Sign-in through the real service"],
  "findings": [
    {
      "id": "F1",
      "skill": "interrogate",
      "severity": "blocking",
      "file": "src/auth.py",
      "line": 88,
      "summary": "A used link signs in again",
      "situation": "Someone opens the same link a second time.",
      "impact": "Anyone who copies the link can sign in as that person.",
      "cause": "Using a link does not mark it as used.",
      "decision_ids": ["S1"],
      "proposed_fix": "Let each link work only once.",
      "failure_path": "POST /callback with a reused nonce bypasses expiry check on line 88"
    }
  ],
  "past_findings": []
}
```

`write-artifact` は、次の欄が欠けた証跡と、上限を超えた証跡を拒否し、どの欄かを示す。上限のある欄は、レポートに出る 1 行の文。長くなる分は、最後の列の欄に書く。レポートは `failure_path` を折りたたんで出す。最後の列のほかの欄はレポートに出さず、次の検証と crazy-diamond の質問のために JSON に残す。

| 欄 | 中身 | 上限 | 長くなる分を書く欄 |
|---|---|---|---|
| `pr_title` | PR のタイトル | | |
| `production_impact` | 今の本番への影響。結論を先に書く | 80 文字 | `checked` |
| `before_release` | リリース前に人が確かめること。なければ `null` | 80 | `unchecked` |
| `spec.purpose` | この PR で、誰が何をできるようになるか | 60 | `spec.exceptions`、`spec.decisions` |
| `spec.example` | 典型的な例 1 つ。`situation` と、1〜5 個の `steps`。なければ `null` | それぞれ 60 | `spec.exceptions` |
| `spec.note` | 例に出てこない補足を 1 つ。なければ `null` | 80 | `spec.exceptions` |
| `spec.exceptions` | 例外の動きの `{"when", "what", "money_loss"}`。`[]` でもよい | | |
| `spec.exceptions[].money_loss` | 設計どおりに動いても、利用者のお金に損が出るとき、誰に、いくら（何が）起き、どう戻すか。レポートはこの行をすべて、同じ行の `when` を前に付けて出すので、その `when` は 60 文字までの 1 行にする。なければ `null` | 70 | `what` |
| `spec.decisions` | 動きを決める選択。それぞれ `id`、`summary`、`topic`、`value`、`reason`、`source` を持つ。`[]` でもよい | `summary` は 60 | `value`、`reason` |
| `source` | `kind`（`owner`、`design`、`external`、`ai`、`unknown` のどれか）と `ref`。`url` と `date`（`YYYY-MM-DD`）は任意 | | |
| `checked` | `{"by", "text"}` の一覧。`by` は `verifier`（動かした）、`pr_test`、`code_read` のどれか。スキルを流したら空にできない | | |
| `unchecked` | 確かめていないこと。`[]` でもよい | | |
| `findings[].summary` | 起きる害。見出しになる | 50 | `failure_path` |
| `findings[].situation` | いつ起きるか | 90 | `failure_path` |
| `findings[].impact` | 人から何が見えるか | 70 | `failure_path` |
| `findings[].cause` | なぜ起きるか | 70 | `failure_path` |
| `findings[].proposed_fix` | 直し方の案 | 70 | `failure_path` |
| `findings[].title` | `summary` の代わりに見出しになる。書くのは、`summary` が上限を超える過去の指摘だけ。保存はどの指摘にもする | 50 | `failure_path` |
| `findings[].decision_ids` | 指摘のもとになった `spec.decisions` の `id`。最も近いものを先に書く。`[]` でもよい | | |

`write-artifact` は `base_sha` を足す。`state.py next` が `--run` の worker に渡したベースのコミットで、入力に書くと拒否する。手で検証したときのように `--run` がなければ `null` になる。

### 指摘の番号

`findings[].id` は `write-artifact` が付けるので、入力には書かない。番号は 1 回の検証ではなく PR に付く。`orca/lib/verification_artifacts.py` が、その PR の保存済みの証跡を古い順に見て、初めて出てきた指摘に次の番号を付ける。`skill`、`file`、`summary` が同じなら、同じ指摘とみなす。一度使った番号を別の指摘に付けることはない。crazy-diamond も同じ数え方をするので、何回検証しても、指摘2 は 2 つのレポートで同じ指摘を指す。前の証跡にもある指摘は、`summary` が上限を超えていてもよい。言葉を変えると、新しい指摘になってしまうため。新しい証跡の `created_at` は、必ず保存済みの最新の証跡より後にする。番号が後から変わらないようにするため。1 つの証跡に、同じ指摘を 2 回入れることはできない。

### 過去の指摘

`past_findings` には、その PR の前の証跡にあって今回の `findings` にない指摘を、1 件ずつすべて書く。漏れていれば、`write-artifact` が番号と要約を挙げて拒否する。書く対象は `state.py earlier-findings` で分かる。判定、番号、crazy-diamond を起こす条件には影響しない。

指摘は、見つけたときのまま残す。レポートの過去の指摘には、最初に挙げた証跡の内容を出す。文、もとの決めごと、重さ、場所、再現のどれも、その検証の日付とコミットを付けて出し、後の検証では変わらない。変わるのは、どの証跡にもなかった文を 1 回足すときだけ。後の検証で見た状態は `past_findings` に書く。レポートの最初の行は、マージを止めるものだけを知らせる。指摘ごとの状態は、crazy-diamond の [`verification-triage`](../crazy-diamond/README.ja.md#公開するレポート) だけが、どう扱ったかと並べて出す。crazy-diamond がなければ、JSON にだけ残る。

| 欄 | 中身 | 上限 |
|---|---|---|
| `id` | 指摘の番号。`F1` など | |
| `status` | 今回の検証で見た結果。`resolved`（直っている）、`remains`（残っている）、`not_checked`（確かめていない）のどれか | |
| `checked_by` | `verifier`、`pr_test`、`code_read` のどれか。`not_checked` なら `null` | |
| `status_note` | 何をして何を見たか。確かめていないなら、その理由 | 70 文字 |
| `title`、`situation`、`impact`、`cause`、`proposed_fix` | `findings` と同じ。前の証跡にないものだけ | 50、90、70、70、70 |
| `decision_ids` | `findings` と同じ。前の証跡にないときだけで、省いてもよい | |

- 毎回書くのは `id`、`status`、`checked_by`、`status_note` だけ。文の欄ができる前に保存された指摘には、足りない文を 1 回だけ書く。どの文が足りないかは `write-artifact` が示す。使うのは保存済みの最も古い文で、違う文を書いた入力は拒否する。もう一度挙げた指摘の `title` も同じ。
- `"skills_run": []` のときは何も確かめていないので、`write-artifact` が過去の指摘をすべて `not_checked` として載せ、状態を書いた入力は拒否する。
- `fingerprint` は `write-artifact` が付ける。crazy-diamond は、これで指摘を引く。

`write-artifact` が形を検査するのは、書き込む証跡だけ。古い形で保存された証跡も、検証済みとして数え、前回の証跡として使い、履歴にも過去の指摘にも載せる。

### 初回 full と 2 回目以降の incremental 検証

`precheck.py` は対象 PR を選ぶとき、`artifacts_dir` から同じ `repo`・`pr_number` で `target_sha` が異なる最新の有効な `schema_version: 1` 証跡を探す。

- 候補は UTC に正規化した `created_at` の降順で選び、同一時刻の場合はファイル名の降順で決定的に決める。
- 壊れた JSON、オブジェクト以外のルート、未対応の `schema_version`、不正な `target_sha`、欠落または不正な `created_at` は stderr に警告を出してスキップする。別リポジトリ・別 PR の証跡とシンボリックリンクは静かに無視する。
- 過去の証跡がない場合、`pending.json` に `"review_mode": "full"` と `"previous_sha": null` を出力し、ワーカーは PR 全体の差分（`base_sha...head_sha`）を検証する。
- 過去の証跡がある場合、`pending.json` に `"review_mode": "incremental"` と `"previous_sha": "<prev_target_sha>"` を出力する。
  - rebase・force-push・shallow clone などで `previous_sha` がローカルにない、または `head_sha` の祖先ではない場合、ワーカーは `full` 検証へ安全にフォールバックし、`"review_mode": "full"` と `"previous_sha": null` で保存する。
  - `previous_sha` が `head_sha` の祖先である場合、ベースブランチのマージで混入した無関係な上流変更を除外するため、`<previous_sha>..<head_sha>` と PR 自身の変更ファイル（`git diff --name-only <base_sha>...<head_sha>`）の積集合を取り、非マージコミットの差分（例: `git log --no-merges -p <previous_sha>..<head_sha> -- <pr_files>`）を確認する。
  - 更新がクリーンなベースブランチマージのみで新しい PR 側の差分が実質ない場合、スキルの実行をスキップして `"skills_run": []`・`"verdict": "pass"`・`"findings": []`・`"review_mode": "incremental"`・`"previous_sha": "<previous_sha>"` で保存する。ただし、前回の証跡に、まだ誰も判断していない指摘があるときはスキップせず、その指摘をもう一度確かめる。
- `incremental` では、入力に `spec` か `production_impact` がなければ、`write-artifact` が `previous_sha` の証跡から写す。worker が書くのは、変わったときだけでよい。`"skills_run": []` のときは `checked`、`unchecked`、`before_release` も写すので、ベースブランチのマージだけのレポートでも仕様が消えない。前回の証跡にその欄がないか、今の検査を通らない値なら、終了コード `1` で、どのキーを書けばよいかを伝える。

`review_mode` と `previous_sha` は `schema_version: 1` 証跡の任意フィールドである。入力 JSON と CLI フラグの両方で省略すると保存 JSON からも両キーを省略し、`crazy-diamond` との互換性を保つ。

### ノイズ抑止ルール

`normalize_artifact` は保存前に 3 つの機械的なルールを適用する。

1. **自動降格:** `severity: "blocking"` でも `failure_path` が未指定・`null`・空文字・空白のみの場合は `"suggestion"` に自動降格する。
2. **`verdict` の再計算:** `verdict` は最終的な `findings` から毎回機械的に再計算する。`"blocking"` が 1 件以上残れば `"fail"`、そうでなければ `"pass"`。
3. **検証メタデータの検査:** `review_mode: "full"` では `previous_sha` は未指定または `null` のみ許可する。`review_mode: "incremental"` では `target_sha` と異なる有効な `previous_sha` が必須。`skills_run: []` は `review_mode` が `"incremental"` かつ `findings` が空のときだけ許可する。

書き込みは `artifacts_dir` 内の一時ファイルへ `flush()`・`os.fsync()`・`os.replace()`・ディレクトリ fsync で行う。同じ `(repo, pr_number, target_sha)` のファイルがすでにある場合は上書きせず終了コード `3` で拒否する。

## コマンド

### `pstack` スキルの事前実在チェック

Coding Agent が判明している場合（`claude`、`antigravity`、`codex`）、`precheck.py` は PR 照会前に `checks` で有効な各スキルが環境に実在するか確認する。

| Agent | 探索パス（`--skills-home`、`MOODY_BLUES_SKILLS_HOME`、または `HOME` 配下） |
|---|---|
| `claude` | `.claude/plugins/**/pstack*/skills/<skill>/SKILL.md`、`.claude/skills/<skill>/SKILL.md` |
| `antigravity` | `.gemini/config/plugins/pstack/skills/<skill>/SKILL.md`、`.gemini/skills/<skill>/SKILL.md` |
| `codex` | `.codex/skills/<skill>/SKILL.md`、`.agents/skills/<skill>/SKILL.md` |

有効なスキルが 1 つでも欠けている場合:

- `precheck.py` は worker 起動対象の PR を選ばず、`state/moody-blues/missing_skills.json` を記録し、`"prs": []` と `"missing_skills": {"agent": ..., "skills": [...], "searched": [...]}` を含む `pending.json` を書いて終了コード `0` で終わる。
- エージェントは worker を起動せず、`state/moody-blues/missing_skills.json` に紐づく Orca item を Needs you にして「pstack（pstack-claude / open-pstack）の `<スキル名>` が見つからないため検証できません。インストール後に再実行してください」と案内し、`state.py ack-missing-skills` を実行する。
- 同じ `(agent, skills)` の組が `reported: true` の間は `precheck.py` が終了コード `1` を返して二重通知を抑止する。スキルが導入されると `missing_skills.json` は自動で削除され、通常の PR 検証に戻る。

`bot.json` がなく `--agent` も未指定の場合や、上記 3 種以外の Agent の場合はスキル実在チェックをスキップする。

### `precheck.py`

```bash
cd ~/.orca/bots/<bot>
python3 scripts/moody-blues/precheck.py --home . [--agent ID] [--skills-home DIR] [--dry-run]
```

#### 初回自動 baseline

`state/moody-blues/seen.json` が存在しない初回実行では、更新の新しい20件までの open PR（除外対象・CI 未完了・`path_globs` 不一致も含む）の現在の `head_sha` を ISO8601 UTC の `baseline_at` とともに `seen.json` に記録し、`baseline: recorded <N> PRs; only new PRs or new commits from now on wake the agent` を出力してエージェントを起こさずに終了コード `1` で終わる。

- `pstack` スキルの事前実在チェックは baseline 記録より先に走る。スキルが欠けている間は `missing_skills` を報告するだけで `seen.json` は書かないため、スキル導入後の初回実行で正しく baseline が刻まれる。
- `--dry-run` を付けると `seen.json`・`pending.json`・`missing_skills.json`・`outlook_unreadable.json`・`stop.json` の書き込みや削除を行わない。
- 2 回目以降の実行では、`head_sha` が `seen.json` と一致する PR は `exclude`・`require_ci_green`・`path_globs` の設定が変わってもスキップされる。新規 PR と `head_sha` が進んだ既存 PR は通常どおり検証候補として扱われる。
- `head_sha` が進んだエントリは `seen.json` から整理され、全 open PR が取得できたとき（`issueCount <= 20`）はクローズ済み PR も整理される。`seen.json` ファイルと `baseline_at` は常に残るため、2 回目以降に初回 baseline へ逆戻りすることはない。
- `crazy-diamond` と同じく、GraphQL 1 回の取得対象は初回 baseline・2 回目以降ともに更新順の上位 20 件（`MAX_PRS = 20`）まで。

| 終了コード | 意味 |
|---|---|
| 0 | 検証する PR と空き枠があるか、足りないスキルや読めない `outlook.json` を知らせる必要があり、`state/moody-blues/pending.json` を書いた（`--dry-run` 時は、書くはずだった） |
| 1 | 対象なし、空き枠なし、実行中（`pending.json` ができてから 15 分以内）、または初回 baseline を記録した |
| 2 | 使い方の誤り |
| 10 | 設定エラー、`seen.json` の形式不正、またはリポジトリが見つからない／読めない |
| 11 | `gh` がログインしていない |
| 12 | `gh` 不在・失敗、または GitHub API エラー |

終了コード `10` 以上のときは理由を `state/moody-blues/stop.json` に記録する。`automation-precheck.sh` は `state.py ack-stop` が実行されるまで、新しい停止ごとに 1 回だけエージェントを起こす。

### `state.py`

```bash
cd ~/.orca/bots/<bot>
python3 scripts/moody-blues/state.py --home . next
python3 scripts/moody-blues/state.py --home . started <OWNER/REPO#N> --run <run> --dispatch <id> [--item <N>]
python3 scripts/moody-blues/state.py --home . done <OWNER/REPO#N> --run <run>
python3 scripts/moody-blues/state.py --home . ack-stop
python3 scripts/moody-blues/state.py --home . unreported-stop
python3 scripts/moody-blues/state.py --home . ack-missing-skills
python3 scripts/moody-blues/state.py --home . ack-outlook-unreadable
python3 scripts/moody-blues/state.py --home . show
python3 scripts/moody-blues/state.py --home . write-artifact [--run R] [--input-file PATH] [--review-mode MODE] [--previous-sha SHA]
python3 scripts/moody-blues/state.py --home . list-artifacts [--repo OWNER/REPO] [--pr NUMBER]
python3 scripts/moody-blues/state.py --home . earlier-findings <OWNER/REPO> <PR_NUMBER>
python3 scripts/moody-blues/state.py --home . show-artifact <OWNER/REPO> <PR_NUMBER> <SHA>
```

`next` は、`pending.json` の先頭の PR を `workers.json` で実行中にし、worker に渡す内容を出力する。PR が残っていないか、枠がなければ `1` で終わる。`pending.json` に `outlook_unreadable` があれば、`ack-outlook-unreadable` で伝えたことを記録するまで、それだけを出力する。`started` は worker の dispatch を記録し、`done` は記録を消す。`<run>` がもうその PR の worker でなければ、どちらも何も変えずに `1` で終わる。

`write-artifact` は `--input-file` または stdin から JSON を読み、正規化して原子的に保存し、最終 JSON を出力する。成功は `0`、既存ファイルありは `3`、検証・パス・IO エラーは `1`、使い方エラーは `2`。

`publish_pr_artifact: true` のとき、`write-artifact` は先にローカル JSON を保存してから `orca/lib/pr_artifact.py` 経由で `PUT /repos/{owner}/{repo}/pulls/{pr_number}/artifacts/verification-report` を `gh api` で呼び出し、下に書くレポートを公開する。公開に失敗してもローカル証跡は削除せず、stderr に警告を出して JSON 出力へ `"pr_artifact_published": false` と `"pr_artifact_error"` を含め、終了コード `0` で終わる。成功時は `"pr_artifact_published": true` を含める。`false` のときは `gh` を呼ばない。

レポートは日本語で書く（`orca/lib/verification_text.py`）。順に、結果、今の本番への影響、リリース前に確かめること、設計どおりでも利用者のお金に損が出る動き（すべて）、この PR でできるようになること（例 1 つ）、指摘（マージを止めるものが先）、過去の指摘（番号順にすべて、[見つけたときの内容](#過去の指摘)）、今回と過去の検証の表を載せる。最初の行には過去の指摘の件数も書き、マージを止めるものが残っているか確かめていなければ、そのことも書く。お金の行は、`spec.exceptions` のうち `money_loss` がある行で、それぞれ `when` と `money_loss` を並べる。指摘ではないので、判定にも件数にも入れない。証跡を読む crazy-diamond があれば、同じコミットに[自分のレポート](../crazy-diamond/README.ja.md#公開するレポート)を公開する。各指摘の場所と再現は折りたたむ。`spec.exceptions` と `spec.decisions` の残り、`checked`、`unchecked` は、レポートに出さない。

## Automation を有効にする

```bash
orca automations edit <id> --enabled
```

`--results-to none` で動かすため、エージェントの最終メッセージは誰にも届かず、各実行は `NO_REPLY` で終わる。結果は各ケースの Orca item（`orca bot item list --link <link>` で検索）にだけ書く。`verdict: "fail"` のときは質問と選択肢つきの Needs you にし、`verdict: "pass"` のときはコメントを残して Waiting にする（crazy-diamond からの質問など、その item にまだ答えていない別の質問があれば、Needs you のままにする）。検証対象がない実行は何も書かない。

## テスト

```bash
./orca/automations/moody-blues/tests/test-moody-blues.sh
```

隔離された一時ディレクトリ内で `tests/fake_gh.py` に対して実行し、GitHub にはアクセスしない。
