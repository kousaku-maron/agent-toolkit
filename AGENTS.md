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
| 1. No `playbooks/` links in this repo | `dev/check-repo.sh`: fails when `./.agents/playbooks/` is a symlink, or holds a link into `playbooks/` or a copy of a `playbooks/` file |
| 2. `CLAUDE.md` is exactly `@AGENTS.md` | `dev/check-repo.sh` |
| 3. No script touches `pstack-models.md` | `dev/check-repo.sh`: fails on any `pstack-models.md` other than the root `./.claude/pstack-models.md` and on any reference in `scripts/` or `wrapper-template/`. A line that only blocks or reads a sheet ends with an `allow-sheet-ref` exception |
| 4. Bash 3.2 portability | `dev/check-repo.sh`: runs `/bin/bash -n` on every shell script a commit carries (a `.sh` name or a `bash`/`sh` shebang, `dev/` included), fails on GNU-only flags and Bash 4+ syntax (`sed -i`, `declare -A`, `mapfile`, `${x,,}`, `grep -P`, `readlink -f`, `date -d`, `[[ -v`, `stat -c`) with the portable replacement in the message, and fails on a `dev/test-*.sh` that does not source `dev/lib/system-bash.sh`, which reruns the test and every `#!/usr/bin/env bash` script it starts under `/bin/bash`. A line that must keep a flagged construct ends with an `allow-nonportable` exception |
| 5. Playbook anchors | `./scripts/install.sh --check-only` (local only; needs the pstack-claude plugin) |
| 6. Sandbox all tests | `dev/check-repo.sh`: fails on a `dev/test-*.sh` that mentions `scripts/` without `mktemp -d` and `export HOME=`, unless one of its lines carries an `allow-unsandboxed-test` exception. Copy the setup at the top of `dev/test-install-wrapper.sh` for a new script test |
| 7. Public OSS hygiene | `dev/check-repo.sh`: fails on personal home paths (`/Users/<name>`, `/home/<name>`) and token shapes (GitHub, `sk-`, Slack, AWS, private keys) in every file a commit carries, printing only the location. A line that must keep one ends with an `allow-private-ref` exception. Company, client and product names and private URLs are text only |

Every exception follows pstack's `/correct`: it ends the line with `# check-repo: allow-<kind> (reason: <why>; approved: PR #<n>; expires: YYYY-MM-DD)` (wrapped in `<!-- -->` in Markdown), and a missing field or past expiry fails. `dev/test-check-repo.sh` breaks each rule above the way a past change did and proves `dev/check-repo.sh` fails on it. `dev/run-all.sh` runs `dev/check-repo.sh` and every `dev/test-*.sh`, locally and in CI.

When a correction repeats a text-only rule, add a check here in the same change.

## Quick Verification Commands

```bash
# 1. dev/check-repo.sh and every dev/test-*.sh (the command CI runs)
./dev/run-all.sh

# 2. Upstream playbook anchor check (requires michael-denyer/pstack-claude plugin installed)
./scripts/install.sh --check-only
```
