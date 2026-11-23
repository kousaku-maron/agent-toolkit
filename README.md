# pstack-out-of-tree

> **English (`README.md`)** | [日本語 (`README.ja.md`)](./README.ja.md)

Out-of-tree wrapper and overlay framework for running [michael-denyer/pstack-claude](https://github.com/michael-denyer/pstack-claude) against team-managed repositories with **zero team-repo pollution**.

Instead of forking `pstack` (550+ files), this repository stays tiny and layers cleanly on top of `pstack-claude` using per-wrapper **Project Playbooks** (`<wrapped_target_repo>/.agents/playbooks/`) and a private **Wrapper Repository (`<wrapped_target_repo>`)** around each product repo. Non-wrapper repositories stay untouched (`session hook: off` globally, `session hook: on` inside each wrapper).

---

## Architecture (3 Layers)

| Layer | Repository / Location | Purpose |
| :--- | :--- | :--- |
| **1. Engine** | [`michael-denyer/pstack-claude`](https://github.com/michael-denyer/pstack-claude) (installed as a Claude Code plugin) | `poteto-mode`, 22 playbooks, 24 principles, `deslop`, `thermos`, `watch-pr`, `SessionStart` routing hook |
| **2. Overlay & Framework** | **`pstack-out-of-tree`** (this repo) | Cross-repo playbook extensions (`playbooks/`), default model sheet (`config/`), wrapper scaffolding (`wrapper-template/`), and generic out-of-tree gates (`scripts/`) |
| **3. Product Wrapper** | `<wrapped_target_repo>/` (one private repo per product) | Repo-specific `AGENTS.md` (+ 2-line `CLAUDE.md` bridge), `.claude/skills/verify/`, 4-scope `./guardrails/` rules & exceptions, `./worktrees/`, and gitignored `./<repo>/` |

---

## Quick Start

### 1. Install `pstack-claude` in Claude Code

```text
/plugin marketplace add michael-denyer/pstack-claude
/plugin install pstack@pstack-claude
```

### 2. Install this overlay (MacBook or Windows WSL2)

```bash
./scripts/install.sh
```

This creates:
- `~/.config/pstack-out-of-tree` → symlink to this checkout
- `~/.claude/pstack-models.md` (created from `config/pstack-models.md` if absent, with `session hook: off` so non-wrapper repos remain plain Claude Code unless you invoke `/pstack:poteto-mode`)
- Runs `pstack-claude`'s `check-playbooks.mjs` when the plugin is installed to verify every playbook anchor matches upstream.

### 3. Wrap a team repository

```bash
./scripts/init-wrapper.sh ~/Workspace/wrap-my-app my-app --clone git@github.com:<org>/my-app.git
cd ~/Workspace/wrap-my-app
claude
```

Each wrapper gets its own `.claude/pstack-models.md` (`session hook: on`) and `.agents/playbooks/wrapper-*.md` symlinks (gitignored), so `pstack` + `pstack-out-of-tree` auto-activate **only** inside wrapper repos. When cloning an existing wrapper repo on another machine (e.g. Windows WSL2), re-link its playbooks once:

```bash
~/.config/pstack-out-of-tree/scripts/install.sh --wrapper .
```

Always launch Claude Code from `<wrapped_target_repo>/` (never from inside `./<repo>/` or `./worktrees/<task>`).

---

## Upgrading `pstack-claude`

```bash
claude plugin update pstack@pstack-claude
./scripts/install.sh --check-only
```

If an upstream playbook wording changes, `check-playbooks.mjs` fails loudly with the exact unanchored line so you can update the matching `playbooks/wrapper-*.md` file without guessing.

See [`CUSTOMIZATION_POLICY.md`](./CUSTOMIZATION_POLICY.md) for the governing constraints (A–D) and parallel worktree rules.
