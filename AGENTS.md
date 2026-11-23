# pstack-out-of-tree Agent Rules

This repository is the `pstack-out-of-tree` framework itself (NOT a wrapped team repository). Develop it directly with standard `pstack` workflows.

## Non-Negotiables

1. **Do NOT link `playbooks/` into `./.agents/playbooks/` inside this repository:** `playbooks/wrapper-*.md` are templates distributed to wrapped repositories. Linking them into this repo's own `.agents/playbooks/` would falsely require `./.pstack-wrapper` during framework development.
2. **Keep `AGENTS.md` as the single source of truth:** Put shared agent instructions in `AGENTS.md` (and `wrapper-template/AGENTS.md`). Keep `CLAUDE.md` (and `wrapper-template/CLAUDE.md`) as a 2-line Claude Code bridge (`@AGENTS.md` + `@.claude/pstack-models.md`) so Claude Code, Codex, and other harnesses never drift.
3. **macOS Bash 3.2 & Linux/WSL2 portability:** Every script under `scripts/` and `wrapper-template/scripts/` must pass `/bin/bash -n` on macOS (GNU Bash 3.2) and run cleanly on Linux/WSL2 without GNU-only flags (`sed -i`, associative arrays, etc.).
4. **Verify playbook anchors on every edit:** Whenever any file under `playbooks/` changes, run `./scripts/install.sh --check-only` (or run `michael-denyer/pstack-claude`'s `check-playbooks.mjs` directly) and confirm `Every project playbook matches this pstack's playbooks.`.
5. **Sandbox all tests:** Test `install.sh`, `init-wrapper.sh`, `cleanliness-gate.sh`, and `guardrail-runner` inside a `mktemp -d` sandbox with an isolated `HOME`. Never mutate the developer's real `~/.claude/`, `~/.config/`, or `~/.agents/` during automated tests.
6. **Public OSS hygiene:** Never commit company/client/product names, personal absolute paths (`/Users/...`), tokens, or private repository URLs anywhere in this repository.

## Quick Verification Commands

```bash
# 1. Bash 3.2 syntax check
for s in scripts/cleanliness-gate.sh scripts/guardrail-runner scripts/init-wrapper.sh scripts/install.sh wrapper-template/scripts/*; do
  /bin/bash -n "$s"
done

# 2. Upstream playbook anchor check (requires michael-denyer/pstack-claude plugin installed)
./scripts/install.sh --check-only
```
