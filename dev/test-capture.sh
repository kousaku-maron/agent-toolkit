#!/usr/bin/env bash
set -euo pipefail

# Tests what skills/mstack/skills/capture promises without a browser: that only
# the user can start it, the clear error when Playwright is missing, how replay
# finds and checks saved scenarios before it needs a browser, what scan flags
# before scenarios are committed, and how the two takes of a comparison and the
# fast-forwards are timed.
# dev/test-marketplace.sh covers the install. The videos need a browser:
# skills/mstack/skills/capture/example/ holds the page and scenarios.
#
#   ./dev/test-capture.sh

SCRIPT_DIR="$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)"
. "$SCRIPT_DIR/lib/system-bash.sh"
ROOT="$(CDPATH='' cd -- "$SCRIPT_DIR/.." && pwd)"
SANDBOX="$(mktemp -d)"
trap 'rm -rf "$SANDBOX"' EXIT
export HOME="$SANDBOX/home"
mkdir -p "$HOME"
unset XDG_CACHE_HOME
cd "$ROOT"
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

frontmatter="$(awk 'NR > 1 && /^---$/ { exit } NR > 1' skills/mstack/skills/capture/SKILL.md)"
check "the model cannot start /capture by itself" grep -qx 'disable-model-invocation: true' <<<"$frontmatter"

CAPTURE="$ROOT/skills/mstack/skills/capture"
names_both_installs() {
  grep -q 'npm install --prefix' <<<"$1" && grep -q 'playwright-core" install chromium' <<<"$1"
}
not_grep() {
  ! grep -q "$1" <<<"$2"
}

out="$(node "$CAPTURE/scripts/shoot.mjs" "$CAPTURE/example/demo.mjs" "$SANDBOX/take" --url about:blank 2>&1)" && rc=0 || rc=$?
check "a missing Playwright fails" test "$rc" -ne 0
check "a missing Playwright names the install command" grep -q 'npm install --prefix' <<<"$out"

out="$(node "$CAPTURE/scripts/preflight.mjs" 2>&1)" && rc=0 || rc=$?
check "preflight fails without Playwright" test "$rc" -ne 0
check "preflight names both install commands" names_both_installs "$out"

# replay runs from the target repository, so each case gets its own folder.
repo="$SANDBOX/repo"
mkdir -p "$repo"
cd "$repo"
out="$(node "$CAPTURE/scripts/replay.mjs" "$SANDBOX/out-none" --url http://127.0.0.1:3000 2>&1)" && rc=0 || rc=$?
check "replay with no scenarios fails" test "$rc" -ne 0
check "replay with no scenarios says so" grep -q 'no scenarios' <<<"$out"

out="$(node "$CAPTURE/scripts/replay.mjs" "$SANDBOX/out-pair" --url http://127.0.0.1:3000 "$CAPTURE/example/demo.mjs" "$CAPTURE/example/compare.mjs" 2>&1)" && rc=0 || rc=$?
check "a comparison without --before-url fails" test "$rc" -ne 0
check "a comparison without --before-url names the scenario" grep -q 'compare.mjs: .*--before-url' <<<"$out"
check "a comparison without --before-url stops before the browser" not_grep 'npm install' "$out"
check "a comparison without --before-url leaves no output folder" test ! -e "$SANDBOX/out-pair"

printf 'export default { form: "gif", async open() {}, async run() {} }\n' >bad-form.mjs
out="$(node "$CAPTURE/scripts/replay.mjs" "$SANDBOX/out-bad" --url http://127.0.0.1:3000 bad-form.mjs 2>&1)" && rc=0 || rc=$?
check "a scenario with an unknown form fails" test "$rc" -ne 0
check "a scenario with an unknown form names the file and form" grep -q 'bad-form.mjs: form' <<<"$out"

mkdir -p .agents/capture
cp "$CAPTURE/example/demo.mjs" .agents/capture/
out="$(node "$CAPTURE/scripts/replay.mjs" "$SANDBOX/out-saved" --url http://127.0.0.1:3000 2>&1)" && rc=0 || rc=$?
check "replay picks up the saved scenarios and reaches the browser check" names_both_installs "$out"
cd "$ROOT"

# Fake secrets are assembled here, so this file never holds one.
cat >"$SANDBOX/leaky.md" <<EOF
mail: taro@corp-mail.jp
url: https://api.my-service.co.jp/v1/orders
path: /ho${EMPTY:-}me/alice/app
key: ghp_$(printf '%036d' 0)
EOF
out="$(node "$CAPTURE/scripts/scan.mjs" "$SANDBOX/leaky.md" 2>&1)" && rc=0 || rc=$?
check "scan fails on leaked values" test "$rc" -ne 0
for line in 1 2 3 4; do
  check "scan reports line $line of the leaky file" grep -q "leaky.md:$line: " <<<"$out"
done

cat >"$SANDBOX/clean.md" <<'EOF'
mail: taro@example.com, hanako@shop.example.org
url: https://example.com/a, http://localhost:3000/x, http://127.0.0.1:8080/healthz, http://app.localhost/
EOF
scan_passes() {
  node "$CAPTURE/scripts/scan.mjs" "$1" >/dev/null
}
check "scan passes example.com, localhost and 127.0.0.1" scan_passes "$SANDBOX/clean.md"

check "a comparison starts each scene on both sides together" node --input-type=module -e '
import assert from "node:assert/strict"
import { alignScenes, takeTime, videoTime } from "./skills/mstack/skills/capture/scripts/timeline.mjs"
// before: scenes of 1000 and 500 ms. after: scenes of 400 and 900 ms.
const scenes = alignScenes([[0, 1000], [0, 400]], [1500, 1300])
const at = (t) => [takeTime(scenes, 0, t), takeTime(scenes, 1, t)]
assert.deepEqual(at(0), [0, 0])
// The shorter side waits just before its next scene, so its caption does not run ahead.
assert.deepEqual(at(700), [700, 399])
assert.deepEqual(at(1000), [1000, 400])
assert.equal(videoTime(scenes, 1, 400), 1000)
assert.deepEqual(at(1800), [1500, 1200])
assert.deepEqual(at(1900), [1500, 1300])
assert.throws(() => alignScenes([[0, 10], [0]], [20, 20]), /say/)
'

check "a long wait is fast-forwarded and labelled, a short one is kept" node --input-type=module -e '
import assert from "node:assert/strict"
import { squeezeWaits, thinFrames } from "./skills/mstack/skills/capture/scripts/timeline.mjs"
const { now, spans } = squeezeWaits([{ from: 1000, to: 2000 }, { from: 5000, to: 11000 }])
assert.deepEqual([0, 2000, 5000, 8000, 11000, 12000].map(now), [0, 2000, 5000, 5750, 6500, 7500])
assert.deepEqual(spans, [{ t: 5000, ms: 1500, text: "Fast-forward 6s" }])
// Frames packed together by the squeeze thin out, but the newest one stays.
assert.deepEqual(thinFrames([0, 5, 10, 40, 41, 900].map((t) => ({ t }))).map((f) => f.t), [10, 41, 900])
'

if [[ "$FAILURES" -gt 0 ]]; then
  echo "test-capture: $FAILURES failure(s)." >&2
  exit 1
fi
echo "test-capture: all passed."
