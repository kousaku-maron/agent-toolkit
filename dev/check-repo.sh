#!/usr/bin/env bash
set -euo pipefail

# Development-only static checks that enforce the AGENTS.md Non-Negotiables
# for this repository. Lives in dev/, not apps/pstack-out-of-tree/scripts/, which
# installed machines and wrappers run through ~/.config/pstack-out-of-tree.
# Reads files only: it never runs install.sh or init-wrapper.sh and never
# touches $HOME. Run it locally and in CI with the same command:
#
#   ./dev/check-repo.sh [<repo-root>]
#
# <repo-root> defaults to this repository; pass another checkout (for example
# an extracted old commit) to check that tree instead.
#
# A line a check flags can carry an exception only when, as pstack's /correct
# requires, it ends with a reason, a human's approval, and an expiry date:
#   # check-repo: allow-<kind> (reason: <why>; approved: PR #<n>; expires: YYYY-MM-DD)
# In Markdown, wrap it in <!-- ... -->.
# A shellcheck warning takes shellcheck's own directive with a reason instead.

SCRIPT_DIR="$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)"
ROOT="$(CDPATH='' cd -- "${1:-$SCRIPT_DIR/..}" && pwd)"
BASH_BIN="/bin/bash"
[[ -x "$BASH_BIN" ]] || BASH_BIN="$(command -v bash)"
cd "$ROOT"

FAILURES=0
fail() {
  echo "FAIL: $*" >&2
  FAILURES=$((FAILURES + 1))
}

TODAY="$(date +%Y-%m-%d)"
REASON_RE='(^|;)[[:space:]]*reason:[[:space:]]*[^;[:space:]]'
APPROVED_RE='(^|;)[[:space:]]*approved:[[:space:]]*PR #[0-9]+'
EXPIRES_RE='(^|;)[[:space:]]*expires:[[:space:]]*([0-9]{4}-(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01]))([;[:space:]]|$)'

# exception_status <kind> <line>: prints "none" when <line> carries no
# allow-<kind> marker, "ok" for a complete unexpired one, else what is wrong.
exception_status() {
  local re="check-repo: allow-$1 \\((.*)\\)[[:space:]]*(-->)?[[:space:]]*\$" body
  if [[ ! "$2" =~ $re ]]; then
    echo "none"
    return
  fi
  body="${BASH_REMATCH[1]}"
  if [[ ! "$body" =~ $REASON_RE ]]; then
    echo "has an allow-$1 exception without 'reason:'"
  elif [[ ! "$body" =~ $APPROVED_RE ]]; then
    echo "has an allow-$1 exception without 'approved: PR #<n>'"
  elif [[ ! "$body" =~ $EXPIRES_RE ]]; then
    echo "has an allow-$1 exception without 'expires: YYYY-MM-DD'"
  elif [[ "${BASH_REMATCH[2]}" < "$TODAY" ]]; then
    echo "has an allow-$1 exception that expired on ${BASH_REMATCH[2]}"
  else
    echo "ok"
  fi
}

exception_fix() {
  echo "end the line with '# check-repo: allow-$1 (reason: <why>; approved: PR #<n>; expires: YYYY-MM-DD)'"
}

# check_hits <kind> <problem> <fix> <rule>: reads grep -n hits (file:line:text)
# on stdin and fails each one that carries no valid allow-<kind> exception.
check_hits() {
  local hit file rest status
  while IFS= read -r hit; do
    file="${hit%%:*}"
    rest="${hit#*:}"
    status="$(exception_status "$1" "${rest#*:}")"
    case "$status" in
      ok) ;;
      none) fail "$file:${rest%%:*} $2. $3, or, if the line must stay, $(exception_fix "$1") (AGENTS.md rule $4)." ;;
      *) fail "$file:${rest%%:*} $status. $(exception_fix "$1") (AGENTS.md rule $4)." ;;
    esac
  done
}

. "$SCRIPT_DIR/lib/repo-files.sh"
. "$SCRIPT_DIR/lib/automation-template.sh"
FILES=()
while IFS= read -r f; do FILES+=("$f"); done < <(repo_files)
if [[ ${#FILES[@]} -eq 0 ]]; then
  echo "check-repo: no files found under $ROOT." >&2
  exit 1
fi
TEST_ENTRIES=()
for f in "${FILES[@]}"; do
  if [[ "$f" =~ $TEST_ENTRY_RE ]]; then TEST_ENTRIES+=("$f"); fi
done

# Shell scripts: a .sh name or a bash/sh shebang, in any directory.
SHELL_FILES=()
for f in "${FILES[@]}"; do
  if is_shell_file "$f"; then SHELL_FILES+=("$f"); fi
done

# Rule 1: this repository never links or copies apps/pstack-out-of-tree/playbooks/
# into its own .agents/playbooks/.
RULE1_FIX="Delete it: apps/pstack-out-of-tree/playbooks/wrapper-*.md are templates for wrapped repositories, and loading them here makes pstack require ./.pstack-wrapper (AGENTS.md rule 1)."
if [[ -L .agents/playbooks ]]; then
  fail ".agents/playbooks is a symlink. $RULE1_FIX"
elif [[ -d .agents/playbooks ]]; then
  for e in .agents/playbooks/* .agents/playbooks/.[!.]*; do
    [[ -e "$e" || -L "$e" ]] || continue
    if [[ -L "$e" && "$(readlink "$e")" == *playbooks/* ]]; then
      fail "$e links into apps/pstack-out-of-tree/playbooks/. $RULE1_FIX"
    elif [[ -f "apps/pstack-out-of-tree/playbooks/${e##*/}" ]]; then
      fail "$e copies apps/pstack-out-of-tree/playbooks/${e##*/}. $RULE1_FIX"
    fi
  done
fi

# Rule 2: CLAUDE.md files are exactly the @AGENTS.md bridge.
for f in CLAUDE.md apps/pstack-out-of-tree/wrapper-template/CLAUDE.md; do
  if [[ ! -f "$f" ]]; then
    fail "$f is missing. It must contain exactly '@AGENTS.md' (AGENTS.md rule 2)."
  elif [[ "$(cat "$f")" != "@AGENTS.md" ]]; then
    fail "$f must contain exactly '@AGENTS.md'. Move its rules into the sibling AGENTS.md (AGENTS.md rule 2)."
  fi
done

# Rule 3: pstack-claude owns every pstack-models.md sheet. Ship none except
# this repository's own project sheet, ./.claude/pstack-models.md, which the
# owner commits so poteto-mode is always on here. Keep scripts and the wrapper
# template from referencing one, except on a line that only blocks or reads a
# sheet and carries an allow-sheet-ref exception.
while IFS= read -r sheet; do
  [[ "$sheet" != "./.claude/pstack-models.md" ]] || continue
  fail "${sheet#./} must not exist. Configure models and the session hook with pstack-claude's /pstack:setup-pstack (AGENTS.md rule 3)."
done < <(find . -name .git -prune -o -name pstack-models.md -print)

check_hits sheet-ref "references pstack-models.md" "Leave the sheet to /pstack:setup-pstack" 3 \
  < <(grep -rn 'pstack-models' apps/pstack-out-of-tree/scripts apps/pstack-out-of-tree/wrapper-template 2>/dev/null || true)

# Rule 4: every shell script parses under the system bash (3.2 on macOS).
for s in ${SHELL_FILES[@]+"${SHELL_FILES[@]}"}; do
  if ! "$BASH_BIN" -n "$s" 2>/dev/null; then
    fail "$s does not parse with $BASH_BIN -n. Keep scripts Bash 3.2 compatible (AGENTS.md rule 4)."
  fi
done

# Rule 4: shellcheck reports no warning. A missing or broken shellcheck fails
# too, so a pass always means it ran. --norc and the empty SHELLCHECK_OPTS keep
# a .shellcheckrc or a personal setting from hiding a warning. It checks four
# files per run, as many runs at once as there are CPUs, and each run still
# follows the files its four source.
if [[ ${#SHELL_FILES[@]} -gt 0 ]]; then
  status=0
  report="$(printf '%s\0' "${SHELL_FILES[@]}" | SHELLCHECK_OPTS="" xargs -0 -n 4 -P "$(getconf _NPROCESSORS_ONLN 2>/dev/null || echo 2)" \
    shellcheck --norc --severity=warning --external-sources --source-path=SCRIPTDIR --format=gcc 2>&1)" || status=$?
  if [[ "$status" -ne 0 ]]; then
    printf '%s\n' "$report" >&2
    fail "shellcheck failed (xargs exited $status) with the output above. Fix each warning, or, if the code is right, put '# shellcheck disable=SC<n> # <why>' on the line above it. If shellcheck did not run, install it; CI uses the version pinned in .github/workflows/check.yml (AGENTS.md rule 4)."
  fi
fi

# Rule 4: no GNU-only flags or Bash 4+ syntax. bash -n accepts most of these
# and they fail only when run on macOS. Comment lines are skipped. The bracket
# in each pattern keeps this file from matching itself.
# A flag may follow other arguments of the same command (sed -E -i), so the
# patterns allow any words that are not a pipe, a list operator or a ")".
ARGS='([[:space:]]+[^|;&)[:space:]]+)*[[:space:]]+'
nonportable() {
  # nonportable <extended regex> <what breaks and the portable replacement>
  [[ ${#SHELL_FILES[@]} -gt 0 ]] || return 0
  check_hits nonportable "is not portable: $2" "Rewrite it" 4 \
    < <(grep -HnE "$1" "${SHELL_FILES[@]}" 2>/dev/null | grep -vE '^[^:]*:[0-9]+:[[:space:]]*#' || true)
}
nonportable "(^|[^[:alnum:]_])[s]ed$ARGS(-[a-zA-Z]*i|--in-place)" "BSD and GNU sed disagree on in-place editing; write to a temp file and mv it over the original"
nonportable '(declare|typeset|local)[[:space:]]+-[a-zA-Z]*[A]' "associative arrays need Bash 4; use a case statement, parallel indexed arrays, or a key=value list read with a while loop"
nonportable '(^|[^[:alnum:]_])(map[f]ile|read[a]rray)([^[:alnum:]_]|$)' "this builtin needs Bash 4; fill the array with 'while IFS= read -r line; do arr+=(\"\$line\"); done'"
nonportable '\$[{][#!]?([A-Za-z_][A-Za-z0-9_]*|[0-9@*])(\[[^]]*\])?(,,?|\^\^?)' "case conversion in parameter expansion needs Bash 4; pipe through tr '[:upper:]' '[:lower:]'"
nonportable "(^|[^[:alnum:]_])[g]rep$ARGS(-[a-zA-Z]*P|--perl-regexp)" "BSD grep has no Perl regex; use grep -E with a POSIX class"
nonportable "(^|[^[:alnum:]_])[r]eadlink$ARGS-[a-zA-Z]*[fem]" "older macOS readlink cannot canonicalize; use \"\$(CDPATH='' cd -- \"\$(dirname -- \"\$p\")\" && pwd -P)\""
nonportable "(^|[^[:alnum:]_])[d]ate$ARGS(-[a-zA-Z]*d|--date)" "BSD date cannot parse a date argument; compare YYYY-MM-DD strings or let a tool such as git or node parse it"
nonportable '\[\[[[:space:]]+-[v][[:space:]]' "the -v test needs Bash 4.2; test \"\${name+set}\" instead"
nonportable "(^|[^[:alnum:]_])[s]tat$ARGS-[a-zA-Z]*c" "BSD stat takes a different format flag than GNU stat; read a size with wc, or compare times with find -newer"

# Rule 4: every test entry point runs itself, and
# every script it starts through `#!/usr/bin/env bash`, under /bin/bash (Bash 3.2
# on macOS), even on CI runners where a newer bash comes first on PATH.
for t in ${TEST_ENTRIES[@]+"${TEST_ENTRIES[@]}"}; do
  grep -qE '^[[:space:]]*(\.|source)[[:space:]].*lib/system-bash\.sh' "$t" \
    || fail "$t does not run under /bin/bash. Source the root dev/lib/system-bash.sh through \$SCRIPT_DIR right after it sets SCRIPT_DIR (AGENTS.md rule 4)."
done

# Rule 6: a test entry point that runs scripts/ works in a mktemp -d sandbox with
# an isolated HOME. A test that cannot carries an allow-unsandboxed-test
# exception on any line.
for t in ${TEST_ENTRIES[@]+"${TEST_ENTRIES[@]}"}; do
  grep -q 'scripts/' "$t" || continue
  if grep -q 'mktemp -d' "$t" && grep -qE '^[[:space:]]*export HOME=' "$t"; then
    continue
  fi
  marker="$(grep -n 'check-repo: allow-unsandboxed-test' "$t" | head -n 1 || true)"
  if [[ -z "$marker" ]]; then
    fail "$t runs scripts/ without a sandbox. Create it with SANDBOX=\"\$(mktemp -d)\" and isolate HOME with export HOME=\"\$SANDBOX/home\" (copy the setup in apps/pstack-out-of-tree/tests/test-install-wrapper.sh), or, if it never writes outside its sandbox, $(exception_fix unsandboxed-test) (AGENTS.md rule 6)."
  else
    status="$(exception_status unsandboxed-test "${marker#*:}")"
    [[ "$status" != none ]] || status="has a malformed allow-unsandboxed-test exception"
    [[ "$status" == ok ]] || fail "$t:${marker%%:*} $status. $(exception_fix unsandboxed-test) (AGENTS.md rule 6)."
  fi
done

# Rule 10: test entry points live with what they test. dev/ is only the root
# one, so no other folder carries that name.
seen=""
for f in "${FILES[@]}"; do
  [[ "$f" == */dev/* ]] || continue
  d="${f%/dev/*}/dev"
  case "$seen" in *"|$d|"*) continue ;; esac
  seen="$seen|$d|"
  fail "$d/ is a dev/ folder outside the repository root. Move its test-*.sh into ${d%/dev}/tests/ and its tools into the root dev/ (AGENTS.md rule 10)."
done

# Rule 10: a test in the root dev/ spans the repository. One whose every
# path through $ROOT or $REPO_ROOT opens a single top-level folder, not a
# dot folder such as .github or a root file, tests one component.
for t in ${TEST_ENTRIES[@]+"${TEST_ENTRIES[@]}"}; do
  [[ "$t" == dev/* ]] || continue
  paths="$(grep -oE '[$][{]?(REPO_)?ROOT[}]?"?/[A-Za-z0-9_./-]+' "$t" | sed 's#^[^/]*/##; s#/*$##' | grep -vE '^dev(/|$)' || true)"
  touched="$(printf '%s\n' "$paths" | awk -F/ '{ print ($1 == "apps" && NF > 1) ? $1 "/" $2 : $1 }' | LC_ALL=C sort -u)"
  if [[ -n "$touched" && "$touched" != *$'\n'* && "$touched" != .* && -d "$touched" ]]; then
    shared="$(printf '%s\n' "$paths" | awk -F/ '
      NR == 1 { n = NF; for (i = 1; i <= n; i++) p[i] = $i; next }
      { for (i = 1; i <= n; i++) if (i > NF || p[i] != $i) { n = i - 1; break } }
      END { s = p[1]; for (i = 2; i <= n; i++) s = s "/" p[i]; print s }')"
    fail "$t opens only $shared through \$ROOT, so it tests one component. Move it to that component's tests/ folder, as <component>/tests/${t#dev/}, and keep dev/ for tests that span the repository (AGENTS.md rule 10)."
  fi
done

# Rule 7: no personal absolute paths or credentials in any file a commit
# carries. Only the location is printed, so a real token never reaches CI logs.
PRIVATE_RE='/[U]sers/[A-Za-z0-9_]|(^|[^[:alnum:]_}.~-])/[h]ome/[a-z_][a-z0-9_-]*|gh[pousr]_[A-Za-z0-9]{36}|github_[p]at_[A-Za-z0-9_]{22}|(^|[^A-Za-z0-9])[s]k-[A-Za-z0-9_-]{20}|xox[abprs]-[A-Za-z0-9-]{10}|AKI[A][0-9A-Z]{16}|-----BEGIN [A-Z ]*PRIVATE KEY-----'
# The made-up user "me" in test data passes.
check_hits private-ref "looks like a personal path or a credential" "Replace it with a placeholder such as ~/, <you> or <token>, and rotate the credential if it was real" 7 \
  < <(grep -HnIE "$PRIVATE_RE" "${FILES[@]}" 2>/dev/null \
    | sed -E 's#/[h]ome/me([^A-Za-z0-9_.-]|$)#ALLOWED\1#g' \
    | grep -E "$PRIVATE_RE" || true)

# Rule 7: repository URLs name only this repository, the public upstreams it
# cites, and the made-up repositories its test data uses.
# Each line drops its allowed github.com URLs first, so a private URL beside a
# public one still fails. A <placeholder> owner passes. In a package-lock.json
# the funding links and deprecation notices npm packages publish are skipped. The brackets keep this file from matching itself.
PUBLIC_OWNERS='escape9th|michael-denyer|gitleaks|google|koalaman|posaune0423|tlaplus'
THIS_REPO='kousaku-maron/dark-factory(\.git)?'
MADE_UP_REPOS='(acme/app|me/alpha|me/wrapped|o/r|o/web)(\.git)?'
check_hits private-ref "names a repository outside the public owner list" "Replace the owner with a placeholder such as <org>, or, for a public upstream, add it to PUBLIC_OWNERS in dev/check-repo.sh" 7 \
  < <(grep -HnIE '[g]it@|[g]ithub\.com[/:]' "${FILES[@]}" 2>/dev/null \
    | grep -vE '^[^:]*package-lock\.json:[0-9]+:[[:space:]]*("(url|deprecated)":|"https:)' \
    | sed -E "s#[g]ithub\\.com[/:]($PUBLIC_OWNERS|$THIS_REPO|$MADE_UP_REPOS)([/\"' )>\\]|\$)#ALLOWED\\5#g" \
    | grep -E '[g]it@[A-Za-z0-9.-]+:[^<]|[g]ithub\.com[/:][A-Za-z0-9_.-]' || true)

# Rule 9: README.md and CONTRIBUTING.md come in pairs with their .ja.md, and
# Japanese text stays in *.ja.md files, tests, a SKILL.md frontmatter
# description: line, and the paths dev/japanese-allowlist.txt names with a
# reason.
if ! command -v perl >/dev/null 2>&1; then
  fail "perl is not installed, so the language check cannot run. Install perl (AGENTS.md rule 9)."
else
  while IFS= read -r problem; do
    fail "$problem"
  done < <(perl "$SCRIPT_DIR/lib/check-language.pl" dev/japanese-allowlist.txt "${FILES[@]}" || echo "dev/lib/check-language.pl failed. Fix the error above (AGENTS.md rule 9).")
fi

# Rule 12: every plugins/mstack skill runs only when a person calls it, so its
# SKILL.md frontmatter sets disable-model-invocation: true. Skills under
# orca/automations/, .agents/skills/, and .claude/skills/ stay out of scope:
# agents must load those on their own.
#
# The mstack skills an agent may start on its own, one name per case pattern:
# - x-read: the user pastes an X post URL and expects the agent to read it,
#   without typing /x-read first. Its SKILL.md names when to use it.
model_invoked_mstack_skill() {
  case "$1" in
    x-read) return 0 ;;
    *) return 1 ;;
  esac
}
for f in "${FILES[@]}"; do
  [[ "$f" =~ ^plugins/mstack/skills/([^/]+)/SKILL\.md$ ]] || continue
  model_invoked_mstack_skill "${BASH_REMATCH[1]}" && continue
  value="$(awk '
    NR == 1 && $0 != "---" { exit }
    NR == 1 { open = 1; next }
    /^---[[:space:]]*$/ { v = "<missing>"; exit }
    /^disable-model-invocation:/ { v = $0; sub(/^disable-model-invocation:[[:space:]]*/, "", v); sub(/[[:space:]]+$/, "", v); exit }
    END { print (!open ? "<no frontmatter>" : v == "" ? "<missing>" : v) }' "$f")"
  [[ "$value" == true ]] && continue
  case "$value" in
    "<no frontmatter>") problem="has no frontmatter" ;;
    "<missing>") problem="does not set disable-model-invocation in its frontmatter" ;;
    *) problem="sets disable-model-invocation: $value" ;;
  esac
  fail "$f $problem. Add the line 'disable-model-invocation: true' between its --- lines, so the skill runs only when a person types it (AGENTS.md rule 12)."
done

# Rule 13: repo-local skills live under .agents/skills/<name>/, and
# .claude/skills/<name> is a relative symlink to ../../.agents/skills/<name>.
RULE13_FIX="Keep the canonical skill under .agents/skills/<name>/ and make .claude/skills/<name> a relative symlink to ../../.agents/skills/<name> (AGENTS.md rule 13)."
if [[ -L .claude/skills ]]; then
  fail ".claude/skills is a symlink. $RULE13_FIX"
elif [[ -d .claude/skills ]]; then
  for e in .claude/skills/* .claude/skills/.[!.]*; do
    [[ -e "$e" || -L "$e" ]] || continue
    name="${e##*/}"
    want="../../.agents/skills/$name"
    if [[ ! -L "$e" ]]; then
      fail "$e is not a symlink. $RULE13_FIX"
      continue
    fi
    target="$(readlink "$e")"
    if [[ "$target" != "$want" ]]; then
      fail "$e links to '$target', not '$want'. $RULE13_FIX"
    elif [[ ! -e "$e" ]]; then
      fail "$e is a broken symlink (target '$target' does not exist). $RULE13_FIX"
    elif [[ ! -d "$e" ]]; then
      fail "$e does not point to a directory. $RULE13_FIX"
    fi
  done
fi
if [[ -d .agents/skills ]]; then
  for d in .agents/skills/*; do
    [[ -d "$d" && -f "$d/SKILL.md" ]] || continue
    name="${d##*/}"
    link=".claude/skills/$name"
    if [[ ! -e "$link" && ! -L "$link" ]]; then
      fail "$d/ has no symlink at $link. $RULE13_FIX"
    fi
  done
fi

# Rule 14: a part lives in one of four top-level folders. Tools choose the
# names of dot folders, such as .github, so those pass.
while IFS= read -r top; do
  case "$top" in
    "" | .* | orca | plugins | apps | dev) ;;
    *) fail "$top/ is not one of this repository's top-level folders. Move what goes into an Orca bot to orca/, an agent skill to plugins/, what is installed and used on its own to apps/, and a test or tool of this repository to dev/ (AGENTS.md rule 14)." ;;
  esac
done < <(printf '%s\n' "${FILES[@]}" | awk -F/ 'NF > 1 { print $1 }' | LC_ALL=C sort -u)

# Rules 15 and 16: orca/lib and orca/plugins depend on no automation, and no
# automation on another one.
while IFS= read -r problem; do
  fail "$problem"
done < <(perl "$SCRIPT_DIR/lib/check-automation-deps.pl" "${FILES[@]}" || echo "dev/lib/check-automation-deps.pl failed. Fix the error above (AGENTS.md rule 15).")

# Rule 17: every Automation has the files of dev/automation-template/. Only the
# name of the module that reads its config is its own choice.
AUTOMATIONS="$(printf '%s\n' "${FILES[@]}" | awk -F/ '$1 "/" $2 == "orca/automations" && NF > 3 && $3 != "tests" { print $3 }' | LC_ALL=C sort -u)"
template_files=0
for f in "${FILES[@]}"; do
  [[ "$f" == "$AUTOMATION_TEMPLATE"/* && "$f" != "$AUTOMATION_TEMPLATE/scripts/my_automation.py" ]] || continue
  template_files=$((template_files + 1))
  for name in $AUTOMATIONS; do
    part="$(automation_part "$f" "$name")"
    [[ -f "orca/automations/$name/$part" ]] \
      || fail "orca/automations/$name/ has no $part. Create a new Automation with ./dev/new-automation.sh <name>, which writes every part, or add this one as $f has it (AGENTS.md rule 17)."
  done
done
[[ "$template_files" -gt 0 ]] || fail "$AUTOMATION_TEMPLATE/ has no files, so ./dev/new-automation.sh creates nothing. Restore it (AGENTS.md rule 17)."

# Rule 17: the text the template leaves to replace never reaches main. A fresh
# Automation still passes locally, so there it is only a note.
while IFS= read -r hit; do
  [[ -n "$hit" ]] || continue
  if [[ -n "${CI:-}" ]]; then
    fail "$hit still has text of the template. Replace what $AUTOMATION_TODO marks, and the mark (AGENTS.md rule 17)."
  else
    echo "note: $hit still has text of the template. CI fails until what $AUTOMATION_TODO marks is replaced (AGENTS.md rule 17)." >&2
  fi
done < <(printf '%s\n' "${FILES[@]}" | grep -E '^orca/automations/[^/]+/' | grep -v '^orca/automations/tests/' \
  | tr '\n' '\0' | xargs -0 grep -HnF "$AUTOMATION_TODO" | cut -d: -f1,2)

if [[ "$FAILURES" -gt 0 ]]; then
  echo "check-repo: $FAILURES failure(s)." >&2
  exit 1
fi
echo "check-repo: all checks passed."
