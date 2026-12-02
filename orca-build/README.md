# orca-build

Orca のリポジトリと AI セッションを VS Code のサイドバーに並べる拡張機能。

Activity Bar の「Orca Build」を開くと、Orca に登録したリポジトリと、その下にワーカーの作業（worktree と会話）が並ぶ。セッションを押すと、その worktree のフォルダを VS Code で開く。

ゲーミング PC（WSL）で動く VS Code サーバーに入れて、MacBook から Remote Tunnels でつないで使う前提の workspace 拡張機能（`extensionKind: ["workspace"]`）。マーケットプレイスには出さない。

## 画面

Grok Build（旧 Cursor の Cloud Agent）の左サイドバーの Repositories をお手本にした、平らな一覧（WebviewView）。

```
ORCA BUILD: REPOSITORIES                    ⟳
 🗀  pstack-out-of-tree
 •   Poteto mode task                      1d
 •   trial-linux-verify-pr30               1d
 🗀  orca-build
 ◌   Vscode extension orca sidebar        46m   ← 今のウィンドウで開いている worktree は塗られる
```

- リポジトリ行: 線のフォルダアイコン（codicon `folder`）＋名前。`orca repo list --json` の順。
- セッション行: 印＋題名、右端に最終活動からの経過（`now` / `5m` / `3h` / `2d`）。`orca worktree ps --json` のうち、そのリポジトリの AI セッションを新しく動いた順に、リポジトリ行の直後に並べる。開閉や字下げはなく、印はフォルダアイコンと同じ列に並ぶ。
- 行の印:

| 印 | 意味 | 判定（`orca worktree ps --json` の行） |
|---|---|---|
| 回転するアイコン（codicon `loading`） | 動作中 | `status === "working"`、または `agents[].state` のどれかが `"working"` |
| 青い点 | 未読 | 動作中でなく `unread === true` |
| 灰色の点 | 終了 | それ以外（`status` が `inactive` / `done`、エージェントが `done` か無し） |

- 出さないもの: Bot のホーム（`botHome: true`。`~/.orca/bots` 配下の `folder-workspace`）、アーカイブ済み（`isArchived`）、別ホストのもの（`hostId` が `local` 以外）、エージェントのいない本体のチェックアウト（`isMainWorktree` で `agents` が空）。
- 行にマウスを載せると、ブランチ・場所・最後の依頼・最後の返事がツールチップに出る。
- 色・フォント・大きさは VS Code のテーマ変数（`--vscode-*`）に従う。ライトテーマでも読める。

## 操作

- セッションをクリック: その worktree を開く。既定は今のウィンドウで開き直す（設定 `orcaBuild.openIn`）。
- キーボード: ↑↓ で行を移動、Home / End で先頭・末尾、Enter（または Space）でセッションを開く。
- 右クリック: 「Open in This Window」「Open in New Window」「Add Folder to Workspace」（マルチルートに足す）。リポジトリの行でも使え、本体のチェックアウトを開く。
- 右上の ⟳: 今すぐ読み直す。

開く URI: 拡張機能は `file://<worktree のパス>` を `vscode.openFolder` に渡す。トンネル接続中、この拡張機能はリモートの拡張機能ホスト（`--transformURIs` 付きで起動される）で動き、VS Code が外へ出す `file://` を今の接続先の `vscode-remote://<authority><パス>`（例: `vscode-remote://tunnel+gaming-pc/home/...`）に書き換える。逆に入ってくる `vscode-remote://` は `file://` に書き換えられるので、拡張機能からは authority が見えない。結果として、ウィンドウには今の接続先を引き継いだ `vscode-remote://` の URI が届き、ローカルでは `file://` のまま開く。

## 設定

| 設定 | 既定 | 説明 |
|---|---|---|
| `orcaBuild.orcaPath` | `orca` | `orca` コマンドの場所。既定のまま PATH に無いときは `~/.config/orca/cli/bin/orca` も試す。見つからないときはビューに案内が出る。マシン単位の設定（リモートでは「Remote」タブで設定する） |
| `orcaBuild.refreshIntervalSeconds` | `5` | ビューが見えている間、何秒ごとに読み直すか。`0` で自動更新しない |
| `orcaBuild.openIn` | `sameWindow` | クリックで開くウィンドウ。`sameWindow` / `newWindow` |

## ゲーミング PC の VS Code サーバーに入れる

1. `.vsix` を作る（WSL 上で）:

   ```sh
   npm ci
   npm run package   # → orca-build.vsix
   ```

   GitHub Actions の CI の成果物（`orca-build-vsix`）からも取れる。

2. 入れる。どちらか:
   - MacBook の VS Code でトンネルにつないだ状態で、拡張機能ビューの「…」→「Install from VSIX...」→ WSL 上の `orca-build.vsix` を選ぶ。リモート側（`SSH/Tunnel: …` の欄）に入る。
   - WSL のターミナル（トンネルにつないだ VS Code の統合ターミナルなど）で:

     ```sh
     code --install-extension ./orca-build.vsix
     ```

     リモートの統合ターミナルでは `code` がリモートの VS Code サーバーを指すので、そのサーバーに入る。

3. ウィンドウを再読み込み（「Developer: Reload Window」）。Activity Bar に Orca Build が出る。

更新は同じ手順で上書きする。消すときは拡張機能ビューから Uninstall。

`orca` が見つからないと出たら、WSL で `which orca` の結果を `orcaBuild.orcaPath` に入れる。

## 開発

```sh
npm ci
npm run typecheck          # 型チェック（src・単体テスト・統合テスト）
npm run lint               # ESLint
npm test                   # 単体テスト（JSON のパース、行の組み立て、読み直し、HTML の CSP、URI、CLI 呼び出し）
npm run test:integration   # VS Code を落として拡張機能ホストで動かす（画面が無い環境では xvfb-run -a を前に付ける）
npm run package            # orca-build.vsix を作る
```

統合テストは `test/fixtures` の JSON を出す偽の `orca` を使い、本物の Orca には触らない。

構成:

- `src/model.ts` — `orca` の JSON のパース、印の判定、ツリーの組み立て（`vscode` に依存しない）
- `src/rows.ts` — サイドバーに出す平らな行の組み立て（`vscode` に依存しない）
- `src/store.ts` — `orca` を読み直し、変わったときだけ知らせる（`vscode` に依存しない）
- `src/html.ts` — Webview の HTML（CSP と nonce）
- `src/uri.ts` — 開くフォルダの URI の組み立て（`vscode` に依存しない）
- `src/orca.ts` — `orca` コマンドの実行
- `src/view.ts` — WebviewViewProvider
- `src/webview/main.ts` — Webview の中で行を描き、マウス・キーボードを扱う（`media/sidebar.css` と合わせて dist に入る）
- `src/extension.ts` — 起動、定期更新、コマンド

Webview は CSP で `default-src 'none'`、スクリプトは nonce 付きの `dist/webview.js` だけ、スタイルとフォントは拡張機能の中のもの（同梱した `@vscode/codicons`）だけを読む。外部の CDN は使わない。
