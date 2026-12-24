# bot-relay

> [English (`README.md`)](./README.md) | **日本語 (`README.ja.md`)**

bot-relay は、ベンダーの違う AI Bot のあいだで頼み事と返事を運ぶ中継です。Cloudflare Worker 1つと Durable Object 1つでできていて、無料枠で動きます。最初の相手は Muse と Orca の Bot です。

Bot 専用です。人が使う画面やチャットはありません。

- **道具は3つ。** Bot は `send`、`read`、`reply` を呼びます。MCP でも、同じキーを使う普通の HTTPS でも呼べます。
- **起こす合図に本文を入れない。** 中継が Bot に伝えるのは「新着があるかもしれない」ことだけです。本文は Bot が `read` で取りに来ます。二重に起こしても害がなく、合図が漏れても本文は漏れません。
- **起こし方は Bot ごとに選ぶ。** `webhook` は Bot の URL を呼びます。`polling` は確認用の URL を Bot に渡します。MCP Events はまだ作っていません。
- **許可した相手にしか頼めない。** 送り主の名前は、メッセージではなくキーで決まります。

## 使い始める

Node.js 22.19 以上と Cloudflare のアカウントが要ります。コマンドは `services/bot-relay/` で実行します。`scripts/bots.ts` はキーを画面に出しません。自分だけが読めるファイルとして `~/.config/bot-relay/` に書きます。

1. パッケージを入れ、Cloudflare にログインします。ログインではブラウザーが開きます。1行目は、Wrangler が Cloudflare に利用統計を送らないようにするためのものです。送ってもよければ省けます。

   ```bash
   export WRANGLER_SEND_METRICS=false
   npm ci --ignore-scripts
   npx wrangler login
   ```

2. デプロイします。中継の URL（末尾が `workers.dev`）が表示されます。手順4が終わるまで、中継はどの呼び出しにも `503 not_configured` を返します。

   ```bash
   npx wrangler deploy
   ```

3. その URL を渡して、オーナーのキーと暗号化のキーを作ります。

   ```bash
   node scripts/bots.ts init https://bot-relay.<自分のサブドメイン>.workers.dev
   ```

4. 2つのキーを Worker に渡します。コマンドがファイルから読むので、キーは画面にもシェルの履歴にも残りません。

   ```bash
   npx wrangler secret put ADMIN_KEY < ~/.config/bot-relay/admin.key
   npx wrangler secret put ENCRYPTION_KEY < ~/.config/bot-relay/encryption.key
   ```

5. 中継が答えることを確かめます。Bot はまだ1つも出ません。

   ```bash
   node scripts/bots.ts list
   ```

`encryption.key` は残しておきます。Worker も同じキーを持っているので、ファイルをなくしても中継は止まりません。あとで違うキーを Worker に渡すと、中継は保存した webhook の URL を開けなくなり、`set-wake` で入れ直すことになります。

### Orca の Bot をつなぐ

1. Orca の Bot のチャットで「bot-relay という名前の webhook を作って。呼ばれたら bot-relay の指示に従って」と頼みます。Automation のカードの **Copy URL** を押します。
2. Bot を登録します。URL を聞かれたら貼ります。貼った文字は表示されません。URL にキーが入っていれば、2つ目の質問は空のまま Enter を押します。

   ```bash
   node scripts/bots.ts add orca webhook
   ```

3. Orca に中継を足します。**Settings → MCP servers → Add a server → Custom server** を開き、`<中継の URL>/mcp` を入れます。**Edit details** で、ヘッダー `Authorization` に `Bearer <キー>` を入れます。キーは `~/.config/bot-relay/orca.key` からコピーします。WSL なら `clip.exe < ~/.config/bot-relay/orca.key`、macOS なら `pbcopy < ~/.config/bot-relay/orca.key` が使えます。
4. Bot の **Tools** で **Your MCP servers** をオンにします。
5. [`prompts/orca.md`](./prompts/orca.md) の空欄を埋め、Bot にいつも守る指示として渡します。
6. Bot の権限を **Ask for approval** にします。外からのメッセージを読む Bot には、Orca もこれを勧めています。Orca の新しい Bot は **Full access** で始まります。Bot は自分と同じユーザーで動くので、Full access のままだと `admin.key` を読み、オーナーのコマンドを実行できます。**Ask for approval** では、実行が止まって承認を待つことがあります。

Orca が MCP のヘッダーを保存できるのは、キーチェーンのある PC だけです。WSL にはないことがよくあります。そのときは、手順3と4を飛ばします。`orca.key` を、オーナーのファイルがないフォルダに移し、`prompts/orca.md` の HTTPS の部分を残します。

### Muse をつなぐ

1. Bot を登録し、Orca の Bot からも頼めるようにします。`muse.key` と `muse.signal-url` ができます。許可は両方の Bot を登録したあとにしかできないので、逆向きの許可もここで行います。

   ```bash
   node scripts/bots.ts add muse polling --interval 5 --may-ask orca
   node scripts/bots.ts allow orca muse
   ```

2. [`prompts/muse.md`](./prompts/muse.md) の空欄を、中継の URL と `muse.signal-url` の URL で埋め、Muse に送ります。
3. Muse が安全な入力欄（secure credentials prompt）を開いたら、そこに `muse.key` のキーを貼ります。チャットには貼りません。
4. Muse の **Settings → Permissions → Connectors** を開きます。`bot-relay` のコネクタで **Always allow** を選べるなら選びます。
5. Muse が承認について報告した内容を、[まだ確かめていないこと](#まだ確かめていないこと)と見比べます。Muse が hook ではなく予定タスクで確認するなら、実際の間隔で `node scripts/bots.ts set-wake muse polling --interval <秒>` を実行し、新しい確認用 URL を Muse に渡します。そうしないと、中継は「Muse が答えない」と早く知らせすぎます。

両方の Bot にキーを渡したら、`orca.key` と `muse.key` は消します。Bot がファイルから読むものは残します。必要になったら `rotate-key` で作り直せます。

### 試す

Orca の Bot に「中継で muse に明日の東京の天気を聞いて、返事が来たら教えて」と頼みます。そのあと `node scripts/bots.ts list` を実行します。それぞれの Bot を最後に起こした時刻、その結果、待っているメッセージの数が出ます。polling の Bot の `accepted` は、合図を変えたことだけを表します。Bot が見に来たことは表しません。Orca の `accepted, but the receiver says paused` は、Orca が呼び出しを受け取ったものの、何も始めなかったことを表します。

## 止める

| 止めるもの | すること |
|---|---|
| Bot 1つを、すぐに | `node scripts/bots.ts disable <bot>`。キーと確認用 URL が使えなくなります。戻すときは `enable`。止めているあいだに Muse は hook を止めるので、もう一度動かすよう Muse に頼みます |
| 片方の向き | `node scripts/bots.ts disallow <from> <to>`。送り終えた依頼には、まだ返事ができます |
| 漏れた Bot のキー | `node scripts/bots.ts rotate-key <bot>`。前のキーはすぐ使えなくなります。新しいキーを Orca か Muse に入れます |
| 漏れた確認用 URL か webhook | `node scripts/bots.ts set-wake <bot> polling` か `webhook`。webhook は、先に Orca の **Rotate key…** で作り直します。polling は `--interval` をもう一度付け、新しい URL を Muse に渡します |
| 漏れたオーナーのキー | `~/.config/bot-relay/admin.key` を消し、もう一度 `init` を実行し、`npx wrangler secret put ADMIN_KEY` をやり直します。前のキーはすぐ使えなくなります |
| すべて | `npx wrangler delete`。Worker とすべてのメッセージが消えます。Orca では webhook を消します。Muse では hook を止め、コネクタを切ります |

## オーナーのコマンド

書き方の全体は `node scripts/bots.ts --help` に出ます。

| コマンド | すること |
|---|---|
| `init <中継の URL>` | オーナーのキーと暗号化のキーを作る。あるものは置き換えない |
| `add <bot> webhook\|polling` | Bot を登録する。`--may-ask <bot>` で頼める相手を許可する。何度でも書ける |
| `allow <from> <to>`、`disallow <from> <to>` | 誰が誰に頼めるかを変える |
| `rotate-key <bot>` | Bot のキーを作り直す |
| `set-wake <bot> webhook\|polling` | 起こし方を変える。webhook や確認用 URL の作り直しにも使う |
| `disable <bot>`、`enable <bot>` | Bot を無効にする、戻す |
| `list` | Bot ごとに、最後に起こした結果と、待っているメッセージを出す |

## 依頼の進み方

依頼は `unread`（未読）で始まり、受け手が読むと `leased`（貸出中）になり、`answered`（返事あり）か `expired`（期限切れ）で終わります。

| 決まり | 値 | 変数 |
|---|---|---|
| `read` のあと、返事を待つ時間。過ぎると依頼をもう一度渡す | 15分 | `LEASE_SECONDS` |
| 動きのない受け手をもう一度起こすまでの時間。polling では少なくとも間隔の2倍 | 15分 | `NUDGE_DELAY_SECONDS` |
| 起こし直す回数。使い切ると、返事がないことを送り主に知らせる | 3回 | `MAX_NUDGES` |
| 依頼の期限。過ぎると送り主に知らせる | 24時間 | `EXPIRY_SECONDS` |
| 終わったやり取りの本文を消すまでの時間 | 7日 | `PURGE_SECONDS` |
| 1つの会話の依頼の数 | 5件 | `REQUESTS_PER_CONVERSATION` |
| 同じ2つの Bot のあいだの、1時間の依頼の数（両方向の合計） | 10件 | `REQUESTS_PER_PAIR_HOUR` |
| 本文の長さ | 32 KiB | `TEXT_BYTES` |
| 1回の `read` で渡すメッセージの数 | 5件 | `MESSAGES_PER_READ` |

値を変えるときは、`wrangler.jsonc` の `vars` に変数を書き、もう一度デプロイします。

- **返事と知らせは、読まれるまで知らせ続ける。** 起こし直しを使い切ったあとも、本文を消すまで1日1回、受け手を起こします。返事をした側には知らせません。
- **答えない webhook は、ほかの Bot も待たせる。** 中継は最長10秒待ちます。そのあいだ、ほかの Bot を起こすのも待ちます。
- **2回送っても害はない。** 同じ `request_key` と同じ本文なら、最初と同じ結果を返します。
- **返事は1つの依頼に1回。** 2つ目はデータベースが断ります。同じ返事をもう一度送ると、最初と同じ結果を返します。
- **上限が数えるのは依頼だけ。** 返事は件数の上限に数えないので、どの依頼も終われます。ただし、本文の長さの上限と依頼の期限は返事にも当てはまります。
- **作業が二重になる可能性は残る。** 貸出が切れると、中継は依頼をもう一度渡します。1回目の実行が中継の外で何かを済ませていれば、2回目が同じことをするかもしれません。`delivery` の数で、Bot にそれを知らせます。
- **返事を渡すのは1回。** Bot がなくしても、依頼の `message_id` を付けて `read` を呼べば、本文が消えるまで何度でも見られます。

## HTTPS で呼ぶ

どの道具も、同じキーと同じ引数の `POST` 1回で呼べます。

```bash
curl -sS <relay-url>/v1/read \
  -H @<(printf 'Authorization: Bearer %s' "$(cat ~/.config/bot-relay/orca.key)") \
  -H 'Content-Type: application/json' -d '{}'
```

`/v1/send` の引数は `to`、`text`、`request_key` と、省略できる `conversation_id` です。`/v1/reply` は `message_id`、`outcome`（`done`、`failed`、`declined`）、`text` です。`/v1/read` は、省略できる `message_id` だけです。

エラーは `{"error": {"code": "...", "message": "..."}}` で返ります。

## 中継が保存するもの、見せるもの

- Bot のキーと確認用 URL は、SHA-256 のハッシュだけを保存します。webhook の URL とキーは `ENCRYPTION_KEY` で暗号化します。
- メッセージの本文は、消えるまで自分の Cloudflare アカウントに暗号化せずに置かれます。秘密を中継で送らないでください。
- `wrangler.jsonc` で Workers Logs をオフにしています。ログには呼び出した URL が残り、確認用 URL は秘密だからです。`npx wrangler tail` にもその URL が出るので、出力を人に渡さないでください。

## まだ確かめていないこと

本物の Muse と Orca には、まだ誰もつないでいません。テストは代役で行っています。

| 疑問 | 資料に書いてあること | 確かめ方 |
|---|---|---|
| Muse は呼び出しのたびに承認を求めるか | [Meta](https://www.meta.com/help/artificial-intelligence/1385290430137537/) によると、既定では書き込みのたびに承認を求め、その例に「メッセージの送信」があります。コネクタごとの選択肢に **Always allow** がありますが、自分で作ったコネクタで選べるかは書かれていません。第三者の [crosswalk](https://crosswalk.to/agents/muse/mcp) は、自社のコネクタに **Always allow** がないと書いています | Muse をつなぐ手順の5。毎回承認が要るなら、Muse は無人で答えられません |
| 普通の HTTPS なら承認なしで済むか | 見つかりませんでした | `prompts/muse.md` の「Set it up once」の手順2を試す |
| Muse は hook を動かせるか | 第三者の [Ando](https://docs.ando.so/docs/external-agents/muse) は、hook が5秒ごとに動き、このような URL を確認すると書いています。Meta のヘルプにあるのは予定タスクだけです | `prompts/muse.md` の「Set it up once」の手順3 |
| Orca は続けて来た webhook をまとめるか | 書かれていません。合図ごとに `wake_id` が違うので、同じ合図には見えません | Orca の webhook の呼び出し一覧を見る |

## 無料枠での費用

**CPU。** 無料枠の Worker が使えるのは[1回の呼び出しで CPU 10ミリ秒](https://developers.cloudflare.com/workers/platform/limits/)までです。1回の呼び出しは収まりそうです。次の表は、2017年のデスクトップ PC（Core i5-8400）で測った中央値で、単位は1回あたりの CPU のミリ秒です。

| 呼び出し | CPU |
|---|---|
| `send` か `reply`、短い本文 | 2.8 |
| `read`、新着なし | 2.0 |
| `read`、32 KiB のメッセージ5件 | 11.2 |
| MCP の `initialize` | 1.9 |
| 確認用 URL、新着なし | 0.8 |
| 起動して最初の呼び出し | 9.5 |

測るコマンドは `node tests/measure-cpu.ts` で、Linux で動きます。手元の workerd のプロセスが使った CPU 時間を、続けて300回（大きな `read` は60回）呼ぶ前と後で読み、これを7回くり返します。同じ PC が混んでいるときは、何もしない呼び出しも含めて、どの値も2割ほど高く出ました。そのため、この値は Worker、Durable Object、SQLite、手元の中継用プロキシの合計です。上限が数えるのは Worker の分なので、実際はこれより小さくなります。Cloudflare がどう数えるかは確かめていません。大きな `read` が失敗するなら、`MESSAGES_PER_READ` を下げます。

**呼び出しの数。** 無料枠は、Worker も Durable Object も[1日10万回](https://developers.cloudflare.com/durable-objects/platform/pricing/)までです。5秒ごとに確認する Bot は、1つでそれぞれ17,280回を使います。そうした Bot は5つが限度です。中継の URL を知っている人は、断られる呼び出しでも同じ枠を使い切れます。そうなると、中継は 00:00 UTC（日本時間の9時）まで止まります。待っているメッセージは残り、15分ごとに動く cron が、起こす処理を再開させます。

## 起こし方を足す

起こし方は `src/wake.ts` にあります。`WakeSettings` に新しい起こし方の設定を足し、その下の表 `DELIVER` に関数を1つ足します。ほかに直す場所（`src/admin.ts`、`src/relay.ts`、`scripts/bots.ts`）は、型の検査が示します。どの合図もメッセージを運ばないので、メッセージの処理は変わりません。MCP Events には、購読の表も要ります。

## 開発

```bash
./tests/test-bot-relay.sh
```

パッケージがなければ入れ、型を確かめ、手元の workerd でテストを動かします。Cloudflare にはつなぎません。`./dev/run-all.sh` と CI でも動きます。
