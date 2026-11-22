---
name: setup-pstack
description: Configure which models pstack uses per role and at what reasoning budget. Detects your available models and writes an always-applied rule that overrides the skill defaults. Use for /setup-pstack, "configure pstack models", "pstack budget", or changing pstack's model choices.
---

# Setup pstack

Write `$BOT_HOME/profiles/_global/models.yaml` (default `$BOT_HOME`: `~/Workspace/maron/my-bot-workspace`), a T3 Code–ready YAML config that sets pstack's provider, model, and reasoning options per role.

## Steps

### 1. Detect available models

Call `orchestrator_capabilities` (per `../../docs/harness/t3-code.md`) to enumerate the enabled providers, model IDs, and reasoning option keys (`effort` for `claudeAgent`, `reasoningEffort` for `codex`, `thought_level` for `antigravity`). If you cannot detect any, ask the user to paste the provider/model IDs they have access to. Never write a model you have not confirmed is available. The aliases `inherit-parent` and `auto` are always valid even though they are not detected models.

### 2. Load current state

The default role-to-model mapping is the YAML shape shown in step 5 below. If `$BOT_HOME/profiles/_global/models.yaml` already exists, read it and treat its `budget` and `roles` entries as the current choices. Otherwise start from those defaults. Drop any retired role keys not listed in step 5.

Older defaults put another Gemini model, then `gemini-4-neon-high`, in the panel seat. So in any rule, a `gemini-4-neon-high` entry, or a `gemini-4-*` entry other than `gemini-4-neon-*`, in a panel role (`arena runners`, `arena cross-judge pool`, `interrogate reviewers`) is an old default. Each one becomes `gemini-4-neon-xhigh`. A Gemini 4 Neon entry at any other level is the user's choice and stays. Tell the user which entries you replaced.

A rule without the `# defaults: 3` line comes from an older setup. That setup wrote a line for every role, so some of its values are old defaults, not choices. Before step 3, replace these values:

- An `arena cross-judge pool` list of exactly one `claude-fable-*` entry, one `claude-opus-*` entry, and one `gemini-*` entry, in any order, takes the role's step 5 list. Fable and Opus are one vendor, so the Fable entry could judge only where the Opus entry also could.
- A `# budget: unlimited` line becomes `large`, because no role runs above `xhigh`.
- If the rule has no `# defaults: 2` line either, an old slug is one that matches `grok-*`. An old slug in `feature, refactoring`, `bug-fix`, `perf-issue`, `hillclimb`, or `swarm workers` takes the role's step 5 default. In a panel role (`arena runners`, `arena cross-judge pool`, `interrogate reviewers`), a list of exactly one `claude-opus-*` entry and one old slug, in either order, takes the role's step 5 list. In any other list, each old slug becomes `claude-opus-5-5-high-fast`.

Every other value is the user's choice and stays, including an old slug in any other role and every `inherit-parent` or `auto` value. Tell the user which values you replaced.

### 3. Budget, map, and confirm

**(a) Ask for a budget.** Prefer AskQuestion over free text. Offer these three options with these exact labels, and name the current budget when the rule records one. With no rule, say that `large` matches the skill defaults.

- `large — xhigh reasoning`
- `medium — high reasoning`
- `small — medium reasoning`

**(b) Apply it.** Build the working table from the skill defaults, and on a re-run keep any role you changed by family, list, or alias (`inherit-parent`, `auto`). Families are the ones Phase A of the **arena** skill defines, so Fable is its own family. Each role has a target effort, which is its default's effort moved by the budget. `large` keeps it, `medium` lowers it one step, and `small` lowers it two steps, on the ladder `xhigh` > `high` > `medium` > `low`. No role runs above `xhigh`, and a target at the bottom of the ladder stays there. Most defaults are at `xhigh`, and each budget label names where those land. Set the effort token of every real slug in the role, panel entries included, to the role's target. The effort token is the last token, or the one before a trailing `fast`. If the result is not a detected slug, use the same family's detected slug with the highest effort at or below the target, else mark the role as needing a choice. `inherit-parent` and `auto` do not change. So `medium` turns `claude-opus-5-5-xhigh-fast` into `claude-opus-5-5-high-fast` and `claude-opus-5-5-high-fast` into `claude-opus-5-5-medium-fast`, and `small` turns them into `claude-opus-5-5-medium-fast` and `claude-opus-5-5-low-fast`. Opus 5.5 always runs its `-fast` slug, so every Opus 5.5 value ends in `-fast`. Fable 5.2 and Gemini have no fast slug, so never write one. Gemini 4 Neon slugs run from `low` to `xhigh` with no `max` or `fast` slug, so its seat runs at `gemini-4-neon-xhigh`, its top slug. A Gemini 4 Neon entry in a panel role takes its own target, `xhigh` moved by the budget, so `large` keeps `gemini-4-neon-xhigh`, `medium` writes `gemini-4-neon-high`, and `small` writes `gemini-4-neon-medium`.

**(c) Show the roles and confirm.** Show every role with its model, marking any real slug not in the detected set as needing a choice. Also list each line step 2 dropped. Ask whether to accept as-is or change specific roles, offering the detected models at `xhigh` or below plus `inherit-parent` and `auto` (both mean: this role runs on the parent chat model, which is how Auto users stay on Auto) as the options. Prefer AskQuestion over free text. For panel roles (arena runners, interrogate reviewers) the value is a list, and one subagent runs per entry, alias entries included, so the list length sets the count. `arena cross-judge pool` is also a list, but Arena runs one judge. It tries only values from a vendor other than the parent's, in list order, so order it by preference. Fable and the other Claude models are one vendor. An `inherit-parent` or `auto` value never judges. `swarm workers` is the default model for every worker unless a race or comparison assigns another model per arm.

### 4. Validate

Every real slug written must be in the detected set and at `xhigh` or below. `inherit-parent` and `auto` always pass. If a chosen real slug is not available, stop and ask again.

### 5. Write `$BOT_HOME/profiles/_global/models.yaml`

Write `$BOT_HOME/profiles/_global/models.yaml` (creating parent dirs if needed) with `defaults_version: 3`, `budget`, and one entry per role mapped directly to T3 Code `delegate_task.target` (`providerInstanceId`, `model`, `options`). Overwrite the whole file so re-runs stay idempotent. Shape:

```yaml
# pstack T3 Code model configuration. Delete a role to fall back to the skill default.
# `inherit-parent` or `auto`: run on the parent thread's model.
defaults_version: 3
budget: large # large (xhigh) | medium (high) | small (medium)
roles:
  feature_refactoring: { providerInstanceId: claudeAgent, model: claude-opus-5-5, options: { effort: xhigh } }
  bug_fix: { providerInstanceId: claudeAgent, model: claude-opus-5-5, options: { effort: xhigh } }
  perf_issue: { providerInstanceId: claudeAgent, model: claude-opus-5-5, options: { effort: xhigh } }
  hillclimb: { providerInstanceId: claudeAgent, model: claude-opus-5-5, options: { effort: xhigh } }
  judgment_and_prose: { providerInstanceId: claudeAgent, model: claude-opus-5-5, options: { effort: xhigh } }
  swarm_workers: { providerInstanceId: claudeAgent, model: claude-opus-5-5, options: { effort: high } }
  arena_runners:
    - { providerInstanceId: claudeAgent, model: claude-opus-5-5, options: { effort: high } }
    - { providerInstanceId: codex, model: gpt-6.2-sol, options: { reasoningEffort: high } }
    - { providerInstanceId: antigravity, model: gemini-4-neon, options: { thought_level: xhigh } }
  arena_cross_judge_pool:
    - { providerInstanceId: claudeAgent, model: claude-opus-5-5, options: { effort: high } }
    - { providerInstanceId: codex, model: gpt-6.2-sol, options: { reasoningEffort: high } }
    - { providerInstanceId: antigravity, model: gemini-4-neon, options: { thought_level: xhigh } }
  interrogate_reviewers:
    - { providerInstanceId: claudeAgent, model: claude-fable-5-2, options: { effort: high } }
    - { providerInstanceId: codex, model: gpt-6.2-sol, options: { reasoningEffort: high } }
    - { providerInstanceId: antigravity, model: gemini-4-neon, options: { thought_level: xhigh } }
```

### 6. Confirm

Tell the user `$BOT_HOME/profiles/_global/models.yaml` was written and that it applies to new sessions. Re-running this skill updates it.

### 7. Offer a verification skill (optional)

Check whether `$BOT_HOME/profiles/<repo>/verify/SKILL.md` exists for this repo. If not, offer once: "want an out-of-tree verification skill under `$BOT_HOME/profiles/<repo>/verify/`, so agents can drive the app the way a user does and prove changes work? I can generate one with /create-verification-skill." On yes, invoke `/create-verification-skill`. On no, move on without pushing.

### 8. Offer a formal verification skill (optional)

Check whether `$BOT_HOME/profiles/<repo>/formal/` already has a formal verification skill for this repo. If not, offer once: "want an out-of-tree formal verification skill under `$BOT_HOME/profiles/<repo>/formal/`, so agents can prove a key property of your code holds in every case in scope, not only the cases tests reach? I can generate one with /create-formal-verification-skill." On yes, invoke `/create-formal-verification-skill`.
