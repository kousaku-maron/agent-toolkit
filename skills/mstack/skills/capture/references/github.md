# GitHub の PR に付ける

1. 付ける先を確かめる。`gh pr view <番号> --repo <owner>/<repo> --json url,title,headRefName,headRefOid` の PR が、撮ったブランチのものであること。リポジトリが公開なら、付けたものは誰でも見られる。
2. `gh pr edit --help` に `--attach` があることを確かめる。ないときは、下の「`--attach` が使えないとき」に進む。
3. ファイルのあるフォルダで、今の本文を取り出す。

   ```bash
   gh pr view <番号> --repo <owner>/<repo> --json body --jq .body > body.md
   ```

4. `body.md` の確認の節（`## Verification` など）に足す。ほかの文は変えない。
   - 操作と結果を1文で書き、見てほしい所を書く。
   - 撮ったコミットを書く。比較なら前後の両方を書く。
   - 前に `/capture` で付けた同じ内容のものがあれば、足さずに差し替える。
   - その下に、ファイルだけの段落を足す。動画は `![](./demo.mp4)`、画像は `![画面の説明](./result.png)`。文の途中に置いた動画は、プレーヤーにならない。
5. 付ける。

   ```bash
   gh pr edit <番号> --repo <owner>/<repo> --body-file body.md --attach ./demo.mp4
   ```

6. 公開された形を確かめる。動画なら `<video`、画像なら `<img` が出る。手元のパスが残っていないことと、ほかの文が残っていることも見る。

   ```bash
   gh api repos/<owner>/<repo>/pulls/<番号> -H "Accept: application/vnd.github.html+json" --jq .body_html
   ```

7. PR のリンクを伝え、作業フォルダを消してよいかを聞く。ブラウザで再生していなければ、そう伝える。

## `--attach` が使えないとき

`gh` が 2.99.0 より古い、書き込む権限がない、GitHub 以外に載せる、のどれか。`gh` を勝手に更新しない。別の置き場所に上げたり、動画をコミットしたりしない。

ファイルの絶対パスと、本文に貼る文を渡す。PR の編集画面にファイルを落とせば付くことを伝える。
