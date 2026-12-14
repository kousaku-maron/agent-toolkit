#!/usr/bin/env bash
set -euo pipefail

# Installs transcript-healthcheck into an Orca Bot home and registers its Automation on the bot,
# disabled. Rerunning it changes nothing. orca/lib/install.py does the work and
# its --help lists the options.
#
#   install.sh <bot home> --bot <bot name> [--set timezone=<IANA zone>] [--dry-run]

HERE="$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)"
if [[ $# -lt 1 || "$1" == -* ]]; then
  echo "usage: install.sh <bot home> --bot <bot name> [--set <input>=<value>]... [--name <automation name>] [--update] [--dry-run]" >&2
  exit 2
fi
home="$1"
shift
exec python3 "$HERE/../../lib/install.py" automation "$HERE" "$home" "$@"
