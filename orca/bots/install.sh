#!/usr/bin/env bash
set -euo pipefail

# Installs a bot template from this folder into an Orca bot home that Orca
# already created: seeds SOUL.md, MEMORY.md and memory/ where they are
# missing, links the template's skills, and installs each automation it names,
# disabled. Rerunning it changes nothing. orca/lib/install.py does the work
# and its --help lists the options.
#
#   install.sh <bot home> <template> --bot <bot name> [--set timezone=<IANA zone>] [--dry-run]

HERE="$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)"
if [[ $# -lt 2 || "$1" == -* || "$2" == -* ]]; then
  echo "usage: install.sh <bot home> <template> --bot <bot name> [--set <input>=<value>]... [--update] [--dry-run]" >&2
  echo "templates:$(for d in "$HERE"/*/; do [[ -f "$d/bot.json" ]] && printf ' %s' "$(basename "$d")"; done)" >&2
  exit 2
fi
home="$1"
template="$2"
shift 2
if [[ "$template" == */* || ! -f "$HERE/$template/bot.json" ]]; then
  echo "install.sh: no template named $template in $HERE" >&2
  exit 2
fi
exec python3 "$HERE/../lib/install.py" bot "$HERE/$template" "$home" "$@"
