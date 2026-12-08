# pstack-out-of-tree Agent Rules

This repository is the `pstack-out-of-tree` framework itself (NOT a wrapped team repository). Develop it directly with standard `pstack` workflows. Before you call a change done, run `./dev/run-all.sh` (the command CI runs). Each failure names the rule below and the fix.

## Non-Negotiables

1. **No `playbooks/` links or copies in this repository's `.agents/playbooks/`.** `playbooks/wrapper-*.md` are templates for wrapped repositories.
2. **`AGENTS.md` is the single source of truth; `CLAUDE.md` is exactly `@AGENTS.md`.** The same holds for `wrapper-template/`.
3. **Leave every `pstack-models.md` to `pstack-claude`'s `/setup-pstack`.** The one sheet this repository ships is `./.claude/pstack-models.md` (`session hook: on`). Codex and Antigravity read only the global sheet, so invoke poteto-mode explicitly there.
4. **Shell scripts run on macOS Bash 3.2 and Linux/WSL2.**
5. **Playbooks anchor to pstack's bundled playbooks.** CI does not check this. After any change under `playbooks/`, run `./scripts/install.sh --check-only` (needs the pstack-claude plugin) and confirm `Every project playbook matches this pstack's playbooks.`.
6. **Tests never touch the developer's real `~/.claude/`, `~/.config/`, or `~/.agents/`.** Run them in `mktemp -d` with an isolated `HOME`, as `dev/test-install-wrapper.sh` does. The check only sees whether a test sets that up.
7. **Public OSS hygiene.** No company, client, or product names anywhere in this repository. Checks catch home paths, tokens, and repository URLs, not names.

When a correction repeats a rule that no check enforces, add a check to `dev/check-repo.sh` or a `dev/test-*.sh` in the same change.
