<!-- 対象のリポジトリの .agents/capture.md に写して使う。wrapper があるなら wrapper 側に置く。鍵やパスワードは書かない。 -->
# 動画の撮り方（このアプリ）

## 起動

- 修正後: `npm ci && npm run build && PORT=3000 npm start`。`http://127.0.0.1:3000/healthz` が 200 を返すまで待つ。
- 修正前: 分岐点の worktree で、同じコマンドを使う。
- 止め方: 起動したプロセスを止める。

## ログイン

本物の認証は使わない。台本の `open` で、テスト用の Cookie を入れる。

```js
await page.context().addCookies([{ name: "session", value: "test-user", url }])
```

## テスト用データ

`npm run seed:demo` で架空のデータを入れる。メールアドレスは `@example.com` だけを使う。

## 撮れない画面

外部の決済画面は、代役がないので撮らない。
