#!/usr/bin/env bash
set -euo pipefail

# Tests that .claude-plugin/marketplace.json lists every plugin under skills/
# and nothing else, and that each skill sits at skills/<plugin>/skills/<name>/,
# so a new skill cannot ship without a way to install it. CI has no claude, so
# this reads only the files; `claude plugin validate .` checks the manifest
# against Claude Code's own schema.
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
const plugins = Array.isArray(market.plugins) ? market.plugins : []
const folders = readdirSync(join(root, "skills"), { withFileTypes: true }).filter((d) => d.isDirectory()).map((d) => d.name)
const skillsOf = {}
for (const name of readdirSync(join(root, "skills"), { recursive: true })) {
  if (!name.endsWith("SKILL.md")) continue
  const parts = name.split("/")
  if (parts.length === 4 && parts[1] === "skills") (skillsOf[parts[0]] ??= []).push(parts[2])
  else say(`skills/${name} is not at skills/<plugin>/skills/<name>/SKILL.md. Move it into a plugin, so that the marketplace can list it.`)
}
for (const plugin of folders) {
  const listed = plugins.filter((p) => p.name === plugin)
  if (listed.length !== 1 || listed[0].source !== `./skills/${plugin}`) say(`skills/${plugin} is not listed exactly once. Add { "name": "${plugin}", "source": "./skills/${plugin}", "description": ... } to plugins in ${file}.`)
  if (!skillsOf[plugin]) say(`skills/${plugin} has no skill. Add skills/${plugin}/skills/<name>/SKILL.md or remove the folder.`)
  for (const name of skillsOf[plugin] ?? []) {
    if (!readFileSync(join(root, "skills", plugin, "skills", name, "SKILL.md"), "utf8").split("\n").includes(`name: ${name}`)) say(`skills/${plugin}/skills/${name}/SKILL.md: name must match its folder, so that /${plugin}:${name} starts it.`)
  }
}
for (const p of plugins) {
  if (!folders.includes(p.name)) say(`${file} lists "${p.name}", but skills/${p.name}/ does not exist. Remove the entry.`)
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

check "marketplace.json lists every plugin" "" "$ROOT"

copy unlisted
mkdir -p "$SANDBOX/unlisted/skills/extra/skills/extra"
printf -- '---\nname: extra\n---\n' >"$SANDBOX/unlisted/skills/extra/skills/extra/SKILL.md"
check "an unlisted plugin fails" "skills/extra is not listed exactly once" "$SANDBOX/unlisted"

copy removed
rm -r "$SANDBOX/removed/skills/mstack"
check "an entry without a plugin folder fails" 'lists "mstack"' "$SANDBOX/removed"

copy empty
rm -r "$SANDBOX/empty/skills/mstack/skills"
check "a plugin without a skill fails" "skills/mstack has no skill" "$SANDBOX/empty"

copy renamed
skill="$SANDBOX/renamed/skills/mstack/skills/capture/SKILL.md"
sed 's/^name: capture$/name: other/' "$skill" >"$SANDBOX/SKILL.md" && mv "$SANDBOX/SKILL.md" "$skill"
check "a skill named unlike its folder fails" "name must match its folder" "$SANDBOX/renamed"

copy versioned
sed 's/"name": "mstack",/"name": "mstack", "version": "1.0.0",/' "$ROOT/.claude-plugin/marketplace.json" >"$SANDBOX/versioned/.claude-plugin/marketplace.json"
check "a fixed version fails" "sets version" "$SANDBOX/versioned"

copy manifest
mkdir "$SANDBOX/manifest/skills/mstack/.claude-plugin"
echo '{ "name": "mstack", "version": "1.0.0" }' >"$SANDBOX/manifest/skills/mstack/.claude-plugin/plugin.json"
check "a fixed version in plugin.json fails" "sets version" "$SANDBOX/manifest"

copy loose
mkdir -p "$SANDBOX/loose/skills/mstack/extra"
printf -- '---\nname: extra\n---\n' >"$SANDBOX/loose/skills/mstack/extra/SKILL.md"
check "a skill outside a plugin's skills/ fails" "skills/mstack/extra/SKILL.md is not at" "$SANDBOX/loose"

copy twice
sed 's|"plugins": \[|"plugins": [{ "name": "mstack", "source": "./other", "description": "x" },|' "$ROOT/.claude-plugin/marketplace.json" >"$SANDBOX/twice/.claude-plugin/marketplace.json"
check "a plugin listed twice fails" "skills/mstack is not listed exactly once" "$SANDBOX/twice"

copy broken
echo '{' >"$SANDBOX/broken/.claude-plugin/marketplace.json"
check "broken JSON fails" "cannot be read as JSON" "$SANDBOX/broken"

if [[ "$FAILURES" -gt 0 ]]; then
  echo "test-marketplace: $FAILURES failure(s)." >&2
  exit 1
fi
echo "test-marketplace: all passed."
