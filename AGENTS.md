# pstack-out-of-tree Agent Rules

This repository is the `pstack-out-of-tree` framework itself (NOT a wrapped team repository). Develop it directly with standard `pstack` workflows.

## Non-Negotiables

1. **Do NOT link `playbooks/` into `./.agents/playbooks/` inside this repository:** `playbooks/wrapper-*.md` are templates distributed to wrapped repositories. Linking them into this repo's own `.agents/playbooks/` would falsely require `./.pstack-wrapper` during framework development.
2. **Keep `AGENTS.md` as the single source of truth:** Put shared agent instructions in `AGENTS.md` (and `wrapper-template/AGENTS.md`). Keep `CLAUDE.md` (and `wrapper-template/CLAUDE.md`) as a minimal `@AGENTS.md` bridge so Claude Code, Codex, Antigravity, and other harnesses never drift — and so `/pstack:setup-pstack` appending `@.claude/pstack-models.md` never shadows `AGENTS.md`.
3. **Never touch `pstack-claude`'s model/hook sheets from scripts:** Leave `~/.claude/pstack-models.md`, `~/.codex/pstack-models.md`, and `~/.gemini/config/pstack-models.md` to `pstack-claude`'s own `/setup-pstack` workflow. The one sheet this repository ships is its own project sheet, `./.claude/pstack-models.md` at the repository root: the owner keeps poteto-mode always on for Claude Code sessions here (`session hook: on`) while the global sheet stays `off`. The session hook reads it directly, so `CLAUDE.md` stays exactly `@AGENTS.md` (rule 2); if `/pstack:setup-pstack` appends an `@.claude/pstack-models.md` line there, drop it. Codex and Antigravity read only the global sheet, so invoke poteto-mode explicitly there.
4. **macOS Bash 3.2 & Linux/WSL2 portability:** Every script under `scripts/`, `wrapper-template/scripts/` and `recipes/` must pass `/bin/bash -n` on macOS (GNU Bash 3.2) and run cleanly on Linux/WSL2 without GNU-only flags (`sed -i`, associative arrays, etc.).
5. **Verify playbook anchors on every edit:** Whenever any file under `playbooks/` changes, run `./scripts/install.sh --check-only` (or run `michael-denyer/pstack-claude`'s `check-playbooks.mjs` directly) and confirm `Every project playbook matches this pstack's playbooks.`.
6. **Sandbox all tests:** Test `install.sh`, `init-wrapper.sh`, and `guardrail-runner.sh` (including its built-in cleanliness check) inside a `mktemp -d` sandbox with an isolated `HOME`. Never mutate the developer's real `~/.claude/`, `~/.config/`, or `~/.agents/` during automated tests.
7. **Public OSS hygiene:** Never commit company/client/product names, personal absolute paths (`/Users/...`), tokens, or private repository URLs anywhere in this repository.

## Rule Enforcement

| Rule | Enforced by |
|------|-------------|
| 1. No `playbooks/` links in this repo | Text only |
| 2. `CLAUDE.md` is exactly `@AGENTS.md` | `dev/check-repo.sh` (local + CI) |
| 3. No script touches `pstack-models.md` | `dev/check-repo.sh`: fails on any `pstack-models.md` other than the root `./.claude/pstack-models.md` (tested by `dev/test-check-repo.sh`) and on any reference in `scripts/` or `wrapper-template/`. A line that only blocks or reads a sheet is an exception: per pstack's `/correct`, it ends with `# check-repo: allow-sheet-ref (reason: <why>; approved: PR #<n>; expires: YYYY-MM-DD)`, and a missing field or past expiry fails (tested by `dev/test-check-repo.sh`) |
| 4. Bash 3.2 portability | `dev/check-repo.sh` runs `/bin/bash -n` (syntax only; GNU-only flags are still text only) |
| 5. Playbook anchors | `./scripts/install.sh --check-only` (local only; needs the pstack-claude plugin) |
| 6. Sandbox all tests | Text only. `dev/test-guardrail-runner.sh`, `dev/test-install-wrapper.sh`, `dev/test-install-checker.sh` and `dev/test-pre-tool-use.sh` are the sandboxed tests for `guardrail-runner.sh`, `install.sh --wrapper`, the checker `install.sh` picks and the wrapper PreToolUse gate, and `dev/test-recipes.sh` tests the recipe hooks (local + CI); copy its `mktemp -d` + isolated `HOME` setup for new script tests |
| 7. Public OSS hygiene | Text only |

When a correction repeats a text-only rule, add a check here in the same change.

## Quick Verification Commands

```bash
# 1. Repository checks and their test (same commands as CI)
./dev/check-repo.sh
./dev/test-check-repo.sh

# 2. Sandboxed script tests (same commands as CI)
./dev/test-guardrail-runner.sh
./dev/test-install-wrapper.sh
./dev/test-install-checker.sh
./dev/test-recipes.sh
./dev/test-pre-tool-use.sh

# 3. Upstream playbook anchor check (requires michael-denyer/pstack-claude plugin installed)
./scripts/install.sh --check-only
```
