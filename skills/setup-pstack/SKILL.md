---
name: setup-pstack
description: Configure which T3 Code providers, models, and reasoning options my-pstack uses per role. Calls `orchestrator_capabilities` and writes `$BOT_HOME/profiles/_global/models.yaml` as the single source of truth. Use for /setup-pstack, "configure pstack models", "pstack budget", or changing pstack's model choices.
---

# Setup pstack (T3 Code)

Write `$BOT_HOME/profiles/_global/models.yaml` (default `$BOT_HOME`: `~/Workspace/maron/my-bot-workspace`), storing exact T3 Code `delegate_task` targets (`providerInstanceId`, `model`, `options`) per role across enabled providers (`claudeAgent`, `codex`, `antigravity`, etc.).

Never write model configuration files into a team repository or into `CLAUDE.md` / `AGENTS.md`.

## Steps

### 1. Detect available providers, models, and options

Call `orchestrator_capabilities` once (if not already called in this thread). Record every enabled provider (`canRunChildTask: true`), its available `models`, and each model's exact reasoning option key and allowed values:
- `claudeAgent` → `options.effort`
- `codex` → `options.reasoningEffort`
- `antigravity` → `options.thought_level`

Use `orchestrator_capabilities(search=...)` only if a requested catalog model was omitted from the short list. Never write a provider or model you have not confirmed is enabled. The aliases `inherit-parent` and `auto` are always valid.

### 2. Load current state

If `$BOT_HOME/profiles/_global/models.yaml` already exists, read it and treat its `budget` and `roles` entries as the current choices. Otherwise start from the defaults in step 5 below. Drop any retired role keys not listed in step 5 and report which keys were dropped.

### 3. Budget, map, and confirm

**(a) Ask for a budget.** Use `ask_question` with these three exact options, naming the current budget when `models.yaml` already records one:

- `large — xhigh reasoning`
- `medium — high reasoning`
- `small — medium reasoning`

**(b) Apply it.** Start from the defaults and preserve any role the user explicitly customized by `providerInstanceId`, model list, or alias (`inherit-parent`, `auto`). Move each role's reasoning level on the ladder `xhigh` > `high` > `medium` > `low`: `large` keeps the default, `medium` lowers one step, and `small` lowers two steps. Map the resulting level to the provider's native option key (`effort` / `reasoningEffort` / `thought_level`). No role runs above `xhigh`. `inherit-parent` and `auto` do not change. If a target level is unavailable for a model, pick the highest available level at or below the target, else mark the role as needing a choice.

**(c) Show the roles and confirm.** Show every role with its `providerInstanceId`, `model`, and `options`, marking any disabled or unavailable entry as needing a choice. Ask whether to accept as-is or change specific roles. For panel roles (`arena_runners`, `interrogate_reviewers`), one `delegate_task` runs per list entry — prefer cross-vendor coverage across enabled providers (`claudeAgent` + `codex` + `antigravity`). `arena_cross_judge_pool` is an ordered preference list; Arena picks the first entry from a different vendor than the parent (never `inherit-parent` or `auto`). `swarm_workers` is the default worker target unless a task assigns per-arm targets.

### 4. Validate

Every non-alias `providerInstanceId`, `model`, and `options` entry must match `orchestrator_capabilities` (see `../../docs/harness/t3-code.md`). If any chosen entry is unavailable or disabled, stop and ask again.

### 5. Write `$BOT_HOME/profiles/_global/models.yaml`

Create parent directories if missing and overwrite `$BOT_HOME/profiles/_global/models.yaml` idempotently. Shape (each role maps 1:1 to T3 Code `delegate_task.target`):

```yaml
# my-pstack T3 Code model configuration
# Each entry maps directly to delegate_task.target ({ providerInstanceId, model, options }).
# Use `inherit-parent` or `auto` to run a role on the current thread's model.
schema_version: 2
harness: t3-code
defaults_version: 3
budget: large # large (xhigh) | medium (high) | small (medium)

roles:
  feature_refactoring:
    providerInstanceId: claudeAgent
    model: claude-opus-5-5
    options: { effort: xhigh }
  bug_fix:
    providerInstanceId: claudeAgent
    model: claude-opus-5-5
    options: { effort: xhigh }
  perf_issue:
    providerInstanceId: claudeAgent
    model: claude-opus-5-5
    options: { effort: xhigh }
  hillclimb:
    providerInstanceId: claudeAgent
    model: claude-opus-5-5
    options: { effort: xhigh }
  judgment_and_prose:
    providerInstanceId: claudeAgent
    model: claude-opus-5-5
    options: { effort: xhigh }
  swarm_workers:
    providerInstanceId: claudeAgent
    model: claude-opus-5-5
    options: { effort: high }
  routine_ops:
    providerInstanceId: antigravity
    model: gemini-3.8-flash
    options: { thought_level: low }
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

Tell the user `$BOT_HOME/profiles/_global/models.yaml` was written and applies to all future T3 Code threads reading `$BOT_HOME`. Re-running this skill updates it.

### 7. Offer an out-of-tree verification skill (optional)

Check whether `$BOT_HOME/profiles/<repo>/verify/SKILL.md` exists for the current repository. If not, offer once: "want an out-of-tree verification skill under `$BOT_HOME/profiles/<repo>/verify/`, so agents can drive the app the way a user does without touching the team repo? I can generate one with `/create-verification-skill`." On yes, invoke `/create-verification-skill`. On no, move on without pushing.

### 8. Offer an out-of-tree formal verification skill (optional)

Check whether `$BOT_HOME/profiles/<repo>/formal/` already has a formal verification skill for this repository. If not, offer once: "want an out-of-tree formal verification skill under `$BOT_HOME/profiles/<repo>/formal/`, so agents can prove a key property in every case in scope without touching the team repo? I can generate one with `/create-formal-verification-skill`." On yes, invoke `/create-formal-verification-skill`.
