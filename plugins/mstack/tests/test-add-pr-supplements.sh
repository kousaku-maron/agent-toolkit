#!/usr/bin/env bash
set -euo pipefail

# Tests plugins/mstack/skills/add-pr-supplements against a fake gh, a fake orca,
# and made-up Claude Code and Codex sessions in a sandboxed HOME.
#
#   ./plugins/mstack/tests/test-add-pr-supplements.sh

SCRIPT_DIR="$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)"
. "$SCRIPT_DIR/../../../dev/lib/system-bash.sh"
PLUGIN="$(CDPATH='' cd -- "$SCRIPT_DIR/.." && pwd)"
SKILL="$PLUGIN/skills/add-pr-supplements"
SANDBOX="$(mktemp -d)"
trap 'rm -rf "$SANDBOX"' EXIT
export HOME="$SANDBOX/home"
unset CLAUDE_CONFIG_DIR CODEX_HOME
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

C1="$(printf 'a%.0s' $(seq 40))"
C2="$(printf 'b%.0s' $(seq 40))"
C3="$(printf 'c%.0s' $(seq 40))"
OLD="$(printf 'd%.0s' $(seq 40))"
MERGE="$(printf 'e%.0s' $(seq 40))"
URL="https://github.com/acme/app/pull/7"

cat >"$SANDBOX/bin/gh" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
call="$*"; echo "${call//$'\n'/ }" >>"$FAKE_GH/calls"
case "$1 $2" in
  "api user") echo me ;;
  "pr view") cat "$FAKE_GH/pr.json" ;;
  "pr diff") printf 'FULL DIFF\n--- a/src/upload.js\n+++ b/src/upload.js\n@@ -1 +1 @@\n+retry()\n' ;;
  "pr comment")
    n="$(wc -l <"$FAKE_GH/calls" | tr -d ' ')"; cat >"$FAKE_GH/posted-$n"
    if grep -q FAILME "$FAKE_GH/posted-$n"; then echo "HTTP 502" >&2; exit 1; fi
    echo "https://github.com/acme/app/pull/7#issuecomment-$n" ;;
  "api graphql")
    case "$*" in
      *"reviewThreads("*) cat "$FAKE_GH/graphql-threads" ;;
      *"comments("*) cat "$FAKE_GH/graphql-comments" ;;
      *"reviews("*) cat "$FAKE_GH/graphql-reviews" ;;
      *) echo "fake gh: unexpected query" >&2; exit 1 ;;
    esac ;;
  "api --paginate")
    case "$3" in
      */issues/7/comments) cat "$FAKE_GH/issue-comments" ;;
      */pulls/7/reviews) cat "$FAKE_GH/reviews" ;;
      */pulls/7/comments) cat "$FAKE_GH/review-comments" ;;
      *) echo "fake gh: unexpected path $3" >&2; exit 1 ;;
    esac ;;
  api\ repos/acme/app/commits/eeee*) echo '{"parents":[{},{}],"files":[{"filename":"FROM_MAIN","patch":"@@ main @@"}]}' ;;
  api\ repos/acme/app/commits/*) echo '{"parents":[{}],"files":[{"filename":"src/log.js","patch":"@@ -1 +1 @@\n+log(lastError)"}]}' ;;
  *) echo "fake gh: unexpected call: $*" >&2; exit 1 ;;
esac
EOF
cat >"$SANDBOX/bin/orca" <<'EOF'
#!/usr/bin/env bash
case "$*" in
  "bot list --json") echo '{"ok":true,"result":{"bots":[{"id":"b1","name":"Helper"}]}}' ;;
  "bot item list --bot b1 --all --link https://github.com/acme/app/pull/7 --json")
    echo '{"ok":true,"result":{"items":[{"uid":"u1","title":"Retry uploads","status":"done","description":"Uploads failed on flaky networks","doneMeans":"PR merged"}]}}' ;;
  "bot item show u1 --json")
    echo '{"ok":true,"result":{"item":{},"events":[{"kind":"comment","at":1764547200000,"data":{"text":"Owner asked for a retry cap of three"}},{"kind":"status","at":1764547300000,"data":{"status":"done"}}]}}' ;;
  *) echo '{"ok":false,"error":{"message":"unexpected"}}' ;;
esac
EOF
chmod +x "$SANDBOX/bin/gh" "$SANDBOX/bin/orca"
export PATH="$SANDBOX/bin:$PATH" FAKE_GH="$SANDBOX/data"

cat >"$FAKE_GH/pr.json" <<EOF
{"number":7,"url":"$URL","title":"Retry failed uploads","body":"Adds retries to uploads.","author":{"login":"me"},
 "baseRefName":"main","headRefName":"feature/retry-uploads","headRefOid":"$C3","createdAt":"2026-12-01T00:00:00Z",
 "commits":[
  {"oid":"$C1","authoredDate":"2026-12-01T01:00:00Z","committedDate":"2026-12-01T01:00:00Z","messageHeadline":"Retry uploads","messageBody":""},
  {"oid":"$C2","authoredDate":"2026-12-02T01:00:00Z","committedDate":"2026-12-02T01:00:00Z","messageHeadline":"Cap retries","messageBody":""},
  {"oid":"$MERGE","authoredDate":"2026-12-02T20:00:00Z","committedDate":"2026-12-02T20:00:00Z","messageHeadline":"Merge main","messageBody":""},
  {"oid":"$C3","authoredDate":"2026-12-03T01:00:00Z","committedDate":"2026-12-03T01:00:00Z","messageHeadline":"Log the last error","messageBody":""}]}
EOF
: >"$FAKE_GH/issue-comments"
: >"$FAKE_GH/graphql-comments"
: >"$FAKE_GH/graphql-reviews"
echo '{"id":11,"minimized":false,"resolved":false,"outdated":true}' >"$FAKE_GH/graphql-threads"
echo '{"user":{"login":"rev"},"state":"CHANGES_REQUESTED","body":"Please cap the retries.","submitted_at":"2026-12-01T12:00:00Z","html_url":"https://github.com/acme/app/pull/7#pullrequestreview-1","commit_id":"'"$C1"'"}' >"$FAKE_GH/reviews"
echo '{"id":11,"user":{"login":"rev"},"body":"Why log here?","created_at":"2026-12-02T12:00:00Z","html_url":"https://github.com/acme/app/pull/7#discussion_r11","path":"src/upload.js","line":12,"original_commit_id":"'"$C2"'"}' >"$FAKE_GH/review-comments"

mkdir -p "$SANDBOX/work/app" "$SANDBOX/work/lib" "$SANDBOX/work/wrapper/app"
git -C "$SANDBOX/work/wrapper/app" init -q && git -C "$SANDBOX/work/wrapper/app" remote add origin https://github.com/acme/app.git
git -C "$SANDBOX/work/app" init -q && git -C "$SANDBOX/work/app" remote add origin git@github.com:acme/app.git
git -C "$SANDBOX/work/lib" init -q && git -C "$SANDBOX/work/lib" remote add origin https://github.com/o/web.git
CLAUDE_PROJECTS="$HOME/.claude/projects"
mkdir -p "$CLAUDE_PROJECTS/-work-app" "$CLAUDE_PROJECTS/-work-lib" "$CLAUDE_PROJECTS/-work-wrapper" "$CLAUDE_PROJECTS/-work-gone"
cat >"$CLAUDE_PROJECTS/-work-app/s-branch.jsonl" <<EOF
{"type":"user","cwd":"$SANDBOX/work/app","gitBranch":"feature/retry-uploads","timestamp":"2026-12-01T00:30:00Z","message":{"role":"user","content":"Uploads drop on bad networks; add retries in src/upload.js."}}
{"type":"assistant","cwd":"$SANDBOX/work/app","gitBranch":"feature/retry-uploads","timestamp":"2026-12-01T00:31:00Z","message":{"role":"assistant","content":[{"type":"thinking","thinking":"SECRET THOUGHT"},{"type":"text","text":"I will retry with backoff."},{"type":"tool_use","name":"Bash","input":{}}]}}
{"type":"user","cwd":"$SANDBOX/work/app","gitBranch":"feature/retry-uploads","timestamp":"2026-12-01T00:32:00Z","message":{"role":"user","content":[{"type":"tool_result","content":"TOOL OUTPUT"}]}}
{"type":"user","isSidechain":true,"cwd":"$SANDBOX/work/app","gitBranch":"feature/retry-uploads","message":{"role":"user","content":"SIDECHAIN"}}
{"type":"assistant","cwd":"$SANDBOX/work/app","gitBranch":"feature/retry-
EOF
cat >"$CLAUDE_PROJECTS/-work-app/s-other.jsonl" <<EOF
{"type":"user","cwd":"$SANDBOX/work/app","gitBranch":"feature/other","timestamp":"2026-12-01T00:30:00Z","message":{"role":"user","content":"Unrelated work."}}
EOF
cat >"$CLAUDE_PROJECTS/-work-lib/s-lib.jsonl" <<EOF
{"type":"user","cwd":"$SANDBOX/work/lib","gitBranch":"feature/retry-uploads","timestamp":"2026-12-01T00:30:00Z","message":{"role":"user","content":"Same branch name, other repository."}}
EOF
cat >"$CLAUDE_PROJECTS/-work-wrapper/s-wrapper.jsonl" <<EOF
{"type":"user","cwd":"$SANDBOX/work/wrapper","gitBranch":"main","timestamp":"2026-12-02T00:30:00Z","message":{"role":"user","content":"Answer the review on $URL"}}
EOF
cat >"$CLAUDE_PROJECTS/-work-wrapper/s-wrapper-branch.jsonl" <<EOF
{"type":"user","cwd":"$SANDBOX/work/wrapper","gitBranch":"main","timestamp":"2026-12-02T00:40:00Z","message":{"role":"user","content":"Push feature/retry-uploads from the worktree."}}
EOF
cat >"$CLAUDE_PROJECTS/-work-gone/s-gone.jsonl" <<EOF
{"type":"user","cwd":"$SANDBOX/work/deleted","gitBranch":"feature/retry-uploads","timestamp":"2026-12-01T00:30:00Z","message":{"role":"user","content":"A deleted worktree of some repository."}}
EOF
cat >"$CLAUDE_PROJECTS/-work-lib/s-tool-url.jsonl" <<EOF
{"type":"user","cwd":"$SANDBOX/work/lib","gitBranch":"main","timestamp":"2026-12-02T00:30:00Z","message":{"role":"user","content":"List my open pull requests."}}
{"type":"assistant","cwd":"$SANDBOX/work/lib","gitBranch":"main","timestamp":"2026-12-02T00:31:00Z","message":{"role":"assistant","content":[{"type":"tool_use","name":"Bash","input":{"command":"gh pr list"}}]}}
{"type":"user","cwd":"$SANDBOX/work/lib","gitBranch":"main","timestamp":"2026-12-02T00:32:00Z","message":{"role":"user","content":[{"type":"tool_result","content":"$URL Retry failed uploads"}]}}
{"type":"assistant","cwd":"$SANDBOX/work/lib","gitBranch":"main","timestamp":"2026-12-02T00:33:00Z","message":{"role":"assistant","content":[{"type":"text","text":"You have one open pull request."}]}}
EOF
cat >"$CLAUDE_PROJECTS/-work-lib/s-assistant-url.jsonl" <<EOF
{"type":"user","cwd":"$SANDBOX/work/lib","gitBranch":"main","timestamp":"2026-12-02T00:30:00Z","message":{"role":"user","content":"Which pull request caps the retries?"}}
{"type":"assistant","cwd":"$SANDBOX/work/lib","gitBranch":"main","timestamp":"2026-12-02T00:31:00Z","message":{"role":"assistant","content":[{"type":"text","text":"It is $URL, so the cap lives there."}]}}
EOF
cat >"$CLAUDE_PROJECTS/-work-lib/s-longer-pr.jsonl" <<EOF
{"type":"user","cwd":"$SANDBOX/work/lib","gitBranch":"main","timestamp":"2026-12-02T00:30:00Z","message":{"role":"user","content":"Review ${URL}0 please."}}
EOF
long_line() {
  # long_line <role> <text>: one Claude Code message on the PR's branch, padded to about 2 KB.
  printf '{"type":"%s","cwd":"%s","gitBranch":"feature/retry-uploads","timestamp":"2026-12-01T03:00:00Z","message":{"role":"%s","content":"%s %s"}}\n' \
    "$1" "$SANDBOX/work/app" "$1" "$2" "$(printf 'x%.0s' $(seq 2000))"
}
i=0
while [[ "$i" -lt 200 ]]; do
  case "$i" in
    20) long_line user "FAR-AWAY talk about the release notes." ;;
    98) long_line user "REASON-NEAR: uploads time out on trains, so they need retries." ;;
    100) long_line assistant "I changed src/upload.js to retry." ;;
    *) long_line assistant "Working on step $i." ;;
  esac
  i=$((i + 1))
done >"$CLAUDE_PROJECTS/-work-app/s-long.jsonl"
cat >"$CLAUDE_PROJECTS/-work-app/s-quiet.jsonl" <<EOF
{"type":"user","cwd":"$SANDBOX/work/app","gitBranch":"feature/retry-uploads","timestamp":"2026-12-01T04:00:00Z","message":{"role":"user","content":"QUIET-USER: make it faster."}}
{"type":"assistant","cwd":"$SANDBOX/work/app","gitBranch":"feature/retry-uploads","timestamp":"2026-12-01T04:01:00Z","message":{"role":"assistant","content":[{"type":"text","text":"QUIET-ASSISTANT: a long answer."}]}}
EOF
cat >"$CLAUDE_PROJECTS/-work-app/s-own-run.jsonl" <<EOF
{"type":"user","cwd":"$SANDBOX/work/app","gitBranch":"feature/retry-uploads","timestamp":"2026-12-02T05:00:00Z","message":{"role":"user","content":"<command-name>/mstack:add-pr-supplements</command-name> $URL"}}
{"type":"assistant","cwd":"$SANDBOX/work/app","gitBranch":"feature/retry-uploads","timestamp":"2026-12-02T05:01:00Z","message":{"role":"assistant","content":[{"type":"text","text":"Drafting supplements for $URL and src/upload.js."}]}}
EOF
cat >"$CLAUDE_PROJECTS/-work-app/s-mixed.jsonl" <<EOF
{"type":"user","cwd":"$SANDBOX/work/app","gitBranch":"feature/retry-uploads","timestamp":"2026-12-02T07:00:00Z","message":{"role":"user","content":"MIXED-WORK: uploads stall on hotel wifi, so retry in src/upload.js."}}
{"type":"assistant","cwd":"$SANDBOX/work/app","gitBranch":"feature/retry-uploads","timestamp":"2026-12-02T07:01:00Z","message":{"role":"assistant","content":[{"type":"text","text":"MIXED-WORK-REPLY: added the retry."}]}}
{"type":"user","cwd":"$SANDBOX/work/app","gitBranch":"feature/retry-uploads","timestamp":"2026-12-02T07:10:00Z","message":{"role":"user","content":"Now draft the notes for $URL."}}
{"type":"assistant","cwd":"$SANDBOX/work/app","gitBranch":"feature/retry-uploads","timestamp":"2026-12-02T07:11:00Z","message":{"role":"assistant","content":[{"type":"text","text":"MIXED-RUN: collecting first."},{"type":"tool_use","name":"Bash","input":{"command":"node scripts/supplements.mjs collect --pr 7"}}]}}
{"type":"user","cwd":"$SANDBOX/work/app","gitBranch":"feature/retry-uploads","timestamp":"2026-12-02T07:12:00Z","message":{"role":"user","content":[{"type":"tool_result","content":"PR: $URL"}]}}
{"type":"assistant","cwd":"$SANDBOX/work/app","gitBranch":"feature/retry-uploads","timestamp":"2026-12-02T07:13:00Z","message":{"role":"assistant","content":[{"type":"text","text":"MIXED-RUN-REPLY: here are two drafts about src/upload.js."}]}}
{"type":"user","cwd":"$SANDBOX/work/app","gitBranch":"feature/retry-uploads","timestamp":"2026-12-02T07:20:00Z","message":{"role":"user","content":"MIXED-LATER: cap the retries in src/upload.js, a test hung."}}
EOF
cat >"$CLAUDE_PROJECTS/-work-app/s-tool-reason.jsonl" <<EOF
{"type":"user","cwd":"$SANDBOX/work/app","gitBranch":"feature/retry-uploads","timestamp":"2026-12-02T08:00:00Z","message":{"role":"user","content":"Read the notes file."}}
{"type":"user","cwd":"$SANDBOX/work/app","gitBranch":"feature/retry-uploads","timestamp":"2026-12-02T08:01:00Z","message":{"role":"user","content":[{"type":"tool_result","content":"notes: src/log.js logs the last error because TOOL-REASON support asked for it."}]}}
EOF
mkdir -p "$HOME/.codex/sessions/2026/12/02"
cat >"$HOME/.codex/sessions/2026/12/02/rollout-2026-12-02-x4.jsonl" <<EOF
{"timestamp":"2026-12-02T06:00:00Z","type":"session_meta","payload":{"id":"x4","cwd":"$SANDBOX/work/app","git":{"branch":"feature/retry-uploads"}}}
{"timestamp":"2026-12-02T06:01:00Z","type":"response_item","payload":{"type":"message","role":"user","content":[{"type":"input_text","text":"How good were the supplements on $URL?"}]}}
{"timestamp":"2026-12-02T06:02:00Z","type":"response_item","payload":{"type":"function_call","name":"shell","arguments":"node scripts/supplements.mjs collect --pr 7"}}
EOF
cat >"$HOME/.codex/sessions/2026/12/02/rollout-2026-12-02-x2.jsonl" <<EOF
{"timestamp":"2026-12-02T03:00:00Z","type":"session_meta","payload":{"id":"x2","cwd":"$SANDBOX/work/lib","git":{"branch":"main"}}}
{"timestamp":"2026-12-02T03:01:00Z","type":"response_item","payload":{"type":"message","role":"user","content":[{"type":"input_text","text":"What is open?"}]}}
{"timestamp":"2026-12-02T03:02:00Z","type":"response_item","payload":{"type":"function_call_output","output":"$URL Retry failed uploads"}}
{"timestamp":"2026-12-02T03:03:00Z","type":"response_item","payload":{"type":"message","role":"assistant","content":[{"type":"output_text","text":"One pull request is open."}]}}
EOF
cat >"$HOME/.codex/sessions/2026/12/02/rollout-2026-12-02-x3.jsonl" <<EOF
{"timestamp":"2026-12-02T04:00:00Z","type":"session_meta","payload":{"id":"x3","cwd":"$SANDBOX/work/lib","git":{"branch":"main"}}}
{"timestamp":"2026-12-02T04:01:00Z","type":"response_item","payload":{"type":"message","role":"user","content":[{"type":"input_text","text":"Fix the review on $URL"}]}}
EOF
cat >"$HOME/.codex/sessions/2026/12/02/rollout-2026-12-02-x1.jsonl" <<EOF
{"timestamp":"2026-12-02T02:00:00Z","type":"session_meta","payload":{"id":"x1","cwd":"$SANDBOX/work/app","git":{"branch":"feature/retry-uploads"}}}
{"timestamp":"2026-12-02T02:01:00Z","type":"response_item","payload":{"type":"message","role":"user","content":[{"type":"input_text","text":"Cap the retries at three in upload.js."}]}}
{"timestamp":"2026-12-02T02:02:00Z","type":"response_item","payload":{"type":"function_call","name":"shell"}}
{"timestamp":"2026-12-02T02:03:00Z","type":"response_item","payload":{"type":"message","role":"assistant","content":[{"type":"output_text","text":"Capped at three."}]}}
EOF

frontmatter="$(awk 'NR > 1 && /^---$/ { exit } NR > 1' "$SKILL/SKILL.md")"
check "the model cannot start /add-pr-supplements by itself" grep -qx 'disable-model-invocation: true' <<<"$frontmatter"

supplements() { (cd "$SANDBOX/work/app" && node "$SKILL/scripts/supplements.mjs" "$@"); }
field() { node -e 'const c=require(process.argv[1]); console.log(eval("c."+process.argv[2]))' "$1/context.json" "$2"; }

supplements collect --out "$SANDBOX/out1" >"$SANDBOX/log" 2>&1 || cat "$SANDBOX/log"
check "the first run covers the whole PR" test "$(field "$SANDBOX/out1" 'commits.length')" = 4
check "the first run diffs the whole PR" grep -qx 'FULL DIFF' "$SANDBOX/out1/range.diff"
check "without a settings file the mode is draft" test "$(field "$SANDBOX/out1" 'settings.mode')" = draft
check "the discussion holds the body, the review, and the review comment" test "$(field "$SANDBOX/out1" 'discussion.map(d=>d.kind).join()')" = "pr-body,review (CHANGES_REQUESTED),review-comment"
check "a line comment in an outdated thread is marked easy to miss" test "$(field "$SANDBOX/out1" 'discussion.find(d=>d.id===11).missable')" = "outdated thread"
check "the PR body and a review in view are not marked" test "$(field "$SANDBOX/out1" 'discussion.filter(d=>d.missable).length')" = 1
check "Orca items linked to the PR are read with their events" test "$(field "$SANDBOX/out1" 'orca.items[0].events.map(e=>e.text).join()')" = "Owner asked for a retry cap of three"
check "it only reads from GitHub" test -z "$(grep -vE '^(api user|pr view|pr diff|api --paginate |api graphql --paginate )' "$FAKE_GH/calls")"

sessions="$(field "$SANDBOX/out1" 'sessions.map(s=>s.file).sort().join(" ")')"
check "a Claude Code session on the branch in the repository is read" grep -q 'claude-code-s-branch.md' <<<"$sessions"
check "a session naming the PR URL is read" grep -q 'claude-code-s-wrapper.md' <<<"$sessions"
check "a Codex session on the branch is read" grep -q 'codex-rollout-2026-12-02-x1.md' <<<"$sessions"
check "a wrapper session naming the branch is read" grep -q 'claude-code-s-wrapper-branch.md' <<<"$sessions"
check "a Claude Code session whose assistant names the PR URL is read" grep -q 'claude-code-s-assistant-url.md' <<<"$sessions"
check "a Codex session whose user names the PR URL is read" grep -q 'codex-rollout-2026-12-02-x3.md' <<<"$sessions"
check "a Claude Code session with the PR URL only in tool output is skipped" test -z "$(grep 's-tool-url' <<<"$sessions")"
check "a Codex session with the PR URL only in tool output is skipped" test -z "$(grep 'x2' <<<"$sessions")"
check "a session naming a longer PR number is skipped" test -z "$(grep 's-longer-pr' <<<"$sessions")"
check "the summary gives the size of the sessions" grep -qE 'sessions: [0-9]+ \([0-9]+ KB,' "$SANDBOX/log"
check "a session that ran the skill is skipped" test -z "$(grep 's-own-run' <<<"$sessions")"
check "a session that ran supplements.mjs is skipped" test -z "$(grep 'x4' <<<"$sessions")"
check "the summary counts the messages left out as runs of the skill" grep -q '6 message(s) from runs of this skill left out' "$SANDBOX/log"
mixed_md="$SANDBOX/out1/sessions/claude-code-s-mixed.md"
check "PR work before a run of the skill is kept" grep -q 'MIXED-WORK-REPLY' "$mixed_md"
check "PR work after a run of the skill is kept" grep -q 'MIXED-LATER' "$mixed_md"
check "the turn that ran the skill is left out, with its reply" test -z "$(grep -E 'MIXED-RUN|draft the notes' "$mixed_md")"
check "the excerpt counts what the run left out" grep -q '3 more from runs of this skill left out' "$mixed_md"
node "$SKILL/scripts/supplements.mjs" around "$CLAUDE_PROJECTS/-work-app/s-tool-reason.jsonl" src/log.js >"$SANDBOX/around" 2>&1 || true
check "around finds a reason that only a tool result holds" grep -q 'TOOL-REASON support asked' "$SANDBOX/around"
check "around names the line and the record kind" grep -q '^## line 2 (user tool_result)' "$SANDBOX/around"
node "$SKILL/scripts/supplements.mjs" around "$CLAUDE_PROJECTS/-work-app/s-tool-reason.jsonl" src/none.js >"$SANDBOX/around" 2>&1 || true
check "around says when the text is not there" grep -q 'src/none.js does not appear' "$SANDBOX/around"
check "a session whose folder is gone is skipped" test -z "$(grep 's-gone' <<<"$sessions")"
check "a session on another branch is skipped" test -z "$(grep 's-other' <<<"$sessions")"
check "the same branch name in another repository is skipped" test -z "$(grep 's-lib' <<<"$sessions")"
branch_md="$SANDBOX/out1/sessions/claude-code-s-branch.md"
check "user and assistant text is kept" grep -q 'I will retry with backoff.' "$branch_md"
check "thinking, tool output, and sidechains are left out" test -z "$(grep -E 'SECRET THOUGHT|TOOL OUTPUT|SIDECHAIN' "$branch_md")"
long_md="$SANDBOX/out1/sessions/claude-code-s-long.md"
check "the reason next to a message naming a changed file is kept" grep -q 'REASON-NEAR' "$long_md"
check "a message far from any mention of the PR is left out" test -z "$(grep 'FAR-AWAY' "$long_md")"
check "left-out messages are counted in place" grep -q '^\[\.\.\. 97 message(s) left out\]' "$long_md"
check "the excerpt says what it kept" grep -q '^- kept: 7 of 200 messages' "$long_md"
check "the excerpt is a small part of the session" test "$(wc -c <"$long_md")" -lt "$(($(wc -c <"$CLAUDE_PROJECTS/-work-app/s-long.jsonl") / 10))"
quiet_md="$SANDBOX/out1/sessions/claude-code-s-quiet.md"
check "a session that never names the PR keeps what the user wrote" grep -q 'QUIET-USER' "$quiet_md"
check "and leaves out the assistant" test -z "$(grep 'QUIET-ASSISTANT' "$quiet_md")"
check "Codex messages are kept" grep -q 'Capped at three.' "$SANDBOX/out1/sessions/codex-rollout-2026-12-02-x1.md"

# A session file can hold NUL bytes, on a line of their own or next to a record.
nuls() { head -c "$1" /dev/zero; }
said() {
  # said <role> <text>: one Claude Code message on the PR's branch, with no newline.
  printf '{"type":"%s","cwd":"%s","gitBranch":"feature/retry-uploads","timestamp":"2026-12-02T09:00:00Z","message":{"role":"%s","content":"%s"}}' \
    "$1" "$SANDBOX/work/app" "$1" "$2"
}
collect_from() {
  # collect_from <Claude config folder> <out>: collects from that folder's sessions only.
  (export CLAUDE_CONFIG_DIR="$1" CODEX_HOME="$SANDBOX/no-codex" && supplements collect --out "$2")
}
nul_log="$SANDBOX/nul/projects/-work-app/s-nul.jsonl"
broken_log="$SANDBOX/broken/projects/-work-app/s-broken.jsonl"
mkdir -p "$(dirname "$nul_log")" "$(dirname "$broken_log")"
{
  said user "NUL-BEFORE: retry in src/upload.js." && echo
  nuls 1769 && echo
  said assistant "NUL-AFTER: src/upload.js retries." && echo
  printf ' ' && nuls 2 && printf '\t\r\n'
  echo
  nuls 64 && said user "NUL-JOINED: cap src/upload.js." && echo
  said assistant "NUL-TAIL: src/upload.js is capped." && nuls 64
} >"$nul_log"
{
  said user "Retry in src/upload.js." && echo
  echo
  nuls 8 && echo
  nuls 8 && echo '{"type":"user","message":"CUT-OFF'
  said assistant "AFTER-CUT: src/upload.js retries." && echo
} >"$broken_log"

collect_from "$SANDBOX/nul" "$SANDBOX/out-nul" >"$SANDBOX/log" 2>&1 && rc=0 || { rc=$?; cat "$SANDBOX/log"; }
check "collect reads past a line of NUL bytes" test "$rc" -eq 0
nul_md="$SANDBOX/out-nul/sessions/claude-code-s-nul.md"
for word in NUL-BEFORE NUL-AFTER NUL-JOINED NUL-TAIL; do
  check "collect keeps the $word record" grep -qs "^$word" "$nul_md"
done
for want in 3:NUL-AFTER 6:NUL-JOINED 7:NUL-TAIL; do
  supplements around "$nul_log" "${want#*:}" >"$SANDBOX/around" 2>&1 || true
  check "around finds ${want#*:} on line ${want%%:*} of the file" grep -q "^## line ${want%%:*} " "$SANDBOX/around"
done
collect_from "$SANDBOX/broken" "$SANDBOX/out-broken" >"$SANDBOX/log" 2>&1 && rc=0 || rc=$?
check "collect still refuses a broken line that holds text" test "$rc" -ne 0
check "and names its line in the file" grep -q "s-broken.jsonl:4: " "$SANDBOX/log"
supplements around "$broken_log" CUT-OFF >"$SANDBOX/around" 2>&1 && rc=0 || rc=$?
check "around refuses a broken line that names the text" test "$rc" -ne 0
check "and names its line in the file" grep -q "s-broken.jsonl:4: " "$SANDBOX/around"
supplements around "$broken_log" AFTER-CUT >"$SANDBOX/around" 2>&1 || true
check "around finds a record past a broken line that does not name the text" grep -q '^## line 5 ' "$SANDBOX/around"

cat >"$FAKE_GH/issue-comments" <<EOF
{"user":{"login":"me"},"body":"https://github.com/acme/app/blob/$C1/src/upload.js#L1-L5\nOlder supplement.","created_at":"2026-12-01T10:00:00Z","html_url":"https://github.com/acme/app/pull/7#issuecomment-1"}
{"user":{"login":"me"},"body":"\nhttps://github.com/acme/app/blob/$C2/src/upload.js#L10-L20\nCapped retries.","created_at":"2026-12-02T10:00:00Z","html_url":"https://github.com/acme/app/pull/7#issuecomment-2"}
{"user":{"login":"rev"},"body":"https://github.com/acme/app/blob/$C3/src/upload.js#L1\nA reviewer's link.","created_at":"2026-12-03T10:00:00Z","html_url":"https://github.com/acme/app/pull/7#issuecomment-3"}
{"user":{"login":"me"},"body":"Thanks, see https://github.com/acme/app/blob/$C3/x.js","created_at":"2026-12-03T11:00:00Z","html_url":"https://github.com/acme/app/pull/7#issuecomment-4"}
{"id":5,"user":{"login":"me"},"body":"https://github.com/acme/app/blob/$C3/x.js#L3 is the reason.","created_at":"2026-12-03T12:00:00Z","html_url":"https://github.com/acme/app/pull/7#issuecomment-5"}
EOF
echo '{"id":5,"minimized":true}' >"$FAKE_GH/graphql-comments"
echo '{"id":11,"minimized":false,"resolved":true,"outdated":true}' >"$FAKE_GH/graphql-threads"
supplements collect --pr 7 --out "$SANDBOX/out2" >"$SANDBOX/log" 2>&1 || cat "$SANDBOX/log"
check "the newest supplement by the gh user is the boundary" test "$(field "$SANDBOX/out2" 'since.sha')" = "$C2"
check "a hidden comment is marked easy to miss" test "$(field "$SANDBOX/out2" 'discussion.find(d=>/-5$/.test(d.url)).missable')" = "hidden comment"
check "a resolved thread is marked easy to miss" test "$(field "$SANDBOX/out2" 'discussion.find(d=>d.id===11).missable')" = "resolved thread"
check "only commits after it are in range" test "$(field "$SANDBOX/out2" 'commits.map(c=>c.sha).join()')" = "$MERGE,$C3"
check "the range diff holds the commits' own changes" grep -qx '+log(lastError)' "$SANDBOX/out2/range.diff"
check "changes a merge brought in from the base stay out" test -z "$(grep FROM_MAIN "$SANDBOX/out2/range.diff")"

sed "s/$C2/$OLD/" "$FAKE_GH/issue-comments" >"$FAKE_GH/tmp" && mv "$FAKE_GH/tmp" "$FAKE_GH/issue-comments"
supplements collect --pr 7 --out "$SANDBOX/out3" >"$SANDBOX/log" 2>&1 || cat "$SANDBOX/log"
check "a rebased-away commit falls back to the whole PR" test "$(field "$SANDBOX/out3" 'commits.length')" = 4

mkdir -p "$SANDBOX/work/app/.agents"
printf -- '---\nmode: post\n---\n\n- Write in Japanese.\n' >"$SANDBOX/work/app/.agents/pr-supplements.md"
supplements collect --out "$SANDBOX/out4" >"$SANDBOX/log" 2>&1 || cat "$SANDBOX/log"
check "settings are found at the checkout root" test "$(field "$SANDBOX/out4" 'settings.mode')" = post
check "the settings body becomes the rules" test "$(field "$SANDBOX/out4" 'settings.rules')" = "- Write in Japanese."
printf -- '---\nmode: draft\n---\nOther rules.\n' >"$SANDBOX/other.md"
supplements collect --config "$SANDBOX/other.md" --out "$SANDBOX/out5" >"$SANDBOX/log" 2>&1 || cat "$SANDBOX/log"
check "--config wins over the checkout's file" test "$(field "$SANDBOX/out5" 'settings.mode')" = draft
printf -- '---\nmode: "draft"\n---\n' >"$SANDBOX/quoted.md"
supplements collect --config "$SANDBOX/quoted.md" --out "$SANDBOX/out7" >"$SANDBOX/log" 2>&1 || cat "$SANDBOX/log"
check "a quoted mode is read" test "$(field "$SANDBOX/out7" 'settings.mode')" = draft
printf -- '---\nmode: publish\n---\n' >"$SANDBOX/bad.md"
supplements collect --config "$SANDBOX/bad.md" --out "$SANDBOX/out6" >"$SANDBOX/log" 2>&1 && rc=0 || rc=$?
check "an unknown mode is refused" test "$rc" -ne 0
printf -- '---\nlanguage: ja\n---\n' >"$SANDBOX/bad.md"
supplements collect --config "$SANDBOX/bad.md" --out "$SANDBOX/out6" >"$SANDBOX/log" 2>&1 && rc=0 || rc=$?
check "an unknown setting is refused and named" grep -q 'unknown setting "language"' "$SANDBOX/log"

mkdir -p "$SANDBOX/drafts"
printf 'https://github.com/acme/app/blob/%s/src/upload.js#L1-L3\nWhy and what.\n' "$C3" >"$SANDBOX/drafts/01.md"
printf 'https://github.com/acme/app/blob/%s/src/log.js#L4\nSecond topic.\n' "$C3" >"$SANDBOX/drafts/02.md"
printf 'https://github.com/acme/app/blob/%s/src/upload.js#L1\nStale.\n' "$C2" >"$SANDBOX/drafts/stale.md"
printf 'No link.\n' >"$SANDBOX/drafts/nolink.md"
printf 'https://github.com/acme/app/blob/%s/src/log.js#L4\nNo record says why the log line moved.\n' "$C3" >"$SANDBOX/unexplained.md"

: >"$FAKE_GH/calls"
supplements post --pr 7 --config "$SANDBOX/other.md" "$SANDBOX/drafts/01.md" >"$SANDBOX/log" 2>&1 && rc=0 || rc=$?
check "draft mode refuses to post" test "$rc" -ne 0
supplements post --pr 7 "$SANDBOX/drafts/01.md" "$SANDBOX/drafts/stale.md" >"$SANDBOX/log" 2>&1 && rc=0 || rc=$?
check "a draft linking to an old head is refused" grep -q 'head is now' "$SANDBOX/log"
supplements post --pr 7 "$SANDBOX/drafts/nolink.md" >"$SANDBOX/log" 2>&1 && rc=0 || rc=$?
check "a draft without a permalink first is refused" grep -q 'first line must be a permalink' "$SANDBOX/log"
supplements post --pr 7 "$SANDBOX/drafts/01.md" "$SANDBOX/unexplained.md" >"$SANDBOX/log" 2>&1 && rc=0 || rc=$?
check "the list of changes without a reason is never posted" grep -q 'unexplained.md: post only files in a drafts/ folder' "$SANDBOX/log"
check "nothing is posted when any draft is refused" test -z "$(grep '^pr comment' "$FAKE_GH/calls")"
supplements post --pr 7 "$SANDBOX/drafts/01.md" "$SANDBOX/drafts/02.md" >"$SANDBOX/log" 2>&1 || cat "$SANDBOX/log"
check "post mode posts each draft as its own conversation comment" test "$(grep -c '^pr comment 7 -R acme/app --body-file -' "$FAKE_GH/calls")" = 2
check "the posted bodies are the drafts, in order" test "$(cat "$FAKE_GH"/posted-* | grep -c 'topic\|Why and what')" = 2
check "post prints each comment URL" test "$(grep -c 'issuecomment-' "$SANDBOX/log")" = 2
printf 'https://github.com/acme/app/blob/%s/src/a.js#L1\nFAILME\n' "$C3" >"$SANDBOX/drafts/03.md"
supplements post --pr 7 "$SANDBOX/drafts/01.md" "$SANDBOX/drafts/03.md" "$SANDBOX/drafts/02.md" >"$SANDBOX/log" 2>&1 && rc=0 || rc=$?
check "a failed post stops and says which drafts are left" grep -q "Posted 1 of 3. Post only the rest: $SANDBOX/drafts/03.md $SANDBOX/drafts/02.md" "$SANDBOX/log"

if [[ "$FAILURES" -gt 0 ]]; then
  echo "test-add-pr-supplements: $FAILURES failure(s)." >&2
  exit 1
fi
echo "test-add-pr-supplements: all passed."
