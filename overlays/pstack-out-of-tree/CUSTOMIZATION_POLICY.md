# pstack-out-of-tree Policy

`pstack-out-of-tree` is a component of the `agent-toolkit` repository. It provides a lightweight overlay and out-of-tree wrapper framework on top of [`michael-denyer/pstack-claude`](https://github.com/michael-denyer/pstack-claude) (installed directly as a plugin, never forked).

---

## 1. Four Governing Constraints

| ID | Constraint | How `pstack-out-of-tree` Enforces It |
| :--- | :--- | :--- |
| **A** | **Zero team-repo pollution (Wrapper Repo required)** | Never commit bot-only files into a team-managed repository (`./<repo>/`). Always launch Claude Code from `<wrapped_target_repo>/` containing the mandatory fail-closed marker `./.pstack-wrapper`. `./<repo>/`, `./worktrees/`, and `./artifacts/` are gitignored in the wrapper, and `./scripts/guardrail-runner.sh` always runs a built-in cleanliness check that blocks any bot/stray file from entering `./<repo>/` or a PR diff. |
| **B** | **Four-scope out-of-tree guardrails** | Layer 1 runs team CI inside `./<repo>/`. Layer 2 runs `./scripts/guardrail-runner.sh` from the wrapper root across 4 scopes: (1) Diff-only, (2) Co-change / completeness, (3) Impact Scope (emitting unchanged candidate paths for `/blast-radius` & `/interrogate`), and (4) Domain/Repo-wide invariants (Strict 0 or Baseline/Ratchet cached per `merge-base` SHA, via the `guardrail_ratchet` helper). |
| **C** | **Trust Ladder (human-gated merges & high-risk pauses)** | `pstack-claude`'s `autopilot-full` already stops at merge-ready for human clicks. PRs open ready for review, as `pstack-claude` does; a wrapper whose team wants draft PRs says so in its own `AGENTS.md` notes. `playbooks/wrapper-autopilot.md` defaults multi-PR autonomous runs to `autopilot-stack` (`autopilot-full` only when explicitly named), the wrapper's PreToolUse gate (`scripts/agent-hooks/pre-tool-use`) asks a human before merges and force-pushes, and the wrapper `AGENTS.md` requires human confirmation before high-risk changes. |
| **D** | **Harness-neutral out-of-tree baseline (macOS / Linux / Windows (WSL2))** | Uses `pstack-claude` directly via plugin + `AGENTS.md` SSOT (+ 1-line `CLAUDE.md` bridge) + per-wrapper `.agents/playbooks/` + `gh` CLI. Leaves `pstack-models.md` and `session hook` management entirely to `pstack-claude`'s own `/setup-pstack`; the `agent-toolkit` repository's own `.claude/pstack-models.md` (`session hook: on`, so poteto-mode is always on while developing it in Claude Code) is the one exception. All wrapper scripts are POSIX/bash portable across macOS, Linux, and Windows (WSL2) with zero hardcoded machine paths. |

---

## 2. Wrapper Repository Layout (`<wrapped_target_repo>`)

```text
<wrapped_target_repo>/              # Personal Private Git repo (Claude Code launch root / CWD)
├── .pstack-wrapper                 # Required fail-closed marker file (target_repo=<repo>)
├── .gitignore                      # Ignores /<repo>/, /.agents/playbooks/, /worktrees/, /artifacts/
├── AGENTS.md                       # Managed block (layout + 6 rules, synced by install.sh --wrapper) + Project Notes (yours, incl. the rule table)
├── CLAUDE.md                       # 1-line Claude Code bridge (@AGENTS.md; /setup-pstack may append @.claude/pstack-models.md)
├── .agents/
│   ├── hooks.json                  # Antigravity PreToolUse gate (synced by install.sh --wrapper)
│   └── playbooks/                  # Gitignored symlinks -> ~/.config/pstack-out-of-tree/playbooks/wrapper-*.md
├── .codex/
│   └── hooks.json                  # Codex PreToolUse gate (synced by install.sh --wrapper; trust it in /hooks)
├── .opencode/
│   └── plugins/pstack-out-of-tree.js  # OpenCode 2 plugin that loads the PreToolUse gate (synced by install.sh --wrapper)
├── .claude/
│   ├── settings.json               # WorktreeCreate hook (blocks Agent worktree isolation of the wrapper) + PreToolUse gate (synced by install.sh --wrapper)
│   ├── pstack-models.md            # Optional: created via /pstack:setup-pstack (e.g. session hook: on when global is off)
│   └── skills/
│       ├── verify/                 # Generated & maintained by /create-verification-skill
│       └── formal-*/               # Generated & maintained by /create-formal-verification-skill
├── guardrails/
│   ├── exceptions.yaml             # Time-boxed, human-approved exceptions (whole file, or one finding via match + max) and requires entries that hold a check until the target has what it needs
│   ├── scope1-diff/                # Executable diff-only checks (disabled example: guardrail_finding from $GUARDRAIL_HELPERS)
│   ├── scope2-cochange/            # Executable co-change / completeness checks
│   ├── scope3-impact/              # Executable impact-candidate extractors
│   └── scope4-invariants/          # Executable repo-wide invariant / ratchet checks (disabled example: guardrail_ratchet)
├── scripts/
│   └── guardrail-runner.sh         # Shim -> ~/.config/pstack-out-of-tree/scripts/guardrail-runner.sh
├── artifacts/                      # Evidence, task-local proposals, baselines/<sha>/ (gitignored)
├── worktrees/                      # Target repo worktrees: git -C ./<repo> worktree add ../worktrees/<task>
└── <repo>/                         # Team-managed git repository (100% clean, gitignored)
```

---

## 3. Parallel Worktree & Shared State Rules

Per `principle-separate-before-serializing-shared-state`:

1. **Always launch from `<wrapped_target_repo>/`** — never launch Claude Code from inside `./<repo>/` or `./worktrees/<task>`, and never use `Agent(isolation: "worktree")` on the wrapper root (that branches the wrapper instead of `./<repo>/`).
2. **Create isolated target worktrees explicitly** — `git -C ./<repo> worktree add ../worktrees/<task> -b <branch> <base>`, and pass the worktree path in each subagent brief.
3. **Keep shared wrapper state read-only during concurrent feature work** — `./guardrails/` and `.claude/skills/` are shared across all worktrees. Feature/bugfix workers must not mutate them directly; instead write proposals to `./artifacts/<task-id>/` and land updates sequentially in a dedicated `/correct` or `/reflect` session.
4. **Separate Scope 4 baselines by `merge-base` SHA** — store ratchet baselines under `./artifacts/baselines/<merge-base-sha>/` (where `guardrail_ratchet` from `$GUARDRAIL_HELPERS` keeps them) so parallel worktrees cut from different base commits never collide.

---

## 4. What Lives Here vs. Upstream vs. Wrapper

- **Upstream (`michael-denyer/pstack-claude`)**: core skills, playbooks, principles, hooks, `watch-pr`, `deslop`, `thermos`, and `/setup-pstack` model/hook management. Updated via `claude plugin update pstack@pstack-claude` (or the equivalent runtime update command).
- **This folder (`overlays/pstack-out-of-tree/` in `agent-toolkit`)**: the framework, which consists of reusable playbook extensions (`playbooks/`), generic gate engines (`scripts/`), wrapper scaffolding (`wrapper-template/`), and optional guardrails for conventions only some teams have (`recipes/`, copied into a wrapper by hand, never installed).
- **Each `<wrapped_target_repo>`**: the `## Project Notes` part of `AGENTS.md`, `.claude/skills/verify/`, optional `.claude/pstack-models.md`, and `./guardrails/` rule implementations.
