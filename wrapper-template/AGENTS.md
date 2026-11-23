# Wrapper Repository Rules (`__TARGET_REPO__`)

This directory is a private `pstack-out-of-tree` wrapper repository for the team-managed product repository `./__TARGET_REPO__/`.
It works with Claude Code (via `CLAUDE.md` → `@AGENTS.md`) as well as Codex and other `AGENTS.md`-compatible harnesses.

## Non-Negotiables

1. **Fail-closed wrapper root check:** Verify `./.pstack-wrapper` exists in the current working directory before editing files, generating skills, or running tasks. Always launch your coding agent from this wrapper root (never from inside `./__TARGET_REPO__/` or `./worktrees/<task>`).
2. **Zero team-repo pollution:** Never create, copy, or commit wrapper assets (`AGENTS.md`, `CLAUDE.md`, `.pstack-wrapper`, `.agents/`, `.claude/`, `guardrails/`, `scripts/`, `artifacts/`, `decisions.tsv`, `todo.md`) inside `./__TARGET_REPO__/` or any target worktree. If a task explicitly requires editing a team-owned path that `./scripts/cleanliness-gate.sh` rejects (for example the team's own `.agents/`), stop and ask the human; after explicit approval, add a `rule: "cleanliness-gate"` entry for that exact path to `./guardrails/exceptions.yaml` (rule 8).
3. **Target repo git & worktrees:** Run product code edits, `git`, and `gh` commands against `./__TARGET_REPO__/` (or an isolated worktree created via `git -C ./__TARGET_REPO__ worktree add ../worktrees/<task> -b <branch> <base>`). Never use `Agent(isolation: "worktree")` on this wrapper repo.
4. **Parallel worktree safety:** During concurrent feature/bugfix worktrees, treat `./guardrails/` and `.claude/skills/` as read-only (`principle-separate-before-serializing-shared-state`). Write task-local guardrail or skill proposals to `./artifacts/<task-id>/` and apply them separately in a dedicated `/correct` or `/reflect` run.
5. **Two-layer verification before commit/PR:**
   - **Layer 1 (Team CI):** Run the target repo's own build/lint/test commands inside `./__TARGET_REPO__/` (fill in below).
   - **Layer 2 (Out-of-tree gates):** Run `./scripts/guardrail-runner.sh` and `./scripts/cleanliness-gate.sh` from this wrapper root.
6. **Impact scope & reviews (`/blast-radius`, `/interrogate`):** Whenever `./scripts/guardrail-runner.sh` writes unchanged impact candidates to `./artifacts/impact-candidates.txt`, include and inspect those files in `/blast-radius` and `/interrogate`.
7. **Two-tier `/correct` landing:** Land repeated mistake prevention in this wrapper's `./guardrails/` (Scopes 1–4) and `./guardrails/RULES.md` first. Queue broadly useful product/architecture fixes separately in `./guardrails/team-proposals.md` instead of sneaking bot rules into `./__TARGET_REPO__/`.
8. **Human-gated merges & high-risk pauses:** Default PRs to `--draft`. Always pause for explicit human confirmation before merging to trunk/main or shipping changes to auth, billing, DB migrations, public APIs, or `./guardrails/exceptions.yaml`.

## Target Repository Quick Reference (`./__TARGET_REPO__/`)

- **Default branch:** `main`
- **Build / Typecheck:** `(fill in, e.g. pnpm typecheck)`
- **Unit tests:** `(fill in, e.g. pnpm test)`
- **Lint / Format:** `(fill in, e.g. pnpm lint)`
- **High-risk paths (require explicit human review):** `(fill in, e.g. src/auth/, prisma/migrations/, src/billing/)`
