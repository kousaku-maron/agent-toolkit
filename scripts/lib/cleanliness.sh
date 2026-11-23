# shellcheck shell=bash
# Sourced by scripts/guardrail-runner.sh, which runs this check on every
# invocation, before and regardless of --scope. Fails when wrapper/bot files
# appear inside the team repository: untracked, modified, or staged in its
# working tree, or committed since the merge base. A path the team already
# owns (for example its own .agents/) passes only through an exact-path
# "cleanliness-gate" entry in ./guardrails/exceptions.yaml (lib/exceptions.sh).
#
# Forbidden paths: generic names only at the team repo root (guardrails/,
# artifacts/, decision(s).tsv, todo.md, .github/skills/); agent-specific ones at
# any depth (.agents/, .audit/, .claude/skills/, the pstack model sheet, the
# wrapper scripts), since pstack skills may write them inside a package.

CLEANLINESS_FORBIDDEN_REGEX='^(\.pstack-wrapper|\.pstack-out-of-tree|\.my_pstack_wrapped_repo|guardrails/|artifacts/|decisions?\.tsv$|todo\.md$|\.github/skills/)|(^|/)(\.agents/|\.audit/|\.claude/skills/|\.claude/pstack-models\.md$|cleanliness-gate\.sh$|guardrail-runner(\.sh)?$)'  # check-repo: allow-sheet-ref (reason: blocks the sheet from entering the team repo, never writes it; approved: PR #5; expires: 2027-11-23)

_cleanliness_excepted() {
  local allowed
  while IFS= read -r allowed; do
    [[ -n "$allowed" && "$allowed" == "$1" ]] && return 0
  done <<< "$CLEANLINESS_ALLOWED_PATHS"
  return 1
}

# run_cleanliness_check <target-dir> <base-sha|unborn>: returns 1 on pollution.
run_cleanliness_check() {
  local target="$1" base_sha="$2" line path
  local violations=() excepted=()

  while IFS= read -r line; do
    [[ -z "$line" ]] && continue
    # Strip 2-char status + space; handle renames ("old -> new")
    path="${line:3}"
    if [[ "$path" == *" -> "* ]]; then
      path="${path##* -> }"
    fi
    path="${path%\"}"
    path="${path#\"}"
    if [[ "$path" =~ $CLEANLINESS_FORBIDDEN_REGEX ]]; then
      if _cleanliness_excepted "$path"; then excepted+=("working-tree: $path"); else violations+=("working-tree: $path"); fi
    fi
  done < <(git -C "$target" status --porcelain --untracked-files=all)

  if [[ "$base_sha" != "unborn" ]]; then
    while IFS= read -r path; do
      [[ -z "$path" ]] && continue
      if [[ "$path" =~ $CLEANLINESS_FORBIDDEN_REGEX ]]; then
        if _cleanliness_excepted "$path"; then excepted+=("committed ($base_sha..HEAD): $path"); else violations+=("committed ($base_sha..HEAD): $path"); fi
      fi
    done < <(git -C "$target" diff --name-only "$base_sha" HEAD)
  fi

  if [[ ${#CLEANLINESS_IGNORED[@]} -gt 0 ]]; then
    echo "[cleanliness] NOTE: Ignored cleanliness-gate exceptions in $EXCEPTIONS_FILE:" >&2
    printf '  - %s\n' "${CLEANLINESS_IGNORED[@]}" >&2
  fi
  if [[ ${#excepted[@]} -gt 0 ]]; then
    echo "[cleanliness] NOTE: Allowed by human-approved exceptions in $EXCEPTIONS_FILE:"
    printf '  - %s\n' "${excepted[@]}"
  fi
  if [[ ${#violations[@]} -gt 0 ]]; then
    echo "FAIL: [cleanliness] Bot/wrapper pollution detected inside $target:" >&2
    printf '  - %s\n' "${violations[@]}" >&2
    echo "If the task explicitly requires editing a team-owned path above, stop and ask the human." >&2
    echo "Only after explicit approval, add a rule \"cleanliness-gate\" entry with that exact path," >&2
    echo "reason, approved_by, and expires to $EXCEPTIONS_FILE (wrapper AGENTS.md rule 8)." >&2
    return 1
  fi
  echo "[cleanliness] PASS: no wrapper/bot artifacts in $target"
}
