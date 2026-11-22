---
name: setup-pstack
description: Configure which models my-pstack uses per role and at what reasoning budget. Detects your available models across your active harness and writes `$BOT_HOME/profiles/_global/models.yaml` so every harness shares one source of truth. Use for /setup-pstack, "configure pstack models", "pstack budget", or changing pstack's model choices.
---

# Setup pstack

Write `$BOT_HOME/profiles/_global/models.yaml` (default `$BOT_HOME`: `~/Workspace/maron/my-bot-workspace`), a harness-neutral YAML configuration that sets my-pstack's model and reasoning effort per role across Claude Code, Codex, Antigravity, Cursor, and self-hosted orchestrator workers.

Never write model configuration files into a team repository or into `CLAUDE.md` / `AGENTS.md`.

## Steps

### 1. Detect available models

Enumerate the providers and models available in this session (e.g., `orchestrator_capabilities` in T3 Code, the subagent tool schema in Claude Code/Codex, or the active CLI's model catalog). If you cannot detect any, ask the user to confirm the provider/model IDs they have access to. Never write a model ID you have not confirmed is available. The aliases `inherit-parent` and `auto` are always valid.

### 2. Load current state

If `$BOT_HOME/profiles/_global/models.yaml` already exists, read it and treat its `budget` and `roles` entries as the current choices. Otherwise start from the defaults in step 5 below. Drop any retired role keys not listed in step 5 and report which keys were dropped.

### 3. Budget, map, and confirm

**(a) Ask for a budget.** Prefer structured multiple-choice over free text. Offer these three options with these exact labels, naming the current budget when `models.yaml` already records one:

- `large — xhigh reasoning`
- `medium — high reasoning`
- `small — medium reasoning`

**(b) Apply it.** Start from the defaults and preserve any role the user explicitly customized by provider/family, list, or alias (`inherit-parent`, `auto`). Each role has a target effort moved by the budget on the ladder `xhigh` > `high` > `medium` > `low`: `large` keeps the default, `medium` lowers one step, and `small` lowers two steps. No role runs above `xhigh`. `inherit-parent` and `auto` do not change. If a target effort is unavailable for a model, pick the highest available effort at or below the target, else mark the role as needing a choice.

**(c) Show the roles and confirm.** Show every role with its provider, model, and effort, marking any unavailable entry as needing a choice. Ask whether to accept as-is or change specific roles, offering detected models plus `inherit-parent` and `auto`. For panel roles (`arena_runners`, `interrogate_reviewers`), the value is an ordered list and one subagent runs per entry. `arena_cross_judge_pool` is an ordered preference list; Arena picks the first entry from a different vendor than the parent (never `inherit-parent` or `auto`). `swarm_workers` is the default worker model unless a task assigns per-arm models.

### 4. Validate

Every non-alias model and effort written must be valid for its target harness (see `../../docs/harness/claude-code.md`). If any chosen model is unavailable, stop and ask again.

### 5. Write `$BOT_HOME/profiles/_global/models.yaml`

Create parent directories if missing and overwrite `$BOT_HOME/profiles/_global/models.yaml` idempotently. Shape:

```yaml
# my-pstack harness-neutral model configuration
# Delete a role entry to fall back to skill defaults.
# Use `inherit-parent` or `auto` to run a role on the parent session model.
schema_version: 1
defaults_version: 3
budget: large # large (xhigh) | medium (high) | small (medium)

roles:
  feature_refactoring:
    provider: claudeAgent
    model: claude-opus-5-5
    effort: xhigh
  bug_fix:
    provider: claudeAgent
    model: claude-opus-5-5
    effort: xhigh
  perf_issue:
    provider: claudeAgent
    model: claude-opus-5-5
    effort: xhigh
  hillclimb:
    provider: claudeAgent
    model: claude-opus-5-5
    effort: xhigh
  judgment_and_prose:
    provider: claudeAgent
    model: claude-opus-5-5
    effort: xhigh
  swarm_workers:
    provider: claudeAgent
    model: claude-opus-5-5
    effort: high
  arena_runners:
    - { provider: claudeAgent, model: claude-fable-5-2, effort: high }
    - { provider: claudeAgent, model: claude-opus-5-5, effort: high }
    - { provider: antigravity, model: gemini-4-neon, effort: xhigh }
  arena_cross_judge_pool:
    - { provider: claudeAgent, model: claude-opus-5-5, effort: high }
    - { provider: antigravity, model: gemini-4-neon, effort: xhigh }
  interrogate_reviewers:
    - { provider: claudeAgent, model: claude-fable-5-2, effort: high }
    - { provider: claudeAgent, model: claude-opus-5-5, effort: high }
    - { provider: antigravity, model: gemini-4-neon, effort: xhigh }
```

### 6. Confirm

Tell the user `$BOT_HOME/profiles/_global/models.yaml` was written and applies to all harnesses reading `$BOT_HOME`. Re-running this skill updates it.

### 7. Offer an out-of-tree verification skill (optional)

Check whether `$BOT_HOME/profiles/<repo>/verify/SKILL.md` exists for the current repository. If not, offer once: "want an out-of-tree verification skill under `$BOT_HOME/profiles/<repo>/verify/`, so agents can drive the app the way a user does without touching the team repo? I can generate one with `/create-verification-skill`." On yes, invoke `/create-verification-skill`. On no, move on without pushing.

### 8. Offer an out-of-tree formal verification skill (optional)

Check whether `$BOT_HOME/profiles/<repo>/formal/` already has a formal verification skill for this repository. If not, offer once: "want an out-of-tree formal verification skill under `$BOT_HOME/profiles/<repo>/formal/`, so agents can prove a key property in every case in scope without touching the team repo? I can generate one with `/create-formal-verification-skill`." On yes, invoke `/create-formal-verification-skill`.
