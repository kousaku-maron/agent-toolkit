# my-pstack Customization Policy

This repository (`kousaku-maron/my-pstack`) is a personal customization of `cursor/plugins/pstack`, optimized for **T3 Code** as the primary harness.
Upstream `pstack` is tracked unmodified on the `upstream-pstack` branch and merged into `main` via 3-way Git merge (`scripts/sync-upstream-pstack.sh`).

When resolving future merge conflicts with `upstream-pstack`, preserve upstream improvements while strictly enforcing the four constraints and path contract below.

---

## 1. Four Governing Constraints

| ID | Constraint | Requirement |
| :--- | :--- | :--- |
| **A** | **Zero team-repo pollution** | Never commit bot-only files (`.cursor/skills/verify-*`, formal verification harnesses, decision TSV logs, bot lint configs, `AGENTS.md`/`CLAUDE.md` additions) into team-managed repositories. Store all repo-specific bot assets out-of-tree under `$BOT_HOME/profiles/<repo>/`. |
| **B** | **Four-scope out-of-tree guardrails** | Do not rely solely on diff-only checks. Run Layer 1 (team repo CI) followed by Layer 2 (`$BOT_HOME/tools/guardrail-runner`) across four scopes: (1) Diff-only, (2) Co-change / completeness, (3) Impact Scope via dependency/reference graph, and (4) Domain/Repo-wide invariants (strict 0 or Baseline/Ratchet against base branch). Feed unchanged impact candidates into `/blast-radius` and `/interrogate`. |
| **C** | **Trust Ladder (initial phase — no auto-merge)** | Autonomous runs stop at verified green PRs for human review (`autopilot-stack` is the default). No unattended auto-merge to `main`/`trunk`. High-risk changes (auth, billing, DB migrations, public API breaks, guardrail exceptions) require explicit human approval (chat confirmation or Discord `#approvals`). |
| **D** | **T3 Code primary harness (+ always-on Windows PC via Linked Environments)** | Standardize on **T3 Code** as the orchestration harness: `orchestrator_capabilities` + `delegate_task` (cross-provider Claude / Codex / Antigravity + `isolation: "worktree"`), `schedule_task` (interval / cron / webhook), `link_pull_request` + `watch_pull_request`, `request_secret`, `preview_*` / `device_*`, `t3_thread_read`, and Linked Environments (`environmentId`) for the always-on home Windows (WSL2) PC (with optional Discord bridge). Remove Cursor-only dependencies (`cursor-team-kit`, `Bugbot`, `Origin CLI`, Cursor Automations, `~/.cursor/rules/pstack-models.mdc`). |

---

## 2. Out-of-Tree Path Contract (`$BOT_HOME`)

Set `BOT_HOME` in your environment (default fallback: `~/Workspace/maron/my-bot-workspace`).

```text
$BOT_HOME/
├── profiles/
│   ├── _global/
│   │   └── models.yaml                 # Per-role T3 Code targets (providerInstanceId, model, options)
│   └── <repo>/
│       ├── profile.yaml                # Repo base branch, team CI commands, draft default, high-risk paths
│       ├── context/                    # Repo-specific architecture notes & lessons
│       ├── guardrails/                 # 4-scope deterministic guardrails & baselines
│       ├── verify/                     # Generated verification skill (SKILL.md) + features/ map
│       └── formal/                     # Generated formal verification skills & models (TLA+ etc.)
├── tools/
│   ├── cleanliness-gate.sh             # Blocks commits/PRs if bot/stray files pollute team repo
│   └── guardrail-runner                # Executes 4-scope guardrails and emits impact candidates
└── artifacts/
    └── <task-id>/
        ├── decision-log.tsv            # Decision trail from /show-me-your-work
        ├── evidence/                   # Proof artifacts surviving verification cleanup
        └── checkpoints/                # Resume checkpoints for session-pickup / pause-safely
```

`<repo>` defaults to the repository directory name (or the normalized `owner--repo` slug configured in `profile.yaml`).

---

## 3. Customization Inventory (Upstream vs. `main`)

All **61 `Keep`** items from upstream `pstack` remain untouched so upstream updates merge automatically.
Only the **27 customized items** (plus `docs/harness/t3-code.md`, `CUSTOMIZATION_POLICY.md`, and `scripts/sync-upstream-pstack.sh`) diverge from `upstream-pstack`:

### Added in `my-pstack` (3)
- `CUSTOMIZATION_POLICY.md` — This policy and conflict-resolution contract.
- `scripts/sync-upstream-pstack.sh` — Safe upstream `cursor/plugins/pstack` snapshot sync onto `upstream-pstack`.
- `docs/harness/t3-code.md` — Primary **T3 Code** harness adapter (cross-provider `delegate_task`, `schedule_task`, PR link/watch, `request_secret`, `preview_*`/`device_*`, Linked Environments, `$BOT_HOME` remapping).

### Deleted (3)
- `automations/benny/` — Cursor Automations only + commits into target team repo. Replaced by T3 Code `schedule_task` (webhook/cron) + Linked Environments + optional Discord bridge in `$BOT_HOME`.
- `skills/poteto-mode/playbooks/autopilot-full.md` — Assumes unattended auto-merge. Replaced by self-contained `autopilot-stack.md`.
- `skills/poteto-mode/references/bugbot-triage.md` — Cursor Bugbot only.

### Extended (4)
- `skills/blast-radius/SKILL.md` — Supports automated verifier invocation and accepts machine-extracted unchanged impact-candidate files from `$BOT_HOME/tools/guardrail-runner`.
- `skills/interrogate/SKILL.md` — Runs true cross-provider adversarial panels via T3 Code `delegate_task(isolation: "worktree")` from `$BOT_HOME/profiles/_global/models.yaml` and hunts omissions in unchanged impact-candidate files.
- `skills/poteto-mode/playbooks/autopilot-stack.md` — Self-contained default autonomous playbook built on T3 Code (`delegate_task` worktrees, `link_pull_request`/`watch_pull_request`, `schedule_task` root audits, Linked Environments) + Layer 1 team CI + Layer 2 4-scope guardrails + Cleanliness Gate (no auto-merge).
- `docs/harness/claude-code.md` — Slimmed to standalone Claude Code CLI fallback pointing to `docs/harness/t3-code.md` as primary harness.

### Modified (20)
- **Skills (11)**: `poteto-mode`, `setup-pstack`, `create-verification-skill`, `maintain-verification-skill`, `create-formal-verification-skill`, `maintain-formal-verification-skill`, `correct`, `reflect`, `automate-me`, `show-me-your-work`, `make-bot-ui`.
- **Playbooks (6)**: `shipping`, `opening-a-pr`, `babysit`, `worktree-cleanup`, `session-pickup`, `eval`.
- **Principles (2)**: `principle-encode-lessons-in-structure`, `principle-never-block-on-the-human`.
- **Agent (1)**: `agents/poteto-agent.md`.

---

## 4. How to Sync Upstream Updates

```bash
# 1. Preview whether upstream cursor/plugins/pstack has new commits
./scripts/sync-upstream-pstack.sh --dry-run

# 2. Update the upstream-pstack tracking branch
./scripts/sync-upstream-pstack.sh

# 3. Merge into main and resolve any conflicts using the 4 constraints above
git merge upstream-pstack
```

When resolving conflicts:
1. Accept upstream changes cleanly on all `Keep` files.
2. On `Deleted` files, keep them deleted (`git rm`).
3. On `Modified`/`Extended` files, absorb upstream behavioral improvements while re-applying Constraints A–D (T3 Code primary harness, `$BOT_HOME` paths, no auto-merge, no team-repo writes).
