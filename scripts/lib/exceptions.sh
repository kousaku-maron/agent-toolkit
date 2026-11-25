# shellcheck shell=bash
# Sourced by scripts/guardrail-runner.sh and scripts/lib/check-helpers.sh.
# Reads the wrapper's time-boxed, human-approved exceptions from
# $EXCEPTIONS_FILE line by line (Bash 3.2, no yq). After load_exceptions <YYYY-MM-DD>:
#   EXPIRED_EXCEPTIONS  entries of any rule whose expires is past or invalid
#   ACTIVE_EXCEPTIONS   newline-separated "<rule><TAB><path>" lines for entries
#                       with reason, approved_by, and an unexpired expires
#   IGNORED_EXCEPTIONS  entries with a rule and path that are incomplete or expired
# exception_active <rule> <path> then succeeds only for an exact rule and path.

EXCEPTIONS_FILE="${EXCEPTIONS_FILE:-./guardrails/exceptions.yaml}"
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

_exc_flush() {
  local today="$1" expired="0"
  if [[ -n "$_E_EXPIRES" ]]; then
    if [[ ! "$_E_EXPIRES" =~ ^[0-9]{4}-[0-9]{2}-[0-9]{2}$ || "$_E_EXPIRES" < "$today" ]]; then
      expired="1"
      EXPIRED_EXCEPTIONS+=("rule=${_E_RULE:-?} path=${_E_PATH:-?} expires=$_E_EXPIRES")
    fi
  fi
  if [[ -n "$_E_RULE" && -n "$_E_PATH" ]]; then
    if [[ -z "$_E_REASON" || -z "$_E_APPROVED" || -z "$_E_EXPIRES" ]]; then
      IGNORED_EXCEPTIONS+=("rule=$_E_RULE path=$_E_PATH (needs reason, approved_by, and expires)")
    elif [[ "$expired" == "1" ]]; then
      IGNORED_EXCEPTIONS+=("rule=$_E_RULE path=$_E_PATH (expired or invalid expires: $_E_EXPIRES)")
    else
      ACTIVE_EXCEPTIONS="$ACTIVE_EXCEPTIONS$_E_RULE"$'\t'"$_E_PATH"$'\n'
    fi
  fi
  _E_RULE=""; _E_PATH=""; _E_REASON=""; _E_APPROVED=""; _E_EXPIRES=""
}

load_exceptions() {
  local today="$1" line item key value
  local key_re='^[[:space:]]*(-[[:space:]]+)?([a-z_]+):[[:space:]]*(.*)$'
  EXPIRED_EXCEPTIONS=(); IGNORED_EXCEPTIONS=(); ACTIVE_EXCEPTIONS=""
  _E_RULE=""; _E_PATH=""; _E_REASON=""; _E_APPROVED=""; _E_EXPIRES=""
  [[ -f "$EXCEPTIONS_FILE" ]] || return 0
  while IFS= read -r line || [[ -n "$line" ]]; do
    [[ "$line" =~ ^[[:space:]]*# ]] && continue
    [[ "$line" =~ $key_re ]] || continue
    # BASH_REMATCH is global: copy it out before _exc_flush runs its own match.
    item="${BASH_REMATCH[1]}"
    key="${BASH_REMATCH[2]}"
    value="$(_exc_trim "${BASH_REMATCH[3]}")"
    [[ -n "$item" ]] && _exc_flush "$today"
    case "$key" in
      rule) _E_RULE="$value" ;;
      path) _E_PATH="$value" ;;
      reason) _E_REASON="$value" ;;
      approved_by) _E_APPROVED="$value" ;;
      expires) _E_EXPIRES="$value" ;;
    esac
  done < "$EXCEPTIONS_FILE"
  _exc_flush "$today"
}

exception_active() {
  local want="$1"$'\t'"$2" entry
  while IFS= read -r entry; do
    [[ -n "$entry" && "$entry" == "$want" ]] && return 0
  done <<< "$ACTIVE_EXCEPTIONS"
  return 1
}
