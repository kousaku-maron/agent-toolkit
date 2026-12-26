#!/usr/bin/env bash
set -euo pipefail

# Creates orca/automations/<name>/ from dev/automation-template/, a small
# Automation that works and finds nothing to do. A name that cannot be used, or
# a failure on the way, leaves nothing behind.
#
#   ./dev/new-automation.sh <name>

[[ $# -eq 1 && "$1" != -* ]] || { echo "usage: $0 <name>, such as my-automation" >&2; exit 2; }
export LC_ALL=C # [a-z] holds no capital letter in any locale
name="$1" module="${1//-/_}"
cd "$(CDPATH='' cd -- "$(dirname -- "$0")/.." && pwd)"
. dev/lib/repo-files.sh
. dev/lib/automation-template.sh
dir="orca/automations/$name"

command -v python3 > /dev/null && command -v perl > /dev/null || { echo "new-automation: install python3 and perl first." >&2; exit 1; }
refuse() {
  echo "new-automation: '$name' $1. Nothing was written." >&2
  exit 1
}
[[ "$name" =~ ^[a-z][a-z0-9]*(-[a-z0-9]+)*$ ]] \
  || refuse "is not a name. Use lowercase letters and digits, in words joined by one '-', such as my-automation"
[[ ! -e "$dir" && ! -L "$dir" ]] || refuse "is taken: $dir exists. Choose another name"
# scripts/<module>.py would hide a module of Python or orca/lib from the others.
python3 -I -S - "$module" <<'PY' || refuse "is the name of a Python or orca/lib module or keyword. Add a word, such as $name-bot"
import importlib.util, keyword, sys
sys.path.append("orca/lib")
sys.exit(keyword.iskeyword(sys.argv[1]) or importlib.util.find_spec(sys.argv[1]) is not None)
PY
FILES=()
while IFS= read -r f; do FILES+=("$f"); done < <(repo_files)
# dev/check-repo.sh would take a word the code in orca/ already uses for a
# dependency on the new Automation. The README stands for its folder.
used="$(perl dev/lib/check-automation-deps.pl "${FILES[@]}" "$dir/README.md" | grep -F " depends on $name. " || true)"
[[ -z "$used" ]] || refuse "is a word that code in orca/ already uses (${used%% depends on *}). Add a word, such as $name-bot"

title="$(printf '%s\n' "$name" | awk -F- '{ for (i = 1; i <= NF; i++) printf "%s%s%s", (i > 1 ? " " : ""), toupper(substr($i, 1, 1)), substr($i, 2) }')"
# Everything is written beside the folder and moved there in one step.
tmp="$(mktemp -d orca/automations/.new-automation.XXXXXX)"
trap 'rm -rf "$tmp"' EXIT
for f in "${FILES[@]}"; do
  [[ "$f" == "$AUTOMATION_TEMPLATE"/* ]] || continue
  out="$tmp/$name/$(automation_part "$f" "$name")"
  mkdir -p "$(dirname "$out")"
  sed -e "s/my-automation/$name/g" -e "s/my_automation/$module/g" -e "s/My Automation/$title/g" "$f" > "$out"
  [[ ! -x "$f" ]] || chmod +x "$out"
done
mv "$tmp/$name" "$dir"

cat <<EOF
Created $dir/. It finds nothing to do yet, and its tests pass:
  ./$dir/tests/test-$name.sh
Next:
  1. Replace each line that says $AUTOMATION_TODO. CI fails while one is left:
     grep -rnF '$AUTOMATION_TODO' $dir
  2. Add a row for it to the table in orca/README.md and orca/README.ja.md.
EOF
