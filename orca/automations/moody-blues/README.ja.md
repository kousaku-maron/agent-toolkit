# moody-blues

![紫の装甲の人物が並んだ差分のカードを扇状に広げ、赤い亀裂の入った 1 枚を指さしている](./assets/hero.webp)

> [English (`README.md`)](./README.md) | **日本語 (`README.ja.md`)**

自分の open な PR を Orca Bot が別コンテキストの読み取り専用環境で検証し、証明できた指摘を不変な JSON 証跡として保存する Automation。

スタンドのムーディー・ブルースが現場を再生して真実を暴くように、PR の変更を別コンテキストで検証し、見落とした破綻を証跡として残す。

- precheck（LLM を使わない）が、解決された Coding Agent の環境に有効な `pstack` スキルが実在することを確認したうえで、定期的に GitHub の GraphQL を 1 回呼び、設定したリポジトリにある自分の open な PR を取得する。
- 初回実行時（`seen.json` がないとき）は、現在 open な全 PR の `head_sha` を baseline として記録し、誰も起こさない。以降は新規 PR と新しいコミット（`head_sha` の変化）だけが検証対象になる。
- baseline の `seen.json`、`exclude`、`require_ci_green`、任意の `path_globs`、および現在の `head_sha` の証跡ファイルがすでにあるかどうかで対象を絞る。
- 対象になった PR を、有効にした `pstack` の検証スキル（`interrogate`、`blast-radius`、`thermos`）を使って別コンテキストの読み取り専用ワーカーで検証する。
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
| `max_parallel_workers` | `1` | 同時に動かす検証ワーカー数（`1` 以上） |
| `state_dir` | `state/moody-blues` | ボットホームからの相対パスでの状態ディレクトリ |
| `artifacts_dir` | `state/verifications` | ボットホームからの相対パスでの不変証跡 JSON 保存先 |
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
  - 更新がクリーンなベースブランチマージのみで新しい PR 側の差分が実質ない場合、スキルの実行をスキップして `"skills_run": []`・`"verdict": "pass"`・`"findings": []`・`"review_mode": "incremental"`・`"previous_sha": "<previous_sha>"` で保存する。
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

`state/moody-blues/seen.json` が存在しない初回実行では、除外対象・CI 未完了・`path_globs` 不一致も含むすべての open PR の現在の `head_sha` を ISO8601 UTC の `baseline_at` とともに `seen.json` に記録し、`baseline: recorded <N> PRs; only new PRs or new commits from now on wake the agent` を出力してエージェントを起こさずに終了コード `1` で終わる。

- `pstack` スキルの事前実在チェックは baseline 記録より先に走る。スキルが欠けている間は `missing_skills` を報告するだけで `seen.json` は書かないため、スキル導入後の初回実行で正しく baseline が刻まれる。
- `--dry-run` を付けると `seen.json`・`pending.json`・`missing_skills.json`・`stop.json` の書き込みや削除を行わない。
- 2 回目以降の実行では、`head_sha` が `seen.json` と一致する PR は `exclude`・`require_ci_green`・`path_globs` の設定が変わってもスキップされる。新規 PR と `head_sha` が進んだ既存 PR は通常どおり検証候補として扱われる。
- `head_sha` が進んだエントリは `seen.json` から整理され、全 open PR が取得できたとき（`issueCount <= 20`）はクローズ済み PR も整理される。`seen.json` ファイルと `baseline_at` は常に残るため、2 回目以降に初回 baseline へ逆戻りすることはない。
- `crazy-diamond` と同じく、GraphQL 1 回の取得対象は初回 baseline・2 回目以降ともに更新順の上位 20 件（`MAX_PRS = 20`）まで。

| 終了コード | 意味 |
|---|---|
| 0 | 対象 PR を見つけ、`state/moody-blues/pending.json` を書いた（`--dry-run` 時は対象 PR あり） |
| 1 | 対象なし、実行中、または初回 baseline を記録した |
| 2 | 使い方の誤り |
| 10 | 設定エラー、`seen.json` の形式不正、またはリポジトリが見つからない／読めない |
| 11 | `gh` がログインしていない |
| 12 | `gh` 不在・失敗、または GitHub API エラー |

終了コード `10` 以上のときは理由を `state/moody-blues/stop.json` に記録する。`automation-precheck.sh` は `state.py ack-stop` が実行されるまで、新しい停止ごとに 1 回だけエージェントを起こす。

### `state.py`

```bash
cd ~/.orca/bots/<bot>
python3 scripts/moody-blues/state.py --home . claim
python3 scripts/moody-blues/state.py --home . finish
python3 scripts/moody-blues/state.py --home . ack-stop
python3 scripts/moody-blues/state.py --home . unreported-stop
python3 scripts/moody-blues/state.py --home . ack-missing-skills
python3 scripts/moody-blues/state.py --home . show
python3 scripts/moody-blues/state.py --home . write-artifact [--input-file PATH] [--review-mode MODE] [--previous-sha SHA]
python3 scripts/moody-blues/state.py --home . list-artifacts [--repo OWNER/REPO] [--pr NUMBER]
python3 scripts/moody-blues/state.py --home . earlier-findings <OWNER/REPO> <PR_NUMBER>
python3 scripts/moody-blues/state.py --home . show-artifact <OWNER/REPO> <PR_NUMBER> <SHA>
```

`write-artifact` は `--input-file` または stdin から JSON を読み、正規化して原子的に保存し、最終 JSON を出力する。成功は `0`、既存ファイルありは `3`、検証・パス・IO エラーは `1`、使い方エラーは `2`。

`publish_pr_artifact: true` のとき、`write-artifact` は先にローカル JSON を保存してから `orca/lib/pr_artifact.py` 経由で `PUT /repos/{owner}/{repo}/pulls/{pr_number}/artifacts/verification-report` を `gh api` で呼び出し、下に書くレポートを公開する。公開に失敗してもローカル証跡は削除せず、stderr に警告を出して JSON 出力へ `"pr_artifact_published": false` と `"pr_artifact_error"` を含め、終了コード `0` で終わる。成功時は `"pr_artifact_published": true` を含める。`false` のときは `gh` を呼ばない。

レポートは日本語で書く（`orca/lib/verification_text.py`）。順に、結果、今の本番への影響、リリース前に確かめること、設計どおりでも利用者のお金に損が出る動き（すべて）、この PR でできるようになること（例 1 つ）、指摘（マージを止めるものが先）、過去の指摘（番号順にすべて、[見つけたときの内容](#過去の指摘)）、今回と過去の検証の表を載せる。最初の行には過去の指摘の件数も書き、マージを止めるものが残っているか確かめていなければ、そのことも書く。お金の行は、`spec.exceptions` のうち `money_loss` がある行で、それぞれ `when` と `money_loss` を並べる。指摘ではないので、判定にも件数にも入れない。crazy-diamond も入っていれば、エージェントは `write-artifact` の後に [`publish-triage`](../crazy-diamond/README.ja.md#公開するレポート) を動かし、同じコミットに仕分けも出す。各指摘の場所と再現は折りたたむ。`spec.exceptions` と `spec.decisions` の残り、`checked`、`unchecked` は、レポートに出さない。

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
