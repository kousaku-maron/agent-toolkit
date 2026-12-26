# dark-factory Agent Rules

This repository is `dark-factory`: a factory where AI turns the owner's tickets into pull requests, verifies them, and fixes them, and the owner decides what to merge. `orca/` holds what goes into an Orca bot: the Automations under `orca/automations/`, the Python they share and the one installer (`orca/lib/install.py`) under `orca/lib/`, and the Orca plugins under `orca/plugins/`. `plugins/` holds self-written agent skills, one Claude Code plugin per folder, listed in `.claude-plugin/marketplace.json`. `apps/` holds what is installed and used on its own: the `pstack-out-of-tree` framework itself (NOT a wrapped team repository), the VS Code extension Review Desk (commands in its `README.md`), and `bot-network`, the message relay between bots, which GitHub Actions deploys to Cloudflare when a change to it reaches `main`. `dev/` holds the development tools and the tests that span the repository, and each component keeps its own tests in `<component>/tests/test-*.sh`. When you add a part that starts to run once it reaches `main`, add its files to `HELD` in `.github/scripts/auto-merge-gate.sh`; the owner's pull requests that change only paths no pattern there matches, such as a new folder in `apps/`, merge on their own. Develop this repository directly with standard `pstack` workflows. Before you call a change done, run `./dev/run-all.sh --changed`, which runs the tests your branch needs, the same choice CI makes for a pull request. CI runs every test on `main` after each merge and once a day, and opens the issue "Tests fail on main" when one fails, so a test the choice misses fails there. For a change under `apps/vscode-extension-review-desk/`, run its npm checks too. Each failure names the rule below and the fix.

## Non-Negotiables

1. **No `apps/pstack-out-of-tree/playbooks/` links or copies in this repository's `.agents/playbooks/`.** `apps/pstack-out-of-tree/playbooks/wrapper-*.md` are templates for wrapped repositories.
2. **`AGENTS.md` is the single source of truth; `CLAUDE.md` is exactly `@AGENTS.md`.** The same holds for `apps/pstack-out-of-tree/wrapper-template/`.
3. **Leave every `pstack-models.md` to `pstack-claude`'s `/setup-pstack`.** The one sheet this repository ships is `./.claude/pstack-models.md` (`session hook: on`). Codex and Antigravity read only the global sheet, so invoke poteto-mode explicitly there.
4. **Shell scripts run on macOS Bash 3.2 and Linux/WSL2.**
5. **Playbooks anchor to pstack's bundled playbooks.** CI does not check this. After any change under `apps/pstack-out-of-tree/playbooks/`, run `./apps/pstack-out-of-tree/scripts/install.sh --check-only` (needs the pstack-claude plugin) and confirm `Every project playbook matches this pstack's playbooks.`.
6. **Tests never touch the developer's real `~/.claude/`, `~/.config/`, or `~/.agents/`.** Run them in `mktemp -d` with an isolated `HOME`, as `apps/pstack-out-of-tree/tests/test-install-wrapper.sh` does. The check only sees whether a test sets that up.
7. **Public OSS hygiene.** No company, client, or product names anywhere in this repository. Checks catch home paths, tokens, and repository URLs, not names.
8. **Write PR titles, descriptions, and comments in Japanese.** Use no `feat(scope):`-style title prefix. Keep headings such as `## Why`, and commit messages, in English.
9. **English files, Japanese only in `*.ja.md`.** Every `README.md` and `CONTRIBUTING.md` has its Japanese `.ja.md` beside it, and the reverse. Other files hold no Japanese, except tests, a `SKILL.md` frontmatter `description:` line (write it in Japanese), and the paths `dev/japanese-allowlist.txt` names with a reason.
10. **Tests live with what they test.** A test of one component, such as `apps/pstack-out-of-tree/`, `plugins/mstack/`, `apps/bot-network/`, `orca/lib/`, or one bot under `orca/automations/`, has its entry point at `<component>/tests/test-*.sh`. The root `dev/` holds only the development tools and the tests that span the repository, and no other folder is named `dev/`. `./dev/run-all.sh` finds every entry point, so a new test needs no list edit.
11. **No compatibility code for past layouts, names, or versions.** A rename, move, or format change updates every caller and doc in the same PR. Fix existing installs by hand.
12. **Every `plugins/mstack` skill runs only when a person calls it.** Its `SKILL.md` frontmatter sets `disable-model-invocation: true`. The exceptions are the skills an agent may start on its own, listed with a reason in the rule 12 allowlist in `dev/check-repo.sh` (today only `x-read`); each one's `SKILL.md` says when to use it and when not to. Skills under `orca/automations/`, `.agents/skills/`, and `.claude/skills/` are exempt, because agents load them on their own.
13. **Repo-local skills live in `.agents/skills/<name>/`; `.claude/skills/<name>` is a relative symlink to `../../.agents/skills/<name>`.** Do not put real directories, regular files, absolute symlinks, or broken symlinks under `.claude/skills/`. Every `.agents/skills/<name>/` directory with a `SKILL.md` has its matching relative symlink at `.claude/skills/<name>`.
14. **Every part has one top-level folder to live in.** `orca/` holds what goes into an Orca bot, `plugins/` the agent skills, `apps/` what is installed and used on its own, and `dev/` the tests and tools of this repository. Create no other top-level folder. Dot folders, such as `.github/`, are named by the tools that read them.
15. **`orca/lib/` never reads an Automation, and no Automation reads the code of another.** Move code that two of them need into `orca/lib/`. Tests are exempt, and so is the `settings.py` of rule 16.
16. **An Automation's settings are defined in its own folder, in `orca/automations/<name>/settings.py`.** `orca/lib/` finds that file by listing the folders; `orca/lib/` and `orca/plugins/` name no Automation.
17. **Create a new Automation with `./dev/new-automation.sh <name>`.** It copies `dev/automation-template/`, and every Automation keeps the files of that template.

## Rule Enforcement

| Rule | Enforced by |
|------|-------------|
| 1. No `apps/pstack-out-of-tree/playbooks/` links | `dev/check-repo.sh` |
| 2. `CLAUDE.md` is `@AGENTS.md` | `dev/check-repo.sh` |
| 3. No `pstack-models.md` but the root sheet | `dev/check-repo.sh` |
| 4. Bash 3.2 portability | `dev/check-repo.sh` (`bash -n`, `shellcheck`, GNU-only flags, `dev/lib/system-bash.sh` in every test entry point); in a pull request, the tests under Bash 3.2 in a `bash:3.2` container (`.github/scripts/run-bash32.sh`); on `main`, the tests on macOS |
| 5. Playbook anchors | `./apps/pstack-out-of-tree/scripts/install.sh --check-only`, local only |
| 6. Sandbox all tests | `dev/check-repo.sh` (a test entry point that runs `scripts/` sets up `mktemp -d` and `export HOME=`) |
| 7. Public OSS hygiene | `dev/check-repo.sh` (home paths, tokens, GitHub repositories outside the lists in the script); names: Text only |
| 8. Japanese PRs | `apps/pstack-out-of-tree/recipes/ja-pr/ja-pr-gate.sh` (PreToolUse hook in `.claude/settings.json`), Claude Code only; Codex, Antigravity, heading language, and commit messages: Text only |
| 9. English files, README and CONTRIBUTING pairs | `dev/check-repo.sh` (`dev/lib/check-language.pl`, allowlist in `dev/japanese-allowlist.txt`) |
| 10. Tests live with what they test | `dev/check-repo.sh` (a `dev/` folder outside the root; a root `dev/` test whose every `$ROOT` or `$REPO_ROOT` path opens one top-level folder) |
| 11. No compatibility code | Text only |
| 12. mstack skills run only when called | `dev/check-repo.sh` (allowlist of the skills an agent may start in the script) |
| 13. Repo-local skills in `.agents/skills/` with `.claude/skills/` symlinks | `dev/check-repo.sh` |
| 14. Four top-level folders | `dev/check-repo.sh` (any other folder that is not a dot folder); which of the four a part belongs in: Text only |
| 15. No reads from `orca/lib/` into an Automation, or between Automations | `dev/check-repo.sh` (`dev/lib/check-automation-deps.pl`) |
| 16. An Automation's settings in its own folder | `dev/check-repo.sh` (`dev/lib/check-automation-deps.pl` finds an Automation's name in `orca/lib/` or `orca/plugins/`) |
| 17. A new Automation from the template | `dev/check-repo.sh` (a file of the template that an Automation lacks; in CI, text marked `TODO(template)`); `orca/automations/tests/test-new-automation.sh` creates one and runs its tests |

`dev/test-check-repo.sh` proves each `dev/check-repo.sh` row fails on a real violation. When a correction repeats a Text only rule, add a check in the same change and update its row.
