#!/usr/bin/env bash
set -euo pipefail

# Tests that .claude-plugin/marketplace.json lists every plugin under plugins/
# and nothing else, and that each skill sits at plugins/<plugin>/skills/<name>/,
# so a new skill cannot ship without a way to install it. Each plugin also needs
# its Codex marketplace entry and its Codex, Grok Build, Antigravity, and
# OpenCode manifests, and each skill with disable-model-invocation: true needs
# agents/openai.yaml, which keeps Codex from starting it on its own. CI has no
# claude, so this reads only the files; `claude plugin validate .` checks the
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
if (market.name !== "agent-toolkit") say(`${file}: name must be "agent-toolkit", which the install commands in plugins/README.md use.`)
if (!market.owner?.name) say(`${file}: owner.name is missing.`)
const plugins = Array.isArray(market.plugins) ? market.plugins : []
const codexFile = ".agents/plugins/marketplace.json"
let codex
try {
  codex = JSON.parse(readFileSync(join(root, codexFile), "utf8"))
  if (codex.name !== "agent-toolkit") say(`${codexFile}: name must be "agent-toolkit", which the Codex install commands in plugins/README.md use.`)
} catch (e) {
  say(`${codexFile} cannot be read as JSON: ${e.message}`)
}
const folders = readdirSync(join(root, "plugins"), { withFileTypes: true }).filter((d) => d.isDirectory()).map((d) => d.name)
const skillsOf = {}
for (const name of readdirSync(join(root, "plugins"), { recursive: true })) {
  if (!name.endsWith("SKILL.md")) continue
  const parts = name.split("/")
  if (parts.length === 4 && parts[1] === "skills") (skillsOf[parts[0]] ??= []).push(parts[2])
  else say(`plugins/${name} is not at plugins/<plugin>/skills/<name>/SKILL.md. Move it into a plugin, so that the marketplace can list it.`)
}
for (const plugin of folders) {
  const listed = plugins.filter((p) => p.name === plugin)
  if (listed.length !== 1 || listed[0].source !== `./plugins/${plugin}`) say(`plugins/${plugin} is not listed exactly once. Add { "name": "${plugin}", "source": "./plugins/${plugin}", "description": ... } to plugins in ${file}.`)
  if (!skillsOf[plugin]) say(`plugins/${plugin} has no skill. Add plugins/${plugin}/skills/<name>/SKILL.md or remove the folder.`)
  for (const name of skillsOf[plugin] ?? []) {
    const lines = readFileSync(join(root, "plugins", plugin, "skills", name, "SKILL.md"), "utf8").split("\n")
    if (!lines.includes(`name: ${name}`)) say(`plugins/${plugin}/skills/${name}/SKILL.md: name must match its folder, so that /${plugin}:${name} starts it.`)
    const policy = join("plugins", plugin, "skills", name, "agents/openai.yaml")
    if (lines.includes("disable-model-invocation: true") && !(existsSync(join(root, policy)) && readFileSync(join(root, policy), "utf8").split("\n").some((l) => l.trim() === "allow_implicit_invocation: false"))) say(`plugins/${plugin}/skills/${name}: disable-model-invocation is true, but ${policy} does not set allow_implicit_invocation: false. Copy agents/openai.yaml from another skill, so that Codex starts it only from $${plugin}:${name}.`)
  }
  const codexPlugins = Array.isArray(codex?.plugins) ? codex.plugins : []
  if (codex && codexPlugins.filter((p) => p.name === plugin && p.source?.path === `./plugins/${plugin}`).length !== 1) say(`plugins/${plugin} is not listed exactly once in ${codexFile}. Copy the mstack entry and change the name and path.`)
  for (const manifest of [".codex-plugin/plugin.json", ".grok-plugin/plugin.json", ".antigravity-plugin/plugin.json", "package.json"]) {
    const where = join("plugins", plugin, manifest)
    let json
    try {
      json = JSON.parse(readFileSync(join(root, where), "utf8"))
    } catch (e) {
      say(`${where} is missing or not JSON (${e.message}). Copy it from plugins/mstack/ and change the name, so that Codex, Grok Build, Antigravity, and OpenCode can install ${plugin}.`)
      continue
    }
    if (json.name !== plugin) say(`${where}: name must be "${plugin}", the folder name the install commands in plugins/README.md use.`)
    if ("version" in json) say(`${where}: sets version. Remove it: a fixed version stops updates from reaching users.`)
  }
}
for (const p of plugins) {
  if (!folders.includes(p.name)) say(`${file} lists "${p.name}", but plugins/${p.name}/ does not exist. Remove the entry.`)
  if (!p.description) say(`${file}: "${p.name}" has no description.`)
  const manifest = join("plugins", String(p.name), ".claude-plugin/plugin.json")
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
  cp -R "$ROOT/.claude-plugin" "$ROOT/.agents" "$ROOT/plugins" "$SANDBOX/$1/"
}

check "marketplace.json lists every plugin" "" "$ROOT"

copy unlisted
mkdir -p "$SANDBOX/unlisted/plugins/extra/skills/extra"
printf -- '---\nname: extra\n---\n' >"$SANDBOX/unlisted/plugins/extra/skills/extra/SKILL.md"
check "an unlisted plugin fails" "plugins/extra is not listed exactly once" "$SANDBOX/unlisted"

copy removed
rm -r "$SANDBOX/removed/plugins/mstack"
check "an entry without a plugin folder fails" 'lists "mstack"' "$SANDBOX/removed"

copy empty
rm -r "$SANDBOX/empty/plugins/mstack/skills"
check "a plugin without a skill fails" "plugins/mstack has no skill" "$SANDBOX/empty"

copy renamed
skill="$SANDBOX/renamed/plugins/mstack/skills/capture/SKILL.md"
sed 's/^name: capture$/name: other/' "$skill" >"$SANDBOX/SKILL.md" && mv "$SANDBOX/SKILL.md" "$skill"
check "a skill named unlike its folder fails" "name must match its folder" "$SANDBOX/renamed"

copy versioned
sed 's/"name": "mstack",/"name": "mstack", "version": "1.0.0",/' "$ROOT/.claude-plugin/marketplace.json" >"$SANDBOX/versioned/.claude-plugin/marketplace.json"
check "a fixed version fails" "sets version" "$SANDBOX/versioned"

copy manifest
mkdir "$SANDBOX/manifest/plugins/mstack/.claude-plugin"
echo '{ "name": "mstack", "version": "1.0.0" }' >"$SANDBOX/manifest/plugins/mstack/.claude-plugin/plugin.json"
check "a fixed version in plugin.json fails" "sets version" "$SANDBOX/manifest"

copy loose
mkdir -p "$SANDBOX/loose/plugins/mstack/extra"
printf -- '---\nname: extra\n---\n' >"$SANDBOX/loose/plugins/mstack/extra/SKILL.md"
check "a skill outside a plugin's skills/ fails" "plugins/mstack/extra/SKILL.md is not at" "$SANDBOX/loose"

copy twice
sed 's|"plugins": \[|"plugins": [{ "name": "mstack", "source": "./other", "description": "x" },|' "$ROOT/.claude-plugin/marketplace.json" >"$SANDBOX/twice/.claude-plugin/marketplace.json"
check "a plugin listed twice fails" "plugins/mstack is not listed exactly once" "$SANDBOX/twice"

copy broken
echo '{' >"$SANDBOX/broken/.claude-plugin/marketplace.json"
check "broken JSON fails" "cannot be read as JSON" "$SANDBOX/broken"

copy implicit
rm "$SANDBOX/implicit/plugins/mstack/skills/capture/agents/openai.yaml"
check "a manual-only skill without the Codex policy fails" "does not set allow_implicit_invocation: false" "$SANDBOX/implicit"

copy nocodex
sed 's|"path": "./plugins/mstack"|"path": "./plugins/other"|' "$ROOT/.agents/plugins/marketplace.json" >"$SANDBOX/nocodex/.agents/plugins/marketplace.json"
check "a plugin missing from the Codex marketplace fails" "is not listed exactly once in .agents/plugins/marketplace.json" "$SANDBOX/nocodex"

copy nogrok
rm -r "$SANDBOX/nogrok/plugins/mstack/.grok-plugin"
check "a plugin without a Grok Build manifest fails" "plugins/mstack/.grok-plugin/plugin.json is missing" "$SANDBOX/nogrok"

copy codexversion
sed 's|"name": "mstack",|"name": "mstack", "version": "1.0.0",|' "$ROOT/plugins/mstack/.codex-plugin/plugin.json" >"$SANDBOX/codexversion/plugins/mstack/.codex-plugin/plugin.json"
check "a fixed version in the Codex manifest fails" ".codex-plugin/plugin.json: sets version" "$SANDBOX/codexversion"

if [[ "$FAILURES" -gt 0 ]]; then
  echo "test-marketplace: $FAILURES failure(s)." >&2
  exit 1
fi
echo "test-marketplace: all passed."
