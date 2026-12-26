# CI と Auto-merge

> [English (`ci.md`)](./ci.md) | **日本語 (`ci.ja.md`)**

CI がどのテストを動かすか、どの PR が自動でマージされるかを調べるときに読みます。PR を出すだけなら、[CONTRIBUTING.ja.md](../CONTRIBUTING.ja.md) で足ります。

## main で動くテスト

`.github/workflows/check.yml` は、テストをシャードに分けて実行します。シャードごとのジョブが `./dev/run-all.sh --shard <k>/<n>` を実行します。`main` へのマージのたびと、毎日 03:00（日本時間）の定期実行では、Ubuntu と macOS ですべてのテストを実行します。`orca/` の下のテストは Ubuntu でだけ実行します。Bot は Linux でしか動かないためです。

## PR で動くテスト

PR では macOS を実行しません。Ubuntu で `dev/check-repo.sh` と、変わった部品のテストだけを実行します。変更によっては、同じテストを `bash:3.2` のコンテナでも実行します（`.github/scripts/run-bash32.sh`）。macOS に入っている Bash が 3.2 だからです。このコンテナでは、`orca/` と `apps/bot-network/` の下のテストを飛ばします。中継のテストが起動する workerd が、そこでは動きません。何を実行するかは `dev/select-tests.sh` が決めます。

| PR が変えるもの | 実行するもの | Bash 3.2 |
|---|---|---|
| `orca/automations/<Bot>/` | その Bot のテスト、`orca/automations/tests/`、`orca/lib/tests/`、その Bot を使うもののテスト | 飛ばす |
| `orca/automations/tests/` | そのテスト、`orca/lib/tests/`、プラグインのテスト（プラグインはすべてを使っているとみなすため） | 飛ばす |
| `orca/lib/` のモジュールかパッケージ | `orca/lib/tests/` と、それを使うもののテスト | 飛ばす |
| `orca/plugins/<プラグイン>/` | そのプラグインのテストと、それを使うもののテスト | 飛ばす |
| `orca/README.md`、`orca/README.ja.md` | `dev/check-repo.sh` だけ | 飛ばす |
| `orca/lib/` のファイルの削除か名前の変更、Bot かプラグインの削除、`orca/` の下のそれ以外 | `orca/` の下のすべてのテスト | 飛ばす |
| `orca/` の下のファイルの削除か名前の変更（すべて） | 上の行のテストと、書かれたファイルがあるかを確かめる `plugins/mstack/tests/test-add-formal-verification-oracle.sh` と `dev/test-auto-merge.sh` | 飛ばす |
| `.agents/skills/` または `.claude/skills/` のプロジェクトのスキル | 名前の先頭が Bot の名前なら（`harvest-status-writes` など）その Bot のテストと、`plugins/mstack/tests/test-add-formal-verification-oracle.sh` | 飛ばす |
| `apps/pstack-out-of-tree/` | そのテスト | Markdown 以外なら実行する |
| `plugins/mstack/` | そのテストと `dev/test-marketplace.sh` | Markdown 以外なら実行する |
| `plugins/README.md`、`plugins/README.ja.md`、`.claude-plugin/marketplace.json` | `dev/test-marketplace.sh` | 飛ばす |
| `apps/vscode-extension-review-desk/` | `dev/check-repo.sh` だけ | 飛ばす |
| `apps/bot-network/` | そのテスト | 飛ばす |
| `dev/new-automation.sh`、`dev/lib/automation-template.sh`、`dev/automation-template/` | Automation を作ってみる `orca/automations/tests/test-new-automation.sh` と `dev/test-check-repo.sh` | `dev/test-check-repo.sh` を実行する |
| `dev/japanese-allowlist.txt` | `dev/test-check-repo.sh` | 飛ばす |
| それ以外の Markdown、`.agents/capture/` | `dev/check-repo.sh` だけ | 飛ばす |
| それ以外のファイル（`dev/`、`.github/`、リポジトリ直下のファイルなど） | すべてのテスト | 実行する |

### 使っているものの見つけ方

Bot、プラグイン、`orca/lib/` のモジュールを何が使っているかは、`dev/lib/orca-users.awk` が調べます。コード、パス、シェルの呼び出しのどこかに、その名前が単語として出てくるファイルを「使っている」とみなします。使っているものを、さらに使っているものも数えます。Markdown、画像、コメントの行は数えません。`importlib` や `f"{name}.py"` のように、実行時にモジュールの名前を組み立てるファイルは、すべてを使っているとみなします。次のものは見つけられません。

- 実行時に組み立てた名前のうち、このファイルの `COMPUTED` にある目印がないもの
- フォルダの一覧を取り、見つけたファイルを読むもの
- Markdown にだけ出てくる名前
- シンボリックリンクを通した使い方と、名前にタブ、引用符、バックスラッシュを含むファイルの中の使い方

こうして漏れたテストは、マージのあとの `main` と、毎日の定期実行で動きます。選ばれたテストごとの理由は、`./dev/select-tests.sh --branch --why` で確認できます。

`orca/` の外のシェルスクリプト（`.sh` のファイルか、bash か sh のシバンを持つファイル）を変えた PR では、場所にかかわらず Bash 3.2 のジョブも実行します。このジョブが確かめるのは Bash 3.2 で、macOS の BSD のツールではありません。そのツールでだけ出る違いは `main` で落ちます。

## main でテストが落ちたとき

`main` のテストのジョブが、Ubuntu か macOS で落ちるか、終わらなかったときは、`main-alert` のジョブが issue「Tests fail on main」を開きます（`.github/scripts/main-alert.sh`）。issue には、そのジョブの名前と実行へのリンクを書きます。落ち続ける間はコメントし、すべてのジョブが通ったら閉じます。`main` の先頭でなくなったコミットの実行は、何も知らせません。

runner に一度も割り当たらなかった macOS のシャードは、失敗とはみなしません。GitHub の macOS の runner が空いていないことがよくあるためです。実行の問題がそれだけなら、`main-alert` は issue を開かず、閉じもしません。issue を開くのは、macOS の全シャードが最後まで流れた（成功か失敗かは問わない）最後の実行から 3 日を過ぎたときと、`main` の新しい 100 回の実行にそのような実行がないときだけです。その issue には、最後に流れた日時と実行へのリンクを書きます。`main-alert` はこれを実行のジョブから読みます。割り当たらなかったシャードは `runner_id` が 0 です。読み取れなかったときは、`main-alert` のジョブが失敗します。

## シャード

`dev/select-tests.sh` は、コストの予算ごとに 1 つのシャードを割り当てます。上限は Ubuntu で 10、macOS で 2、Bash 3.2 で 3 です。Ubuntu の 10 個のジョブはすべて同時に始まり、それぞれが `dev/select-tests.sh --ubuntu-shard <k>` で自分のシャードを求めます。PR に必要なシャードの数を超えたジョブは何も実行しません。Select tests のジョブを待つのは macOS と Bash 3.2 のジョブだけです。

shellcheck は、シャードが `dev/check-repo.sh`、`dev/test-check-repo.sh`、`orca/automations/tests/test-new-automation.sh` のどれかを実行するときだけ入れます。

各テストのコストと分割数は `dev/run-all.sh` の `cost_of` にあります。`dev/test-check-repo.sh`、`apps/pstack-out-of-tree/tests/test-pre-tool-use.sh`、`apps/pstack-out-of-tree/tests/test-guardrail-runner.sh`、`orca/` の下のテストは `TEST_PART=<k>/<n>` を読み、その部分のケースだけを実行します。`--shard` は、コストの大きい部分から順に、その時点でコストの合計がいちばん小さいシャードへ割り当てます。

`main` の ruleset が求める `check-repo (ubuntu-latest)` は、Ubuntu と Bash 3.2 のシャードがすべて成功したときに成功します。macOS を待つものはありません。ジョブの中では、テストはすべての CPU を使います。`dev/test-check-repo.sh` はケースを同時に実行し、`dev/check-repo.sh` は shellcheck を 4 ファイルずつ並列に実行し、`orca/` の下のテストは `dev/lib/unittest_parallel.py` で CPU ごとに 1 プロセスずつ実行します。

## Auto-merge

`.github/workflows/auto-merge.yml` は、次の 2 種類の PR で GitHub の Auto-merge をオンにし、`auto-merge` ラベルを付けます。マージは、`main` の ruleset（`.github/rulesets/main.json`）が求めるチェックが通ったあとに GitHub が行います。ほかの PR と、push で次の条件から外れた PR では Auto-merge をオフにします。このリポジトリの中だけで動き、wrapper には関係しません。

- このリポジトリ自身の actions と `apps/vscode-extension-review-desk/` の npm パッケージに対する Dependabot の patch・minor 更新。major 更新と、下の `deploy` グループのファイルに触れる更新は、人がマージします。
- オーナーが `main` に出した、ドラフトでない PR のうち、止めるファイル（held file）を追加・変更・名前変更・削除しないもの。大きさは問いません。止めるファイルは `.github/scripts/auto-merge-gate.sh` の `HELD` に 4 つのグループで並んでおり、ゲートの notice は当たったファイルをグループの名前つきで示します。
  - `hook`: `apps/pstack-out-of-tree/` の下の、Markdown と `tests/` 以外すべて。`install.sh` がフレームワークを `~/.config` にリンクし、その hook を各 wrapper に登録するので、マージした変更はこの PC のすべてのエージェントで動きます。
  - `write`: オーナーの名前でチームの Notion・GitHub・Slack に書くコードとエージェントへの指示。コネクタとの通信（`orca/lib/codex_connector/`、`orca/lib/notion_codex.py`）、すべての bot のスキル（`orca/automations/*/skills/`）、`aerosmith` と `harvest` の Notion アダプタ、`aerosmith` の PR コメント（`pr_links.py`）、`harvest-status-writes` と `crazy-diamond-dispatch` のモデルが確かめるファイル（`harvest` の `precheck.py` と `ledger.py`、`crazy-diamond/scripts/` のすべて、`orca/lib/pr_stack.py`、`orca/lib/worker_runs.py`）、`hierophant-green` の Slack への投稿（`slack_codex.py`、`hierophant.py`）です。
  - `deploy`: `apps/bot-network/` の下すべてと、`.github/workflows/deploy-bot-network.yml`。`main` へのマージで中継が Cloudflare にデプロイされるので、マージがオーナーの承認になります。このワークフローが使う action の更新も、このファイルを変えるので止まります。
  - `github`: `.github/` の下すべて。ゲート自身、CI、ruleset です。

`no-auto-merge` ラベルを付けた PR は自動ではマージされません。Auto-merge がすでにオンの PR に付けるとオフになり、外すと改めて判定します。使う前に、リポジトリのラベルのページでこのラベルを一度作ってください。

Auto-merge は `GITHUB_TOKEN` でマージするので、GitHub は push のワークフローを起動しません。そこで `.github/workflows/main-tests.yml` が、必須のチェックを持つワークフローが PR で終わるたびに動き、マージを最大 3 分待って、`main` で `check.yml` を起動します（`.github/scripts/start-main-tests.sh`）。Auto-merge がマージしなかったときと、`main` の先頭にもう実行があるときは起動しません。起動できなかったときは失敗します。`main` への push で動くほかのワークフロー（`security.yml`、`review-desk.yml`、`deploy-bot-network.yml`）は、このマージのあとには動きません。`deploy-bot-network.yml` を起動するファイルは Auto-merge の対象にならないので、これで困ることはありません。
