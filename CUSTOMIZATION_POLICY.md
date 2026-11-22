# my-pstack Customization Policy

This repository (`kousaku-maron/my-pstack`) is a minimal personal customization of `cursor/plugins/pstack`, standardized on **Claude Code** as the baseline harness (leveraging upstream's `docs/harness/claude-code.md` directly, with optional cross-vendor panel delegation when run inside T3 Code).

Upstream `pstack` is tracked unmodified on `upstream-pstack` and merged into `main` via 3-way Git merge (`scripts/sync-upstream-pstack.sh`).

When resolving future merge conflicts with `upstream-pstack`, preserve upstream improvements while strictly enforcing the four constraints and `$BOT_HOME` contract below.

---

## 1. Four Governing Constraints

| ID | Constraint | Requirement |
| :--- | :--- | :--- |
| **A** | **Zero team-repo pollution** | Never commit bot-only files (`.cursor/skills/verify-*`, formal verification harnesses, decision TSV logs, bot lint configs, `AGENTS.md`/`CLAUDE.md` additions) into team-managed repositories. Store all repo-specific bot assets out-of-tree under `$BOT_HOME/profiles/<repo>/`, and expose repo-specific skills natively via global symlinks (`~/.claude/skills/verify-<repo> -> $BOT_HOME/profiles/<repo>/verify`). |
| **B** | **Four-scope out-of-tree guardrails** | Do not rely solely on diff-only checks. Run Layer 1 (team repo CI) followed by Layer 2 (`$BOT_HOME/tools/guardrail-runner`) across four scopes: (1) Diff-only, (2) Co-change / completeness, (3) Impact Scope via dependency/reference graph, and (4) Domain/Repo-wide invariants (Strict 0 or Baseline/Ratchet against base branch). Feed unchanged impact candidates into `/blast-radius` and `/interrogate`. |
| **C** | **Trust Ladder (explicit opt-in for auto-merge)** | Autonomous runs default to `autopilot-stack` (stop at verified green PRs for human review; `--draft` PRs default). `autopilot-full` stays in the repo but runs **only when explicitly named by the user**. High-risk changes (auth, billing, DB migrations, public API breaks, guardrail exceptions) require explicit human confirmation. |
| **D** | **Claude Code baseline (no Cursor-only lock-in)** | Standardize on Claude Code (`~/.claude/skills/`, `~/.claude/rules/pstack-models.md`, `docs/harness/claude-code.md`, `gh` CLI) so the same skills run cleanly on MacBook, inside T3 Code (where cross-vendor review panels can optionally use `delegate_task`), and headless (`claude -p`) on an always-on Windows WSL2 PC. Remove hard dependencies on Cursor-only features (`automations/benny/`, `Bugbot`, `Origin CLI`, `cursor-team-kit`). |

---

## 2. Out-of-Tree Path Contract (`$BOT_HOME`)

Set `BOT_HOME` in your environment (default: `~/Workspace/maron/my-bot-workspace`) and `MY_PSTACK_HOME` (default: `~/Workspace/maron/my-pstack`).

```text
~/.claude/skills/
├── poteto-mode -> $MY_PSTACK_HOME/skills/poteto-mode       # Shared skills symlinked globally
├── ...
└── verify-<repo> -> $BOT_HOME/profiles/<repo>/verify       # Repo-specific skills exposed natively, out-of-tree

$BOT_HOME/
├── profiles/
│   └── <repo>/
│       ├── profile.yaml                # Base branch, team CI commands, draft default, high-risk paths
│       ├── context/                    # Repo-specific architecture notes & team PR proposals
│       ├── guardrails/                 # 4-scope deterministic guardrails, RULES.md & baselines
│       ├── verify/                     # Generated verification skill (SKILL.md) + features/ map
│       └── formal/                     # Generated formal verification skills & models
├── tools/
│   ├── cleanliness-gate.sh             # Blocks commits/PRs if bot/stray files pollute team repo
│   └── guardrail-runner                # Executes 4-scope guardrails and emits impact candidates
└── artifacts/
    └── <task-id>/
        ├── decision-log.tsv            # Decision trail from /show-me-your-work
        ├── evidence/                   # Proof artifacts surviving verification cleanup
        └── checkpoints/                # Resume checkpoints for session-pickup
```

---

## 3. Customization Inventory (Upstream vs. `main`)

Upstream `Keep` items remain completely untouched (including `eval.md`, `make-bot-ui`, and all 60+ untouched skills/playbooks/principles) so upstream updates merge automatically.

### Added (2)
- `CUSTOMIZATION_POLICY.md` — This policy and conflict-resolution contract.
- `scripts/sync-upstream-pstack.sh` — Safe upstream `cursor/plugins/pstack` snapshot sync onto `upstream-pstack`.

### Deleted (2)
- `automations/benny/` — Cursor Automations only + commits into target team repo.
- `skills/poteto-mode/references/bugbot-triage.md` — Cursor Bugbot only.

### Modified / Extended (surgical diffs only)
- **Harness & Agent (2)**: `docs/harness/claude-code.md` (append `$BOT_HOME` table + T3 Code cross-vendor note), `agents/poteto-agent.md` (2 lines: `model:` + `~/.claude/skills/` lookup).
- **Skills (11)**: `poteto-mode`, `setup-pstack` (steps 7–8 only), `create-verification-skill`, `maintain-verification-skill`, `create-formal-verification-skill`, `maintain-formal-verification-skill`, `correct`, `reflect`, `automate-me`, `show-me-your-work`, plus `blast-radius` & `interrogate` (unchanged impact-candidate auditing).
- **Playbooks (7)**: `autopilot-full` (explicit opt-in guard + drop Cursor-only tools), `autopilot-stack` (Layer 2 + impact-aware verification), `opening-a-pr`, `babysit`, `shipping`, `worktree-cleanup`, `session-pickup`.
- **Principles (2)**: `principle-encode-lessons-in-structure`, `principle-never-block-on-the-human`.
- **Docs (2)**: `README.md`, `docs/guide/07-overnight.md` (minimal header & removed-link cleanup).

---

## 4. How to Sync Upstream Updates

```bash
./scripts/sync-upstream-pstack.sh --dry-run
./scripts/sync-upstream-pstack.sh
git merge upstream-pstack
```

When resolving conflicts: accept upstream cleanly on all untouched files, keep the 2 deleted items deleted (`git rm`), and preserve Constraints A–D on modified files.
