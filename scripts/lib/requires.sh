# shellcheck shell=bash
# Sourced by scripts/guardrail-runner.sh after lib/exceptions.sh. Decides
# whether a check runs, from the requires entries in REQUIRES_ACTIVE for its
# rule (the check's file name without its extension). Reads TARGET_DIR,
# BASE_SHA and TMP_DIR. After evaluate_requires <rule>:
#   REQ_STATE  run   no entry, or every requirement is in the target
#              skip  a requirement is in neither the target nor the merge base:
#                    the feature the check needs has not reached this branch
#              fail  a requirement is in the merge base but not the target:
#                    this branch deleted or renamed it
#   REQ_LOG    one line per missing requirement, for the runner to print
#   REQ_MET    " <line> " list of entries whose requirements are all in the
#              merge base too: the feature has merged, so the entry is unused.
#              Present in the target alone is the feature branch itself (or a
#              PR stacked on it), where other branches still need the entry.

_req_in_target() {
  # _req_in_target <file|grep> <path> <text>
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
