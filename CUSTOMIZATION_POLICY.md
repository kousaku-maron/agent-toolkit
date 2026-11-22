# my-pstack Customization Policy

This repository (`kousaku-maron/my-pstack`) is a minimal personal customization of `cursor/plugins/pstack`, standardized on **Claude Code** with a **Wrapper Repository (`<wrapped_target_repo>`)** layout.

Upstream `pstack` is tracked unmodified on `upstream-pstack` and merged into `main` via 3-way Git merge (`scripts/sync-upstream-pstack.sh`).

When resolving future merge conflicts with `upstream-pstack`, preserve upstream improvements while enforcing the four constraints and wrapper layout below.

---

## 1. Four Governing Constraints

| ID | Constraint | Requirement |
| :--- | :--- | :--- |
| **A** | **Zero team-repo pollution (Wrapper Repo required)** | Never commit bot-only files into a team-managed repository (`./<repo>/`). Launch Claude Code from a private wrapper repository (`<wrapped_target_repo>/`) identified by a required marker file `./.my_pstack_wrapped_repo` (fail-closed: if missing, stop immediately and report). The wrapper holds `CLAUDE.md`, `.claude/skills/`, `./guardrails/`, `./scripts/`, `./artifacts/`, and `./worktrees/`, with `./<repo>/` gitignored inside it. |
| **B** | **Four-scope out-of-tree guardrails** | Run Layer 1 (team repo CI inside `./<repo>/`) followed by Layer 2 (`./scripts/guardrail-runner` using `./guardrails/`) across four scopes: (1) Diff-only, (2) Co-change / completeness, (3) Impact Scope via dependency/reference graph, and (4) Domain/Repo-wide invariants (Strict 0 or Baseline/Ratchet against base branch). Feed unchanged impact candidates into `/blast-radius` and `/interrogate`. |
| **C** | **Trust Ladder (explicit opt-in for auto-merge)** | Autonomous runs default to `autopilot-stack` (stop at verified green PRs for human review; `--draft` PRs default). `autopilot-full` stays in the repo but runs **only when explicitly named by the user**. High-risk changes (auth, billing, DB migrations, public API breaks, guardrail exceptions) require explicit human confirmation. |
| **D** | **Claude Code baseline (no Cursor lock-in)** | Standardize on Claude Code (`~/.claude/skills/`, `~/.claude/rules/pstack-models.md`, `docs/harness/claude-code.md`, `gh` CLI) for both MacBook and headless Windows WSL2 (`claude -p`) operation. Remove Cursor-only dependencies (`automations/benny/`, `bugbot-triage.md`, `Origin CLI`, `cursor-team-kit`). |

---

## 2. Wrapper Repository Layout (`<wrapped_target_repo>`)

```text
<wrapped_target_repo>/              # Personal Private Git repo (Claude Code launch root / CWD)
├── .my_pstack_wrapped_repo         # Required marker file (fail-closed check; may set target_repo=<repo>)
├── .gitignore                      # Ignores /<repo>/, /worktrees/, /artifacts/
├── CLAUDE.md                       # Target repo rules, CI commands, high-risk paths, ./<repo>/ git rule
├── .claude/
│   └── skills/
│       ├── verify-<repo>/          # Generated & maintained directly by /create-verification-skill
│       └── formal-*/               # Generated & maintained directly by /create-formal-verification-skill
├── guardrails/                     # 4-scope deterministic guardrails, RULES.md, exceptions.yaml, baselines
├── scripts/
│   ├── cleanliness-gate.sh         # Verifies zero bot/stray file pollution in ./<repo>/ (or worktree)
│   └── guardrail-runner            # Executes 4-scope guardrails and emits unchanged impact candidates
├── artifacts/                      # Evidence & scratch logs (gitignored)
├── worktrees/                      # Target repo worktrees: git -C ./<repo> worktree add ../worktrees/<task>
└── <repo>/                         # Team-managed git repository (kept 100% clean)
```

Global `my-pstack` skills are symlinked once into `~/.claude/skills/`. Always launch Claude Code from `<wrapped_target_repo>/` (never from inside `./worktrees/<task>`). During parallel feature/bugfix worktrees, treat `./guardrails/` and `.claude/skills/` as read-only: write task-local proposals to `./artifacts/<task-id>/`, land updates in a dedicated `/correct` or `/reflect` run, and cache Scope 4 baselines per `merge-base` commit SHA in `./artifacts/baselines/<sha>.json`.

---

## 3. Customization Inventory (Upstream vs. `main`)

Because the wrapper repo absorbs `.claude/skills/`, `CLAUDE.md`, and `decisions.tsv` natively outside `./<repo>/`, **all verification, formal-verification, setup, reflection, decision-log, and session-pickup skills remain 100% untouched (`Keep`)**.

### Added (2)
- `CUSTOMIZATION_POLICY.md` — This policy and conflict-resolution contract.
- `scripts/sync-upstream-pstack.sh` — Safe upstream `cursor/plugins/pstack` snapshot sync onto `upstream-pstack`.

### Deleted (2)
- `automations/benny/` — Cursor Automations only + commits into target team repo.
- `skills/poteto-mode/references/bugbot-triage.md` — Cursor Bugbot only.

### Modified / Extended (16 files, minimal surgical diffs only)
- **Harness & Agent (2)**: `docs/harness/claude-code.md` (append Wrapper Repo layout & worktree rule), `agents/poteto-agent.md` (2 lines: `model:` + `~/.claude/skills/` lookup).
- **Skills (4)**: `poteto-mode`, `correct`, `blast-radius`, `interrogate`.
- **Playbooks (6)**: `autopilot-full` (explicit opt-in guard), `autopilot-stack`, `opening-a-pr`, `babysit`, `shipping`, `worktree-cleanup`.
- **Principles (2)**: `principle-encode-lessons-in-structure`, `principle-never-block-on-the-human`.
- **Docs (2)**: `README.md`, `docs/guide/07-overnight.md` (minimal header & removed-link cleanup).

---

## 4. How to Sync Upstream Updates

```bash
./scripts/sync-upstream-pstack.sh --dry-run
./scripts/sync-upstream-pstack.sh
git merge upstream-pstack
```

When resolving conflicts: accept upstream cleanly on all untouched `Keep` files, keep the 2 deleted items deleted (`git rm`), and preserve Constraints A–D on the 16 modified files.
