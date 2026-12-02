# Recipe: record each guardrail in team-proposals.md

> **English (`README.md`)** | [日本語 (`README.ja.md`)](./README.ja.md)

For a wrapper whose `guardrails/team-proposals.md` falls behind. Wrapper rule 4 says changes the team should own go there, but nothing asks for it when a guardrail is added, so new checks pile up in `./guardrails/` and never reach the team.

`team-proposals.sh` is a Scope 2 check for the guardrail runner. It fails when the wrapper's diff adds or changes a guardrail and adds no line to `guardrails/team-proposals.md`. Every path that commits through the runner hits it: a bot worker, Claude Code or Codex run by hand, and `/correct`.

## What the check does

It reads the wrapper repository's diff, not the target repository's: the changes from the wrapper's merge base with `origin/HEAD`, `origin/main`, `origin/master`, `main` or `master` (the first that exists) to the working tree, untracked files included. On a wrapper that pushes to a remote, that is everything not pushed yet. On a wrapper that commits straight to `main` with no remote, it is the uncommitted work.

| The diff holds | Result |
|----------------|--------|
| No added or changed file under `guardrails/` | Passes |
| Only `guardrails/team-proposals.md`, `guardrails/exceptions.yaml`, or the check itself | Passes |
| Only deleted guardrails | Passes |
| An added or changed guardrail (checks, hooks, lint rules, overlay tests, any other file under `guardrails/`), and `team-proposals.md` gains a table row or a `- personal:` line | Passes |
| An added or changed guardrail, and `team-proposals.md` gains neither | Fails, naming each guardrail and both fixes |
| The wrapper is not its own git repository, or has no commit yet | Exits 75 (not checked) |

A blank line or a table separator in `team-proposals.md` does not count. Lines count net of removed ones, so editing a row, such as changing its Status, is not a new line. The check asks for one line per change, not one per guardrail. Whether a proposal is open, merged or declined belongs to whoever updates the Status column, not to this check.

## Write the line

Decide whether the team should own the guardrail, then add one of these to `guardrails/team-proposals.md`:

- **For the team:** a row in the table.

  ```markdown
  | 2026-12-02 | Debug prints left in handlers | Add a no-console rule to the team's lint config | proposed |
  ```

- **Personal (not for the team):** a line under a `## Personal (not for the team)` heading at the end of the file, with the guardrail's path and why it stays in the wrapper.

  ```markdown
  ## Personal (not for the team)

  - personal: guardrails/scope1-diff/no-debug.sh: only agents leave these prints
  ```

A failing run prints both forms with today's date:

```text
FAIL: [team-proposals] These guardrails changed, and guardrails/team-proposals.md has no new line:
  - guardrails/scope1-diff/no-debug.sh
Decide whether the team should own each one, then add to guardrails/team-proposals.md either
  a table row:  | 2026-12-02 | <mistake class> | <clean change in the team repo> | proposed |
  or, under '## Personal (not for the team)':  - personal: <guardrail path>: <why it stays in the wrapper>
```

## Apply it to a wrapper

From the wrapper root:

1. Copy the check:

   ```bash
   mkdir -p guardrails/scope2-cochange
   cp ~/.config/pstack-out-of-tree/recipes/team-proposals/team-proposals.sh guardrails/scope2-cochange/
   chmod +x guardrails/scope2-cochange/team-proposals.sh
   ```

2. Add the personal section to the end of `guardrails/team-proposals.md`, so agents see where a personal line goes:

   ```markdown
   ## Personal (not for the team)

   Guardrails that stay in this wrapper, one line each: `- personal: <path>: <why>`.
   ```

3. Add a row to the rule table under Project Notes in `AGENTS.md`:

   ```markdown
   | A change that adds or edits a guardrail adds a row to `guardrails/team-proposals.md`, or a `- personal:` line when the team should not own it | `guardrails/scope2-cochange/team-proposals.sh` |
   ```

4. With at least one commit in the wrapper, check it, then commit the check, `team-proposals.md` and `AGENTS.md`:

   ```bash
   ./scripts/guardrail-runner.sh --scope 2                      # passes: the check skips its own file
   touch guardrails/scope1-diff/try.sh
   ./scripts/guardrail-runner.sh --scope 2                      # fails and names guardrails/scope1-diff/try.sh
   rm guardrails/scope1-diff/try.sh
   ```

To turn it off, delete the file or remove its executable bit: the runner skips a file that is not executable.

## Limits

- It knows that `team-proposals.md` gained a line, not that the line is about the guardrail that changed, or that the team row is a good proposal. That stays a judgment for the agent and the reviewer.
- Backlog from before the check is not found. Add the missing rows by hand once.
- A guardrail pushed to the wrapper's remote, or committed to `main` in a wrapper with no remote, is in the merge base, so a later run no longer sees it. The check catches the change in the runs before that.
