# shellcheck shell=bash
# Forbidden paths: generic names only at the team repo root (guardrails/,
# artifacts/, decision(s).tsv, todo.md, .github/skills/); agent-specific ones at
# any depth (.agents/, .audit/, .claude/skills/, the pstack model sheet, the
# wrapper scripts), since pstack skills may write them inside a package.

CLEANLINESS_FORBIDDEN_REGEX='^(\.pstack-wrapper|\.pstack-out-of-tree|\.my_pstack_wrapped_repo|guardrails/|artifacts/|decisions?\.tsv$|todo\.md$|\.github/skills/)|(^|/)(\.agents/|\.audit/|\.claude/skills/|\.claude/pstack-models\.md$|cleanliness-gate\.sh$|guardrail-runner(\.sh)?$)'  # check-repo: allow-sheet-ref (reason: blocks the sheet from entering the team repo, never writes it; approved: PR #5; expires: 2027-11-23)

# pstack's log.sh adds each decision log to info/exclude as "/<path>", so git
# status omits a log left in the team checkout. Prints the untracked ones that
# exist, in git status format. Linked worktrees share the file, so a line may
# name a log of another checkout.
hidden_decision_logs() {
  local target="$1" exclude line
  exclude="$(cd "$target" && git rev-parse --git-path info/exclude)"
  [[ "$exclude" == /* ]] || exclude="$target/$exclude"
  [[ -f "$exclude" ]] || return 0
  while IFS= read -r line; do
    [[ "$line" == /*.tsv && -f "$target$line" ]] || continue
    git -C "$target" ls-files --error-unmatch -- "${line#/}" >/dev/null 2>&1 || echo "!! ${line#/}"
  done < <(sort -u "$exclude")
}

# With merging=1 the index stands in for the merge commit: git status compares
# it with the old HEAD, which lists what the merge brings in as staged changes.
run_cleanliness_check() {
  local target="$1" base_sha="$2" merging="$3" line path
  local violations=() excepted=() committed=("$base_sha" HEAD) label="committed ($base_sha..HEAD)"
  if [[ "$merging" == "1" ]]; then
    committed=(--cached "$base_sha")
    label="merge in progress ($base_sha..index)"
  fi

  while IFS= read -r line; do
    [[ -z "$line" ]] && continue
    [[ "$merging" == "1" && "${line:1:1}" == " " ]] && continue
    # Strip 2-char status + space; handle renames ("old -> new")
    path="${line:3}"
    if [[ "$path" == *" -> "* ]]; then
      path="${path##* -> }"
    fi
    path="${path%\"}"
    path="${path#\"}"
    if [[ "$path" =~ $CLEANLINESS_FORBIDDEN_REGEX ]]; then
      if exception_active cleanliness-gate "$path"; then excepted+=("working-tree: $path"); else violations+=("working-tree: $path"); fi
    fi
  done < <(git -C "$target" status --porcelain --untracked-files=all; hidden_decision_logs "$target")

  if [[ "$base_sha" != "unborn" ]]; then
    while IFS= read -r path; do
      [[ -z "$path" ]] && continue
      path="${path%\"}"
      path="${path#\"}"
      if [[ "$path" =~ $CLEANLINESS_FORBIDDEN_REGEX ]]; then
        if exception_active cleanliness-gate "$path"; then excepted+=("$label: $path"); else violations+=("$label: $path"); fi
      fi
    done < <(git -C "$target" diff --name-only "${committed[@]}")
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
    echo "reason, approved_by, and expires to $EXCEPTIONS_FILE (wrapper AGENTS.md rule 6)." >&2
    return 1
  fi
  echo "[cleanliness] PASS: no wrapper/bot artifacts in $target"
}
