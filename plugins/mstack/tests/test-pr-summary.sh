#!/usr/bin/env bash
set -euo pipefail

# Tests plugins/mstack/skills/pr-summary against a fake gh: that only the user
# can start it, how open PRs are grouped and stacks ordered, the exact Markdown
# it prints, the defaults for repository, author, and trunks, and that it only
# reads from GitHub.
#
#   ./plugins/mstack/tests/test-pr-summary.sh

SCRIPT_DIR="$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)"
. "$SCRIPT_DIR/../../../dev/lib/system-bash.sh"
PLUGIN="$(CDPATH='' cd -- "$SCRIPT_DIR/.." && pwd)"
SKILL="$PLUGIN/skills/pr-summary"
SANDBOX="$(mktemp -d)"
trap 'rm -rf "$SANDBOX"' EXIT
export HOME="$SANDBOX/home"
mkdir -p "$HOME" "$SANDBOX/bin" "$SANDBOX/data"
FAILURES=0

check() {
  # check <description> <command...>
  local name="$1"
  shift
  if "$@"; then
    echo "ok   - $name"
  else
    echo "FAIL - $name"
    FAILURES=$((FAILURES + 1))
  fi
}

# The fake gh logs each call and answers from $SANDBOX/data. A repository
# without a file there has no open PRs.
cat >"$SANDBOX/bin/gh" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
call="$*"; echo "${call//$'\n'/ }" >>"$FAKE_GH/calls"
case "$1 $2" in
  "api user") echo '{"login":"me"}' ;;
  "repo view")
    if [[ "$3" == --json ]]; then
      [[ -f "$FAKE_GH/cwd" ]] || { echo "not a git repository" >&2; exit 1; }
      repo="$(cat "$FAKE_GH/cwd")"
    else
      repo="$3"
    fi
    printf '{"nameWithOwner":"%s","defaultBranchRef":{"name":"develop"}}\n' "$repo" ;;
  "pr list") file="$FAKE_GH/$(echo "$4" | tr / _).json"; if [[ -f "$file" ]]; then cat "$file"; else echo '[]'; fi ;;
  "api graphql") cat "$FAKE_GH/threads.json" ;;
  *) echo "fake gh: unexpected call: $*" >&2; exit 1 ;;
esac
EOF
chmod +x "$SANDBOX/bin/gh"
export PATH="$SANDBOX/bin:$PATH" FAKE_GH="$SANDBOX/data"
echo acme/app >"$FAKE_GH/cwd"

# acme/app, listed out of order: a draft stack #1 <- #2 <- #3, a conflict, an
# approved PR, unresolved threads, drafts on the default branch and on a
# release branch, a PR nobody was asked to review, and one from a fork's main.
cat >"$FAKE_GH/acme_app.json" <<'EOF'
[
  {"number":3,"title":"Stack top","url":"https://github.com/acme/app/pull/3","isDraft":true,"mergeable":"MERGEABLE","baseRefName":"stack-b","headRefName":"stack-c","reviewRequests":[],"latestReviews":[],"statusCheckRollup":[]},
  {"number":2,"title":"Stack middle","url":"https://github.com/acme/app/pull/2","isDraft":true,"mergeable":"MERGEABLE","baseRefName":"stack-a","headRefName":"stack-b","reviewRequests":[],"latestReviews":[],"statusCheckRollup":[{"name":"test","workflowName":"ci","conclusion":"","status":"IN_PROGRESS","startedAt":"2026-01-01T00:00:00Z"}]},
  {"number":1,"title":"Stack bottom","url":"https://github.com/acme/app/pull/1","isDraft":true,"mergeable":"MERGEABLE","baseRefName":"main","headRefName":"stack-a","reviewRequests":[],"latestReviews":[],"statusCheckRollup":[{"name":"test","workflowName":"ci","conclusion":"SUCCESS","startedAt":"2026-01-01T00:00:00Z"}]},
  {"number":4,"title":"Conflicted","url":"https://github.com/acme/app/pull/4","isDraft":false,"mergeable":"CONFLICTING","baseRefName":"main","headRefName":"conflict","reviewRequests":[],"latestReviews":[],"statusCheckRollup":[{"name":"lint","workflowName":"ci","conclusion":"SUCCESS","startedAt":"2026-01-02T00:00:00Z"},{"name":"lint","workflowName":"ci","conclusion":"FAILURE","startedAt":"2026-01-01T00:00:00Z"},{"name":"build","workflowName":"ci","conclusion":"FAILURE","startedAt":"2026-01-02T00:00:00Z"},{"name":"docs","workflowName":"ci","conclusion":"SKIPPED","startedAt":"2026-01-03T00:00:00Z"}]},
  {"number":5,"title":"Approved","url":"https://github.com/acme/app/pull/5","isDraft":false,"mergeable":"MERGEABLE","baseRefName":"main","headRefName":"approved","reviewRequests":[],"latestReviews":[{"author":{"login":"alice"},"state":"APPROVED"},{"author":{"login":"me"},"state":"COMMENTED"}],"statusCheckRollup":[{"name":"test","workflowName":"ci","conclusion":"SUCCESS","startedAt":"2026-01-01T00:00:00Z"}]},
  {"number":6,"title":"Threads open","url":"https://github.com/acme/app/pull/6","isDraft":false,"mergeable":"MERGEABLE","baseRefName":"main","headRefName":"threads","reviewRequests":[{"login":"bob"}],"latestReviews":[{"author":{"login":"carol"},"state":"COMMENTED"}],"statusCheckRollup":[{"name":"test","workflowName":"ci","conclusion":"SUCCESS","startedAt":"2026-01-01T00:00:00Z"}]},
  {"number":7,"title":"On develop","url":"https://github.com/acme/app/pull/7","isDraft":true,"mergeable":"UNKNOWN","baseRefName":"develop","headRefName":"dev-work","reviewRequests":[],"latestReviews":[],"statusCheckRollup":[]},
  {"number":8,"title":"On release","url":"https://github.com/acme/app/pull/8","isDraft":true,"mergeable":"MERGEABLE","baseRefName":"release/1.0","headRefName":"hotfix","reviewRequests":[],"latestReviews":[],"statusCheckRollup":[]},
  {"number":9,"title":"Not requested","url":"https://github.com/acme/app/pull/9","isDraft":false,"mergeable":"MERGEABLE","baseRefName":"main","headRefName":"lonely","reviewRequests":[],"latestReviews":[],"statusCheckRollup":[{"name":"test","workflowName":"ci","conclusion":"SUCCESS","startedAt":"2026-01-01T00:00:00Z"}]},
  {"number":10,"title":"From a fork","url":"https://github.com/acme/app/pull/10","isDraft":false,"isCrossRepository":true,"mergeable":"MERGEABLE","baseRefName":"main","headRefName":"main","reviewRequests":[],"latestReviews":[],"statusCheckRollup":[{"name":"test","workflowName":"ci","conclusion":"SUCCESS","startedAt":"2026-01-01T00:00:00Z"}]}
]
EOF
cat >"$FAKE_GH/threads.json" <<'EOF'
{"data":{"search":{"pageInfo":{"hasNextPage":false,"endCursor":null},"nodes":[
  {"number":6,"reviewThreads":{"totalCount":3,"nodes":[{"isResolved":false},{"isResolved":true},{"isResolved":false}]}}
]}}}
EOF

# An UNKNOWN mergeable makes the script wait 5 seconds and ask again; the test skips the wait.
summary() { node --import 'data:text/javascript,Atomics.wait=()=>"ok"' "$SKILL/scripts/pr-summary.mjs" "$@"; }

frontmatter="$(awk 'NR > 1 && /^---$/ { exit } NR > 1' "$SKILL/SKILL.md")"
check "the model cannot start /pr-summary by itself" grep -qx 'disable-model-invocation: true' <<<"$frontmatter"

cat >"$SANDBOX/expected" <<'EOF'
open の PR: 10本（acme/app）

## 対応が必要（2本）
- [Conflicted (#4)](https://github.com/acme/app/pull/4)
  - 衝突あり。CI が失敗（`build`）。main 向け。レビュー依頼がまだ
- [Threads open (#6)](https://github.com/acme/app/pull/6)
  - 未解決のレビュースレッドが2件。main 向け。carol がコメント済み。bob にレビュー依頼中

## レビュー待ち（2本）
- [Not requested (#9)](https://github.com/acme/app/pull/9)
  - main 向け。レビュー依頼がまだ
- [From a fork (#10)](https://github.com/acme/app/pull/10)
  - main 向け。レビュー依頼がまだ

## 承認済み（マージ待ち）（1本）
- [Approved (#5)](https://github.com/acme/app/pull/5)
  - main 向け。alice が承認済み

## Draft: 積み上げ（下から順）（3本）
- [[Draft] Stack bottom (#1)](https://github.com/acme/app/pull/1)
  - main 向け
- [[Draft] Stack middle (#2)](https://github.com/acme/app/pull/2)
  - 「[Draft] Stack bottom (#1)」の上。CI は実行中（`test`）
- [[Draft] Stack top (#3)](https://github.com/acme/app/pull/3)
  - 「[Draft] Stack middle (#2)」の上。CI の結果なし

## Draft: 単独（2本）
- [[Draft] On develop (#7)](https://github.com/acme/app/pull/7)
  - develop 向け。衝突の有無は GitHub が確認中。CI の結果なし
- [[Draft] On release (#8)](https://github.com/acme/app/pull/8)
  - release/1.0 向け。CI の結果なし。base のブランチの PR は open の中にない
EOF
summary >"$SANDBOX/out" 2>&1 || true
check "the current repository's PRs are grouped and stacked as expected" diff "$SANDBOX/expected" "$SANDBOX/out"
check "a mergeable GitHub has not worked out yet is asked for twice more" test "$(grep -c '^pr list' "$FAKE_GH/calls")" -eq 3
check "the author defaults to the gh login" grep -q -- '--author me ' "$FAKE_GH/calls"
check "it only reads from GitHub" test -z "$(grep -vE '^(api user|api graphql |repo view|pr list )' "$FAKE_GH/calls")"

summary --trunk release/ >"$SANDBOX/out" 2>&1 || true
check "--trunk release/ treats a release branch as a trunk" test -z "$(grep 'open の中にない' "$SANDBOX/out")"

: >"$FAKE_GH/calls"
summary --author @someone >/dev/null 2>&1 || true
check "--author takes another login" grep -q -- '--author someone ' "$FAKE_GH/calls"
check "--author with a login does not ask for the gh user" test -z "$(grep '^api user' "$FAKE_GH/calls")"

summary --repo acme/app --repo acme/empty --repo acme/app >"$SANDBOX/out" 2>&1 || true
check "several repositories are counted on the first line" grep -qx 'open の PR: 10本（acme/app 10本、acme/empty 0本）' "$SANDBOX/out"
check "each repository with PRs gets a heading" grep -qx '## acme/app' "$SANDBOX/out"
check "groups sit under the repository heading" grep -qx '### 対応が必要（2本）' "$SANDBOX/out"
check "a repository without PRs gets no heading" test -z "$(grep '^## acme/empty' "$SANDBOX/out")"

rm "$FAKE_GH/cwd"
summary >"$SANDBOX/out" 2>&1 && rc=0 || rc=$?
check "outside a repository without --repo it fails" test "$rc" -ne 0
check "the failure shows gh's reason" grep -q 'not a git repository' "$SANDBOX/out"

if [[ "$FAILURES" -gt 0 ]]; then
  echo "test-pr-summary: $FAILURES failure(s)." >&2
  exit 1
fi
echo "test-pr-summary: all passed."
