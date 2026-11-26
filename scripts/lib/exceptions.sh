# shellcheck shell=bash
# Sourced by scripts/guardrail-runner.sh and scripts/lib/check-helpers.sh.
# Reads the wrapper's time-boxed, human-approved exceptions from
# $EXCEPTIONS_FILE line by line (Bash 3.2, no yq). After load_exceptions <YYYY-MM-DD>:
#   EXPIRED_EXCEPTIONS  entries of any rule whose expires is past or invalid
#   ACTIVE_EXCEPTIONS   one line per valid entry, fields joined by $EXC_SEP:
#                         <rule> <path> <match> <max> <line>
#                       <match> and <max> are empty for a whole-file entry;
#                       <line> is where the entry starts in $EXCEPTIONS_FILE
#   IGNORED_EXCEPTIONS  entries with a rule and path that are incomplete,
#                       expired, or set only one of match and max
# exception_active <rule> <path> then succeeds only for a whole-file entry
# (no match) with that exact rule and path. Entries with match need a
# finding's key: see guardrail_finding in check-helpers.sh.

EXCEPTIONS_FILE="${EXCEPTIONS_FILE:-./guardrails/exceptions.yaml}"
EXC_SEP=$'\037'
EXPIRED_EXCEPTIONS=()
IGNORED_EXCEPTIONS=()
ACTIVE_EXCEPTIONS=""

_exc_trim() {
  local v="$1"
  v="${v#"${v%%[![:space:]]*}"}"
  v="${v%"${v##*[![:space:]]}"}"
  v="${v#\"}"; v="${v%\"}"
  v="${v#\'}"; v="${v%\'}"
  printf '%s' "$v"
}

_exc_reset() {
  _E_RULE=""; _E_PATH=""; _E_MATCH=""; _E_MAX=""; _E_HAS_MATCH="0"; _E_HAS_MAX="0"
  _E_REASON=""; _E_APPROVED=""; _E_EXPIRES=""; _E_LINE="$1"
}

_exc_flush() {
  local today="$1" expired="0" where="exceptions.yaml:$_E_LINE"
  if [[ -n "$_E_EXPIRES" ]]; then
    if [[ ! "$_E_EXPIRES" =~ ^[0-9]{4}-[0-9]{2}-[0-9]{2}$ || "$_E_EXPIRES" < "$today" ]]; then
      expired="1"
      EXPIRED_EXCEPTIONS+=("$where rule=${_E_RULE:-?} path=${_E_PATH:-?} expires=$_E_EXPIRES")
    fi
  fi
  if [[ -n "$_E_RULE" && -n "$_E_PATH" ]]; then
    local id="$where rule=$_E_RULE path=$_E_PATH"
    if [[ -z "$_E_REASON" || -z "$_E_APPROVED" || -z "$_E_EXPIRES" ]]; then
      IGNORED_EXCEPTIONS+=("$id (needs reason, approved_by, and expires)")
    elif [[ "$expired" == "1" ]]; then
      IGNORED_EXCEPTIONS+=("$id (expired or invalid expires: $_E_EXPIRES)")
    elif [[ "$_E_HAS_MATCH" != "$_E_HAS_MAX" ]]; then
      IGNORED_EXCEPTIONS+=("$id (match and max go together: set both, or neither for the whole file)")
    elif [[ "$_E_HAS_MATCH" == "1" && -z "$_E_MATCH" ]]; then
      IGNORED_EXCEPTIONS+=("$id (match is empty)")
    elif [[ "$_E_HAS_MAX" == "1" && ! "$_E_MAX" =~ ^[1-9][0-9]*$ ]]; then
      IGNORED_EXCEPTIONS+=("$id (max must be an integer of 1 or more: $_E_MAX)")
    else
      ACTIVE_EXCEPTIONS="$ACTIVE_EXCEPTIONS$_E_RULE$EXC_SEP$_E_PATH$EXC_SEP$_E_MATCH$EXC_SEP$_E_MAX$EXC_SEP$_E_LINE"$'\n'
    fi
  fi
}

load_exceptions() {
  local today="$1" line item key value n=0
  local key_re='^[[:space:]]*(-[[:space:]]+)?([a-z_]+):[[:space:]]*(.*)$'
  EXPIRED_EXCEPTIONS=(); IGNORED_EXCEPTIONS=(); ACTIVE_EXCEPTIONS=""
  _exc_reset 0
  [[ -f "$EXCEPTIONS_FILE" ]] || return 0
  while IFS= read -r line || [[ -n "$line" ]]; do
    n=$((n + 1))
    [[ "$line" =~ ^[[:space:]]*# ]] && continue
    [[ "$line" =~ $key_re ]] || continue
    # BASH_REMATCH is global: copy it out before _exc_flush runs its own match.
    item="${BASH_REMATCH[1]}"
    key="${BASH_REMATCH[2]}"
    value="$(_exc_trim "${BASH_REMATCH[3]}")"
    if [[ -n "$item" ]]; then
      _exc_flush "$today"
      _exc_reset "$n"
    fi
    case "$key" in
      rule) _E_RULE="$value" ;;
      path) _E_PATH="$value" ;;
      match) _E_MATCH="$value"; _E_HAS_MATCH="1" ;;
      max) _E_MAX="$value"; _E_HAS_MAX="1" ;;
      reason) _E_REASON="$value" ;;
      approved_by) _E_APPROVED="$value" ;;
      expires) _E_EXPIRES="$value" ;;
    esac
  done < "$EXCEPTIONS_FILE"
  _exc_flush "$today"
}

exception_active() {
  local rule path match max ln
  while IFS="$EXC_SEP" read -r rule path match max ln; do
    [[ -n "$rule" && "$rule" == "$1" && "$path" == "$2" && -z "$match" ]] && return 0
  done <<< "$ACTIVE_EXCEPTIONS"
  return 1
}
