# shellcheck shell=bash

_req_in_target() {
  if [[ "$1" == "file" ]]; then
    [[ -e "$TARGET_DIR/$2" ]]
  else
    [[ -f "$TARGET_DIR/$2" ]] && grep -qF -- "$3" "$TARGET_DIR/$2"
  fi
}

_req_in_base() {
  [[ "$BASE_SHA" != "unborn" ]] || return 1
  if [[ "$1" == "file" ]]; then
    git -C "$TARGET_DIR" cat-file -e "$BASE_SHA:$2" 2>/dev/null
  else
    # A file, not a pipe: grep -q closing early would fail git show under pipefail.
    git -C "$TARGET_DIR" show "$BASE_SHA:$2" > "$TMP_DIR/requires-base" 2>/dev/null &&
      grep -qF -- "$3" "$TMP_DIR/requires-base"
  fi
}

evaluate_requires() {
  local want="$1" rule ln kind path text what all="" bad="" unmerged=""
  REQ_STATE="run"; REQ_LOG=""; REQ_MET=""
  while IFS="$EXC_SEP" read -r rule ln kind path text; do
    [[ -n "$rule" && "$rule" == "$want" ]] || continue
    [[ "$all" == *" $ln "* ]] || all="$all $ln "
    if _req_in_target "$kind" "$path" "$text"; then
      if [[ "$unmerged" != *" $ln "* ]] && ! _req_in_base "$kind" "$path" "$text"; then
        unmerged="$unmerged $ln "
      fi
      continue
    fi
    what="file \"$path\""
    [[ "$kind" == "grep" ]] && what="text \"$text\" in \"$path\""
    [[ "$bad" == *" $ln "* ]] || bad="$bad $ln "
    if _req_in_base "$kind" "$path" "$text"; then
      REQ_STATE="fail"
      REQ_LOG="${REQ_LOG}exceptions.yaml:$ln requires $what: in the merge base $BASE_SHA but not in the target, so this branch deleted or renamed it. Update the check and its requires entry."$'\n'
    else
      [[ "$REQ_STATE" == "fail" ]] || REQ_STATE="skip"
      REQ_LOG="${REQ_LOG}exceptions.yaml:$ln requires $what: not in the target or the merge base yet."$'\n'
    fi
  done <<< "$REQUIRES_ACTIVE"
  for ln in $all; do
    [[ "$bad" == *" $ln "* || "$unmerged" == *" $ln "* ]] || REQ_MET="$REQ_MET $ln "
  done
  return 0
}
