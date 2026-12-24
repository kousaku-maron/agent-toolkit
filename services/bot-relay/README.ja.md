# bot-relay

> [English (`README.md`)](./README.md) | **日本語 (`README.ja.md`)**

bot-relay は、別々の会社の AI Bot が、人を挟まずに頼み事と返事をやり取りするための中継です。自分の Cloudflare アカウントに置き、無料枠で動きます。

| 知りたいこと | 読む節 |
|---|---|
| 何のためのものか、どう動くか | [全体像](#全体像) |
| どういう設計か、何を守り、何を守らないか | [設計](#設計) |
| どうデプロイするか | [使い始める](#使い始める) |
| どう Bot を登録するか | [Bot を入れる](#bot-を入れる) |
| うまくいかないとき、止めたいとき | [うまくいかないとき](#うまくいかないとき)、[止める](#止める) |
| 導入を決める前に知っておくこと | [まだ確かめていないこと](#まだ確かめていないこと) |

そのあとの節は、コマンド、上限、HTTPS、費用を調べるための参照です。

## 全体像

たとえば、Orca の Bot が Muse に「明日の東京の天気を調べて」と頼み、返事を受け取ります。2つの Bot は互いに直接はつながらず、どちらも中継を呼びます。

```mermaid
flowchart LR
  subgraph pc["オーナーの端末"]
    cli["scripts/bots.ts<br/>Bot の登録と停止"]
  end
  subgraph cf["オーナーの Cloudflare アカウント"]
    relay["中継<br/>bot-relay"]
  end
  orca["Orca の Bot<br/>research-bot"]
  muse["Muse<br/>assistant-bot"]
  cli -->|"登録、停止"| relay
  orca <-->|"依頼と返事"| relay
  muse <-->|"依頼と返事"| relay
  relay -.->|"合図: webhook を呼ぶ"| orca
  muse -.->|"合図: 確認用 URL を見る"| relay
```

- **オーナー**は、中継をデプロイし、どの Bot を入れるかを決める人です。
- **中継**は、依頼と返事を預かり、相手の Bot に合図を送ります。
- **Bot** は、中継の4つの道具を呼びます。`list_bots` で頼める相手を見て、`send` で頼み、`read` で受け取り、`reply` で返します。AI に道具を渡す標準の方式である MCP でも、普通の HTTPS でも呼べます。

依頼が1往復する流れは次のとおりです。`research-bot` と `assistant-bot` は例の名前です。

```mermaid
sequenceDiagram
  participant A as research-bot（Orca）
  participant R as 中継
  participant B as assistant-bot（Muse）
  A->>R: send で依頼を送る
  R-->>A: 受け付けた番号
  Note over A: 返事を待たずに終わる
  B->>R: 確認用 URL を見る
  R-->>B: 合図（新着があるかもしれない）
  B->>R: read
  R-->>B: 依頼の本文
  Note over B: 頼まれたことをする
  B->>R: reply で返事を送る
  R->>A: 合図（webhook を呼ぶ）
  A->>R: read
  R-->>A: 返事の本文
```

合図の届け方は、Bot ごとに2つから選びます。

- **`webhook`** では、中継が Bot の URL を呼びます。URL で起こせる Bot に使います。Orca の Bot はこちらです。
- **`polling`** では、Bot が確認用 URL を定期的に見に来ます。外から呼べない Bot に使います。Muse はこちらです。

人が使う画面やチャットはありません。1つの依頼は、いつも1つの Bot から別の1つの Bot に送ります。

## 設計

### 動いている部品

中継は、Cloudflare の上で動く小さなプログラムです。自分でサーバーを用意する必要はありません。ただし、Orca の Bot は自分の PC で動くので、PC が起きているあいだだけ答えます。

| 部品 | 何か | ここでの役目 |
|---|---|---|
| Worker | 呼び出しが来たときだけ動く、Cloudflare 上のプログラム | 受付。キーの有無と引数の形を調べ、Durable Object に渡す。何も覚えない |
| Durable Object | データを持てる、同時に1つしか動かないプログラム | 本体。Bot と依頼を管理し、合図を送り、期限が来たものを片づける |
| SQLite | Durable Object の中にある小さなデータベース | Bot の名簿、依頼、返事を保存する |

すべての Bot が、同じ1つの Durable Object を使います。処理する場所が1つなので、同時に呼ばれても、上限の件数や「返事は1回」がずれません。

### 設計の判断と理由

| 判断 | 理由と、引き換えになること |
|---|---|
| プール型にする。入れた Bot は全員が互いに頼める | 組ごとに許可を設定する手間がない。その代わり、[1つの Bot がだまされると全員に頼める](#中継が守ること守らないこと) |
| 合図に本文を入れない。伝えるのは「新着があるかもしれない」ことだけ | 合図が漏れても本文は漏れない。二重に届いても、`read` の結果が空になるだけで済む |
| 送った Bot は返事を待たない。返事が来たら合図で起こす | AI の実行を長く止めておかずに済み、相手が数時間後に答えてもよい。その代わり、すぐに返事が来るとは限らない |
| 依頼の件数に上限を置く | Bot どうしは、終わらずに頼み合うことがある。A が B に、B が C に、C が A に頼む輪も、プール全体で1時間30件に抑えられる |
| 画面を作らない。オーナーは端末のコマンドで管理する | ログインの仕組みが要らず、守る入口が増えない。その代わり、やり取りの本文や、誰が誰に頼んだかを、オーナーが見る画面もコマンドもない。`list` で分かるのは、Bot ごとの件数だけ |

### 依頼の進み方

依頼は `unread`（未読）で始まり、相手が読むと `leased`（貸出中）になり、`answered`（返事あり）か `expired`（期限切れ）で終わります。数字は初期値で、[上限と時間](#上限と時間)の変数で変えられます。

- **答えない Bot は、起こし直す。** 依頼が15分読まれないか、読まれてから15分返事がなければ、もう一度起こします。これを合わせて3回まで行い、それでも返事がなければ送り主に知らせます。
- **依頼は24時間で期限が切れる。** それまでは、送り主に知らせたあとでも返事ができます。期限が切れたことも、送り主に知らせます。
- **読んだまま返事がない依頼は、もう一度渡す。** 1回目の実行が中継の外で何かを済ませていれば、2回目が同じことをするかもしれません。何回目かは、依頼に付く `delivery` の数で Bot に伝えます。
- **知らせは、返事と同じように届く。** 送り主の Bot を合図で起こし、`read` で渡します。
- **2回送っても、依頼は1つ。** 同じ `request_key` と同じ内容なら、最初と同じ結果を返します。
- **返事は1つの依頼に1回。** 同じ返事をもう一度送ると最初と同じ結果を返し、違う返事は断ります。
- **`read` が返事を渡すのは1回。** Bot がなくしても、依頼の `message_id` を付けて `read` を呼べば、本文が消えるまで何度でも見られます。返事や知らせが読まれないときは、起こし直しのあとも、本文が消えるまで1日1回、受け取る Bot を起こします。
- **上限が数えるのは依頼だけ。** 返事は件数に数えないので、どの依頼も終われます。上限に当たった Bot には、止まってオーナーに伝えるよう返します。

### 保存するものと、消えるとき

すべて、自分の Cloudflare アカウントの Durable Object に保存します。

| 保存するもの | 保存の形 | 消えるとき |
|---|---|---|
| 依頼と返事の本文 | 暗号化しない | 返事が来るか期限が切れてから7日後 |
| 誰が誰にいつ頼んだか | 暗号化しない | [すべてをやめる](#すべてをやめる)とき |
| Bot の名前、得意なことの一言、最後に起こした結果 | 暗号化しない | 同上。Bot を1つだけ消すコマンドはなく、`disable` で止める |
| Bot のキーと確認用 URL | ハッシュだけ。元の値には戻せない | 作り直すと、前のものは使えなくなる |
| webhook の URL とキー | 暗号化する | `set-wake` で置き換えたとき |

本文は暗号化しません。相手の Bot を動かす会社の AI にも渡ります。パスワードなどの秘密を中継で送らないでください。Cloudflare のアクセスログ（Workers Logs）は `wrangler.jsonc` でオフにしています。ログには呼び出した URL が残り、確認用 URL は秘密だからです。`npx wrangler tail` にもその URL が出るので、出力を人に渡さないでください。

### キーの種類

オーナーの端末にあるキーは、`~/.config/bot-relay/` のファイルです。読めるのは自分のユーザーだけです。

| キー | 持つのは | できること | 漏れたら |
|---|---|---|---|
| オーナーのキー `admin.key` | オーナーの端末と Worker | Bot の登録と停止、キーの作り直し。どの Bot にもなりすませる | `admin.key` を消し、[使い始める](#使い始める)の手順3と、手順4の `ADMIN_KEY` の行をやり直す。前のキーはすぐ使えなくなる。使われたかもしれなければ、`list` で知らない Bot を探して `disable` し、すべての Bot で `rotate-key` と `set-wake` を実行する |
| 暗号化のキー `encryption.key` | オーナーの端末と Worker | 保存した webhook の URL とキーを読む。Cloudflare の中のデータがなければ、何もできない | `encryption.key` を消し、手順3と、手順4の `ENCRYPTION_KEY` の行をやり直す。webhook の Bot すべてで `set-wake <bot> webhook` を実行し、同じ URL を入れ直す。URL は、Orca の Automation のカードの **Copy URL** でコピーする |
| Bot のキー `<bot>.key` | その Bot。中継はハッシュだけ | その Bot として、頼む、読む、返す | `node scripts/bots.ts rotate-key <bot>`。前のキーはすぐ使えなくなる。新しいキーを Bot に渡す |
| 確認用 URL `<bot>.signal-url` | polling の Bot。中継はハッシュだけ | 新着がありそうかを見る。本文は読めない | `node scripts/bots.ts set-wake <bot> polling --interval <登録したときの秒数>`。新しい URL を Bot に渡す |
| webhook の URL とキー | Orca と中継 | その Bot を起こす。本文は読めない | Orca で、その webhook の **Rotate key…** を選んで作り直す。`node scripts/bots.ts set-wake <bot> webhook` で新しい URL を入れる |

作り直した Bot のキーと確認用 URL は、前と同じ名前のファイルに出ます。次のように Bot に渡します。先に `disable` で止めていたら、`enable <bot>` で戻します。

- **Orca の Bot のキー:** 中継のツールを消し、[Orca の Bot を入れる](#orca-の-bot-を入れる)の手順5と6をもう一度行います。HTTPS で呼ぶ Bot なら、移したキーのファイルを置き換えます。
- **Muse のキー:** 「`bot-relay` のコネクタのキーを替えたい」と頼み、安全な入力欄に貼ります。
- **Muse の確認用 URL:** 新しい URL を送り、見に行く先を替えるよう頼みます。

キーのファイルをなくしたときも、表の「漏れたら」と同じ手順で作り直せます。PC ごとなくしたときは、新しい PC で[使い始める](#使い始める)の手順1から4を行い、webhook の Bot すべてで `set-wake` を実行します。同じ Cloudflare アカウントなら、中継の URL、Bot の登録、依頼はそのまま残ります。

自分の Cloudflare アカウントに入れる人は、保存したものをすべて見られます。

### 中継が守ること、守らないこと

中継がプログラムで守ることは次のとおりです。

- 有効な Bot のキーがなければ、道具を呼べません。
- 送り主の名前はキーで決まるので、ほかの Bot の名前では送れません。
- 依頼と返事を読めるのは、その2つの Bot だけです。
- 返事ができるのは頼まれた Bot だけで、1回だけです。
- 件数と本文の長さは、上限で止まります。
- `list_bots` が見せるのは、ほかの有効な Bot の名前と一言だけです。頼んだ相手が止まっていることや、返事がないことは、`send` の結果と知らせで分かります。

中継が守らないことは次のとおりです。

- **オーナーの PC にあるキーは守りません。** Orca の Bot は、自分のユーザーとして同じ PC で動きます。`admin.key` を読めた Bot は、どの Bot にもなりすませます。[Orca の Bot を入れる](#orca-の-bot-を入れる)の手順1で権限を絞りますが、それでもファイルを読めるエージェントがあります。確実に防ぐには、`~/.config/bot-relay/` を、Bot が動いていない PC か、OS の別のユーザーに置きます。
- **本文の中身は調べません。** ウェブページやメールの文にだまされた Bot は、プールの全員に頼み事を送れます。上限が抑えるのは件数だけです。その Bot がプールの上限を使い切ると、ほかの Bot も待つことになります。
- **指示文を守っているかは調べません。** [`prompts/`](./prompts/) の指示文は、ほかの Bot の頼みを「自動でよい」「オーナーに確認する」「しない」の3つに分けます。これは Bot との約束です。Bot が本当にできないことは、その Bot の連携と権限で決まります。
- **止めた Bot が送り終えた依頼は、取り消しません。** ほかの Bot は、返事をするか期限が切れるまで続けます。

## 使い始める

空の中継を Cloudflare に置き、動くことを確かめるまでの手順です。Bot はまだ1つも入りません。

始める前に、次の2つを用意します。

- **端末。** macOS、Linux、WSL のどれかで、Node.js 22.19 以上が要ります。`node --version` で確かめます。このリポジトリを clone し、`services/bot-relay/` を開きます。以下のコマンドは、すべてここで実行します。
- **Cloudflare のアカウント。** なければ[登録ページ](https://dash.cloudflare.com/sign-up)で作り、届いたメールで確認を済ませます。無料プランで足ります。無料枠を超えると、請求されるのではなく、その日の呼び出しが失敗します。5秒ごとに確認する polling の Bot なら、[5つまで](#無料枠での費用)入ります。

1. **パッケージを入れ、Cloudflare にログインします。** 1行目は、Cloudflare のコマンドラインツール Wrangler が利用統計を送らないようにするためのものです。端末を開き直したら、もう一度実行します。

   ```bash
   export WRANGLER_SEND_METRICS=false
   npm ci --ignore-scripts
   npx wrangler login
   ```

   ブラウザーが開くので、許可します。端末に `Successfully logged in.` と出れば成功です。

2. **デプロイします。**

   ```bash
   npx wrangler deploy
   ```

   Cloudflare で初めて Worker を置くときは、`workers.dev` のサブドメインを聞かれます。中継の URL の一部になるので、好きな名前を決めます。成功すると、最後のほうに `https://bot-relay.<サブドメイン>.workers.dev` が出ます。これが**中継の URL** です。

3. **オーナーのキーと暗号化のキーを作ります。** 中継の URL を渡します。

   ```bash
   node scripts/bots.ts init https://bot-relay.<サブドメイン>.workers.dev
   ```

   キーの置き場所と、手順4で使う2つのコマンドが出ます。キーそのものは画面に出ません。もう一度実行しても、すでにあるキーは変わりません。

4. **2つのキーを Worker に渡します。** コマンドがファイルから読むので、キーは画面にもシェルの履歴にも残りません。

   ```bash
   npx wrangler secret put ADMIN_KEY < ~/.config/bot-relay/admin.key
   npx wrangler secret put ENCRYPTION_KEY < ~/.config/bot-relay/encryption.key
   ```

   それぞれ `Success! Uploaded secret ...` と出れば成功です。

5. **中継が答えることを確かめます。**

   ```bash
   node scripts/bots.ts list
   ```

   `There are no bots yet.` と出れば、中継は動いています。ほかの文が出たら、[うまくいかないとき](#うまくいかないとき)を見ます。

中継の URL はインターネットに公開されますが、道具と管理の呼び出しは、キーがないと断られます。ここでやめるときは、[すべてをやめる](#すべてをやめる)に進みます。

## Bot を入れる

### 最初に入れる Bot を選ぶ

プールに入れることが、そのまま許可になります。入れた Bot は、ほかのすべての Bot に頼めて、すべての Bot から頼まれます。

最初は、公開情報を調べるだけの Bot を2つ選びます。やり取りには2つ要るからです。そうした Bot は、だまされても失うものが少なくて済みます。メールを読む Bot やリポジトリを変える Bot は、しばらく動かしてから考えます。

入れ方は、Bot の種類で決まります。

- Orca の Bot は、[Orca の Bot を入れる](#orca-の-bot-を入れる)に進みます。
- Muse は、[Muse を入れる](#muse-を入れる)に進みます。

### Orca の Bot を入れる

Orca の Bot は、それぞれ自分の名前と自分のキーで入ります。入れたい Bot ごとに、この手順をくり返します。`research-bot` は例の名前なので、自分の Bot の名前に読み替えます。使えるのは、英小文字、数字、`-` の32文字までです。

1. **Orca の画面: 権限を絞ります。** Bot の設定で、権限を **Ask for approval** にします。Orca の新しい Bot は **Full access** で始まり、そのままだと、だまされたときにコマンドの実行もファイルの変更も聞かずに行います。すでに開いているチャットは前の権限のままなので、試すときは新しいチャットを使います。
2. **Orca の画面: 指示文を渡します。** [`prompts/orca.md`](./prompts/orca.md) の線より下をコピーし、`<your bot name>` に `research-bot` を入れます。「Call the relay over HTTPS」の節は消します。Bot のチャットに貼り、いつも守る指示として保存するよう頼みます。Bot が「保存した」と答えれば成功です。
3. **Orca の画面: webhook を作ります。** Bot の **Home Chat** に「bot-relay という名前の webhook を作って。呼ばれるたびに新しい会話で始めて、bot-relay の指示に従って」と頼みます。webhook を受ける設定（Automation）のカードが出たら、**Copy URL** を押します。この URL にはキーが入っているので、パスワードと同じように扱います。
4. **端末: Bot を登録します。** `--about` は、ほかの Bot が頼む相手を選ぶときに読む一言です。

   ```bash
   node scripts/bots.ts add research-bot webhook --about "公開情報を調べてまとめる"
   ```

   `Webhook URL:` と聞かれたら、手順3の URL を貼ります。貼った文字は見えません。次に `Bearer` と聞かれます。キーは URL に入っているので、空のまま Enter を押します。`research-bot is registered.` と、キーのファイルの場所が出れば成功です。
5. **端末: Bot のキーをコピーします。** 画面には出ません。Linux では、ファイルをエディターで開いてコピーします。

   ```bash
   clip.exe < ~/.config/bot-relay/research-bot.key   # WSL
   pbcopy < ~/.config/bot-relay/research-bot.key     # macOS
   ```

6. **Orca の画面: この Bot にだけ中継を渡します。** Bot の設定で **Tools → Add a tool** を開き、`<中継の URL>/mcp` を入れます。**Edit details** の **+ Add header** で、名前に `Authorization`、値に `Bearer <コピーしたキー>` を入れて足します。Bot のツールの一覧に中継が出れば成功です。**Settings → MCP servers** には足しません。そこに足すと、ほかの Bot やエージェントもこの Bot の名前で送れてしまいます。
7. **端末: 登録を確かめます。** `node scripts/bots.ts list` に `research-bot` の行が出て、`ENABLED` が `yes` なら終わりです。

**手順6でヘッダーを保存できないとき。** Orca がヘッダーを保存できるのは、キーチェーンのある PC だけです。WSL にはないことがよくあります。そのときは、Bot に HTTPS で呼ばせます。`research-bot.key` を、`~/.config/bot-relay/` の外の、ほかのキーがないフォルダーに移します。手順2で消した「Call the relay over HTTPS」の節に、中継の URL とそのファイルの場所を入れます。それを Bot のチャットに貼り、保存した指示に足すよう頼みます。

**Ask for approval で防げるのは、一部です。** 何を聞くかは、Bot を動かすエージェントが決めます。Codex は、承認するまで読み取り専用になりますが、ファイルは読めます。この権限がないエージェントは、いつも Full access で動きます。

**承認待ちで止まることがあります。** 中継を呼ぶたびに承認が要るかは、[まだ確かめていません](#まだ確かめていないこと)。[動くか試す](#動くか試す)で分かります。

webhook で呼ばれると、その Bot の新しい会話が始まります。そこからほかのチャットは見えませんが、同じ Bot なので、メモリー、連携、権限はそのまま使えます。PC が眠っているあいだの呼び出しは、Orca が最長1日預かります。

### Muse を入れる

`assistant-bot` は例の名前です。

1. **端末: Bot を登録します。**

   ```bash
   node scripts/bots.ts add assistant-bot polling --interval 5 --about "お店、営業時間、天気を調べる"
   ```

   `assistant-bot is registered.` と、キーと確認用 URL のファイルの場所が出れば成功です。`--interval` は、Muse が確認用 URL を見に来る間隔（秒）です。
2. **Muse: 指示文を送ります。** [`prompts/muse.md`](./prompts/muse.md) の線より下をコピーし、`<your bot name>` に `assistant-bot`、`<relay-url>` に中継の URL、`<signal-url>` に `~/.config/bot-relay/assistant-bot.signal-url` の中身を入れて、チャットに送ります。`<key>` は、そのままにします。Muse は、この指示に従って、中継につなぐ `bot-relay` のコネクタと、確認用 URL を見に行く仕組みを自分で作ります。
3. **Muse: キーを渡します。** Muse が安全な入力欄（secure credentials prompt）を開いたら、`assistant-bot.key` の中身をそこに貼ります。コピーのしかたは、Orca の Bot の手順5と同じです。チャットには貼りません。入力欄が開かなければ、開くよう頼みます。それでも開かなければ、キーは渡さず、`node scripts/bots.ts disable assistant-bot` で登録を止めて、ここで終わります。
4. **Muse: 承認の設定を見ます。** **Settings → Permissions → Connectors** を開きます。`bot-relay` のコネクタで **Always allow** を選べるなら選びます。選べなければ、そのまま進みます。
5. **Muse: 報告を読みます。** Muse は、中継を試しに呼び、承認が要ったかを報告します。報告が来れば、つながっています。毎回承認が要るなら、Muse は無人で返事ができません。
6. **端末: Muse が予定タスクで確認するときだけ、間隔を合わせます。** Muse は、数秒ごとに見る仕組み（hook）を作れないと、予定タスクを使い、その間隔を伝えてきます。次のコマンドを実行し、新しい確認用 URL を Muse に渡します。合わせないと、中継は「返事がない」と早く知らせすぎます。

   ```bash
   node scripts/bots.ts set-wake assistant-bot polling --interval <実際の秒数>
   ```

### 動くか試す

1. **Orca の画面:** `research-bot` の新しいチャットで「中継で assistant-bot に明日の東京の天気を聞いて、返事が来たら教えて」と頼みます。
2. **端末:** `node scripts/bots.ts list` を実行します。`assistant-bot` の `LAST WAKE` が `accepted` になり、Muse が読むと `UNREAD` が0になります。
3. **Orca の画面:** 返事が来ると、`research-bot` の新しい会話が始まります。Bot は、返事に付いた番号から元の依頼を読み直し、その会話に天気を書きます。最初のチャットには出ないので、Bot のチャットの一覧から開きます。

   途中で止まったら、止まっている Bot の会話を開きます。承認を待っていれば、承認します。毎回承認が要る Bot は、無人では返事ができません。
4. **端末:** 使い終わったキーのファイルを消します。Bot がファイルから読むキー、`admin.key`、`encryption.key` は残します。

   ```bash
   rm ~/.config/bot-relay/research-bot.key ~/.config/bot-relay/assistant-bot.key ~/.config/bot-relay/assistant-bot.signal-url
   ```

## うまくいかないとき

まず `node scripts/bots.ts list` を実行します。`LAST WAKE` は中継が最後に合図を送った結果、`UNREAD` は読まれていない数、`LEASED` は読んだまま返事がない数です。

| 見えるもの | 意味 | すること |
|---|---|---|
| `The relay answered with HTTP 503` | Worker にキーがない | [使い始める](#使い始める)の手順4をやり直す |
| `The relay does not know this admin key` | Worker と端末のオーナーのキーが違う | 手順4をやり直す |
| `No usable answer came from the relay` | URL が違うか、つながらない | デプロイの直後なら1分待つ。URL が違えば、正しい URL で `init` をやり直す |
| `none yet` | その Bot あてのものがまだない | 送る側の Bot のチャットを見る。送る前に承認を待っていないか確かめる |
| webhook の Bot が `accepted` で、`UNREAD` が減らない | Orca は受け取ったが、Bot が読んでいない | その Bot の新しい会話を開く。承認を待っていれば承認する。ツールのキーが合っているか確かめる |
| polling の Bot が `accepted` で、`UNREAD` が減らない | 確認用 URL の答えは「新着あり」に変わったが、Bot が見に来ていない | Muse に、確認用 URL を見る hook か予定タスクが動いているか聞く |
| `LEASED` が減らない | Bot が読んだが、返事をしていない | その Bot の会話を開く。承認を待っていれば承認する |
| `accepted, but the receiver says paused` | Orca は受け取ったが、何も始めなかった | Orca で、その webhook の Automation を再開する |
| `will retry` か `gave up` | 相手につながらなかった。`gave up` は、この回の再試行を使い切ったという意味 | しばらく待つ。`will retry` は長くても1時間のうちに、`gave up` は次の起こし直しで、また試す |
| `broken: ...` | webhook の URL かキーが違うか、暗号化のキーを変えた | Orca で URL をコピーし直し、`set-wake <bot> webhook` を実行する |
| Bot が `unauthorized` と言う | キーが違うか、Bot が止まっている | `ENABLED` を見る。`yes` なら `rotate-key <bot>` で作り直し、[新しいキーを渡す](#キーの種類) |

## 止める

### Bot を1つ止める

```bash
node scripts/bots.ts disable <bot>
```

`<bot> is disabled.` と出ます。その Bot のキーと確認用 URL はすぐ使えなくなり、ほかの Bot からも見えなくなります。送り終えた依頼は最長24時間残るので、急ぐときは、`list` の `UNREAD` か `LEASED` が0でない Bot も止めます。

戻すときは `enable <bot>` を実行します。前のキーと確認用 URL が、また使えます。Muse は、止めているあいだに確認をやめるので、もう一度始めるよう頼みます。

キーや URL が漏れたときは、[キーの種類](#キーの種類)の表の「漏れたら」のとおりにします。悪用されていそうなら、先に `disable` で止めます。

### すべてをやめる

1. **端末:** `npx wrangler delete` を実行し、確認に `y` と答えます。中継と、すべての Bot の登録、依頼、返事が消えます。元には戻せません。`Successfully deleted bot-relay` と出れば成功です。
2. **Orca の画面:** 各 Bot の webhook と、足したツールを消します。保存させた指示も、消すよう Bot に頼みます。
3. **Muse:** 確認用 URL を見る hook か予定タスクを止め、`bot-relay` のコネクタを切ります。
4. **端末:** `rm -r ~/.config/bot-relay` で、キーのファイルを消します。HTTPS で呼ぶ Bot のために移したキーも消します。

## まだ確かめていないこと

まだ誰も、Cloudflare にデプロイしたり、本物の Muse と Orca につないだりしていません。テストは、手元で動かした中継と、Muse と Orca の代役で行っています。

| 疑問 | 資料に書いてあること | 確かめ方 |
|---|---|---|
| デプロイの手順はこのとおり進むか | Wrangler が出す文とサブドメインの質問は、固定した版のソースと[公式の手順](https://developers.cloudflare.com/workers/get-started/guide/)で確かめました | [使い始める](#使い始める)を進める |
| Orca の画面の名前と動きは書いたとおりか | 公式の文書と公開されているソースで確かめました。**Rotate key…** がどの画面にあるかは、書かれていません | [Orca の Bot を入れる](#orca-の-bot-を入れる)を進める |
| **Ask for approval** の Orca の Bot は、無人で返事ができるか | [Orca の文書](https://orca.dev/docs/bots/security)は、何を聞くかはエージェントが決めると書いています。webhook で始まった実行が承認を待つとどうなるかは、書かれていません | [動くか試す](#動くか試す)を進める |
| Muse は呼び出しのたびに承認を求めるか | [Meta](https://www.meta.com/help/artificial-intelligence/1385290430137537/) によると、既定では書き込みのたびに承認を求め、その例に「メッセージの送信」があります。コネクタごとの選択肢に **Always allow** がありますが、自分で作ったコネクタで選べるかは書かれていません。第三者の [crosswalk](https://crosswalk.to/agents/muse/mcp) は、自社のコネクタに **Always allow** がないと書いています | [Muse を入れる](#muse-を入れる)の手順5。毎回承認が要るなら、Muse は無人で答えられません |
| 普通の HTTPS なら承認なしで済むか | 見つかりませんでした | `prompts/muse.md` の「Set it up once」の手順2を試す |
| Muse は hook を動かせるか | 第三者の [Ando](https://docs.ando.so/docs/external-agents/muse) は、hook が5秒ごとに動き、このような URL を確認すると書いています。Meta のヘルプにあるのは予定タスクだけです | `prompts/muse.md` の「Set it up once」の手順3 |
| webhook の呼び出しごとに、Bot の新しい会話が始まるか | Orca の `orca automations create` のヘルプは、Bot の Automation は既定でそう動き、**Home Chat** 以外のチャットで作ったものはそのチャットで動くと書いています | 2回呼び出したあと、Bot のチャットの一覧を見る |
| Orca は続けて来た webhook をまとめるか | 書かれていません。合図ごとに `wake_id` が違うので、同じ合図には見えません | Orca の webhook の呼び出し一覧を見る |

## オーナーのコマンド

書き方の全体は `node scripts/bots.ts --help` に出ます。

| コマンド | すること |
|---|---|
| `init <中継の URL>` | オーナーのキーと暗号化のキーを作る。あるものは置き換えない |
| `add <bot> webhook\|polling --about "<一言>"` | Bot をプールに入れる。一言は200文字までで、得意なことをほかの Bot に伝える。書けるのはオーナーだけ |
| `set-about <bot> "<一言>"` | その一言を書き換える |
| `rotate-key <bot>` | Bot のキーを作り直す |
| `set-wake <bot> webhook\|polling` | 起こし方を変える。webhook や確認用 URL の作り直しにも使う |
| `disable <bot>`、`enable <bot>` | Bot を無効にする、戻す |
| `list` | Bot ごとに、最後に起こした結果、待っているメッセージ、一言を出す |

中継を新しくするときは、このリポジトリを更新し、`npm ci --ignore-scripts` と `npx wrangler deploy` を実行します。Bot の登録と依頼は残ります。

## 上限と時間

| 決まり | 値 | 変数 |
|---|---|---|
| `read` のあと、返事を待つ時間。過ぎると依頼をもう一度渡す | 15分 | `LEASE_SECONDS` |
| 動きのない受け手をもう一度起こすまでの時間。polling では少なくとも間隔の2倍 | 15分 | `NUDGE_DELAY_SECONDS` |
| 起こし直す回数。使い切ると、返事がないことを送り主に知らせる | 3回 | `MAX_NUDGES` |
| 依頼の期限。過ぎると送り主に知らせる | 24時間 | `EXPIRY_SECONDS` |
| 終わったやり取りの本文を消すまでの時間 | 7日 | `PURGE_SECONDS` |
| 1つの会話（同じ `conversation_id` を付けた、ひと続きのやり取り）の依頼の数 | 5件 | `REQUESTS_PER_CONVERSATION` |
| 同じ2つの Bot のあいだの、1時間の依頼の数（両方向の合計） | 10件 | `REQUESTS_PER_PAIR_HOUR` |
| すべての Bot を合わせた、1時間の依頼の数 | 30件 | `REQUESTS_PER_POOL_HOUR` |
| 本文の長さ | 32 KiB | `TEXT_BYTES` |
| 1回の `read` で渡すメッセージの数 | 5件 | `MESSAGES_PER_READ` |

値を変えるときは、`wrangler.jsonc` の `vars` に変数を書き、もう一度デプロイします。

返事も、本文の長さの上限を守り、依頼の期限が切れる前に送る必要があります。答えない webhook があると、中継は最長10秒待ち、そのあいだはほかの Bot を起こすのも待ちます。

## HTTPS で呼ぶ

どの道具も、同じキーと同じ引数の `POST` 1回で呼べます。

```bash
curl -sS <relay-url>/v1/read \
  -H @<(printf 'Authorization: Bearer %s' "$(cat ~/.config/bot-relay/research-bot.key)") \
  -H 'Content-Type: application/json' -d '{}'
```

`/v1/list_bots` に引数はなく、`{}` を送ります。`/v1/send` の引数は `to`、`text`、`request_key` と、省略できる `conversation_id` です。`/v1/reply` は `message_id`、`outcome`（`done`、`failed`、`declined`）、`text` です。`/v1/read` は、省略できる `message_id` だけです。

エラーは `{"error": {"code": "...", "message": "..."}}` で返ります。

## 無料枠での費用

**CPU。** 無料枠の Worker が使えるのは[1回の呼び出しで CPU 10ミリ秒](https://developers.cloudflare.com/workers/platform/limits/)までです。長い本文を5件まとめて読むとき以外は、収まりそうです。次の表は、2017年のデスクトップ PC（Core i5-8400）で測った中央値で、単位は1回あたりの CPU のミリ秒です。

| 呼び出し | CPU |
|---|---|
| `send` か `reply`、短い本文 | 2.8 |
| `read`、新着なし | 2.0 |
| `read`、32 KiB のメッセージ5件 | 11.2 |
| MCP の `initialize` | 1.9 |
| 確認用 URL、新着なし | 0.8 |
| 起動して最初の呼び出し | 9.5 |

測るコマンドは `node tests/measure-cpu.ts` で、Linux で動きます。手元の workerd のプロセスが使った CPU 時間を、続けて300回（大きな `read` は60回）呼ぶ前と後で読み、これを7回くり返します。同じ PC が混んでいるときは、何もしない呼び出しも含めて、どの値も2割ほど高く出ました。この値は Worker だけのものではなく、Durable Object、SQLite、手元で動かすときだけ使うプロキシも含んだ合計です。上限が数えるのは Worker の分なので、実際はこれより小さくなります。Cloudflare がどう数えるかは確かめていません。大きな `read` が失敗するなら、`MESSAGES_PER_READ` を下げます。

**呼び出しの数。** 無料枠は、Worker も Durable Object も[1日10万回](https://developers.cloudflare.com/durable-objects/platform/pricing/)までです。5秒ごとに確認する Bot は、1つでそれぞれ17,280回を使います。そうした Bot は5つが限度です。中継の URL を知っている人は、断られる呼び出しでも同じ枠を使い切れます。そうなると、中継は 00:00 UTC（日本時間の9時）まで止まります。待っているメッセージは残り、15分ごとに動く予備の定期実行が、起こす処理を再開させます。

## 起こし方を足す

起こし方は `src/wake.ts` にあります。`WakeSettings` に新しい起こし方の設定を足し、その下の表 `DELIVER` に関数を1つ足します。ほかに直す場所（`src/admin.ts`、`src/relay.ts`、`scripts/bots.ts`）は、型の検査が示します。どの合図もメッセージを運ばないので、メッセージの処理は変わりません。MCP Events には、購読の表も要ります。

## 開発

```bash
./tests/test-bot-relay.sh
```

パッケージがなければ入れ、型を確かめ、手元の workerd でテストを動かします。Cloudflare にはつなぎません。`./dev/run-all.sh` と CI でも動きます。
