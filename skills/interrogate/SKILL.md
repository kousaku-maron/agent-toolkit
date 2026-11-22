---
name: interrogate
description: "Use for \"interrogate\", \"adversarial review\", \"multi-model review\", \"challenge this\", \"stress test this code\", \"find blind spots\", or \"tear this apart\". Spawns cross-provider adversaries via T3 Code `delegate_task(isolation: 'worktree')` to break a change — including omissions in unchanged impact-candidate files — and keeps only findings proven by a run."
---

# Interrogate (T3 Code Multi-Provider Adversarial Review)

Adversaries try to break a change or a design. A finding survives only when a run proves it. Report the findings. Do not apply fixes.

This skill runs both interactively and as a standard independent verifier gate in `playbooks/autopilot-stack.md`.

## Frame

The scope is what the user or verifier pipeline names. Otherwise it is the branch diff from its merge base with the base branch, through the working tree. State the intent with the **in-your-own-words** skill, from the user's message, the commits, and the PR description. Ask the user when the intent is unclear.

When `$BOT_HOME/tools/guardrail-runner` has produced an **unchanged impact-candidate list** (Scope 3 dependency/reference graph callers and Scope 2 counterpart areas), attach that list to the scope so adversaries explicitly hunt omissions beyond the diff.

## Fan out (T3 Code `delegate_task`)

1. Ensure `orchestrator_capabilities` has been called once in this thread.
2. Read `interrogate_reviewers` from `$BOT_HOME/profiles/_global/models.yaml` (preferring distinct vendors: e.g. `claudeAgent`, `codex`, `antigravity`).
3. Ensure the branch changes to review are committed on the current branch (since `delegate_task(isolation: "worktree")` checks out the parent commit without uncommitted edits; if reviewing uncommitted edits, pass the patch path under `$BOT_HOME/artifacts/<task-id>/` so each isolated worktree applies it locally).
4. Launch one parallel `delegate_task` per reviewer with:
   - `role: "review"`
   - `isolation: "worktree"`
   - `mode: "async"`
   - `target: { providerInstanceId, model, options }` from `interrogate_reviewers`
   - Never reuse the author agent. Follow `next` (wait for completion wakeups; never poll `task_status`).
5. Give each adversary the scope, the intent, the unchanged impact-candidate file list (if present), and this brief:

> Break this change. Check both the modified code and any listed unchanged impact-candidate files for missed counterpart updates, broken callers, contract drift, or unhandled variants. Prove each finding with a run against the real code, such as a failing test, a repro script, or command output that shows the wrong behavior. For a design or plan, run a prototype or probe the current tree. Keep repros strictly inside your own isolated worktree (never commit repro scaffolding to the team repo). Report each finding with a title, whether it is in the diff or an omission in an unchanged file, the exact command, the output it printed, and the output the intent requires. Leave out anything you did not run. That covers style, naming, structure, and risks that need a future change to matter. No findings is a valid result.

## Verify

Verify each finding per arena Phase F by rerunning its command against the real code. Keep a finding when the output shows the failure and the failure breaks the intent. Drop the rest. Merge findings that share a root cause.

Skip arena Phases C, D, and E. Adversaries find different failures, so the verdict keeps every verified finding, not one adversary's list.

## Output

- **Intent**: the restatement.
- **Scope audited**: diff summary + count of unchanged impact-candidate files checked + reviewer thread links verbatim.
- **Findings**: for each verified finding, location (diff vs. unchanged omission), the command, its output, how it breaks the intent, and the adversaries that found it. Say "no verified findings" when none survive.
- **Guardrail candidates**: any verified omission or bug class worth encoding into `$BOT_HOME/profiles/<repo>/guardrails/` via `/correct`.
- **Dropped**: for each adversary, the count of dropped findings and why.
