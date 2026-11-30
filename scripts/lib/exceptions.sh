# shellcheck shell=bash

EXCEPTIONS_FILE="${EXCEPTIONS_FILE:-./guardrails/exceptions.yaml}"
EXC_SEP=$'\037'
EXPIRED_EXCEPTIONS=()
IGNORED_EXCEPTIONS=()
ACTIVE_EXCEPTIONS=""
REQUIRES_ACTIVE=""
REQUIRES_ERRORS=()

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
  _E_HAS_REQ="0"; _E_REQS=""; _E_REQ_ERR=""
}

_exc_require_error() {
  [[ -n "$_E_REQ_ERR" ]] || _E_REQ_ERR="$1"
}

_exc_require_item() {
  local item="$1" kind path text=""
  local file_re='^-[[:space:]]+file:[[:space:]]*(.*)$'
  local grep_re='^-[[:space:]]+grep:[[:space:]]*[{][[:space:]]*path:[[:space:]]*"([^"]*)"[[:space:]]*,[[:space:]]*text:[[:space:]]*"(.*)"[[:space:]]*[}][[:space:]]*$'
  if [[ "$item" =~ $file_re ]]; then
    kind="file"; path="$(_exc_trim "${BASH_REMATCH[1]}")"
  elif [[ "$item" =~ $grep_re ]]; then
    kind="grep"; path="${BASH_REMATCH[1]}"; text="${BASH_REMATCH[2]}"
  else
    _exc_require_error "unknown requires item '$item'; use '- file: \"<path>\"' or '- grep: { path: \"<path>\", text: \"<text>\" }'"
    return
  fi
  case "$path" in
    "") _exc_require_error "$kind needs a path"; return ;;
    /*|..|../*|*/..|*/../*) _exc_require_error "$kind path must be relative to the target, without '..': $path"; return ;;
    *[*?[]*) _exc_require_error "$kind path takes no wildcards: $path"; return ;;
  esac
  if [[ "$kind" == "grep" && -z "$text" ]]; then
    _exc_require_error "grep needs a text"
    return
  fi
  if [[ "$text" == *$'\t'* ]]; then
    _exc_require_error "grep text cannot hold a tab"
    return
  fi
  _E_REQS="$_E_REQS$kind$EXC_SEP$path$EXC_SEP$text"$'\n'
}

_exc_flush_requires() {
  local id="exceptions.yaml:$_E_LINE rule=${_E_RULE:-?} requires" expired="$1" req kind path text
  if [[ -z "$_E_RULE" ]]; then
    REQUIRES_ERRORS+=("$id: needs a rule (the check's file name without its extension)")
  elif [[ -n "$_E_PATH" || "$_E_HAS_MATCH" == "1" || "$_E_HAS_MAX" == "1" ]]; then
    REQUIRES_ERRORS+=("$id: an entry has requires or path (with match and max), not both")
  elif [[ -n "$_E_REQ_ERR" ]]; then
    REQUIRES_ERRORS+=("$id: $_E_REQ_ERR")
  elif [[ -z "$_E_REQS" ]]; then
    REQUIRES_ERRORS+=("$id: lists no '- file:' or '- grep:' item")
  elif [[ -z "$_E_REASON" || -z "$_E_APPROVED" || -z "$_E_EXPIRES" ]]; then
    REQUIRES_ERRORS+=("$id: needs reason, approved_by, and expires")
  elif [[ "$expired" == "0" ]]; then
    while IFS= read -r req; do
      [[ -z "$req" ]] || REQUIRES_ACTIVE="$REQUIRES_ACTIVE$_E_RULE$EXC_SEP$_E_LINE$EXC_SEP$req"$'\n'
    done <<< "$_E_REQS"
  fi
  return 0
}

_exc_flush() {
  local today="$1" expired="0" where="exceptions.yaml:$_E_LINE"
  if [[ -n "$_E_EXPIRES" ]]; then
    if [[ ! "$_E_EXPIRES" =~ ^[0-9]{4}-[0-9]{2}-[0-9]{2}$ || "$_E_EXPIRES" < "$today" ]]; then
      expired="1"
      if [[ "$_E_HAS_REQ" == "1" ]]; then
        EXPIRED_EXCEPTIONS+=("$where rule=${_E_RULE:-?} requires expires=$_E_EXPIRES")
      else
        EXPIRED_EXCEPTIONS+=("$where rule=${_E_RULE:-?} path=${_E_PATH:-?} expires=$_E_EXPIRES")
      fi
    fi
  fi
  if [[ "$_E_HAS_REQ" == "1" ]]; then
    _exc_flush_requires "$expired"
    return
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
  local today="$1" line item key value n=0 indent in_req="0" req_indent=0
  local key_re='^[[:space:]]*(-[[:space:]]+)?([a-z_]+):[[:space:]]*(.*)$'
  EXPIRED_EXCEPTIONS=(); IGNORED_EXCEPTIONS=(); ACTIVE_EXCEPTIONS=""
  REQUIRES_ACTIVE=""; REQUIRES_ERRORS=()
  _exc_reset 0
  [[ -f "$EXCEPTIONS_FILE" ]] || return 0
  while IFS= read -r line || [[ -n "$line" ]]; do
    n=$((n + 1))
    [[ "$line" =~ ^[[:space:]]*(#.*)?$ ]] && continue
    [[ "$line" =~ ^([[:space:]]*)(.*)$ ]]
    indent="${#BASH_REMATCH[1]}"
    if [[ "$in_req" == "1" && "$indent" -gt "$req_indent" ]]; then
      _exc_require_item "${BASH_REMATCH[2]}"
      continue
    fi
    in_req="0"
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
      requires)
        _E_HAS_REQ="1"; in_req="1"; req_indent=$((indent + ${#item}))
        [[ -z "$value" ]] || _exc_require_error "list requires items on the lines below 'requires:'"
        ;;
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
