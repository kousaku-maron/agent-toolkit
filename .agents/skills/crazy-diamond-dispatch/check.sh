#!/usr/bin/env bash
set -euo pipefail

# Model-checks CrazyDiamondStack.tla (configs/Stack*.cfg) and CrazyDiamond.tla
# (the others) with TLC under each config in configs/, one rule at a time where
# a rule breaks, and compares every verdict with expected.tsv. Exit 0: every
# verdict is the expected one. Exit 1: a verdict changed, or TLC failed. Each
# broken rule prints its path as the TLC action names, in order.
#
#   check.sh [CONFIG ...]    (default: every config, such as Base or NoLock)
#
# TLC_WORKERS sets TLC's worker threads (default: auto). With 1, TLC searches
# breadth first and each path is a shortest one.
#
# TLC is tla2tools.jar TLA_VERSION, downloaded once into <repo>/.cache/tla/
# (gitignored) and checked against TLA_SHA256. Needs java on PATH.

TLA_VERSION=1.7.4
TLA_SHA256=936a262061c914694dfd669a543be24573c45d5aa0ff20a8b96b23d01e050e88
TLA_URL="https://github.com/tlaplus/tlaplus/releases/download/v$TLA_VERSION/tla2tools.jar"

SKILL_DIR="$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)"
ROOT="$(CDPATH='' cd -- "$SKILL_DIR/../../.." && pwd)"
JAR="$ROOT/.cache/tla/tla2tools-$TLA_VERSION.jar"

sha256() {
  if command -v sha256sum >/dev/null 2>&1; then
    sha256sum "$1" | awk '{print $1}'
  else
    shasum -a 256 "$1" | awk '{print $1}'
  fi
}

fetch_tlc() {
  if [[ -f "$JAR" && "$(sha256 "$JAR")" == "$TLA_SHA256" ]]; then
    return
  fi
  mkdir -p "$(dirname "$JAR")"
  echo "downloading tla2tools.jar $TLA_VERSION into $JAR"
  # Each run downloads to a file of its own and renames it into place, so
  # runs that start together, as the harvest oracle tests do, never clash.
  curl -fsSL -o "$JAR.tmp.$$" "$TLA_URL"
  if [[ "$(sha256 "$JAR.tmp.$$")" != "$TLA_SHA256" ]]; then
    rm -f "$JAR.tmp.$$"
    echo "tla2tools.jar from $TLA_URL does not match TLA_SHA256" >&2
    exit 1
  fi
  mv -f "$JAR.tmp.$$" "$JAR"
}

command -v java >/dev/null 2>&1 || { echo "java is not on PATH; install a JDK 11 or later" >&2; exit 1; }
fetch_tlc

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
RESULTS="$WORK/results.tsv"
: > "$RESULTS"

# rules CFG SECTION: the names listed under INVARIANTS or PROPERTIES
rules() {
  awk -v want="$2" '
    /^[A-Z_]+[[:space:]]*$/ { on = ($1 == want); next }
    on && NF == 1 && $1 !~ /^\\\*/ { print $1 }
  ' "$1"
}

# tlc NAME CFG INVARIANTS PROPERTY: runs TLC once; prints the verdict line
# "holds", "breaks RULE", or "error", and leaves the output in $WORK/NAME.out
tlc() {
  local name="$1" cfg="$2" invariants="$3" property="$4" dir="$WORK/$1" module=CrazyDiamond
  case "$name" in Stack*) module=CrazyDiamondStack ;; esac
  mkdir -p "$dir"
  cp "$SKILL_DIR/$module.tla" "$dir/"
  sed -e '/^INVARIANTS/,$d' -e '/^PROPERTIES/,$d' "$cfg" > "$dir/run.cfg"
  if [[ -n "$invariants" ]]; then
    printf 'INVARIANTS\n' >> "$dir/run.cfg"
    printf '%s\n' "$invariants" | tr ' ' '\n' | sed -e '/^$/d' -e 's/^/    /' >> "$dir/run.cfg"
  fi
  if [[ -n "$property" ]]; then
    printf 'PROPERTIES\n    %s\n' "$property" >> "$dir/run.cfg"
  fi
  (cd "$dir" && java -XX:+UseParallelGC -cp "$JAR" tlc2.TLC -config run.cfg -workers "${TLC_WORKERS:-auto}" \
    -metadir "$dir/states" "$module.tla" > "$WORK/$name.out" 2>&1) || true
  local out="$WORK/$name.out" broken
  if grep -q "No error has been found" "$out"; then
    echo holds
  elif broken="$(sed -n 's/^Error: Invariant \([A-Za-z]*\) is violated.*/\1/p' "$out" | head -n 1)" && [[ -n "$broken" ]]; then
    echo "breaks $broken"
  elif grep -q "Temporal properties were violated" "$out"; then
    echo "breaks $property"
  else
    echo error
  fi
}

# path OUT: the steps of the counterexample in OUT
path() {
  sed -n -e 's/^State [0-9]*: <\([A-Za-z]*\).*/\1/p' -e 's/^\(Back to state [0-9]*\).*/(\1)/p' "$1" | tr '\n' ' '
  echo
}

stats() {
  sed -n 's/^\([0-9]*\) distinct states found.*/\1/p; s/.* \([0-9]*\) distinct states found.*/\1/p' "$1" | tail -n 1
}

check_config() {
  local cfg="$SKILL_DIR/configs/$1.cfg" name="$1" left verdict rule n=0 start
  [[ -f "$cfg" ]] || { echo "no config $cfg" >&2; exit 1; }
  start="$(date +%s)"
  left="$(rules "$cfg" INVARIANTS | tr '\n' ' ')"
  while [[ -n "${left// /}" ]]; do
    n=$((n + 1))
    verdict="$(tlc "$name-$n" "$cfg" "$left" "")"
    case "$verdict" in
      holds)
        for rule in $left; do printf '%s\t%s\tholds\n' "$name" "$rule" >> "$RESULTS"; done
        echo "$name: $(stats "$WORK/$name-$n.out") distinct states; holds: $left"
        break ;;
      breaks\ *)
        rule="${verdict#breaks }"
        printf '%s\t%s\tbreaks\n' "$name" "$rule" >> "$RESULTS"
        echo "$name: $rule breaks: $(path "$WORK/$name-$n.out")"
        left="$(printf '%s\n' "$left" | tr ' ' '\n' | grep -vx -e "$rule" -e '' | tr '\n' ' ' || true)"
        [[ -n "${left// /}" ]] || break ;;
      *)
        echo "$name: TLC failed; its output:" >&2
        cat "$WORK/$name-$n.out" >&2
        exit 1 ;;
    esac
  done
  for rule in $(rules "$cfg" PROPERTIES); do
    n=$((n + 1))
    verdict="$(tlc "$name-$n" "$cfg" "" "$rule")"
    case "$verdict" in
      holds) printf '%s\t%s\tholds\n' "$name" "$rule" >> "$RESULTS"
             echo "$name: $(stats "$WORK/$name-$n.out") distinct states; holds: $rule" ;;
      breaks\ *) printf '%s\t%s\tbreaks\n' "$name" "$rule" >> "$RESULTS"
                 echo "$name: $rule breaks: $(path "$WORK/$name-$n.out")" ;;
      *) echo "$name: TLC failed; its output:" >&2; cat "$WORK/$name-$n.out" >&2; exit 1 ;;
    esac
  done
  echo "$name: $(( $(date +%s) - start )) s"
}

if [[ $# -eq 0 ]]; then
  set --
  for f in "$SKILL_DIR"/configs/*.cfg; do
    set -- "$@" "$(basename "$f" .cfg)"
  done
fi
for name in "$@"; do
  check_config "$name"
done

status=0
for name in "$@"; do
  expected="$(awk -F '\t' -v c="$name" '$1 == c' "$SKILL_DIR/expected.tsv" | sort)"
  got="$(awk -F '\t' -v c="$name" '$1 == c' "$RESULTS" | sort)"
  if [[ "$expected" != "$got" ]]; then
    status=1
    echo "$name: the verdicts differ from expected.tsv (- expected, + now):"
    diff <(printf '%s\n' "$expected") <(printf '%s\n' "$got") | sed -n 's/^</ -/p; s/^>/ +/p'
  fi
done
if [[ "$status" -eq 0 ]]; then
  echo "every verdict matches expected.tsv"
fi
exit "$status"
