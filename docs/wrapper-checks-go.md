# Wrapper checks for Go code

> **English (`wrapper-checks-go.md`)** | [日本語 (`wrapper-checks-go.ja.md`)](./wrapper-checks-go.ja.md)

Read this guide when you write or fix a check on Go code: an overlay test, or a structural rule that needs types or the AST. The exit code 75 and `guardrail_diff_matches` apply to checks in every language. The README section [Writing Wrapper Checks](../README.md#writing-wrapper-checks) describes them, and this guide shows how a Go check uses them.

This guide covers when a shell check is enough, how to run a wrapper-owned Go test against product packages with `go test -overlay`, and how such a check reports its result to `guardrail-runner.sh`.

## Choose a shell check or an overlay test

| What you check | Write |
|---|---|
| Text in the diff: a forbidden call, a message, a naming rule, how a migration is written | A shell check in scope 1 or 2. Use `guardrail_diff_matches` for the diff and `guardrail_finding` when an exception may cover one finding. |
| Behavior that only real code and types show: a state transition, idempotency, a contract between packages | An overlay test in scope 4. The test file lives in the wrapper and compiles into the product package only while it runs. |
| A structural rule (route registration, import boundaries, which table a query writes) | An overlay test when the rule needs types or the AST. A shell check when a regular expression is enough. |
| A check that needs product code a branch does not have yet | Either kind, with a `requires` entry in `./guardrails/exceptions.yaml`. |

## Know when overlay tests run

A wrapper never adds files to the team repository, so an overlay test never runs in the team's CI. It runs only when the owner or an agent runs `./scripts/guardrail-runner.sh` from the wrapper, which the wrapper rules ask for before every commit and the PreToolUse gate runs before `git push` and `gh pr create`.

As a result, a teammate can break an invariant and nobody finds out until the owner's next run. An overlay test does not block team pull requests. When the team should own an invariant, propose it as a team test in `./guardrails/team-proposals.md`, and use the overlay test, with proof that it fails on the broken code, as the evidence.

Run a slow test, such as one that starts a database container, only when the diff touches the code it covers.

## Report three results

`guardrail-runner.sh` reads the exit code of each check:

| Exit code | Meaning | Runner |
|---|---|---|
| `0` | The check ran and passed. | PASS |
| `75` | The check could not run on this machine: no `go`, no Docker, no network for a module download. | Not checked. Counted apart from PASS and from requires skips, printed as a WARN with the last lines of output. `--fail-unchecked` or `GUARDRAIL_FAIL_UNCHECKED=1` turns it into a failure. |
| Any other code | The check failed. | FAIL |

Return `75` only when the environment is missing. Do not return `75` for a test that fails or for a wrapper test that no longer compiles. `75` is `EX_TEMPFAIL` from `sysexits.h`. The runner does not use `3`, because existing checks return `3` to mean failure.

Under `set -e`, a command that fails makes the check exit with that command's code. Catch the exit codes of the tools the check runs, so that the check exits `75` only on purpose.

The PreToolUse gate runs the runner without `--fail-unchecked` and hides its output when it passes, so a not-checked check gets past `git push` without a word. Before a push that must prove the invariant, run `./scripts/guardrail-runner.sh --fail-unchecked` yourself on a machine that has the tools.

## Avoid the Go overlay traps

- **Pass `-vet=off`.** Go 1.22 runs `go vet` on test packages and vet cannot open overlay files, so every overlay test fails with `[build failed]`. Go 1.27 still fails vet when the overlay adds a new directory. Measured with Go 1.22.12 and 1.27.4. The guardrail does not need vet.
- **Tell the three failures apart.** `go test` exits `1` for a test failure and for a build failure alike. Read the output. `[build failed]` or `[setup failed]` means the wrapper test no longer compiles against the product, usually because a product API changed. Report it as a failure with a message that says so, because no assertion ran. A missing environment shows only the tool's error text and no `--- FAIL` line. Report that as `75`.
- **Use `-modfile` for a dependency the product's `go.mod` lacks.** Copy `go.mod` and `go.sum` to a temporary directory, add the dependency there with `go get -modfile`, and pass the same `-modfile` to `go test`. Go reads `go.sum` from the file next to the `-modfile` file, with the same base name. When the product has a `vendor/` directory, add `-mod=mod`. Prefer the product's own dependencies: an added dependency can drift from the product's versions, and that shows up as a build failure.
- **Prove that the product tree stays clean.** Record `git status --porcelain` of the target before the test and compare after it. A difference means the check wrote into the team repository, which is a failure.
- **Save output to a file, then search it.** Do not pipe `go test` or `git diff` into `grep -q`. Under `set -o pipefail`, `grep -q` exits on its first match, the writer dies of `SIGPIPE`, and the pipeline reports failure, so a match reads as "no match". For the diff, use `guardrail_diff_matches`. It reads through a temporary file and returns `2`, not `1`, when `git` fails.

## Example check

The check below runs one wrapper test file inside the product package `internal/orders`. The wrapper keeps the test at `./guardrails/overlay-tests/internal/orders/orders_wrapper_test.go`. Adapt the package path, the environment error pattern, and the diff filter.

```bash
#!/usr/bin/env bash
# guardrails/scope4-invariants/orders-invariants.sh
set -euo pipefail
. "$GUARDRAIL_HELPERS"

PKG="internal/orders"
TEST="orders_wrapper_test.go"
ENV_ERROR='Cannot connect to the Docker daemon'

# Skip unless the diff touches a line in the package.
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

To use a dependency that the product's `go.mod` lacks, prepare the module files before `go test` and add `-modfile` to the command:

```bash
cp "$TARGET_DIR/go.mod" "$tmp/wrapper.mod"
cp "$TARGET_DIR/go.sum" "$tmp/wrapper.sum"
(cd "$TARGET_DIR" && go get -modfile="$tmp/wrapper.mod" github.com/google/go-cmp@v0.7.0) \
	> "$tmp/get" 2>&1 || { cat "$tmp/get" >&2; exit 75; }
# then: go test -modfile="$tmp/wrapper.mod" -overlay "$tmp/overlay.json" -vet=off ...
```

`go get` fails without a network or a module cache, so the example returns `75` for it.

## TypeScript differs

Vitest strips types before it runs a test, so a wrapper test against a renamed export fails at run time with an error such as `TypeError: ... is not a function`. That failure looks the same as a failed assertion. To tell a broken API apart from a broken invariant, run `tsc --noEmit` over the wrapper tests first and report its failure the way a Go build failure is reported.
