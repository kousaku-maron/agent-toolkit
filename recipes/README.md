# Recipes

> **English (`README.md`)** | [日本語 (`README.ja.md`)](./README.ja.md)

A recipe is an optional guardrail for a convention that only some teams have, such as opening pull requests as drafts or writing them in Japanese. It is not part of the common wrapper rules, so `install.sh` never installs, syncs or checks it.

To use one, copy its files into a wrapper as its README says, then commit them there. From then on the copy belongs to that wrapper: change it freely, and pull later fixes from here by hand.

| Recipe | What it enforces | Harness |
|--------|------------------|---------|
| [`draft-pr/`](./draft-pr/) | Pull requests open as drafts | Claude Code, Codex, Antigravity (PreToolUse hook) |
| [`ja-pr/`](./ja-pr/) | Pull request titles, descriptions and comments are in Japanese | Claude Code, Codex, Antigravity (PreToolUse hook), plus a project playbook |
| [`team-proposals/`](./team-proposals/) | A change that adds or edits a guardrail adds a line to `guardrails/team-proposals.md`: a proposal for the team, or a personal line | Any (Scope 2 check for the guardrail runner) |
