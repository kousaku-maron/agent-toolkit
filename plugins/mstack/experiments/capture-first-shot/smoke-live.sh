#!/usr/bin/env bash
set -euo pipefail
# Drives the example page through live.mjs without AI, the way an agent would: one failing step that live.mjs must
# refuse, a reset, then the scenes. Saves the scenario and checks that replay.mjs prints ok for it.
#   ./smoke-live.sh
HERE="$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)"
SKILL="$HERE/../../skills/capture"
WORK="$(mktemp -d /var/tmp/live-smoke.XXXXXX)"
URL="file://$SKILL/example/page.html"
live() { node "$HERE/live.mjs" "$@"; }
trap 'live stop "$WORK/s" >/dev/null 2>&1 || true' EXIT

live start "$WORK/s" --url "$URL" >/dev/null
# open() starts on a blank page in the real capture, so an open step that never goes to url must fail here too.
if live open "$WORK/s" 'await page.getByRole("button", { name: "Save", exact: true }).waitFor({ timeout: 1000 })' >/dev/null; then
  echo "FAIL: live.mjs kept an open step that never goes to url" >&2
  exit 1
fi
live open "$WORK/s" 'await page.goto(url)' >/dev/null
live run "$WORK/s" 'const state = page.locator("#state")
await say("The changes are not saved yet")
await wait(1500)
await zoom(state)' >/dev/null
# Zoomed in on the state in the bottom bar, "+1 hour" at the top is outside the zoomed region, so this step must fail and not be kept.
if live run "$WORK/s" 'await say("Press +1 hour")
await click(page.getByRole("button", { name: "+1 hour" }))' >"$WORK/refused.txt"; then
  echo "FAIL: live.mjs kept a click outside the zoomed region" >&2
  exit 1
fi
grep -q "outside the zoomed region" "$WORK/refused.txt"
live reset "$WORK/s" >/dev/null
# A tool called without await breaks the real capture, so live.mjs must refuse it.
if live run "$WORK/s" 'say("No await")' >/dev/null; then
  echo "FAIL: live.mjs kept a tool call without await" >&2
  exit 1
fi
live run "$WORK/s" 'const confirm = page.getByRole("dialog", { name: "Confirm" })
await say("Press Save")
await zoomOut()
await click(page.getByRole("button", { name: "Save", exact: true }))
await zoom(confirm)
await wait(1200)' >/dev/null
live run "$WORK/s" 'const confirm = page.getByRole("dialog", { name: "Confirm" })
const done = page.getByRole("dialog", { name: "Done" })
await say("Confirm with Save changes")
await click(confirm.getByRole("button", { name: "Save changes" }))
await zoom(done)
await fast(() => done.getByText("Done saving.").waitFor())' >/dev/null
live run "$WORK/s" 'const state = page.locator("#state")
const done = page.getByRole("dialog", { name: "Done" })
await say("Saved shows after the dialog closes")
await click(done.getByRole("button", { name: "Close" }))
await zoom(state)
await frame(state)
await wait(1800)
if ((await state.textContent()) !== "Saved") throw new Error("the state is not Saved")
await cover()
await frame(null)
await zoomOut()' >/dev/null
live save "$WORK/s" "$WORK/save.mjs" --form video --about "Pressing Save goes through two dialogs until the state shows Saved." --mask "#user"
cat "$WORK/save.mjs"
node "$SKILL/scripts/replay.mjs" "$WORK/out" --url "$URL" "$WORK/save.mjs" | tail -1
