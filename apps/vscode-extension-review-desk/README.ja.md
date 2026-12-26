# review-desk

> [English (`README.md`)](./README.md) | **日本語 (`README.ja.md`)**

自分の開いている PR を VS Code のサイドバーに並べ、その PR の worktree を開く拡張機能。

Activity Bar の「Review Desk」を開くと、自分が作った開いている PR のうち、ブランチをこのマシンの worktree が出しているものが、GitHub のリポジトリごとに並ぶ。PR を押すと、その worktree のフォルダを VS Code で開く。

Pull Requests ビュー、その通知、設定の説明は日本語（文字は `src/ui-text.ts` と `package.json` にある）。

ゲーミング PC（WSL）で動く VS Code サーバーに入れて、MacBook から Remote Tunnels でつないで使う前提の workspace 拡張機能（`extensionKind: ["workspace"]`）。マーケットプレイスには出さない。

## 画面

Grok Build（旧 Cursor の Cloud Agent）の左サイドバーの Repositories 一覧をまねた、平らな一覧（WebviewView）。

```
REVIEW DESK: PULL REQUESTS                   ⟳
 🗀  dark-factory
 ⎇   サイドバーに PR を並べる               ← このウィンドウで開いている worktree が選ばれる
 ⎇   トンネルの再起動を直す                 （下書き: 灰色のアイコン）
 🗀  sample-app
 ⎇   決済のテストを準備する
```

- リポジトリの行: 線のフォルダのアイコン（codicon `folder`）と GitHub のリポジトリの名前。ツールチップに `owner/name`（GitHub Enterprise ならホストも）。出す PR があるリポジトリだけ出る。並びは、Orca の順（`orca repo list --json`、その中は各リポジトリの worktree の順）で最初に出てくる worktree の順。
- PR の行: 状態で形と色が変わるアイコン（開いていれば緑の codicon `git-pull-request`、下書きなら灰色の `git-pull-request-draft`。GitHub の色で、色を付けるのはアイコンだけ）と PR のタイトル。新しい PR が上。行には PR の番号も GitHub のアイコンも出さない。ツールチップにタイトル、番号と状態、ブランチ、worktree の場所。
- 出す PR: `gh` がログインしているユーザーが作った、開いている PR（下書きを含む）のうち、head のブランチをこのマシンの worktree が出しているもの。出さない: レビューを頼まれた PR、マージ・クローズした PR、どの worktree もブランチを出していない PR。PR の無い AI セッションも出さない（Orca で見る）。
- 見る worktree: `orca worktree ps --json` の、このマシンの git の worktree（本体のチェックアウトも含む。Bot のホーム、アーカイブしたもの、別ホストのものは除く）と、pstack のラッパーの worktree（下の「pstack のラッパー」）。
- 結びつけ方: worktree の GitHub のリポジトリは、そのフォルダで `gh repo view` が選ぶもの。PR のリポジトリ（フォークからの PR なら head のリポジトリ）がそれと同じで、PR の head のブランチが worktree のブランチなら、その worktree の PR。git は 1 つのクローンで同じブランチを 2 つの worktree に出せないので一意に決まる。同じ PR に 2 か所から届くとき（チームのリポジトリも Orca に登録したラッパーの worktree、または 2 つのクローン）も 1 回だけ、Orca の順で先のほうに出す。
- 最初の読み込みが終わるまでは、回転するアイコンと読み込み中の文を出し、ビューの上端に VS Code の進捗バーも出す。右上の ⟳ で読み直したときも進捗バーを出す（自動の読み直しでは出さない）。
- 開いた直後は、前回最後まで読めた一覧をすぐ出し、Orca と GitHub の答えがそろったら差し替える。前回の一覧は拡張機能の `globalStorage` のフォルダの `last-list.json` に置く（`globalState` は保存のたびに全ウィンドウに知らせるので使わない）。
- 読み込みに失敗したら、エラーのアイコン付きの赤い文と、右上の ⟳ で読み直せる案内を出す。`gh` が無いときや GitHub への問い合わせが失敗したときは、一覧の下に理由を出し、前に見つけた PR は残す。
- 出すものが無いときは、手元に worktree がある自分の開いている PR は無い、と出す。
- 色・フォント・大きさは VS Code のテーマの変数（`--vscode-*`）に従う。ライトテーマでも読める。

## PR の探し方

- GitHub のホストごとに 1 回の `gh api graphql` で、ログインしているユーザーの開いている PR を聞く（`viewer.pullRequests(states: OPEN)`、新しい 100 件）。
- worktree のリポジトリは `gh repo view` で、リモートの設定（`git config --get-regexp '^(remote|url)\.'` の出力）ごとに 1 回だけ聞く。GitHub のリポジトリでないフォルダは黙って飛ばす。
- ホストには 5 分ごとに聞き直し、まだ聞いていないリポジトリとブランチの組を worktree が出したとき（新しい worktree やブランチの切り替え）はすぐ聞く。⟳ でもすぐ聞く。ビューが隠れている間は聞かない。Orca は 5 秒ごとに読み直す（`reviewDesk.refreshIntervalSeconds`）。
- 結果はメモリにだけ持つ。GitHub にも Orca にも書かない。

## pstack のラッパー

Orca のリポジトリの根元に `.pstack-wrapper`（`target_repo=<名前>`）があれば、`<リポジトリ>/<名前>` を本体のチェックアウトとみなし、その `git worktree list --porcelain` の worktree（本体のチェックアウトを含み、`prunable` は除く）をそのリポジトリの worktree として扱う。Orca には何も登録しない。チームのリポジトリのクローンが Orca にも登録されていても、PR は 1 回だけ出る。

`.pstack-wrapper` が無いリポジトリは、設定 `reviewDesk.wrappedRepos` に「リポジトリのパス → 本体のフォルダ」を書く:

```jsonc
"reviewDesk.wrappedRepos": {
  "~/workspace/kousaku-maron/foo-wrapped": "foo"   // 値は絶対パスか、リポジトリからの相対パス
}
```

## 制限モード（信頼していないフォルダ）でも動く

worktree を開くと、まだ信頼していないフォルダは VS Code の制限モード（Restricted Mode）で開く。この拡張機能は `capabilities.untrustedWorkspaces.supported: true` を宣言しているので、制限モードでも止められず、サイドバーに Review Desk が残る。開いたフォルダの中身は読まず、実行するのはマシン単位の設定（`reviewDesk.orcaPath`。ワークスペースの設定では変えられない）で決まる `orca` と、`git`・`gh` だけなので、制限モードで動かしても開いたフォルダからは何も実行されない。差分の比較先は開いたフォルダの git を読むので、信頼するまで動かない。

## 差分の比較先（ステータスバー）

下のステータスバーの `Diff: PR` を押すと、エクスプローラーの色・バッジと、エディターの行の横の色帯を、どこからの差分で出すかを選べる（QuickPick の題は `Compare changes against`）。比較はいつも「起点 → 今の作業ツリー（未コミットの変更と追跡外のファイルも含む）」で、選ぶのは起点だけ。この機能の表示は英語だけ。

| 選択肢 | 起点 |
|---|---|
| Off | この機能の表示なし（VS Code 標準の git の表示だけ） |
| PR changes（既定） | 比べるブランチと今の HEAD の分岐点（`git merge-base HEAD <ブランチ>`）。比べるブランチは次の順に決める: (1) ブランチに PR があれば、`gh pr view` の `baseRefName` の `origin/<マージ先>`（`PR base`）。(2) PR が無ければ、そのブランチの reflog の最初の項目「branch: Created from <ref>」の分岐元（`branched from`。`origin/main` やローカルのブランチ。worktree でも共通の `.git` の reflog を読む）。分岐元がローカルのブランチなら、upstream ではなくローカルのまま使う（親のブランチに未 push のコミットがあっても、分岐点がずれないため）。(3) 取れない（reflog が無い、HEAD や SHA から作った、分岐元のブランチが消えた）ときは `origin/HEAD`（無ければ `main`・`master`。`default branch`）。メニューに `vs origin/main (PR base)`、ツールチップに `Comparing with origin/main (PR base). Click to change.` のように出る |
| Unpushed | upstream と HEAD の分岐点（`vs origin/<ブランチ>`）。upstream が無いブランチでは `No upstream branch` と出て選べない |

- 選択は worktree（ワークスペースのフォルダ）ごとに `workspaceState` に覚える。以前の版で選んだ「このコミットから」は PR changes に戻る。マルチルートでは、アクティブなエディターのフォルダ（無ければ最初のフォルダ）の分を出す。エクスプローラーの「Review Desk」の欄（下の「エクスプローラーの Review Desk と Viewed」）も同じフォルダの分を出す。
- エクスプローラー: 起点から変わったファイルを、標準の git と同じ配色テーマ色（`gitDecoration.modifiedResourceForeground` など）と `M`・`A`・`D`・`R`・`U`（追跡外）・`!`（競合）のバッジで塗る。フォルダにも伝わる。
- 行の色帯: 起点の中身（`reviewdesk-base:` で `git show <起点>:<パス>` を返す）を元にした Quick Diff。ソース管理ビューにも `Diff: PR` が出て、`Changes since origin/main` の一覧を押すと `<ファイル名> (origin/main ↔ Working Tree)` の差分を開く。
- 更新: ファイルの保存・作成・削除と、git の HEAD・index・refs の変化で取り直す。自動では fetch しない。マージ先を最新にするときはメニューの `Fetch`（`git fetch`）。
- 信頼したフォルダでだけ動く（リポジトリの設定で git がコマンドを実行しうるため。git 拡張機能と同じ）。
- git 2.31 以上が要る（`git rev-parse --path-format` を使う）。それより古いと、この機能は出ない。

標準の git の表示とは重ねて出す（ユーザー設定は書き換えない）。VS Code 1.149 で試した結果:

- エクスプローラー: 両方に当たるファイルはバッジが `M, A` のように並ぶ（git が先、こちらが後）。色は git のほうが勝つ。未コミットの変更が無いファイルは、こちらの色とバッジだけ。標準側を消すには `git.decorations.enabled` を切るしかない。
- 行の色帯: 両方の色帯が重なって出る。PR changes の差分は未コミットの変更をほぼ含むので、見た目はこちらだけのときとほぼ同じ。標準側は、行番号の右クリック →「Diff Decorations」で Quick Diff ごとに消せる（VS Code が覚える）。

## エクスプローラーの Review Desk と Viewed

エクスプローラー（Outline・Timeline と同じ並び）に「Review Desk」の欄（WebviewView `reviewDesk.changes`）が出る。Activity Bar の Review Desk（Repositories）とは別。表示は英語だけ。

```
REVIEW DESK
 VIEWED
 ━━━━━━━━━━━━──────────
 3 / 11 viewed
 SEARCH IN CHANGES
 [needle            Aa .* ⊟]
 2 results in 2 files
 pr.txt                    1
   62 the needle sits on line 62
 base.txt                  1
   −2 old needle                     ← 消えた行（Include Deleted Lines のときだけ）
```

- 比較先は欄では選ばない。下のステータスバーの `Diff: …`（上の「差分の比較先」）で選び、欄はその起点からの差分を出す。
- Viewed: 起点から変わったファイル（消えたファイルも数える）のうち、Viewed の印が付いた数（`3 / 11 viewed`）と棒。起点が取れないときはその理由（例 `This branch has no upstream branch.`）。読み込み中は出さない。
- Search in Changes: 下の「Search in Changes」。
- ステータスバーで比較先が Off のときは `Diff is off. Turn it on in the status bar to review changes.` とだけ出て、VIEWED と SEARCH IN CHANGES は見出しごと出ない。Off 以外に戻すと 2 つとも元に戻り、検索語と結果も残っている（戻した起点で検索し直す）。
- 信頼したフォルダの git リポジトリが無いときは `Open a trusted git repository folder to compare changes.` とだけ出る。

Viewed は GitHub の PR の「Viewed」のように、見終わったファイルに付ける印。印は手元のワークツリーごとに持ち、GitHub とは読み書きしない。PR が無いブランチでも使える。

- 付け外し: 起点から変わったファイルにだけ出る。
  - エクスプローラーのファイルの右クリック:「Mark as Viewed (Review Desk)」／「Mark as Unviewed (Review Desk)」
  - ソース管理ビューの `Changes since …` の一覧: 行の右の青い輪（未 Viewed）／塗った輪（Viewed 済み）と、右クリック。差分で消えたファイルにも付けられる
  - エディターの右上（タイトルバー）の同じアイコン
  - コマンドパレット「Mark as Viewed (Review Desk)」／「Mark as Unviewed (Review Desk)」（アクティブなエディターのファイル）
  - キーボードショートカットは無い
- 印の見え方: エクスプローラーとソース管理ビューで `✓` のバッジ（`✓, M` のように git や差分の比較先のバッジと並ぶ。フォルダには伝わらない）。ソース管理ビューでは行が薄くなり、ツールチップに `Viewed`。
- 中身が変わると外れる: 印を付けたときのファイルの中身の sha256 を覚え、今の中身と違えば自動で外す（AI の編集も手の編集も同じ）。同じ中身で保存し直しただけなら外れない。ファイルを消すと外れる。差分で消えたファイルの印は「無い」ことを覚え、ファイルが戻れば外れる。差分から外れた消えたファイルの印は捨てる。確かめるのは、差分を取り直すたび（保存・ファイルの変化・git の変化）と、フォルダを開いたとき（VS Code を閉じている間の編集も拾う）、Off から戻したとき。
- 保存: ワークスペースのフォルダごと（`workspaceState`、リポジトリからの相対パスで識別）。リポジトリには何も書かない。PR changes と Unpushed で同じ印を使う（Unpushed で差分に出ないファイルの印も消えない）。Off の間はバッジもコマンドも出ない（印は残り、戻すと出る）。
- ファイルの中身は保存されたディスク上のものを見る（未保存の編集は数えない）。

GitHub Pull Requests を入れていると、エディターの右上にその拡張機能の「Mark as Viewed」のボタンも並ぶ（こちらは GitHub の PR の Viewed で、Review Desk の印とは別）。Review Desk のボタンだけにしたいときは、タイトルバーのそのボタンを右クリックして「非表示」（Hide）を選ぶ。

`resourcePath in reviewDesk.viewed.unviewed` のように、変わったファイルのパスを入れたコンテキストキー（`setContext`）でメニューを出し分ける。ソース管理ビューは行の `contextValue`（`viewed` / `unviewed`）で出し分ける。VS Code 1.149 で、エクスプローラーの右クリック、ソース管理ビューの行のボタンと右クリック、エディターのタイトルバー、コマンドパレットのどれにも出ることを確かめた。

## Search in Changes

エクスプローラーの「Review Desk」の欄の3つ目の段。起点から変わった行だけを、全ファイルにわたって検索する。AI が書いた変更の中から、特定の名前や書き方を探すためのもの。

- 対象: 起点 → 今の作業ツリーの差分（エクスプローラーの色と同じ。コミット済み・未コミット・追跡外のファイル）の、足された行・書き換えた後の行。`git diff -U0 -M <起点>` の `+` の行と、追跡外のファイルの全行。変わっていない行は出ない。
- 入力欄の右のボタン（VS Code の検索と同じ codicon）:
  - `Aa`（Match Case）: 大文字と小文字を区別する。既定は区別しない。
  - `.*`（Use Regular Expression）: JavaScript の正規表現として読む。書き方が誤っていると、その理由を赤字で出す。
  - `⊟`（Include Deleted Lines、codicon `diff-removed`）: 消えた行（書き換える前の行、消えたファイルの行）も探す。行番号の前に `−` が付き、起点のファイルの行番号を出す。
- 結果: ファイルごとにまとめ（ファイル名、フォルダ、件数）、各行は行番号と行の中身で、当たったところを塗る。長い行は当たったところの前後だけを出す。
- 行を押す（Enter でもよい。↑↓ で行を移る）:
  - 足された行: 今のファイルをその行で開き、当たったところを選ぶ。
  - 消えた行: `<ファイル名> (origin/main ↔ Working Tree)` の差分を開き、左（起点）の側のその行を選んで見える所まで送る。ファイルごと消えたときは起点のファイルをその行で開く。
- 打ち終わって 250ms で検索する（Enter ですぐ）。検索語・ボタン・結果は欄を閉じても開き直しても残り、差分を取り直したとき（保存、ファイルの変化、git の変化）に同じ検索をやり直す。
- 使えないとき: 起点の読み込み中は `Waiting for the diff base…`、起点が取れないときは `No diff base to search against.` と出て、入力欄は押せない。
- 大きな差分で固まらないように:
  - 結果は 1000 行まで（`Showing first 1000 results.`）。
  - 差分は約 32 MB まで読み、それを超えたら残りを読まずに `Diff too large: searched the first N files.` と出す。
  - 1 MB を超える追跡外のファイルは読まず `Skipped N untracked files over 1 MB.` と出す。NUL を含むファイル（バイナリ）は git と同じく飛ばす。
  - 変わった行は差分を取り直すたびに 1 回だけ読み、打つたびの検索は読んだ行の中を探す。5000 行ごとに拡張機能ホストに順番を返し、新しい検索が来たら古い検索はやめる。
  - 5 万行を書き換えた差分（変わった行は 10 万行）で、差分を読むのに約 75ms、検索は 2〜18ms だった（WSL2 で測った）。

## Comments for AI

エディターの行にメモを付け、まとめて Markdown でコピーして AI エージェントに貼るためのもの。GitHub のレビューコメントとは別物で、どこにも送らない。表示は英語だけ。

- 付ける: 信頼したフォルダの git リポジトリのファイルなら、どの行でもガター（行番号の横）の＋から付けられる（CommentController `reviewDesk.comments`、名前は「Comments for AI (Review Desk)」）。複数行を選んでから＋を押すと、その範囲に付く。入力欄の「Add Comment」で付け、「Cancel」でやめる。ステータスバーの `Diff: …` が Off でも使える。
- 1 つのスレッドにコメントは 1 つで、返信は無い。コメントの右上の鉛筆で編集（「Save」／「Cancel」）、ごみ箱で消す。
- しまう場所: VS Code の `workspaceState` に、ワークスペースフォルダ（worktree）ごとに持つ。リポジトリにも GitHub にも書かない。パス（リポジトリの根元からの相対）、本文、作った時刻、行、書いたときのその行の中身と前後 3 行を覚える。
- 行を追う（GitHub と同じ考え）: ディスク上のファイルを読み、覚えた行と同じ中身の箇所のうち、前後の行がいちばん合うところ（同じなら元の位置に近いほう）に動かす。`}` のような短い行は何度も出てくるので、元の位置にも同じ中身があるだけでは留まらない。見つからない（その行が書き換わった）、前後の行がひとつも合わない（まわりごと書き換わった）、ファイルが消えたときは Outdated になる。Outdated は元に戻らない。
- 読み直すとき: 起動時、保存したとき、コメントのあるファイルがディスク上で変わったとき（AI エージェントはディスクを直接書くので、コメントのあるファイルだけを 250 ms ごとに確かめる。VS Code の FileSystemWatcher は、Linux では新しいフォルダの中に続けて作られたフォルダを見落とすことがある）、コピーする直前。エディターに保存していない変更がある間は、そのファイルのコメントを Outdated にしない。
- Outdated の見え方: 最後に分かっていた行のそば（ファイルが短くなっていれば最後の行）に、畳んだまま残る。スレッドとコメントに `Outdated` と付き、本文の下に `This code changed after the comment was added; below is the code as it was then.` と書いたときのコードが出る。消えたファイルのコメントも残り、コピーにも入る。
- エディターの右上（タイトルバー）に吹き出しのアイコン（ツールチップは「Comments for AI (Review Desk)」）。押すとメニューが出る。対象はアクティブなエディターのフォルダ。コマンドパレットにも「Review Desk: …」で出る。
  - 「Copy All Comments for AI」: Outdated も含めてコピーする。
  - 「Copy All Comments for AI (Excluding Outdated)」: Outdated を除いてコピーする。
  - 「Delete Outdated Comments」: Outdated の件数を出して確かめてから、Outdated のコメントだけを消す。Outdated が無ければそう知らせる。元に戻せない。
  - 「Delete All Comments」: 件数と Outdated の数を出して確かめてから、Outdated も含めてすべて消す。元に戻せない。
- コピーした後に `Copied 3 comments for AI (1 outdated).` と出る。無いときは `No comments for AI to copy.`。
- エクスプローラーの「Review Desk」の欄に `3 comments for AI · 1 outdated` のように件数が出る（0 件なら出ない。Diff が Off でも出る）。

コピーする Markdown（パス → 行の順。行番号は 1 から、今の作業ツリーの行。Outdated は最後に分かっていた行）:

````markdown
# Comments for AI

Repository: acme/app
Branch: feature/x
Diff base: origin/main (PR base)

Line numbers are 1-based and refer to the working tree.

### src/a.ts:12-14

```ts
（書いたときのコード）
```

（本文）

### src/b.ts:3 (Outdated)

This code changed after the comment was added; below is the code as it was then.

```ts
（書いたときのコード）
```

（本文）
````

- `Repository` は `git remote get-url origin` の `owner/repo`（無ければフォルダ名）。`Branch` はブランチ名（detached ならコミットの短い SHA）。`Diff base` は Diff が Off でなく起点が取れているときだけ。
- コードのフェンスは、中に含まれるバッククォートの並びより長くする。言語はファイルの拡張子。

GitHub Pull Requests を入れていて、そのファイルにもあちらのコメントが付けられるときの＋の出方（どちらのコメントにするかを VS Code が聞くはず）は、まだ実際の画面で確かめていない。

## 操作

- PR をクリック: その worktree を開く。既定は今のウィンドウで開き直す（設定 `reviewDesk.openIn`）。
  - 前回の一覧に残っていて、もう無い worktree をクリックしたときは、フォルダが無いというエラーを出し、あわせて読み直す。新しい一覧が届けばその行は消える。
- リポジトリ（フォルダ）の行をクリック: その下の PR を隠す／出す。行のどこを押してもよい。開いているときは開いたフォルダ（codicon `folder-opened`）、閉じているときは閉じたフォルダ（codicon `folder`）。矢印は出さない。
  - 閉じたリポジトリは覚えていて、読み直しでも、ウィンドウの開き直し（worktree を開いたときの再読み込みを含む）でも閉じたまま。VS Code の `globalState`（`ホスト/owner/name` で識別）に保存するので、ウィンドウをまたいで同じ。最初はすべて開いている。
- キーボード: ↑↓ で行を移動、Home / End で先頭・末尾。リポジトリ行では ← で閉じる、→ で開く（開いていれば最初の PR へ）、Enter / Space で切り替え。PR の行では Enter / Space で開く、← で親のリポジトリ行へ。
- PR を右クリック: 「Open in This Window」「Open in New Window」「Add Folder to Workspace」（マルチルートに足す）「Open Pull Request in Browser」。
- 右上の ⟳: 今すぐ Orca を読み直し、GitHub にも聞き直す。

開く URI: 拡張機能は `file://<worktree のパス>` を `vscode.openFolder` に渡す。トンネル接続中、この拡張機能はリモートの拡張機能ホスト（`--transformURIs` 付きで起動される）で動き、VS Code が外へ出す `file://` を今の接続先の `vscode-remote://<authority><パス>`（例: `vscode-remote://tunnel+gaming-pc/home/...`）に書き換える。逆に入ってくる `vscode-remote://` は `file://` に書き換えられるので、拡張機能からは authority が見えない。結果として、ウィンドウには今の接続先を引き継いだ `vscode-remote://` の URI が届き、ローカルでは `file://` のまま開く。

## 設定

| 設定 | 既定 | 説明 |
|---|---|---|
| `reviewDesk.orcaPath` | `orca` | `orca` コマンドの場所。既定のまま PATH に無いときは `~/.config/orca/cli/bin/orca` も試す。見つからないときはビューに案内が出る。マシン単位の設定（リモートでは「Remote」タブで設定する） |
| `reviewDesk.wrappedRepos` | `{}` | pstack のラッパーのように、リポジトリの中に本体のチェックアウトがあるときの「リポジトリのパス → 本体のフォルダ」。`.pstack-wrapper` があれば不要。マシン単位の設定 |
| `reviewDesk.refreshIntervalSeconds` | `5` | ビューが見えている間、何秒ごとに Orca を読み直すか。`0` で自動更新しない。GitHub には 5 分ごと、新しい worktree やブランチはすぐ聞く |
| `reviewDesk.openIn` | `sameWindow` | PR をクリックしたときに worktree を開くウィンドウ。`sameWindow` / `newWindow` |

## ゲーミング PC の VS Code サーバーに入れる

1. `.vsix` を作る（WSL 上で）:

   ```sh
   cd apps/vscode-extension-review-desk
   npm ci
   npm run package   # → review-desk.vsix
   ```

   GitHub Actions の `review-desk` ワークフローの成果物（`review-desk-vsix`）からも取れる。Dependabot の自動マージでは main のワークフローが動かないので、その更新が入ったものは PR のほうの成果物から取る。

2. 入れる。どちらか:
   - MacBook の VS Code でトンネルにつないだ状態で、拡張機能ビューの「…」→「Install from VSIX...」→ WSL 上の `review-desk.vsix` を選ぶ。リモート側（`SSH/Tunnel: …` の欄）に入る。
   - WSL のターミナル（トンネルにつないだ VS Code の統合ターミナルなど）で:

     ```sh
     code --install-extension ./review-desk.vsix
     ```

     リモートの統合ターミナルでは `code` がリモートの VS Code サーバーを指すので、そのサーバーに入る。

3. ウィンドウを再読み込み（「Developer: Reload Window」）。Activity Bar に Review Desk が出る。

更新は同じ手順で上書きする。消すときは拡張機能ビューから Uninstall。

`orca` が見つからないと出たら、WSL で `which orca` の結果を `reviewDesk.orcaPath` に入れる。

## 開発

```sh
cd apps/vscode-extension-review-desk  # dark-factory の根元から
npm ci
npm run typecheck          # 型チェック（src・単体テスト・統合テスト）
npm run lint               # ESLint
npm test                   # 単体テスト（JSON のパース、PR の取得と結びつけ、行の組み立て、読み直し、HTML の CSP、URI、CLI 呼び出し）
npm run test:integration   # VS Code を落として拡張機能ホストで動かす（画面が無い環境では xvfb-run -a を前に付ける）
npm run package            # review-desk.vsix を作る
```

統合テストは `test/fixtures` の JSON を出す偽の `orca` と偽の `gh` を使い、本物の Orca にも GitHub にも触らない。

構成:

- `src/model.ts` — `orca` の JSON をリポジトリと worktree にパースする（`vscode` に依存しない）
- `src/pr.ts` — `gh` に、ユーザーの開いている PR と各 worktree の GitHub のリポジトリを聞く（`vscode` に依存しない）
- `src/list.ts` — worktree と PR を結んで一覧にする（`vscode` に依存しない）
- `src/rows.ts` — サイドバーに出す平らな行の組み立て（`vscode` に依存しない）
- `src/store.ts` — `orca` を読み直し、変わったときだけ知らせる（`vscode` に依存しない）
- `src/savedlist.ts` — 最後まで読めた一覧をファイルに残す（`vscode` に依存しない）
- `src/html.ts` — Webview の HTML（CSP と nonce）
- `src/uri.ts` — 開くフォルダの URI の組み立て（`vscode` に依存しない）
- `src/orca.ts` — `orca` コマンドの実行
- `src/wrapper.ts` — pstack のラッパーの worktree の一覧（`vscode` に依存しない）
- `src/collapsed.ts` — 閉じたリポジトリの記憶（`vscode` に依存しない）
- `src/globalrecords.ts` — 閉じたリポジトリを `globalState` に項目ごとに保存し、VS Code があとから古い値に戻しても失わない（`vscode` に依存しない）
- `src/view.ts` — WebviewViewProvider
- `src/webview/main.ts` — Webview の中で行を描き、マウス・キーボードを扱う（`media/sidebar.css` と合わせて dist に入る）
- `src/search/diff.ts` — `git diff -U0` と追跡外のファイルから、変わった行を読む（`vscode` に依存しない）
- `src/search/search.ts` — 変わった行の検索（`vscode` に依存しない）
- `src/search/controller.ts` — Search in Changes の検索語と結果、差分の取り直しでのやり直し、エディターで開く
- `src/extension.ts` — 起動、定期更新、コマンド

Webview は CSP で `default-src 'none'`、スクリプトは nonce 付きの `dist/webview.js` だけ、スタイルとフォントは拡張機能の中のもの（同梱した `@vscode/codicons`）だけを読む。外部の CDN は使わない。
