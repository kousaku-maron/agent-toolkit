---
name: capture
description: 画面の操作を動画に撮り、オーナーの OK をもらってから PR に付ける。オーナーが /capture と打ったときだけ使う。
argument-hint: "[見せたい所や PR 番号]"
disable-model-invocation: true
---

# capture

オーナーの要望: $ARGUMENTS

以下の `<skill>` は、この SKILL.md があるフォルダ（`${CLAUDE_SKILL_DIR}`）のこと。

**OK なしに動画を PR へ載せない。** OK は、その動画を見せた後にオーナーが返したものだけを数える。撮り直したら、もう一度見せて OK をもらう。

## 1. どこで撮るかを決める

- 対象のリポジトリの中にいるなら、2 へ進む。
- リポジトリの外（Bot のホームなど）にいるなら、自分では撮らず、最後の「worker に渡す」に従う。対象の PR かリポジトリが会話から決まらなければ、オーナーに聞く。

## 2. PR の変更を読む

- `gh pr view` と `gh pr diff` を読む。PR がまだなければ、base ブランチとの差分を読む。
- バグ修正なら、修正前と修正後の左右比較を撮る。新しい画面や操作なら、操作の動画を1本撮る。画面が変わらない PR なら、撮らずにそう伝える。
- オーナーの要望に見せたい所があれば、そこを中心にする。長さは 30 秒までを目安にする。

## 3. アプリを起動する

- 作業を始めたフォルダの `.agents/capture.md` を読み、起動、ログイン、テスト用データはそれに従う。
- なければ、README などから調べて撮り、終わったら `<skill>/app-template.md` の形で `.agents/capture.md` の案を見せる。チームのリポジトリに勝手にコミットしない。
- 本番の環境、実在の人の情報、鍵が映る画面は撮らない。
- 左右比較の修正前は、base との分岐点（`git merge-base`）を一時的な worktree に出して動かす。サーバーは1つずつ起動する。

## 4. 撮る

作業フォルダは `mktemp -d /var/tmp/capture.XXXXXX` で、リポジトリの外に作る。台本 `scenario.mjs` もそこに書く。書き方は `<skill>/example/demo.mjs`（操作）と `<skill>/example/compare.mjs`（比較）にならう。

| 使えるもの | すること |
|---|---|
| `say(文)` | 字幕を変える。ここが場面の区切りになる |
| `zoom(要素, 倍率)`、`zoomOut()` | なめらかに寄る、戻る。倍率は省くと 2。大きい要素は、収まる倍率に下がる |
| `frame(要素)`、`frame(null)` | 赤枠を付ける、外す |
| `click(要素)`、`type(要素, 文)`、`hover(要素)` | カーソルを動かして操作する。赤い丸は `click` だけに出る |
| `wait(ミリ秒)` | 待つ |
| `page`、`side` | Playwright の page と、`before` か `after` |

台本には、ほかに次を書ける。

- `viewport`: 画面の大きさ。省くと 1280×720。スマートフォンの幅などは、`setViewportSize` でなくここに書く。
- `open`: 録画の前に動く。ログインと、画面を開く所を書く。

ページが移る操作の前には `zoomOut()` で戻す。別サイトの iframe の中を見せるときは、先に `<iframe>` そのものへスクロールする。期待した結果になったかは、`run` の中で確かめ、違えば例外を投げる。

```bash
# 操作の動画
node <skill>/scripts/shoot.mjs scenario.mjs take --url <URL>
node <skill>/scripts/render.mjs demo take

# 左右比較
node <skill>/scripts/shoot.mjs scenario.mjs before --url <修正前の URL> --side before
node <skill>/scripts/shoot.mjs scenario.mjs after --url <修正後の URL> --side after
node <skill>/scripts/render.mjs compare before after
```

Playwright やブラウザがなければ、エラーに出るコマンドで入れる。入る先はリポジトリの外。エラーで止まったら台本を直す。動画だけを都合よく直さない。

映らないものがある。`window.confirm` などブラウザの確認画面、`<select>` を開いた一覧、別タブは映らない。見せたい所がこれなら、映らないことを伝える。

## 5. 自分で確かめる

`render.mjs` が出した「動画の中の時刻」から、拡大（0.8 秒後）、赤枠、クリックの時刻を選ぶ。その時刻のコマを画像にして、目で見る。

- 見せたい所が切れていない。赤枠が正しい要素に付いている。
- 字幕と、画面で起きたことが合っている。
- 個人情報や鍵が映っていない。

動画のコマを画像にするには、`node <skill>/scripts/still.mjs <動画> <秒> <出力.png>` を使う。

## 6. オーナーに見せて、OK を待つ

- 自分で起動したサーバーと、一時的な worktree を片付ける。
- チャットで動画を見せる。動画を出せないチャットなら、絶対パスを書く。
- 映っているもの、長さ、容量、`render.mjs` が出した sha256、付ける先の PR を添える。
- worker なら、同じ内容を「worker に渡す」の形で渡し元に聞く。
- 返事が来るまで、ここで止まる。直しを頼まれたら 3 に戻る。

## 7. PR に付ける

PR がまだなければ、自分で作らず、どの PR に付けるかをオーナーに聞く。

1. `sha256sum`（macOS は `shasum -a 256`）の値が、OK をもらった動画と同じことを確かめる。
2. `gh --version` が 2.99.0 以上であることを確かめる。古ければ付けずに、更新が要ると伝える。
3. 動画のあるフォルダで、今の本文を取り出す。

   ```bash
   gh pr view <番号> --repo <owner>/<repo> --json body --jq .body > body.md
   ```

4. `body.md` の確認の節（`## Verification` など）に、`![](./demo.mp4)` だけの段落を足す。前後に空行を置く。文の途中に書くと、プレーヤーにならない。
5. 付ける。

   ```bash
   gh pr edit <番号> --repo <owner>/<repo> --body-file body.md --attach ./demo.mp4
   ```

6. 本文を読み直し、`./demo.mp4` が GitHub の URL に変わり、ほかの文が残っていることを確かめる。
7. PR のリンクを伝え、作業フォルダを消してよいか聞く。

## worker に渡す

リポジトリの外で打たれたときは、対象のリポジトリで動く worker に渡す。Orca では **orchestration** スキルの手順で worker を1つ起動する。このスキルは自動で読み込まれないので、`SKILL.md` の絶対パスを渡す。依頼には次を書く。

```text
まず <skill>/SKILL.md を Read で全部読み、それに従う。Skill ツールでは呼べない。
あなたは渡された worker で、今いるリポジトリが対象。手順 2 から始める。
オーナーの要望: <打たれた文をそのまま>
対象: <PR の URL かブランチ>
手順 6 では、動画の絶対パス、sha256、映っているもの、付ける先の PR を
orca orchestration ask で私に聞き、返事が来るまで PR に触らない。
```

渡した側がすること:

1. worker の質問が来たら、動画をこのチャットでオーナーに見せる。自分で OK を出さない。
2. オーナーの返事を、言葉を変えずに sha256 を添えて `orca orchestration reply` で返す。
3. worker の報告を読み、PR のリンクをオーナーに伝える。
