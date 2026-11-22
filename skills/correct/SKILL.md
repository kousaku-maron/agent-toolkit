---
name: correct
description: "Find the mistakes agents keep repeating in this repo and make each one impossible. Try architecture first, then types, then a lint whose error names the fix, then a test, and write docs last. Prove each check fails on a real past mistake. Repeat this each time the operator corrects you. Use for /correct."
disable-model-invocation: true
---

# Correct

The operator keeps correcting agents in this repo for the same mistakes. Change the repo so the next agent can't make them.

Assume every contributor is an agent that sees only the files it opened, copies the nearest example, and takes the shortest path that compiles. Design the repo so a change that looks right from one file is right for the whole repo.

## Find the mistake classes

First, read recent commits, reverts, review comments, agent instruction files, and comments that explain workarounds. Group the mistakes into classes. A class counts once it has happened twice.

## Fix each class at the highest level that works (Two-tier: out-of-tree first)

Because target repositories are team-managed, land immediate deterministic checks out-of-tree under `$BOT_HOME/profiles/<repo>/guardrails/` first (zero team-repo pollution) across the 4 guardrail scopes: (1) Diff-only, (2) Co-change / completeness, (3) Impact Scope (dependency graph), and (4) Domain/Repo-wide invariants (Strict 0 or Baseline/Ratchet). Queue broadly useful architectural/type improvements for the team repo separately in `$BOT_HOME/profiles/<repo>/context/team-proposals.md`.

1. **Eliminate it with architecture** (queue as a clean standalone team PR proposal when broadly beneficial). Give each piece of state one owner and each task one supported way. Hide internals so the wrong import fails. Replace hand-synced lists with one source of truth. Delete old ways and dead code an agent would copy.
2. **Enforce it with types or out-of-tree deterministic guardrails.** Prefer types/team checks where appropriate, and land immediate bot-specific checks (lint `--config`, `ast-grep`, co-change, or invariant scripts) in `$BOT_HOME/profiles/<repo>/guardrails/`. If the pattern is already common, fail only when a change adds more (Baseline/Ratchet).
3. **Test the behavior.** Fix or delete any test that still passes when the behavior it checks breaks, or that fails when only the internals change.
4. **Write docs or agent rules last (`$BOT_HOME/profiles/<repo>/context/`), only for judgment calls.** Nothing fails when an agent skips them.

## Fix and prove

Then land the most frequent classes in `$BOT_HOME/profiles/<repo>/guardrails/`, one commit each. Prove each new check fails on a real past mistake (replayed on a scratch worktree, then discarded so the team repo stays clean). Exceptions go in `$BOT_HOME/profiles/<repo>/guardrails/exceptions.yaml` with a reason, an expiry date, and a human's approval.

## Keep the rule table

Last, keep a table in `$BOT_HOME/profiles/<repo>/guardrails/RULES.md` that pairs each rule with its scope (1–4) and what enforces it. When the operator corrects you, fix the mistake and add the rule. If the rule was already there and nothing enforces it, that's a repeat, so fix it at the highest level in the same change. Drop a rule once its mistake can't happen.

**Reply:** each class with its evidence, the level you picked, and why a higher level didn't work.
