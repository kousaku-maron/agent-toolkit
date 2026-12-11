#!/usr/bin/env bash
set -euo pipefail

# Tests that .claude-plugin/marketplace.json lists every skill under skills/ and
# nothing else, so a new skill cannot ship without a way to install it. CI has
# no claude, so this reads only the files; `claude plugin validate .` checks the
# manifest against Claude Code's own schema.
#
#   ./dev/test-marketplace.sh

SCRIPT_DIR="$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)"
. "$SCRIPT_DIR/lib/system-bash.sh"
ROOT="$(CDPATH='' cd -- "$SCRIPT_DIR/.." && pwd)"
SANDBOX="$(mktemp -d)"
trap 'rm -rf "$SANDBOX"' EXIT
FAILURES=0

# problems <root>: prints one line for each thing to fix under <root>.
problems() {
  node --input-type=module -e '
import { existsSync, readFileSync, readdirSync } from "node:fs"
import { join } from "node:path"
const root = process.argv[1]
const file = ".claude-plugin/marketplace.json"
const say = (text) => console.log(text)
let market
try {
  market = JSON.parse(readFileSync(join(root, file), "utf8"))
} catch (e) {
  say(`${file} cannot be read as JSON: ${e.message}`)
  process.exit()
}
if (market.name !== "agent-toolkit") say(`${file}: name must be "agent-toolkit", which the install commands in skills/README.md use.`)
if (!market.owner?.name) say(`${file}: owner.name is missing.`)
const skills = []
for (const name of readdirSync(join(root, "skills"), { recursive: true })) {
  if (!name.endsWith("SKILL.md")) continue
  const folder = name.split("/").slice(0, -1)
  if (folder.length === 1) skills.push(folder[0])
  else say(`skills/${name} is nested. Move it to skills/<name>/SKILL.md, so that the marketplace can list it.`)
}
const plugins = Array.isArray(market.plugins) ? market.plugins : []
for (const name of skills) {
  const listed = plugins.filter((p) => p.name === name)
  if (listed.length !== 1 || listed[0].source !== `./skills/${name}`) say(`skills/${name} is not listed exactly once. Add { "name": "${name}", "source": "./skills/${name}", "description": ... } to plugins in ${file}.`)
  if (!readFileSync(join(root, "skills", name, "SKILL.md"), "utf8").split("\n").includes(`name: ${name}`)) say(`skills/${name}/SKILL.md: name must match its folder, so that /${name} starts it.`)
}
for (const p of plugins) {
  if (!skills.includes(p.name)) say(`${file} lists "${p.name}", but skills/${p.name}/SKILL.md does not exist. Remove the entry.`)
  if (!p.description) say(`${file}: "${p.name}" has no description.`)
  const manifest = join("skills", String(p.name), ".claude-plugin/plugin.json")
  for (const [where, json] of [[file, p], [manifest, existsSync(join(root, manifest)) ? JSON.parse(readFileSync(join(root, manifest), "utf8")) : {}]]) {
    if ("version" in json) say(`${where}: "${p.name}" sets version. Remove it: a fixed version stops updates from reaching users.`)
  }
}
' "$1"
}

check() {
  # check <description> <text the problems must contain, empty for none> <root>
  local out
  out="$(problems "$3")"
  if [[ -z "$2" && -z "$out" ]] || [[ -n "$2" && "$out" == *"$2"* ]]; then
    echo "ok   - $1"
  else
    echo "FAIL - $1"
    printf '%s\n' "$out"
    FAILURES=$((FAILURES + 1))
  fi
}
# copy <name>: a fresh copy of the marketplace and skills to break.
copy() {
  mkdir -p "$SANDBOX/$1"
  cp -R "$ROOT/.claude-plugin" "$ROOT/skills" "$SANDBOX/$1/"
}

check "marketplace.json lists every skill" "" "$ROOT"

copy unlisted
mkdir "$SANDBOX/unlisted/skills/extra"
printf -- '---\nname: extra\n---\n' >"$SANDBOX/unlisted/skills/extra/SKILL.md"
check "an unlisted skill fails" "skills/extra is not listed exactly once" "$SANDBOX/unlisted"

copy removed
rm "$SANDBOX/removed/skills/capture/SKILL.md"
check "an entry without a skill fails" 'lists "capture"' "$SANDBOX/removed"

copy versioned
sed 's/"name": "capture",/"name": "capture", "version": "1.0.0",/' "$ROOT/.claude-plugin/marketplace.json" >"$SANDBOX/versioned/.claude-plugin/marketplace.json"
check "a fixed version fails" "sets version" "$SANDBOX/versioned"

copy manifest
mkdir "$SANDBOX/manifest/skills/capture/.claude-plugin"
echo '{ "name": "capture", "version": "1.0.0" }' >"$SANDBOX/manifest/skills/capture/.claude-plugin/plugin.json"
check "a fixed version in plugin.json fails" "sets version" "$SANDBOX/manifest"

copy nested
mkdir -p "$SANDBOX/nested/skills/group/extra"
printf -- '---\nname: extra\n---\n' >"$SANDBOX/nested/skills/group/extra/SKILL.md"
check "a nested skill fails" "skills/group/extra/SKILL.md is nested" "$SANDBOX/nested"

copy twice
sed 's|"plugins": \[|"plugins": [{ "name": "capture", "source": "./other", "description": "x" },|' "$ROOT/.claude-plugin/marketplace.json" >"$SANDBOX/twice/.claude-plugin/marketplace.json"
check "a skill listed twice fails" "skills/capture is not listed exactly once" "$SANDBOX/twice"

copy broken
echo '{' >"$SANDBOX/broken/.claude-plugin/marketplace.json"
check "broken JSON fails" "cannot be read as JSON" "$SANDBOX/broken"

if [[ "$FAILURES" -gt 0 ]]; then
  echo "test-marketplace: $FAILURES failure(s)." >&2
  exit 1
fi
echo "test-marketplace: all passed."
