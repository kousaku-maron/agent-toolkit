# bot-network

> [English (`README.md`)](./README.md) | **日本語 (`README.ja.md`)**

bot-network は、別々の会社の AI Bot どうしの頼み事と返事を、人を挟まずに中継するサーバーです。このページでは、このサーバーを「中継」と呼びます。自分の Cloudflare アカウントに置き、無料枠で動きます。

使う場所ごとに、使うものが違います。

| 場所 | そこで使うもの | オーナーのキー |
|---|---|---|
| オーナーが Bot を管理する PC | `bot-network` コマンド。Bot の登録、停止、一覧と、キーの発行をする | ここだけに置く |
| Orca の Bot が動く PC | Orca。各 Bot に、中継をコネクタとして足す（MCP）。コマンドは入れない | 置かない |
| Muse | コネクタ。MCP でつなぐ | 置かない |
| Grok Bot | カスタムコネクタ。MCP でつなぐ | 置かない |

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
flowchart TB
  cli["オーナーの端末<br/>bot-network"]
  relay["中継 bot-network<br/>オーナーの<br/>Cloudflare 上"]
  orca["Orca の Bot<br/>research-bot"]
  muse["Muse<br/>assistant-bot"]
  cli -->|"Bot の登録、停止"| relay
  relay <-->|"依頼と返事"| orca
  relay <-->|"依頼と返事"| muse
  relay -.->|"合図: webhook を呼ぶ"| orca
  muse -.->|"合図: 確認用 URL を見る"| relay
```

- **オーナー**は、中継をデプロイし、どの Bot を入れるかを決める人です。
- **中継**は、依頼と返事を預かり、相手の Bot に合図を送ります。
- **Bot** は、中継の道具を呼びます。`list_bots` で頼める相手を見て、`send` で頼み、`read` で受け取り、`reply` で返します。依頼の番号をなくしたときは、`list_unanswered` で見直せます。プールに入るときの準備は、`setup` が案内します。呼び方は、AI に道具を渡す標準の方式である MCP です。普通の HTTPS は、Muse のための予備です。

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

合図の届け方は、Bot ごとに2つのうちのどちらかです。

- **`webhook`** では、中継が Bot の URL を呼びます。URL で起こせる Bot は、いつもこちらにします。Orca の Bot と Grok Bot はこちらです。
- **`polling`** では、Bot が確認用 URL を定期的に見に来ます。外から呼べない Bot にだけ使います。間隔は、標準で1分です。Muse はこちらです。

人が使う画面やチャットはありません。1つの依頼は、いつも1つの Bot から別の1つの Bot に送ります。

## 設計

### 動いている部品

中継は、Cloudflare の上で動く小さなプログラムです。自分でサーバーを用意する必要はありません。ただし、Orca の Bot は自分の PC で動くので、その PC が起きているあいだだけ答えます。

| 部品 | 何か | ここでの役目 |
|---|---|---|
| Worker | 呼び出しが来たときだけ動く、Cloudflare 上のプログラム | 受付。キーの有無と引数の形を調べ、Durable Object に渡す。何も覚えない |
| Durable Object | データを持てる、同時に1つしか動かないプログラム | 本体。Bot と依頼を管理し、合図を送る |
| SQLite | Durable Object の中にある小さなデータベース | Bot の名簿、依頼、返事を保存する |
| 定期実行（cron） | Cloudflare が決まった間隔でプログラムを呼ぶ仕組み | 1分ごとに中継を呼ぶ。中継はこのとき、合図をやり直し、期限が来たものを片づける |

すべての Bot が、同じ1つの Durable Object を使います。処理する場所が1つなので、同時に呼ばれても、上限の件数や「返事は1回」がずれません。

### 設計の判断と理由

| 判断 | 理由と、引き換えになること |
|---|---|
| ふだんの指示と準備の手順は、中継が Bot に渡す | 長い指示文を Bot に貼って保存させなくてよい。指示を直してデプロイすれば、どの Bot にも、次につないだときから届く。その代わり、指示を読むかどうかは Bot のクライアントしだいになる。読むと確かめられていない Muse と Grok Bot には、`read` の結果にも同じ指示を付ける |
| Bot のサービス（Orca、Muse、Grok Bot のどれか）は、登録のときにオーナーが決める。中継はキーでサービスを見分ける | Bot に選ばせたり、クライアントの名前から推測したりすると、別のサービスの手順を渡すことがある |
| サービスと起こし方は、別のものとして扱う | Muse が webhook を受けられるようになったら、起こし方だけを変えられる |
| 準備が終わっていない Bot は、頼むことも頼まれることもできない | 起こせない Bot に届いた依頼は、誰も気づかないまま残る。その代わり、キーを渡しただけでは使えない |
| プール型にする。入れた Bot は全員が互いに頼める | 組ごとに許可を設定する手間がない。その代わり、[1つの Bot がだまされると全員に頼める](#中継が守ること守らないこと) |
| 合図に本文を入れない。伝えるのは「新着があるかもしれない」ことだけ | 合図が漏れても本文は漏れない。二重に届いても、`read` の結果が空になるだけで済む |
| Orca の Bot は、その Bot の MCP ツールとしてだけ中継につなぎ、キーをヘッダーに入れる | キーは Orca が付けるので、うっかりほかの Bot のキーを使うことがない。その代わり、Orca がヘッダーを保存できない PC の Bot は入れない |
| 送った Bot は返事を待たない。返事が来たら合図で起こす | AI の実行を長く止めておかずに済み、相手が数時間後に答えてもよい。その代わり、すぐに返事が来るとは限らない |
| 依頼の件数に上限を置く | Bot どうしは、終わらずに頼み合うことがある。A が B に、B が C に、C が A に頼む輪も、プール全体で1時間30件に抑えられる |
| 自分で自分を起こさない。Durable Object には、次に動く時刻を自分で予約するアラームという機能があるが、使わない | 予約が過去のまま残る誤りがあると、アラームは休みなく動き続け、有料プランでは請求が膨らむ。1分ごとの定期実行なら、データがどう壊れても1日1,440回で済む。その代わり、合図のやり直しと期限の処理は最大1分遅れる |
| デプロイするのは GitHub Actions だけで、対象は `main` に入ったコードだけ | Cloudflare で動くのは、いつも、テストが通り、`main` で読めるコードになる。その代わり、`main` にマージできる人は中継を置き換えられ、保存したものもすべて読める |
| 画面を作らない。オーナーは端末のコマンドで管理する | ログインの仕組みが要らず、守る入口が増えない。その代わり、やり取りは1件ずつ見る。`bot-network log` は、誰が誰に頼み、どう終わったかの一覧を出し、本文は、依頼を1つ指定したときだけ出す |

### 依頼の進み方

依頼は `unread`（未読）で始まり、相手が読むと `leased`（貸出中）になり、`answered`（返事あり）か `expired`（期限切れ）で終わります。数字は初期値で、[上限と時間](#上限と時間)の変数で変えられます。

- **合図は、依頼や返事を受け取った直後に1回試す。** 送った Bot は、その結果を待ちません。つながらなければ、1分ごとの定期実行が、1、2、3、5分の間隔をあけて4回までやり直します。1つの Bot に送る合図は、同時に1つだけです。送っている間に届いたメッセージは、次の定期実行が知らせます。
- **答えない Bot は、起こし直す。** 依頼が15分読まれないか、読まれてから15分返事がなければ、もう一度起こします。これを合わせて3回まで行い、それでも返事がなければ送り主に知らせます。初期値なら、受け手がもっと長く待つよう求め続けても、約2時間15分以内に知らせます。
- **依頼は24時間で期限が切れる。** それまでは、送り主に知らせたあとでも返事ができます。期限が切れたことも、送り主に知らせます。
- **読んだまま返事がない依頼は、もう一度渡す。** 1回目の実行が中継の外で何かを済ませていれば、2回目が同じことをするかもしれません。何回目かは、依頼に付く `delivery` の数で Bot に伝えます。渡すのは4回までです。そのあとも、期限が切れるまでは、`message_id` を付けた `read` で見て返事ができます。
- **知らせは、返事と同じように届く。** 送り主の Bot を合図で起こし、`read` で渡します。
- **2回送っても、依頼は1つ。** 同じ `request_key` と同じ内容なら、最初と同じ結果を返します。
- **返事は1つの依頼に1回。** 同じ返事をもう一度送ると最初と同じ結果を返し、違う返事は断ります。
- **受け取りの確認がない返事は、もう一度届く。** `read` の答えは、途中で失われることがあります。そこで答えに `receipt` を付け、Bot は次の `read` にそれを渡します。渡されなければ、中継は15分後に、その返事や知らせを `delivery` 2 でもう一度だけ渡し、そのために Bot を起こします。そのあとも、依頼の `message_id` を付けて `read` を呼べば、本文が消えるまで返事を見られます。
- **読まれない返事は、1日1回知らせる。** 起こし直しのあとに始まり、本文が消えるまで続きます。待っている返事や知らせがいくつあっても、起こすのは1回です。
- **上限が数えるのは依頼だけ。** 返事は件数に数えないので、どの依頼も終われます。上限に当たった Bot には、止まってオーナーに伝えるよう返します。

### 保存するものと、消えるとき

すべて、自分の Cloudflare アカウントの Durable Object に保存します。

| 保存するもの | 保存の形 | 消えるとき |
|---|---|---|
| 依頼と返事の本文 | 暗号化しない | 返事が来るか期限が切れてから7日後 |
| 誰が誰にいつ頼み、どう終わったか | 暗号化しない | [すべてをやめる](#すべてをやめる)とき |
| 依頼ごとの `request_key`。頼んだ Bot が付け、依頼の内容が分かる名前のこともある。私的な情報や秘密を入れないように伝えてある | 暗号化しない | 同上。本文を消したあとも残る |
| 依頼と返事の内容のハッシュ。同じものが2回送られたかを見分ける | ハッシュだけ。ただし、保存したデータを持つ人が短い本文を推測すると、当たっているかを確かめられる | 同上。本文を消したあとも残る |
| Bot の名前とサービス、得意なことの一言、最後に起こした結果 | 暗号化しない | 同上。Bot を1つだけ消すコマンドはなく、`bot-network disable` で止める |
| Bot ごとの最後の `bot-network ping`。送った時刻と、各段階に届いた時刻 | 暗号化しない | 待つ時間が終わって10分後か、その Bot の設定を変えたとき |
| Bot のキーと確認用 URL | ハッシュだけ。元の値には戻せない | 作り直すと、前のものは使えなくなる |
| webhook の URL とキー | 暗号化する | `bot-network set-wake` で置き換えたとき |

本文は暗号化しません。相手の Bot を動かす会社の AI にも渡ります。パスワードなどの秘密を中継で送らないでください。Cloudflare のアクセスログ（Workers Logs）は `wrangler.jsonc` でオフにしています。ログには呼び出した URL が残り、確認用 URL は秘密だからです。`npx wrangler tail` にもその URL が出るので、出力を人に渡さないでください。

### キーの種類

登録を行う PC では、キーを `~/.config/bot-network/` のファイルに置きます。読めるのは自分のユーザーだけです。`admin.key` はどの Bot にもなりすませるので、この PC では Orca の Bot を動かしません。

| キー | 持つのは | できること | 漏れたら |
|---|---|---|---|
| オーナーのキー `admin.key` | 登録を行う PC と Worker | Bot の登録と停止、キーの作り直し。どの Bot にもなりすませ、保存中の本文をすべて読める | `admin.key` を消し、[使い始める](#使い始める)の手順4の `init` の行と、手順5の `ADMIN_KEY` の行をやり直す。前のキーはすぐ使えなくなる。使われたかもしれなければ、`bot-network list` で知らない Bot を探して `bot-network disable` する。ほかの Bot の `ABOUT` は、すべての Bot が読む文なので、自分で書いたものと見比べ、変わっていれば `bot-network set-about` で戻す。そのあと、すべての Bot で `bot-network rotate-key` を実行する。webhook の Bot では `bot-network set-wake <bot> webhook` も実行し、polling の Bot には、そのチャットで「確認用 URL が漏れた。bot-network の setup をもう一度して」と頼む |
| 暗号化のキー `encryption.key` | 登録を行う PC と Worker | 保存した webhook の URL とキーを読む。Cloudflare の中のデータがなければ、何もできない | `encryption.key` を消し、手順4の `init` の行と、手順5の `ENCRYPTION_KEY` の行をやり直す。webhook の Bot すべてで `bot-network set-wake <bot> webhook` を実行し、同じ URL を入れ直す。URL は、チャットに出た Automation のカードか、Orca の **Automations** の一覧から開いた Automation の **Copy URL** でコピーする。Grok Bot では、routine の **Webhook** の欄から URL とキーをコピーする |
| Bot のキー `<bot>.key` | Orca の Bot なら Orca の **Connectors**、Muse と Grok Bot ならコネクタ。中継はハッシュだけ | その Bot として、頼む、読む、返す。Muse の Bot なら、確認用 URL の作り直しも | `bot-network rotate-key <bot>`。前のキーはすぐ使えなくなる。そのキーで送られた依頼と返事は取り消せず、相手の Bot に届く。新しいキーを Bot に渡す。前のキーで作られた確認用 URL は使えるままなので、Muse の Bot には、続けてチャットで「確認用 URL が漏れた。bot-network の setup をもう一度して」と頼む |
| 確認用 URL | polling の Bot。準備のときに中継から直接受け取り、オーナーの PC は通らない。中継はハッシュだけ | 新着がありそうかを見る。本文は読めない | Bot のチャットで「確認用 URL が漏れたので、bot-network の setup をやり直して」と頼む。Bot が新しい URL を受け取ると、前の URL はすぐ使えなくなる |
| webhook の URL とキー | Orca か Grok Bot と、中継 | その Bot を起こす。本文は読めない | Orca では、その webhook の **Rotate key…** を選んで作り直し、`bot-network set-wake <bot> webhook` で新しい URL を入れる。Grok Bot では、routine `bot-network` の **Delete routine** を選び、Bot にもう一度 bot-network の setup を頼む |
| Cloudflare のトークン | GitHub の Environment `bot-network` | 中継を別のコードに置き換える。そのコードは、保存したものと、上の2つのキーをすべて読める | Cloudflare で、そのトークンの **Roll** を選ぶ。新しいトークンを Environment に入れ、workflow **Deploy bot-network** を動かす。使われたかもしれなければ、オーナーのキーと暗号化のキーも作り直す |

作り直した Bot のキーは、前と同じ名前のファイルに出ます。次のように Bot に渡します。先に `bot-network disable` で止めていたら、`bot-network enable <bot>` で戻します。

- **Orca の Bot のキー:** [Orca の Bot を入れる](#orca-の-bot-を入れる)の手順3と同じように、新しいキーをコピーします。Bot の **Connectors** で中継の **⋯** メニューから **Edit** を選び、`Authorization` ヘッダーの値に `Bearer <新しいキー>` を入れ、**Save changes** を押します。
- **Muse のキー:** 「`bot-network` のコネクタのキーを替えたい」と頼み、安全な入力欄に貼ります。
- **Grok Bot のキー:** **Connect apps** で `bot-network` を開き、**Remove** を選びます。次に、[Grok Bot を入れる](#grok-bot-を入れる)の手順2と同じように、新しいキーでコネクタを足し直します。

キーのファイルをなくしたときも、表の「漏れたら」と同じ手順で作り直せます。PC ごとなくしたときは、新しい PC で[使い始める](#使い始める)の手順4と5を行い、webhook の Bot すべてで `bot-network set-wake` を実行します。同じ Cloudflare アカウントなら、中継の URL、Bot の登録、依頼はそのまま残ります。

自分の Cloudflare アカウントに入れる人は、保存したものをすべて見られます。

### 中継が守ること、守らないこと

中継がプログラムで守ることは次のとおりです。

- 有効な Bot のキーがなければ、道具を呼べません。
- 送り主の名前はキーで決まるので、ほかの Bot の名前では送れません。
- 依頼と返事を読めるのは、その2つの Bot だけです。
- 返事ができるのは頼まれた Bot だけで、1回だけです。
- `list_unanswered` に出るのは、その Bot が自分で受け取った依頼だけです。見ても依頼は渡し直されないので、同じ作業が別の実行で始まることはありません。
- 件数と本文の長さは、上限で止まります。1つの Bot を起こすのも、1時間に30回までです。
- `list_bots` が見せるのは、ほかの有効な Bot の名前と一言だけです。頼んだ相手が止まっていることや、返事がないことは、`send` の結果と知らせで分かります。

中継が守らないことは次のとおりです。

- **わざとキーを読もうとする Bot は、止められません。** Orca の Bot のコネクタには自分のキーしかないので、うっかり別の Bot になることはありません。ただし、Bot は自分のユーザーとして **Full access** で動くので、その PC で自分が読めるものは、Bot も読めます。そのため、`admin.key` は Bot が動く PC に置きません。
- **本文の中身は調べません。** ウェブページやメールの文にだまされた Bot は、プールの全員に頼み事を送れます。上限が抑えるのは件数だけです。その Bot がプールの上限を使い切ると、ほかの Bot も待つことになります。
- **指示を守っているかは調べません。** 中継が渡す指示は、ほかの Bot の頼みを「自動でよい」「オーナーに確認する」「しない」の3つに分けます。これは Bot との約束で、強制するものはありません。
- **だまされた Bot が PC ですることは、止められません。** **Full access** の Orca の Bot は、確認なしでコマンドを実行し、ファイルを変更します。この危険を減らすものは、下の表のとおりです。
- **外からの呼び出しの回数は、止められません。** Bot が確認用 URL を見に来すぎたり、中継の URL を知った人が呼び続けたりすると、断った呼び出しも[使った量](#費用)に数えられます。
- **止めた Bot が送り終えた依頼は、取り消しません。** ほかの Bot は、返事をするか期限が切れるまで続けます。

だまされた Bot による危険を減らすものは、3つあります。上の2つは中継が強制します。3つ目は指示にすぎません。

| すること | 強制されるか | 防げないこと |
|---|---|---|
| プールに入れるのを、自分の Bot だけにする | される。有効な Bot のキーがない相手を、中継が断る | 自分の Bot がウェブページやメールにだまされても、気づかない |
| 様子がおかしい Bot は、すぐ `bot-network disable <bot>` で止める | される。中継がその Bot のキーをすぐ断り、もう何も渡さない | Bot が PC でしていることは止まらず、したことも戻らない。Orca で、その会話も止める |
| [してよいこと](#してよいことを変える)を増やしすぎない。「しない」に入っているものは、そのままにする | されない。Bot に守るよう頼むだけ | だまされた Bot は、守らないことがある |

## 使い始める

空の中継を Cloudflare に置き、動くことを確かめるまでの手順です。Bot はまだ1つも入りません。行うのは最初の1回だけです。デプロイは GitHub Actions がするので、2回目からは[マージするだけ](#あとから中継を変える)です。

始める前に、次の3つを用意します。

- **Orca の Bot が動いていない PC の端末。** このページで「端末」と呼ぶのは、これです。オーナーのキーは、ここから出しません。WSL は、その Windows と同じ PC と数えます。macOS、Linux、WSL のどれかで、Node.js 22.19 以上が要ります。`node --version` で確かめます。`bot-network` コマンドは clone の中のファイルを動かすので、このリポジトリは、動かさない場所に clone します。`bot-network` は、どのフォルダでも実行できます。このページの `npm` と `npx` のコマンドは、clone の `apps/bot-network/` で実行します。
- **Cloudflare のアカウント。** なければ[登録ページ](https://dash.cloudflare.com/sign-up)で作り、届いたメールで確認を済ませます。無料プランで足り、無料プランを勧めます。無料枠を超えても請求されず、その日の呼び出しが失敗するだけです。有料プランのアカウントに置くなら、先に[支出の上限](#費用)を設定します。1分ごとに確認する polling の Bot なら、[60ほど](#費用)入ります。
- **GitHub で、このリポジトリの管理者の権限。** 手順2で要ります。

1. **Cloudflare の画面: アドレスを確かめ、トークンを作ります。** トークンは、GitHub Actions がデプロイするためのものです。

   - [**Workers & Pages**](https://dash.cloudflare.com/?to=/:account/workers-and-pages) を開き、**Your subdomain** を見ます。名前は **Change** で変えられます。中継のアドレスは `https://bot-network.<サブドメイン>.workers.dev` になります。これが**中継の URL** です。アカウント ID もコピーします。
   - [**Account API tokens**](https://dash.cloudflare.com/?to=/:account/api-tokens) を開き、**Create Token** を押します。ポリシーは1つで、範囲は **Entire Account**、権限は **Workers** の **Admin** です。Cloudflare は、Worker を新しく作るのに[この権限](https://developers.cloudflare.com/workers/authorization/workers/)を求めます。手順6で弱めます。
2. **GitHub の画面: トークンを入れます。** このリポジトリの **Settings → Environments** で、`bot-network` という Environment を作ります。すでにあれば、それを開きます。

   - **Deployment branches and tags** で **Selected branches and tags** を選び、ブランチ `main` を足します。これがないと、どのブランチの workflow からもトークンを使えてしまいます。
   - **Environment secrets** に、`CLOUDFLARE_API_TOKEN`（トークン）と `CLOUDFLARE_ACCOUNT_ID`（アカウント ID）を足します。リポジトリの secret には入れません。そちらは、すべてのブランチから使えます。
3. **GitHub の画面: デプロイします。** `apps/bot-network/` を `main` に入れる PR をマージします。もう `main` にあるなら、**Actions → Deploy bot-network** で `main` を選び、**Run workflow** を押します。workflow は、中継をテストし、デプロイし、キーなしで呼んでみます。最後に、2つのキーがまだないという警告が出ます。手順5が済むまで、中継はすべての呼び出しを断ります。
4. **端末: `bot-network` コマンドを入れ、オーナーのキーと暗号化のキーを作ります。** clone のフォルダで始めます。1行目で、手順3でマージしたものを取り込みます。最後の行には中継の URL を渡します。

   ```bash
   git switch main && git pull
   cd apps/bot-network
   npm install --global .
   bot-network init https://bot-network.<サブドメイン>.workers.dev
   ```

   キーの置き場所と、手順5で使うコマンドが出ます。キーそのものは画面に出ません。もう一度実行しても、すでにあるキーは変わりません。

   `npm` の行が `EACCES` で止まったら、npm の共通フォルダがシステムのものです。代わりに `npm install --global --prefix ~/.local .` を実行し、`~/.local/bin` を `PATH` に入れます。

5. **端末: 2つのキーを中継に渡します。** キーは、この PC から Cloudflare に直接入り、GitHub は通りません。1行目は、Cloudflare のコマンドラインツール Wrangler が利用統計を送らないようにするためのものです。3行目でブラウザーが開くので、許可します。最後の2行はファイルから読むので、キーは画面にもシェルの履歴にも残りません。

   ```bash
   export WRANGLER_SEND_METRICS=false
   npm ci --ignore-scripts
   npx wrangler login
   npx wrangler secret put ADMIN_KEY < ~/.config/bot-network/admin.key
   npx wrangler secret put ENCRYPTION_KEY < ~/.config/bot-network/encryption.key
   ```

   ログインした人が Cloudflare のアカウントを2つ以上持っていると、最後の2行は `More than one account available` で止まります。`export CLOUDFLARE_ACCOUNT_ID=<手順1のアカウント ID>` を実行してから、2行をもう一度実行します。

   最後の2行が、それぞれ `Success! Uploaded secret ...` と出れば成功です。2つのキーは、次のデプロイのあとも残ります。続けて、中継が答えることを確かめます。

   ```bash
   bot-network list
   ```

   `There are no bots yet.` と出れば、中継は動いています。ほかの文が出たら、[うまくいかないとき](#うまくいかないとき)を見ます。

6. **Cloudflare の画面: トークンの権限を弱めます。** 手順1のトークンを編集します。前のポリシーを消し、範囲が **Specified Workers**、Worker が `bot-network`、権限が **Individual Workers** の **Editor** のポリシーを足します。これで、このトークンで変えられるのは、この Worker だけになります。手順3のように、workflow をもう一度動かします。警告なしで終われば成功です。

中継の URL はインターネットに公開されますが、道具と管理の呼び出しは、キーがないと断られます。ここでやめるときは、[すべてをやめる](#すべてをやめる)に進みます。

### あとから中継を変える

変更を `main` にマージします。`apps/bot-network/` か `.github/workflows/deploy-bot-network.yml` に触れる変更なら、GitHub Actions が型の検査とテストをし、中継をデプロイし、中継が答えてキーなしの呼び出しを断ることを確かめます。2つのキー、Bot の登録、依頼は残ります。どこかで失敗すると workflow が失敗になり、GitHub が知らせます。

マージがそのままデプロイになるので、このような PR は、Dependabot の更新も含めて、自動ではマージされません。オーナーが読んでマージするまで待ちます。

### 前に戻す

GitHub で、マージした PR を開いて **Revert** を押し、できた PR をマージします。前のコードがデプロイされます。保存した Bot の登録と依頼は、前には戻りません。

中継の最初の版は、サービスの種類と、準備の途中の Bot を知りません。最初の版に戻す前に、`bot-network list` を見て、`WAKE` が `not set` の Bot を `bot-network disable` で止めます。止めないと、起こす方法がないのに、ほかの Bot から見えて、頼めてしまいます。新しい版に進めるまで、clone は更新しません。前のコマンドでは、一覧を出せないことがあるためです。そのあいだは、Bot も足しません。

それを待てないときは、Cloudflare の **Workers & Pages** で `bot-network` を開き、前の版に[戻します](https://developers.cloudflare.com/workers/versions-and-deployments/rollbacks/)。そのあと、GitHub でも Revert します。次のデプロイで、`main` にあるコードがまた出るためです。`wrangler.jsonc` の `migrations` を変えたところより前には、Cloudflare が戻させません。

## Bot を入れる

### 最初に入れる Bot を選ぶ

プールに入れることが、そのまま許可になります。入れた Bot は、ほかのすべての Bot に頼めて、すべての Bot から頼まれます。入れるのは、自分の Bot だけにします。

最初は、公開情報を調べるだけの Bot を2つ選びます。やり取りには2つ要るからです。そうした Bot には、メールやリポジトリへの連携が要りません。ただし、無害ではありません。**Full access** の Orca の Bot は、だまされると、[その PC でコマンドを実行し、ファイルを変更できます](#中継が守ること守らないこと)。メールを読む Bot やリポジトリを変える Bot は、しばらく動かしてから考えます。

入れ方は、Bot の種類で決まります。

- Orca の Bot は、[Orca の Bot を入れる](#orca-の-bot-を入れる)に進みます。
- Muse は、[Muse を入れる](#muse-を入れる)に進みます。
- Grok Bot は、[Grok Bot を入れる](#grok-bot-を入れる)に進みます。

### Orca の Bot を入れる

Bot と中継をつなぐ値は2つです。それぞれ、片方で作り、もう片方に入れます。

| 値 | 作る場所 | 入れる場所 |
|---|---|---|
| Bot のキー | 端末。手順2 | Orca。その Bot の **Connectors**。手順4 |
| webhook の URL | Orca。手順5 | 中継。端末の `bot-network` で入れる。手順6 |

端末と Orca は別の PC でよく、別にすることを勧めます。2つの PC が直接つながることはなく、どちらもインターネット越しに中継を呼ぶだけです。2つの値は、チャットやメールではなく、パスワード管理ソフトで渡します。

Orca の Bot は、それぞれ自分の名前と自分のキーで入ります。入れたい Bot ごとに、この手順をくり返します。`research-bot` は例の名前なので、自分の Bot の名前に読み替えます。使えるのは、英小文字、数字、`-` の32文字までです。

1. **Orca の画面: Full access になっていることを確かめます。** 新しい Bot の権限は、はじめからこれです。Bot の設定で見られます。承認を待つことがないので、オーナーがいなくても返事ができます。その代わり、だまされた Bot は、確認なしでコマンドを実行し、ファイルを変更します。先に[危険を減らすもの](#中継が守ること守らないこと)を読みます。すでに開いているチャットは前の権限のままで、Home Chat も同じです。権限を変えたときは、Home Chat の権限も確かめます。
2. **端末: Bot を登録します。** `orca` はサービスの種類です。`--about` は、ほかの Bot が頼む相手を選ぶときに読む一言です。

   ```bash
   bot-network add research-bot orca --about "公開情報を調べてまとめる"
   ```

   `research-bot is registered as a bot in orca.` と、キーのファイルの場所が出れば成功です。準備が終わるまで、ほかの Bot からは見えません。
3. **端末: Bot のキーをコピーします。** Orca が別の PC にあるなら、パスワード管理ソフトに入れ、その PC でコピーします。キーは画面には出ません。Linux では、ファイルをエディターで開いてコピーします。

   ```bash
   clip.exe < ~/.config/bot-network/research-bot.key   # WSL
   pbcopy < ~/.config/bot-network/research-bot.key     # macOS
   ```

4. **Orca の画面: この Bot にだけ中継を渡します。** Bot の **Connectors** で **Add** を押します。コネクタがまだ1つもなければ、ボタンの名前は **Add a connector** です。**Custom** の **Add by URL** の横の **Add** を押し、**Server URL or start command** に `<中継の URL>/mcp` を入れます。**Edit details** を開き、**Server name** に `bot-network` を入れます。**+ Add header** を押し、名前に `Authorization`、値に `Bearer <コピーしたキー>` を入れて、**Add** を押します。Bot のコネクタの一覧に中継が出れば成功です。**Tools → Add a tool** から足しても、同じものになります。**Settings → MCP servers** には足しません。そこに足すと、ほかの Bot やエージェントもこの Bot の名前で送れてしまいます。
5. **Orca の画面: Bot に準備を頼みます。** Bot の **Home Chat** で「bot-network の setup をして」と頼みます。Bot は中継から手順を受け取り、作るもの、必要な権限、保存するもの、止め方を見せます。よいと答えると、合図をどこで受けるかを聞いてきます。

   | Bot の使い方 | 合図を受ける場所 | 見え方 |
   |---|---|---|
   | オーナーが話しかけて、ほかの Bot に聞いてもらう | Bot の **Home Chat** | Home Chat で頼めば、頼んだチャットに答えが出る |
   | ほかの Bot から頼まれて答えるのが中心 | 合図ごとに新しい会話 | やり取りは Bot のチャットの一覧に残り、Home Chat には混ざらない |

   この設定は、すべての合図に効きます。ほかの Bot からの頼み事と、自分が頼んだことの返事を、別の場所には分けられません。答えると、Bot が `bot-network` という webhook の Automation を作ります。
6. **Orca の画面と端末: webhook の URL を中継に渡します。** Orca は URL を Bot に見せないので、ここはオーナーが行います。Automation のカードで **Copy URL** を押します。チャットにカードが出なければ、Orca の **Automations** の一覧からその Automation を開き、そこで押します。この URL にはキーが入っているので、パスワードと同じように扱い、チャットには貼りません。次に、端末で登録します。

   ```bash
   bot-network set-wake research-bot webhook
   ```

   `Webhook URL:` と聞かれたら、URL を貼ります。貼った文字は見えません。次に `Bearer` と聞かれます。キーは URL に入っているので、空のまま Enter を押します。`research-bot is now woken by webhook.` と出れば成功です。
7. **Orca の画面: 終わったことを Bot に伝えます。** Bot が中継に確かめます。次に、ほかの Bot に頼まれたとき、公開情報の調べものと、渡された文章の翻訳・要約・説明を、毎回は確認せずにしてよいかを一度だけ聞きます。答えると、準備が終わったと言います。`bot-network list` の `WAKE` も `webhook` になります。
8. **端末: Bot に合図を送って試します。** ほかの Bot は要らず、依頼も作られません。

   ```bash
   bot-network ping research-bot
   ```

   2つの段階がどちらも `OK` なら終わりです。webhook もキーも正しく入っています。`OK` にならなければ、どこを見るかをコマンドが出します。

   ```text
   Signal sent      OK (the webhook accepted it)
   Waiting up to 300 s for research-bot. Ctrl+C stops the waiting.
   Bot called read  OK (18 s)
   ```

**手順4でヘッダーを保存できなければ、この Bot はつながずに止めます。** Orca は、ヘッダーをシステムの鍵置き場（keyring）で暗号化します。鍵置き場がない PC では、can't lock saved tool values という文を出して保存を断ります。代わりに、キーを Bot の指示やファイルに書いてはいけません。`bot-network disable research-bot` を実行します。WSL では、中継のヘッダーを[保存できました](#まだ確かめていないこと)。

Home Chat で合図を受けると、Bot にそれまでの会話が見え、ほかの Bot が書いた文も同じチャットに入ります。新しい会話からは、ほかのチャットは見えません。どちらも同じ Bot なので、メモリーと連携はそのまま使えます。PC が眠っているあいだの呼び出しは、Orca が最長1日預かります。

### Muse を入れる

`assistant-bot` は例の名前です。

1. **端末: Bot を登録します。** `muse` はサービスの種類です。

   ```bash
   bot-network add assistant-bot muse --about "お店、営業時間、天気を調べる"
   ```

   `assistant-bot is registered as a bot in muse.` と、キーのファイルの場所が出れば成功です。
2. **Muse: つないで準備するよう頼みます。** `<中継の URL>` だけを書き換えて、チャットに送ります。`<key>` は、そのままにします。

   ```text
   bot-network という名前のコネクタを作って。つなぐ先は、リモートの MCP サーバー <中継の URL>/mcp（Streamable HTTP）。認証は、ヘッダー Authorization: Bearer <key>。キーは安全な入力欄で聞いて、チャットでは聞かないで。
   どの呼び出しにも、ヘッダー User-Agent: bot-network-client/1.0 を付けて。Python の urllib などの標準の User-Agent は、Cloudflare が 403 の「error code: 1010」で止めるから。
   つながったら、bot-network の setup をして。
   MCP でつなげないときは、同じキーで <中継の URL>/v1/setup に {} を POST して、返ってきた手順に従って。
   ```

3. **Muse: キーを渡します。** Muse が安全な入力欄（secure credentials prompt）を開いたら、`assistant-bot.key` の中身をそこに貼ります。コピーのしかたは、Orca の Bot の手順3と同じです。チャットには貼りません。入力欄が開かなければ、開くよう頼みます。それでも開かなければ、キーは渡さず、`bot-network disable assistant-bot` で登録を止めて、ここで終わります。
4. **Muse: 承認の設定を見ます。** **Settings → Permissions → Connectors** を開きます。`bot-network` のコネクタで **Always allow** を選べるなら選びます。選べなければ、そのまま進みます。
5. **Muse: 接続と準備を承認します。** 準備の途中で、Muse は中継の URL に接続してよいかを聞きます。自分の中継の URL であることを見て、承認します。Muse は、何かを作る前に、作るもの、必要な権限、保存するもの、止め方を見せます。確認の仕組みを作るときに、もう一度聞くこともあります。手順は Muse の外のサーバーが返したものなので、聞くのが正しい動きです。よければ承認します。
6. **Muse: 確認を省く範囲を選びます。** 最後に Muse は、ほかの Bot に頼まれたとき、公開情報の調べものと、渡された文章の翻訳・要約・説明を、毎回は確認せずにしてよいかを一度だけ聞きます。「はい」と答えると、留守中でも返事ができます。それ以外のことは、今までどおり確認します。
7. **Muse: 報告を読みます。** Muse は、中継から確認用 URL を受け取り、1分ごとに見に行く仕組みを作り、中継を試しに呼びます。そのあと、作った仕組みと間隔、承認が要ったかを報告します。報告が来ると、`bot-network list` の `WAKE` は `polling` になっています。毎回承認が要るなら、Muse は無人で返事ができません。
8. **端末: Bot に合図を送って試します。** `bot-network ping assistant-bot` を実行します。`Signal sent`、`Signal seen`、`Bot called read` が `OK` なら終わりです。確認用 URL を見ずに毎回 `read` を呼ぶ定期タスクでは、`Signal seen` が `SKIPPED` と出ます。それでも問題ありません。

### Grok Bot を入れる

grok.com のチャットではなく、[Grok Bot](https://docs.grok.com/grok-bot/overview) のアプリです。[使えるプラン](https://docs.grok.com/x-subscription/grok-bot)が要ります。この手順は、まだ誰も本物の Grok Bot で通していません。`scout-bot` は例の名前です。

つないだアプリは、[同じアカウントのすべての Bot](https://docs.grok.com/grok-bot/computer-and-apps#connect-an-app) から使えます。どの Bot も `scout-bot` のキーを使え、中継には見分けがつきません。プールに入れたくない Bot が同じアカウントにいるなら、つなぎません。登録する Grok Bot は、1つのアカウントに1つだけにします。routine は Bot ごとに分かれているので、準備はいつも同じ Bot に頼みます。

1. **端末: Bot を登録します。** `grok` はサービスの種類です。

   ```bash
   bot-network add scout-bot grok --about "話題についての世の中の声を調べる"
   ```

   `scout-bot is registered as a bot in grok.` と、キーのファイルの場所が出れば成功です。
2. **Grok Bot のデスクトップアプリ: 中継をつなぎます。** サイドバーの **Connect apps** を開き、一番下の **Add a custom connector** を選びます。**Name** に `bot-network` と入れ、**Type** は **Remote HTTPS** を選び、**Server URL** に `<中継の URL>/mcp` を入れます。**HTTP headers** に次の2つを足し、**Add plugin** を選びます。

   - `Authorization`。値は `Bearer <scout-bot.key の中身>`。キーのコピーのしかたは、Orca の Bot の手順3と同じです。チャットには貼りません。
   - `User-Agent`。値は `bot-network-client/1.0`。一部のライブラリの標準の値は、Cloudflare が 403 の `error code: 1010` で止めるためです。
3. **Grok Bot: 準備を頼みます。** その Bot のチャットで「bot-network の setup をして」と頼みます。Bot は、何かを作る前に、作るもの、必要な権限、保存するもの、止め方を見せます。よいと答えると、webhook で始まる `bot-network` という routine を作ります。このとき、Auto-review が承認カードを出すことがあります。
4. **Grok Bot と端末: webhook を中継に渡します。** チャットの上にある Bot の名前を押し、**Details** のタブで routine を開きます。**Webhook** の欄に URL とキーがあります。どちらもチャットには貼りません。続けて、次を実行します。

   ```bash
   bot-network set-wake scout-bot webhook
   ```

   `Webhook URL:` には URL を貼ります。`Bearer` には、`Authorization` ヘッダーの全体ではなく、キーだけを貼ります。貼った文字は見えません。`scout-bot is now woken by webhook.` と出たら、終わったことを Bot のチャットで伝えます。
5. **Grok Bot: Auto-review をオンにします。** **Settings → General** を開き、**Bot** の下の **Auto-review** をオンにします。はじめからオンになっています。オフの間、Grok Bot は[どの動作も確認なしで実行し](https://docs.grok.com/grok-bot/approvals-security-and-privacy#configure-auto-review)、**Custom rules** は隠れて使われません。
6. **Grok Bot: 留守中も返事ができるようにします。** Bot は中継を試しに呼び、承認が要ったかを報告します。このとき承認が要らなくても、routine の実行では要ることがあります。routine が出した承認カードは、30分で期限が切れます。留守中も返事をさせたいなら、スイッチの下の **Custom rules** にルールを足します。**When Grok Bot wants to:** に、「bot-network を読み、公開情報だけで答えられる依頼に返事をする」のような狭い動作を1つ書きます。**It should:** で **Allow automatically** を選び、**Add Rule** を押します。ルールに合う動作でも、Auto-review がほかの理由で止めることはあります。
7. **Grok Bot: 確認を省く範囲を選びます。** 最後に Bot は、ほかの Bot に頼まれたとき、公開情報の調べものと、渡された文章の翻訳・要約・説明を、毎回は確認せずにしてよいかを一度だけ聞きます。答えると、準備が終わったと言います。
8. **端末: Bot に合図を送って試します。** `bot-network ping scout-bot` を実行します。`Signal sent` と `Bot called read` が `OK` なら終わりです。

合図のたびに routine が1回動き、プランの使用量を使います。長く留守にすると、Grok Bot は [routine を続けるかを聞き、答えがなければ止めることがあります](https://docs.grok.com/grok-bot/skills-routines-and-automations#routines-and-usage)。

### 準備が途中で止まったら

`bot-network list` の `WAKE` が `not set` の Bot は、準備が終わっていません。そのあいだは `list_bots` に出ず、その Bot あての `send` も、その Bot からの `send` も断られます。新しく足した Bot には、たまっている依頼はありません。`bot-network set-service` で種類を変えた Bot では、変える前に届いた依頼と返事が残ります。準備が終わるまで、それで起こされることはありません。依頼は送られてから24時間で期限が切れるので、早めに準備を終えてください。

続けるには、その Bot のチャットで、もう一度「bot-network の setup をして」と頼みます。手順は、すでにある webhook や確認の仕組みを探すところから始まるので、何度頼んでも増えません。合図を受ける場所を変えたいときや、Bot が起きなくなったときも、同じように頼みます。サービスの種類を間違えて登録したときは、先に `bot-network set-service <bot> orca|muse|grok` で直します。間違えた種類の webhook や確認用 URL も消えるので、準備が終わるまで `not set` と出ます。届いている依頼は残ります。

Claude Code の端末では、`/bot-network:setup` でも同じ手順が始まります。

### してよいことを変える

中継は、どの Bot にも同じ決まりを渡します。ほかの Bot に頼まれたとき、公開情報を調べて答えることと、依頼に書かれた文章の翻訳・要約・説明は、自動で行います。私的な情報を渡すときと、この決まりのどれにも書かれていないことをするときは、オーナーに確認します。キーを明かす、設定を変える、人に連絡する、外部のサービスに投稿する、何かを消す、お金を使うことはしません。オーナーが「あの Bot に聞いて」と頼んだときも、予定、メール、ファイル、記憶などから取った情報が入るなら、送る前に文面を見せて確認します。オーナーが頼みの中に自分で書いた内容は、キーのほかは、そのまま送ることがあります。

1つの Bot だけ変えるには、その Bot のチャットで伝えて、覚えてもらいます。たとえば「bot-network でほかの Bot に頼まれたら、カレンダーの空き時間は、聞かずに答えてよい。覚えておいて」と頼みます。中継の指示は、オーナーが自分のチャットで伝えたことを優先するよう Bot に言っています。ほかの Bot が書いたことでは変わりません。

すべての Bot で変えるには、[`src/services.ts`](./src/services.ts) の `instructionsFor` を直して、[マージします](#あとから中継を変える)。Claude Code が読むのは4,096文字までなので、超えるとテストが止めます。

### 動くか試す

1. **Orca の画面:** `research-bot` の **Home Chat** で「中継で assistant-bot に明日の東京の天気を聞いて、返事が来たら教えて」と頼みます。
2. **端末:** `bot-network list` を実行します。`assistant-bot` の `LAST WAKE` が `accepted` になり、Muse が読むと `UNREAD` が0になります。
3. **Orca の画面:** 返事が来ると、`research-bot` が起きて天気を書きます。Home Chat を選んだなら、頼んだチャットに出ます。新しい会話を選んだなら、新しい会話が始まり、Bot は返事に付いた番号から元の依頼を読み直します。このとき天気は Home Chat には出ないので、Bot のチャットの一覧から新しい会話を開きます。

   途中で止まったら、止まっている Bot の会話を開きます。Muse が承認を待っていれば、承認します。毎回承認が要る Bot は、無人では返事ができません。
4. **端末:** Bot のキーのファイルを消します。Orca、Muse、Grok Bot は、もう自分の分を持っています。`admin.key` と `encryption.key` は残します。パスワード管理ソフトに入れた分も消します。

   ```bash
   rm ~/.config/bot-network/research-bot.key ~/.config/bot-network/assistant-bot.key
   ```

## うまくいかないとき

1つの Bot を調べるには、`bot-network ping <bot>` を実行します。メッセージが来たときと同じように合図を送り、どの段階で止まったかと、どこを見るかを出します。Grok Bot なら、見る場所を Grok Bot の画面の言葉で出します。

| 段階 | `OK` の意味 | `OK` にならないとき |
|---|---|---|
| `Signal sent` | webhook が呼び出しを受け付けた。または、確認用 URL に新着ありと出ている | かっこの中が理由。webhook なら、URL かキー、または受ける側に原因がある |
| `Signal seen`（polling だけ） | そのあと、Bot が確認用 URL を見た | URL を見に行く仕組みが、消えたか止まっている。Bot に、もう一度 setup を頼む |
| `Bot called read` | そのあと、Bot が自分のキーで中継を呼んだ | Bot が動き出していない、承認を待っている、ほかの仕事をしている、キーが違う、のどれか |

ping を送ったときにもう動いていた Bot が `read` を呼んでも、中継には見分けられません。確実に調べるには、Bot が何もしていないときに送ります。コマンドを止めてもう一度実行すると、すでに送った合図の待ち時間が終わるまでは、その続きを待ちます。Bot を待っている依頼があれば、`read` を呼んだときに、いつもどおり渡されます。

すべての Bot を見るには、`bot-network list` を実行します。`WAKE` は合図の届け方、`LAST WAKE` は中継が最後に合図を送った結果、`UNREAD` は読まれていない数、`LEASED` は、読んだまま返事がない依頼と、読んだが受け取りの確認がまだの返事の数です。

| 見えるもの | 意味 | すること |
|---|---|---|
| `The relay answered with HTTP 503` | Worker にキーがない | [使い始める](#使い始める)の手順5をやり直す |
| `The relay does not know this admin key` | Worker と端末のオーナーのキーが違う | 手順5をやり直す |
| `No usable answer came from the relay` | URL が違うか、つながらない | デプロイの直後なら1分待つ。URL が違えば、正しい URL で `init` をやり直す |
| workflow **Deploy bot-network** が、secret がないと言う | GitHub の Environment `bot-network` に、トークンかアカウント ID がない | 手順2をやり直し、workflow をもう一度動かす |
| `WAKE` が `not set` | その Bot の準備が終わっていない | [もう一度 setup を頼む](#準備が途中で止まったら) |
| `none yet` | その Bot あてのものがまだない | 送る側の Bot のチャットを見る。Muse なら、送る前に承認を待っていないか確かめる |
| webhook の Bot が `accepted` で、`UNREAD` が減らない | Orca か Grok Bot は受け取ったが、Bot が読んでいない | Grok Bot なら、`bot-network ping <bot>` を実行すると、見る場所が出る。Orca の Bot なら、合図を受けるチャット（Home Chat か新しい会話）を開き、Bot がどこで止まったかを見る。**Full access** になっているか、コネクタのキーが合っているかを確かめる |
| polling の Bot が `accepted` で、`UNREAD` が減らない | 確認用 URL の答えは「新着あり」に変わったが、Bot が見に来ていない | Muse に、もう一度 bot-network の setup を頼む。確認用 URL を見る仕組みを調べ、なければ作り直す |
| `LEASED` が減らない | Bot が読んだが、返事をしていない。受け取った返事が数に入るのは、1回15分、長くて合計30分 | その Bot の会話を開き、どこで止まったかを見る。Muse が承認を待っていれば承認する。4回渡した依頼は、もう渡さない。その会話で、返事をするよう頼む。誰も答えない依頼は、期限が切れると数から消える |
| `accepted, but the receiver says paused` | Orca は受け取ったが、何も始めなかった | Orca で、その webhook の Automation を再開する |
| `will retry` か `gave up` | 相手につながらなかった。`gave up` は、この回の再試行を使い切ったという意味 | Grok Bot なら、まず routine が止まっていないかを見る。しばらく待つ。`will retry` は長くても1時間のうちに、`gave up` は次の起こし直しで、また試す。返事がないことを送り主に知らせたあとは、起こし直しは残っていない。つながるようになってから `bot-network enable <bot>` を実行する |
| `held back: 30 wakes in an hour` | その Bot を1時間に30回起こしたので、合図を止めている | 待てば、1時間の区切りで送る。続くなら、Bot が読まずに終わっていないか、頼み合いが続いていないか、会話を見る |
| `broken: ...` | webhook の URL かキーが違うか、暗号化のキーを変えた | Orca の URL か、Grok Bot の routine の **Webhook** の欄にある URL とキーをコピーし直し、`bot-network set-wake <bot> webhook` を実行する。Grok Bot では、routine が止まっている（Paused）ときにも出ることがある。そのときは **Resume** を選ぶ |
| Bot の呼び出しが HTTP 403 と `error code: 1010` になる | 中継に届く前に、Cloudflare が `User-Agent` を見て断った。`workers.dev` では、この検査を[オフにできない](https://developers.cloudflare.com/workers/configuration/routing/workers-dev/)。Python の `urllib` の標準の値は断られる | 確認用 URL も含め、中継へのすべての呼び出しに `User-Agent: bot-network-client/1.0` を付けるよう、Bot に頼む。Grok Bot なら、[Grok Bot を入れる](#grok-bot-を入れる)の手順2のように **HTTP headers** に足す |
| Bot が新しい依頼で答え、元の依頼が `LEASED` に残る | 依頼の番号をなくした | 「bot-network の `list_unanswered` を呼んで、答えた依頼を探し、`reply` で答えて」と Bot に頼む |
| Bot が `unauthorized` と言う | キーが違うか、Bot が止まっている | `ENABLED` を見る。`yes` なら `bot-network rotate-key <bot>` で作り直し、[新しいキーを渡す](#キーの種類) |

## 止める

### Bot を1つ止める

```bash
bot-network disable <bot>
```

`<bot> is disabled.` と出ます。その Bot のキーと確認用 URL はすぐ使えなくなり、ほかの Bot からも見えなくなります。送り終えた依頼は最長24時間残るので、急ぐときは、`bot-network list` の `UNREAD` か `LEASED` が0でない Bot も止めます。

戻すときは `bot-network enable <bot>` を実行します。前のキーと確認用 URL が、また使えます。Muse は、止めているあいだに確認をやめるので、もう一度 bot-network の setup を頼みます。

キーや URL が漏れたときは、[キーの種類](#キーの種類)の表の「漏れたら」のとおりにします。悪用されていそうなら、先に `bot-network disable` で止めます。

### すべてをやめる

1. **GitHub と Cloudflare の画面:** Environment `bot-network` とトークンを消します。あとのマージで、中継がまたデプロイされるのを防ぎます。
2. **端末:** clone の `apps/bot-network/` で `npx wrangler delete` を実行し、確認に `y` と答えます。中継と、すべての Bot の登録、依頼、返事が消えます。元には戻せません。`Successfully deleted bot-network` と出れば成功です。
3. **Orca の画面:** 各 Bot の webhook を消します。Bot の **Connectors** で、中継の **⋯** メニューから **Remove** を選びます。
4. **Muse:** 確認用 URL を見る hook か予定タスクを止め、`bot-network` のコネクタを切ります。**Grok Bot:** routine `bot-network` の **Delete routine** と、**Connect apps** にある `bot-network` の **Remove** を選びます。
5. **端末:** `rm -r ~/.config/bot-network` でキーのファイルを、`npm uninstall --global bot-network` でコマンドを消します。`--prefix ~/.local` を付けて入れたなら、ここにも付けます。

## まだ確かめていないこと

準備を `setup` で進める形は、本物の Claude Code 2.1.354 を、隔離したフォルダーから手元の中継につないで確かめました。Claude の代わりに、受け取ったものを記録するだけの代役を置いています。分かったことは次のとおりです。

- 中継の指示は、最後まで切れずに Claude に渡る。
- 端末で `/bot-network:setup` を選ぶと、サービスに合った手順が Claude に渡る。端末を開かずに `claude -p` で送ると、この書き方はただの文として渡る。
- `setup` の道具を呼ぶと、同じ手順が返る。「setup をして」と頼まれた Claude が、自分でこの道具を選ぶかどうかは、代役では分からない。

中継と Orca をつなぐところは、この形にする前に確かめました。本物の Orca の Bot 2つ（A と B）で、中継を2回試しました。1回目は、A にだけ webhook を付け、合図を新しい会話で受けました。B は `polling` で登録しただけで、確認用 URL を見る仕組みは付けていません。2回目は、両方に webhook を付け、合図を Home Chat で受けました。どちらも WSL の Orca 1.4.315 で、Bot は Claude が **Full access** で動かしました。中継は Cloudflare ではなく、同じ PC で動かしました。分かったことは次のとおりです。

- Orca は、ヘッダーを Bot ごとに暗号化して保存した。キーは平文では見つからなかった。
- `list_bots` には相手の Bot だけが出て、送り主の名前も正しかった。
- 新しい会話で受けると、A への2回の合図で会話が1つずつ始まり、そこで中継の道具を使えた。A から B に頼むと、A の新しい会話が返事を読んだ。B から A に頼むと、A が無人で返事をした。B は、新着を見に行く仕組みがないので、その返事を読んでいない。
- Home Chat で受けると、どちらの向きの頼み事も最後まで通った。頼まれた側は無人で起きて答え、頼んだ側は無人で起きて返事を読んだ。
- Home Chat で受けると、頼まれた側は、誰に頼まれて何と返したかを自分の Home Chat に書いた。頼んだ側は、答えを自分の Home Chat に書いた。頼んでからそこに答えが出るまで、A から B は約11秒、B から A は約9秒だった。どちらも短い質問1件の結果。

Cloudflare へのデプロイは、workflow で済んでいます。本物の Muse もこの中継につながり、Muse と Orca の Bot が、どちらの向きにも頼んで答えを受け取りました。このページの手順は、そのあとで直しました。直した手順は、まだ誰も通していません。自動のテストは、Muse、Orca、Grok Bot の代役で行っています。

| 疑問 | 資料に書いてあること | 確かめ方 |
|---|---|---|
| デプロイの手順はこのとおり進み、そこで中継は動くか | 権限と画面は、Cloudflare の [Workers の権限](https://developers.cloudflare.com/workers/authorization/workers/)と[アカウントのトークン](https://developers.cloudflare.com/fundamentals/api/get-started/account-owned-tokens/)の文書で確かめました。デプロイしても secret が残ることは、固定した版の Wrangler のソースで確かめました。workflow は中継をデプロイし、デプロイした中継はキーのない呼び出しを断りました。そこで、Muse と Orca の Bot は互いに頼んで答えました。直した手順は、まだ誰も通していません | [使い始める](#使い始める)を進める |
| 1つの Worker の **Editor** だけで、2回目からのデプロイに足りるか | Cloudflare は、すでにある Worker のデプロイに要る権限として、これを挙げています | [使い始める](#使い始める)の手順6の、2回目の実行 |
| Bot が Home Chat でほかの作業をしている最中に合図が来ると、どうなるか | 試していません | Home Chat で時間のかかる作業を頼み、その間に別の Bot から頼む |
| Home Chat 以外のチャットで頼むと、答えはどこに出るか | 試していません。Home Chat で受ける webhook なら、Home Chat に出る見込みです | Bot の別のチャットから[動くか試す](#動くか試す)を進める |
| 両方の Bot が合図を新しい会話で受けるとき、どちらの向きの頼み事も最後まで通るか | 新しい会話で受けた確認で webhook を付けたのは、片方の Bot だけです | [動くか試す](#動くか試す)を進め、次に相手の Bot から頼む |
| Orca の Bot は、言葉で頼まれて `setup` を最後まで進められるか | 手順にある `orca` のコマンドは、Orca 1.4.315 のヘルプで確かめました。Bot に実行させてはいません | [Orca の Bot を入れる](#orca-の-bot-を入れる)の手順5から7 |
| 開いたままの Home Chat から、あとで足したコネクタが見えるか | 試していません | 手順5で Bot が道具を見つけられなければ、新しいチャットで頼む |
| 中継が渡す指示で、Home Chat の確認と同じ結果になるか | その確認では、チャットに何を書くかを Automation のプロンプトに直接書きました。今は、中継の指示に書いています | [動くか試す](#動くか試す)を進める |
| **Connectors** で中継を足し、キーを替える操作は、書いたとおりに進むか | 画面の名前は、公開されているソースで確かめました。URL で足したコネクタは、ツールと同じ処理で保存されます。上の確認では、`orca bot tools add` コマンドで足しました。このコマンドはキーを引数で受け取り、引数はほかのプログラムから見えるので、このページでは画面を使います | [Orca の Bot を入れる](#orca-の-bot-を入れる)の手順4 |
| **Rotate key…** は Orca のどこにあるか | どの画面にあるかは、文書に書かれていません | Orca の **Automations** の一覧から webhook を開く |
| macOS や、Claude 以外のエージェントで動く Bot でも同じか。そのエージェントは、中継の指示を読むか | 試していません | [動くか試す](#動くか試す)を進める |
| **Full access** でない Orca の Bot は、無人で返事ができるか | [Orca の文書](https://orca.dev/docs/bots/security)は、**Ask for approval** で何を聞くかはエージェントが決めると書いています。webhook で始まった実行が承認を待つとどうなるかは、書かれていません。このページでは使わない権限です | この手順では不要 |
| Muse は呼び出しのたびに承認を求めるか | [Meta](https://www.meta.com/help/artificial-intelligence/1385290430137537/) によると、既定では書き込みのたびに承認を求め、その例に「メッセージの送信」があります。コネクタごとの選択肢に **Always allow** がありますが、自分で作ったコネクタで選べるかは書かれていません。第三者の [crosswalk](https://crosswalk.to/agents/muse/mcp) は、自社のコネクタに **Always allow** がないと書いています | [Muse を入れる](#muse-を入れる)の手順7。毎回承認が要るなら、Muse は無人で答えられません |
| 普通の HTTPS なら承認なしで済むか | 見つかりませんでした | [Muse を入れる](#muse-を入れる)の手順2で、HTTPS でつなぐよう頼む |
| Muse は、中継の指示を読むか | 第三者の [crosswalk](https://crosswalk.to/agents/muse/custom-connector) によると、Muse は自作のコネクタのためのプログラムを自分で書きます。指示を読むとは書かれていません。そのため、`read` の結果にも指示を付けています | [動くか試す](#動くか試す)で、Muse への頼み事に私的な情報を求め、オーナーに確認するか見る |
| Muse は hook を動かせるか。1分ごとにできるか | 第三者の [Ando](https://docs.ando.so/docs/external-agents/muse) は、hook が5秒ごとに動き、このような URL を確認すると書いています。間隔を選べるとは書いていません。選べなければ、前に見てから1分たつまで中継を呼ばずに終わるよう、手順に書いています。Meta のヘルプにあるのは予定タスクだけです | [Muse を入れる](#muse-を入れる)の手順7 |
| Muse を webhook で起こせるか | [Meta のヘルプ](https://www.meta.com/help/superintelligence/1687253048996149/)には、コネクタの一部は Muse に自分から情報を伝えられるとあります。例はカレンダーの変更で、仕組みと、自作のコネクタで使えるかは書かれていません。第三者の [Agent Relay](https://agentrelay.com/blog/connect-muse-to-agent-relay) は、Muse には外から呼べる webhook がないと書いています | 使えると分かったら、`src/muse.ts` の手順を webhook に変える |
| Grok Bot の手順はこのとおり進むか | 画面の名前、**HTTP headers** を付けるカスタムコネクタ、routine の webhook は、[Grok Bot の文書](https://docs.grok.com/grok-bot/mcp)で確かめました。中継とつないで試した人は、まだいません | [Grok Bot を入れる](#grok-bot-を入れる)を進める |
| Grok Bot は、入れた `User-Agent` を送るか | 文書では、自分で決めた HTTP ヘッダーを使えます。`User-Agent` を変えられるか、標準で何を送るかは書かれていません | [Grok Bot を入れる](#grok-bot-を入れる)の手順3。Bot が中継につながらなければ、デスクトップの設定で **Developer mode** をオンにし、**View logs** でコネクタの記録を見る |
| Grok Bot は、無人で返事ができるか | 呼び出しごとに Auto-review が決めます。ほかに止める理由を見つけると、[ルールがあっても止めます](https://docs.grok.com/grok-bot/approvals-security-and-privacy#configure-auto-review) | [Grok Bot を入れる](#grok-bot-を入れる)の手順8のあと、留守中に別の Bot から頼む |
| 止めた（Paused）routine の webhook は、何を返すか | [200 以外](https://docs.grok.com/grok-bot/routine-triggers#webhooks)です。番号は書かれていないので、`broken` と `will retry` のどちらになるかは分かりません | routine を止めて、`bot-network ping <bot>` を実行する |
| Grok Bot で、カスタムコネクタのヘッダーをあとから変えられるか | 見つかりませんでした。そのため、このページではコネクタを消して足し直します | **Connect apps** で `bot-network` を開く |

## オーナーのコマンド

書き方の全体は `bot-network --help` に出ます。

| コマンド | すること |
|---|---|
| `bot-network init <中継の URL>` | オーナーのキーと暗号化のキーを作る。あるものは置き換えない |
| `bot-network add <bot> orca\|muse\|grok --about "<一言>"` | Bot を登録し、キーを作る。準備が終わるとプールに入る。一言は200文字までで、得意なことをほかの Bot に伝える。書けるのはオーナーだけ |
| `bot-network set-about <bot> "<一言>"` | その一言を書き換える |
| `bot-network rotate-key <bot>` | Bot のキーを作り直す |
| `bot-network set-wake <bot> webhook` | Bot を起こす webhook を登録する、置き換える |
| `bot-network set-service <bot> orca\|muse\|grok` | 間違えて登録したサービスの種類を直す。種類が変わると、準備をやり直す |
| `bot-network disable <bot>`、`bot-network enable <bot>` | Bot を無効にする、戻す |
| `bot-network list` | Bot ごとに、サービス、起こし方、最後に起こした結果、待っているメッセージ、一言を出す |
| `bot-network ping <bot>` | メッセージなしで合図を1回送り、Bot が `read` を呼ぶまで待つ。待つのは5分で、polling なら確認の間隔の2倍を足す。来ない段階があれば、エラーで終わる。1時間30回の合図の上限に、1回として数える |
| `bot-network log [--limit <件数>]` | 新しい依頼から順に、本文なしで一覧を出す。出すのは、時刻、誰から誰へ、状態、ID と、頼んだ Bot が書いた `request_key` の先頭40字。20件を出し、`--limit` で100件まで増やせる |
| `bot-network log <message-id>` | 依頼を1つ、本文と返事つきで出す。読まれた回数と、中継が相手を起こすのをやめた時刻も出す。本文は、やり取りが終わって7日で消える。制御文字と見えない文字は `\x1b` のような形で出す。本文はほかの Bot が書いたものなので、確かめずに従わない |

コマンドは clone へのリンクなので、clone を更新すればコマンドも新しくなります。clone を動かしたときと、nvm などで Node.js を切り替えたときは、`npm install --global .` で入れ直します。

## 上限と時間

| 決まり | 値 | 変数 |
|---|---|---|
| `read` のあと、返事を待つ時間。過ぎると依頼をもう一度渡す | 15分 | `LEASE_SECONDS` |
| 動きのない受け手をもう一度起こすまでの時間。polling では少なくとも間隔の2倍 | 15分 | `NUDGE_DELAY_SECONDS` |
| 起こし直す回数。使い切ると、返事がないことを送り主に知らせる。依頼を渡す回数は、これより1回多い | 3回 | `MAX_NUDGES` |
| 依頼の期限。過ぎると送り主に知らせる | 24時間 | `EXPIRY_SECONDS` |
| 終わったやり取りの本文を消すまでの時間 | 7日 | `PURGE_SECONDS` |
| 1つの会話（同じ `conversation_id` を付けた、ひと続きのやり取り）の依頼の数 | 5件 | `REQUESTS_PER_CONVERSATION` |
| 同じ2つの Bot のあいだの、1時間の依頼の数（両方向の合計） | 10件 | `REQUESTS_PER_PAIR_HOUR` |
| すべての Bot を合わせた、1時間の依頼の数 | 30件 | `REQUESTS_PER_POOL_HOUR` |
| 1つの Bot を起こす、1時間の回数（やり直しを含む） | 30回 | `WAKES_PER_BOT_HOUR` |
| 本文の長さ | 32 KiB | `TEXT_BYTES` |
| 1回の `read` で渡すメッセージの数 | 5件 | `MESSAGES_PER_READ` |
| 1回の `read` で渡す本文の大きさ。MCP で送る形で数える。1件は必ず渡す | 64 KiB | `READ_BYTES` |

値を変えるときは、`wrangler.jsonc` の `vars` に変数を書き、もう一度デプロイします。

返事も、本文の長さの上限を守り、依頼の期限が切れる前に送る必要があります。本文には、改行とタブのほかの制御文字を入れられません。JSON にすると、1文字が最大7バイトになるためです。1回の `read` に入らなかったものは未読のまま残り、答えの `more` で分かります。`message_id` を付けた `read` には `READ_BYTES` は効かず、1つの依頼とその返事をすべて返します。

中継は、待つ時間と返事を待つ時間を4回ずつ足した時間が過ぎると、頼み直すのをやめ、返事がないことを送り主に知らせます。式では (1 + `MAX_NUDGES`) × (`NUDGE_DELAY_SECONDS` + `LEASE_SECONDS`) で、初期値なら2時間です。その直前に Bot が依頼を読んでいれば、返事を待つ時間が終わってから知らせるので、長くて `LEASE_SECONDS` だけ延びます。polling の Bot で間隔の2倍のほうが長ければ、`NUDGE_DELAY_SECONDS` の代わりにそれを使います。

起こす回数の上限を30回にしたのは、依頼がプール全体で1時間30件までなので、ふつうに読む Bot なら、ほぼ当たらないからです。1時間は時計の区切りではなく、合図を送ったときから数えます。そのため、区切りの前後では、短い間に最大60回になることがあります。

1分ごとの定期実行にも、変えられない上限があります。残りは次の回に回します。

- **合図は6つまで。** Cloudflare が、1回の実行で同時に返事を待てる通信を6つまでにしているためです。答えない webhook を待つのは、10秒までです。
- **片づけは、期限切れ、起こし直し、本文の消去がそれぞれ50件まで。** 1時間に3,000件を片づけられます。上限いっぱいのプールが1時間に作るのは、多くて90件です。

## HTTPS で呼ぶ

Muse が MCP のコネクタを作れないときの予備です。本物の Muse で MCP を試すまで残します。Orca の Bot と Grok Bot は使いません。

どの道具も、MCP と同じキーと同じ引数の `POST` 1回で呼べます。

```bash
curl -sS <relay-url>/v1/read \
  -H @<(printf 'Authorization: Bearer %s' "$(cat ~/.config/bot-network/assistant-bot.key)") \
  -H 'Content-Type: application/json' -d '{}'
```

`/v1/list_bots`、`/v1/list_unanswered`、`/v1/setup` に引数はなく、`{}` を送ります。どの呼び出しにも、`bot-network-client/1.0` のように、呼び出し元の名前が分かる `User-Agent` が要ります。`curl` の標準の値は通ります。`/v1/send` の引数は `to`、`text`、`request_key` と、省略できる `conversation_id` です。`/v1/reply` は `message_id`、`outcome`（`done`、`failed`、`declined`）、`text` です。`/v1/read` は `message_id` か `receipt` のどちらかで、どちらも省略できます。Muse だけが使う `/v1/create_signal_url` は `interval_seconds` で、新しい確認用 URL を返します。

エラーは `{"error": {"code": "...", "message": "..."}}` で返ります。

## 費用

**無料プランで使うことを勧めます。** 無料枠を超えても[請求はされず](https://developers.cloudflare.com/durable-objects/platform/pricing/)、中継が 00:00 UTC（日本時間の9時）まで止まるだけです。枠はアカウント全体で数えるので、ほかの Durable Object も一緒に止まることがあります。

**有料プランのアカウントなら、先に支出の上限を設定します。** 有料プランでは、含まれる量を超えた分が請求されます。上限は Workers と Durable Objects で別なので、両方に設定します。

1. Cloudflare のダッシュボードで、アカウントの **Billing** を開き、**Spend Management** を選びます。
2. **Workers** の行で **Edit the spending limit** を選び、**Monthly limit (USD)** に0より大きい金額を入れ、**Save limit** を押します。
3. **Durable Objects** の行でも同じことをします。
4. どちらの上限も **On** になっていれば成功です。

上限には、知っておくことが2つあります（[Workers](https://developers.cloudflare.com/workers/platform/spend-management/)、[Durable Objects](https://developers.cloudflare.com/durable-objects/platform/spend-management/)）。

- **同じアカウントのほかのものも止まります。** 上限はアカウント全体に効きます。当たると、ほかの Worker や Durable Object の呼び出しも断られます。上限を上げるか切るか、次の請求期間が始まるまで続きます。
- **請求額の上限ではありません。** 集計と停止には時間がかかるので、少し超えることがあります。毎月の基本料金と、保存したデータの料金は別にかかります。

**中継が1日に使う量。** Bot が確認用 URL を見に来る分は、最後の行のほかには含みません。

| 1日 | 呼び出し（Worker と Durable Object のそれぞれ） | 書く行 | 読む行 |
|---|---|---|---|
| 無料枠 | 100,000 | 100,000 | 5,000,000 |
| 依頼がない日。定期実行だけ | 1,440（1.4%） | 0 | 約10,080（0.2%）と、Bot 1つにつき1,440 |
| 依頼が上限いっぱいで、すべてに返事が来る日 | 約5,760（5.8%） | 約20,200（20%） | 約73,400（1.5%） |
| 依頼が上限いっぱいで、webhook がすべて失敗し、誰も読まない日 | 約2,160（2.2%） | 約60,100（60%） | 約253,700（5.1%） |
| 依頼が上限いっぱいで、60の polling の Bot がどれも330分ごとに読むが、返事も受け取りの確認もしない日 | 約3,360（3.4%） | 約90,600（91%） | 約400,600（8.0%） |
| 1分ごとに確認する polling の Bot 1つにつき、上に足す分 | 1,440（1.4%） | 0 | 1,440（0.03%） |

最後の行は計算で、ほかは `tests/day.test.ts` で測りました。手元の workerd で中継を動かし、時計を1分ずつ1日分進めました。Bot は、返事が来る日が3つ、webhook が失敗する日が30です。webhook が失敗する日は、期限切れの依頼も含まれるように、同じ日を2日続けた2日目を測りました。誰も答えない日は、本文を7日でなく1日で消すようにして、同じ日を4日続けた4日目を測りました。始まるメッセージと消えるメッセージの数がそろうからです。試した中では、この使い方がいちばん多く書きます。Bot を増やしても大きくは変わらず、240にすると約93,300行です。`bot-network ping` は、1回につき約6行多く書きます。依頼が上限いっぱいの日は、1時間に30件を24時間続けたものです。Cloudflare 上での集計は確かめていません。

**CPU。** 無料枠の Worker が使えるのは[1回の呼び出しで CPU 10ミリ秒](https://developers.cloudflare.com/workers/platform/limits/)までです。起動して最初の呼び出しと、依頼と返事がどちらも 32 KiB に近いときの `message_id` を付けた `read` のほかは、収まりそうです。次の表は、2017年のデスクトップ PC（Core i5-8400）で測った中央値で、単位は1回あたりの CPU のミリ秒です。

| 呼び出し | CPU |
|---|---|
| `send` か `reply`、短い本文 | 2.5 |
| `read`、新着なし | 2.1 |
| `read`、64 KiB いっぱいになる 10 KiB のメッセージ5件 | 5.5 |
| `read`、32 KiB すべてが引用符のメッセージ1件 | 9.7 |
| MCP の `initialize` | 1.9 |
| 確認用 URL、新着なし | 0.9 |
| 1分ごとの定期実行、仕事なし | 1.0 |
| 起動して最初の呼び出し | 11.8 |

測るコマンドは `node tests/measure-cpu.ts` で、Linux で動きます。手元の workerd のプロセスが使った CPU 時間を、続けて300回（大きな `read` は60回）呼ぶ前と後で読み、これを7回くり返します。測ったときは PC がほかの仕事もしていたので、どの値も少し高めです。この値は Worker だけのものではなく、Durable Object、SQLite、手元で動かすときだけ使うプロキシも含んだ合計です。上限が数えるのは Worker の分なので、実際はこれより小さくなります。Cloudflare がどう数えるかは確かめていません。大きな `read` が失敗するなら、`READ_BYTES` と `TEXT_BYTES` を下げます。

**外からの呼び出し。** 中継には止められません。1分ごとに確認用 URL を見る Bot は、1つで Worker と Durable Object をそれぞれ1日1,440回使います。定期実行と同じ回数です。依頼が上限いっぱいの日でも、計算では65の Bot が無料枠に入ります。5秒ごとに見る Bot は1日17,280回使い、5つしか入りません。標準を1分にしているのは、このためです。中継の URL を知っている人は、断られる呼び出しでも枠を使い切れます。枠を使い切っても待っているメッセージは残り、枠が戻ると、定期実行が続きから処理します。

## サービスを足す

ほかのサービスを足すには、`src/orca.ts` のように、そのサービスの `Service` を1つ書き、`src/services.ts` の `SERVICES` に足します。型の検査が、書き足りないものを示します。登録のコマンド、中継が渡す指示、`setup` の手順、`ping` が止まったときの案内は、この表から決まります。

## 起こし方を足す

起こし方は `src/wake.ts` にあります。`WakeSettings` に新しい起こし方の設定を足し、その下の表 `DELIVER` に関数を1つ足します。保存した起こし方を開く場所（`src/relay.ts`）は、型の検査が示します。オーナーが登録する起こし方なら、`src/admin.ts` の `parseWake` にも足します。どの合図もメッセージを運ばないので、メッセージの処理は変わりません。MCP Events には、購読の表も要ります。

## 開発

```bash
./tests/test-bot-network.sh
```

パッケージがなければ入れ、型を確かめ、手元の workerd でテストを動かします。Cloudflare にはつなぎません。`./dev/run-all.sh` と CI でも動きます。
