#!/usr/bin/env bash
set -euo pipefail

# Installs caporegime-notion-ticket into an Orca Bot home: links the skill and the
# scripts, and copies the example config when the bot has none. Rerunning it
# changes nothing; it refuses to replace a path it did not create.
#
#   install.sh <bot home>

if [[ $# -ne 1 ]]; then
  echo "usage: install.sh <bot home>" >&2
  exit 2
fi
HERE="$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)"
BOT_HOME="$(CDPATH='' cd -- "$1" && pwd)" || { echo "install.sh: $1 is not a directory" >&2; exit 2; }

link() {
  # link <target> <link path>
  local target="$1" path="$2"
  if [[ -L "$path" && "$(readlink "$path")" == "$target" ]]; then
    echo "ok      $path"
    return 0
  fi
  if [[ -e "$path" || -L "$path" ]]; then
    echo "install.sh: $path exists and is not a link to $target; move it away and rerun" >&2
    return 1
  fi
  mkdir -p "$(dirname -- "$path")"
  ln -s "$target" "$path"
  echo "linked  $path -> $target"
}

link "$HERE/skills/caporegime-notion-ticket" "$BOT_HOME/skills/caporegime-notion-ticket"
link "$HERE/scripts" "$BOT_HOME/scripts/caporegime-notion-ticket"

config="$BOT_HOME/config/caporegime-notion-ticket.yaml"
if [[ -e "$config" ]]; then
  echo "kept    $config"
else
  mkdir -p "$(dirname -- "$config")"
  cp "$HERE/config.example.yaml" "$config"
  echo "copied  $config (edit it before the first run)"
fi
