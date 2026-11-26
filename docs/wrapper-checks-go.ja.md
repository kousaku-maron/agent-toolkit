# Go のコードに対する wrapper チェック

> [English (`wrapper-checks-go.md`)](./wrapper-checks-go.md) | **日本語 (`wrapper-checks-go.ja.md`)**

このガイドは、Go のコードに対するチェック（overlay テスト、型や AST が要る構造のルール）を書く・直すときに読みます。終了コード 75 と `guardrail_diff_matches` はどの言語のチェックにも当てはまります。説明は README の [wrapper のチェックを書く](../README.ja.md#wrapper-のチェックを書く) 節にあり、このガイドでは Go のチェックでの使い方を示します。

ここでは、sh チェックで足りる場面、wrapper が持つ Go のテストを `go test -overlay` で製品のパッケージに足して走らせる方法、その結果を `guardrail-runner.sh` に伝える方法を扱います。

## sh チェックと overlay テストを使い分ける

| 確かめたいこと | 書くもの |
|---|---|
| 差分の文字列（禁止された呼び出し、文言、命名、migration の書き方） | scope 1 か 2 の sh チェック。差分は `guardrail_diff_matches` で調べ、1件ずつ例外を認めるなら `guardrail_finding` を使う。 |
| 本物のコードと型でしか分からない挙動（状態遷移、冪等性、パッケージ間の契約） | scope 4 の overlay テスト。テストファイルは wrapper に置き、走っている間だけ製品のパッケージに入れてコンパイルする。 |
| 構造のルール（ルート登録、import の境界、クエリが書き込むテーブル） | 型や AST が要るなら overlay テスト。正規表現で足りるなら sh チェック。 |
| まだ一部のブランチにしかない製品コードが前提 | どちらでも、`./guardrails/exceptions.yaml` に `requires` を書く。 |

## overlay テストが走る時を知っておく

wrapper はチームのリポジトリにファイルを足さないので、overlay テストはチームの CI では走りません。走るのは、オーナーかエージェントが wrapper から `./scripts/guardrail-runner.sh` を実行したときだけです。wrapper のルールはコミット前ごとの実行を求め、PreToolUse ゲートは `git push` と `gh pr create` の前に実行します。

そのため、チームの誰かが不変条件を壊しても、オーナーが次に runner を走らせるまで誰も気づきません。overlay テストはチームの PR を止めません。チームに持ってほしい不変条件は、`./guardrails/team-proposals.md` にチームのテストとして提案し、壊したコードで落ちることを示した overlay テストを根拠に使ってください。

データベースのコンテナを起動するような重いテストは、そのテストが見るコードに差分が触れたときだけ走らせます。

## 3つの結果を返す

`guardrail-runner.sh` は各チェックの終了コードを読みます。

| 終了コード | 意味 | runner の扱い |
|---|---|---|
| `0` | チェックが走って通った。 | PASS |
| `75` | このマシンではチェックを走らせられなかった（`go` がない、Docker がない、モジュールを取りに行くネットワークがない）。 | 未確認（not checked）。PASS とも requires の SKIP とも別に数え、出力の最後の数行と一緒に WARN で出す。`--fail-unchecked` か `GUARDRAIL_FAIL_UNCHECKED=1` で FAIL にする。 |
| それ以外 | チェックが失敗した。 | FAIL |

`75` を返すのは環境が足りないときだけです。テストが落ちたときや、wrapper のテストがコンパイルできなくなったときに `75` を返さないでください。`75` は `sysexits.h` の `EX_TEMPFAIL` です。既存のチェックが『失敗』の意味で `3` を返しているため、runner は `3` を使いません。

`set -e` の下では、失敗したコマンドの終了コードがそのままチェックの終了コードになります。チェックが呼ぶツールの終了コードは受け止め、`75` は意図したときだけ返してください。

PreToolUse ゲートは `--fail-unchecked` を付けずに runner を走らせ、通ったときは出力を見せないので、未確認のチェックは何も言わずに `git push` を通ります。不変条件を必ず確かめたい push の前には、ツールのそろったマシンで `./scripts/guardrail-runner.sh --fail-unchecked` を自分で実行してください。

## Go overlay の落とし穴を避ける

- **`-vet=off` を付ける。** Go 1.22 はテストのパッケージに `go vet` をかけますが、vet は overlay のファイルを開けないので、どの overlay テストも `[build failed]` で落ちます。Go 1.27 でも、overlay で新しいディレクトリを足すと vet が落ちます。Go 1.22.12 と 1.27.4 で測った結果です。ガードレールに vet は要りません。
- **3種類の失敗を区別する。** `go test` はテストの失敗でもビルドの失敗でも `1` で終わるので、出力を読みます。`[build failed]` か `[setup failed]` は、wrapper のテストが製品に対してコンパイルできなくなったという意味で、たいていは製品の API が変わったのが原因です。アサーションは一つも走っていないので、そう書いたメッセージを付けて失敗として返します。環境が足りないときはツールのエラー文だけが出て `--- FAIL` の行が出ません。これは `75` で返します。
- **製品の `go.mod` にない依存は `-modfile` で足す。** `go.mod` と `go.sum` を一時ディレクトリに写し、そこへ `go get -modfile` で依存を足し、同じ `-modfile` を `go test` に渡します。Go は `go.sum` を `-modfile` のファイルと同じ場所・同じベース名のファイルから読みます。製品に `vendor/` があるなら `-mod=mod` も足します。足した依存は製品の版とずれることがあり、そのずれはビルドの失敗として出るので、できるだけ製品の依存だけで書いてください。
- **製品の木を汚していないことを確かめる。** テストの前後で対象の `git status --porcelain` を記録して比べます。違いが出たら、チェックがチームのリポジトリに書き込んだということなので失敗です。
- **出力はファイルに取ってから検索する。** `go test` や `git diff` をパイプで `grep -q` に流さないでください。`set -o pipefail` の下では、`grep -q` が最初の一致で終わると書き手が `SIGPIPE` で死に、パイプ全体が失敗になるので、一致が『一致なし』に化けます。差分には `guardrail_diff_matches` を使います。これは一時ファイル経由で読み、`git` が失敗したときは `1` ではなく `2` を返します。

## チェックの例

次のチェックは、wrapper のテストファイル1つを製品のパッケージ `internal/orders` の中で走らせます。テストは wrapper の `./guardrails/overlay-tests/internal/orders/orders_wrapper_test.go` に置きます。パッケージのパス、環境不足とみなすエラー文、差分の絞り込みは自分のものに合わせてください。

```bash
#!/usr/bin/env bash
# guardrails/scope4-invariants/orders-invariants.sh
set -euo pipefail
. "$GUARDRAIL_HELPERS"

PKG="internal/orders"
TEST="orders_wrapper_test.go"
ENV_ERROR='Cannot connect to the Docker daemon'

# 差分がパッケージの行に触れていなければ走らせない。
rc=0
guardrail_diff_matches --path "$PKG/" '.' || rc=$?
case "$rc" in
	1) exit 0 ;;
	2) exit 1 ;;
esac

command -v go >/dev/null 2>&1 || { echo "go not found" >&2; exit 75; }

tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
printf '{"Replace":{"%s":"%s"}}\n' \
	"$TARGET_DIR/$PKG/$TEST" \
	"$WRAPPER_ROOT/guardrails/overlay-tests/$PKG/$TEST" > "$tmp/overlay.json"

git -C "$TARGET_DIR" status --porcelain > "$tmp/before"
rc=0
(cd "$TARGET_DIR" && go test -overlay "$tmp/overlay.json" -vet=off -count=1 "./$PKG") \
	> "$tmp/out" 2>&1 || rc=$?
git -C "$TARGET_DIR" status --porcelain > "$tmp/after"
cat "$tmp/out"

if ! cmp -s "$tmp/before" "$tmp/after"; then
	echo "FAIL: the overlay test changed the product tree" >&2
	exit 1
fi
[[ "$rc" -ne 0 ]] || exit 0
if grep -Eq '\[(build|setup) failed\]' "$tmp/out"; then
	echo "FAIL: the wrapper test no longer compiles against the product" >&2
	exit 2
fi
if grep -Fq -- "$ENV_ERROR" "$tmp/out" && ! grep -q -- '--- FAIL' "$tmp/out"; then
	exit 75
fi
exit 1
```

製品の `go.mod` にない依存を使うときは、`go test` の前にモジュールのファイルを用意し、コマンドに `-modfile` を足します。

```bash
cp "$TARGET_DIR/go.mod" "$tmp/wrapper.mod"
cp "$TARGET_DIR/go.sum" "$tmp/wrapper.sum"
(cd "$TARGET_DIR" && go get -modfile="$tmp/wrapper.mod" github.com/google/go-cmp@v0.7.0) \
	> "$tmp/get" 2>&1 || { cat "$tmp/get" >&2; exit 75; }
# 続けて: go test -modfile="$tmp/wrapper.mod" -overlay "$tmp/overlay.json" -vet=off ...
```

`go get` はネットワークもモジュールキャッシュもないと失敗するので、例ではそのとき `75` を返しています。

## TypeScript は事情が違う

Vitest はテストを走らせる前に型を消すので、名前が変わったエクスポートを使う wrapper のテストは、実行時に `TypeError: ... is not a function` のようなエラーで落ちます。この失敗はアサーションの失敗と見分けがつきません。API が壊れたのか不変条件が壊れたのかを区別するには、先に wrapper のテストに `tsc --noEmit` をかけ、その失敗を Go のビルド失敗と同じように返してください。
