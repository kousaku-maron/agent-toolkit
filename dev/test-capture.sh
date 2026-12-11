#!/usr/bin/env bash
set -euo pipefail

# Tests what skills/capture promises without a browser: the documented install
# and uninstall commands, that only the user can start it, the clear error when
# Playwright is missing, and how a comparison lines up its two takes. The
# videos need a browser: skills/capture/example/ holds the page and scenarios.
#
#   ./dev/test-capture.sh

SCRIPT_DIR="$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)"
. "$SCRIPT_DIR/lib/system-bash.sh"
ROOT="$(CDPATH='' cd -- "$SCRIPT_DIR/.." && pwd)"
SANDBOX="$(mktemp -d)"
trap 'rm -rf "$SANDBOX"' EXIT
export HOME="$SANDBOX/home"
mkdir -p "$HOME"
unset XDG_CACHE_HOME CLAUDE_CONFIG_DIR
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
# commands <readme> <heading>: prints the bash block under that heading.
# index(), not ==: macOS awk compares with the locale's collation, which takes
# two different Japanese headings for equal.
commands() { awk -v h="## $2" 'index($0, h) == 1 { on = 1 } on && /^```$/ { exit } on && code { print } on && /^```bash$/ { code = 1 }' "$1"; }
home_entries() { (cd "$HOME" && find . ! -type d | LC_ALL=C sort); }

for names in "README.md|Install|Uninstall" "README.ja.md|入れ方|外し方"; do
  IFS='|' read -r readme install uninstall <<<"$names"
  commands "skills/$readme" "$install" >"$SANDBOX/install.sh"
  commands "skills/$readme" "$uninstall" >"$SANDBOX/uninstall.sh"
  /bin/bash -eu "$SANDBOX/install.sh"
  /bin/bash -eu "$SANDBOX/install.sh"
  check "$readme: installing twice adds only the skill link" test "$(home_entries)" = "./.claude/skills/capture"
  check "$readme: the link reaches SKILL.md" test -f "$HOME/.claude/skills/capture/SKILL.md"
  check "$readme: installing leaves the checkout alone" test ! -e skills/capture/capture
  /bin/bash -eu "$SANDBOX/uninstall.sh"
  check "$readme: uninstalling removes everything" test -z "$(home_entries)"
done

frontmatter="$(awk 'NR > 1 && /^---$/ { exit } NR > 1' skills/capture/SKILL.md)"
check "the model cannot start /capture by itself" grep -qx 'disable-model-invocation: true' <<<"$frontmatter"

out="$(node skills/capture/scripts/shoot.mjs skills/capture/example/demo.mjs "$SANDBOX/take" --url about:blank 2>&1)" && rc=0 || rc=$?
check "a missing Playwright fails" test "$rc" -ne 0
check "a missing Playwright names the install command" grep -q 'npm install --prefix' <<<"$out"

check "a comparison starts each scene on both sides together" node --input-type=module -e '
import assert from "node:assert/strict"
import { alignScenes, takeTime, videoTime } from "./skills/capture/scripts/timeline.mjs"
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
import { squeezeWaits, thinFrames } from "./skills/capture/scripts/timeline.mjs"
const { now, spans } = squeezeWaits([{ from: 1000, to: 2000 }, { from: 5000, to: 11000 }])
assert.deepEqual([0, 2000, 5000, 8000, 11000, 12000].map(now), [0, 2000, 5000, 5750, 6500, 7500])
assert.deepEqual(spans, [{ t: 5000, ms: 1500, text: "6秒を早送り" }])
// Frames packed together by the squeeze thin out, but the newest one stays.
assert.deepEqual(thinFrames([0, 5, 10, 40, 41, 900].map((t) => ({ t }))).map((f) => f.t), [10, 41, 900])
'

if [[ "$FAILURES" -gt 0 ]]; then
  echo "test-capture: $FAILURES failure(s)." >&2
  exit 1
fi
echo "test-capture: all passed."
