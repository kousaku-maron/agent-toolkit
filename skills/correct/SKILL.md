---
name: correct
description: "Find the mistakes agents keep repeating in a repo and make each one impossible — landing immediate deterministic checks out-of-tree under `$BOT_HOME/profiles/<repo>/guardrails/` (never polluting the team repo) and optionally queueing broadly useful architectural/type fixes as standalone team PR proposals. Use for /correct."
disable-model-invocation: true
---

# Correct

The operator keeps correcting agents in this repo for the same mistakes. Make future runs unable to repeat them **without polluting the shared team repository with bot-only configuration**.

Assume every contributor is an agent that sees only the files it opened, copies the nearest example, and takes the shortest path that compiles. Design your guardrails so a change that looks right from one file is also checked against the whole repo's contracts and invariants.

## Find the mistake classes

First, read recent commits, reverts, PR review comments, `$BOT_HOME/artifacts/` decision logs, `$BOT_HOME/profiles/<repo>/context/`, and comments that explain workarounds. Group the mistakes into classes. A class counts once it has happened twice.

## Two-tier landing strategy (Zero Team-Repo Pollution)

Because the target repository is team-managed, split fixes into two tiers:

### Tier 1 — Immediate default: Out-of-tree deterministic guardrails (`$BOT_HOME/profiles/<repo>/guardrails/`)

Encode every mistake class here first using the strongest of the **4 guardrail scopes** that catches it cleanly:

1. **Scope 1 (Diff-only)**: banned patterns on added/changed lines (`ast-grep`, external linter `--config`, secret checks, diff-size/path policies).
2. **Scope 2 (Co-change / completeness)**: when a change touches surface X (API route, schema, enum/union, migration), enforce corresponding updates in counterpart Y (tests, validators, auth definitions, mappers).
3. **Scope 3 (Impact Scope)**: dependency/reference graph extraction so unchanged callers and related modules are checked and injected into `/blast-radius` and `/interrogate`.
4. **Scope 4 (Domain / Repo-wide Invariants)**: layer import boundaries, cycle bans, auth coverage across all endpoints, schema/contract alignment — enforced as **Strict (0 violations)** on critical domains or **Baseline / Ratchet** against the base branch where legacy debt exists.

Write context prose in `$BOT_HOME/profiles/<repo>/context/` **last**, only for judgment calls that cannot be checked deterministically.

### Tier 2 — Optional team promotion (standalone proposal queue)

If a mistake class is best eliminated at the root in product code (e.g., architecture ownership, stricter domain types, removing dead legacy APIs, or fixing a brittle team test) and clearly benefits human teammates too:

- Do **not** mix it silently into bot config or unrelated PRs.
- Record it in `$BOT_HOME/profiles/<repo>/context/team-proposals.md` with the exact evidence and minimal diff plan so the operator can approve opening a clean, idiomatic team PR.

## Fix and prove

Implement the Tier 1 out-of-tree guardrails in `$BOT_HOME/profiles/<repo>/guardrails/`, one focused commit per mistake class in `$BOT_HOME`. Prove each new check fails on a real past mistake (replayed against the offending historical commit or a scratch worktree that is discarded afterward) and passes on the current clean base. Confirm `$BOT_HOME/tools/cleanliness-gate.sh` passes on the team repo. Exceptions require an explicit entry in `$BOT_HOME/profiles/<repo>/guardrails/exceptions.yaml` with reason, expiry date, and human approval.

## Keep the rule table

Maintain `$BOT_HOME/profiles/<repo>/guardrails/RULES.md` pairing each rule with its scope (1–4) and the exact check that enforces it. When the operator corrects an agent, fix the mistake and add the rule. If the rule was already listed with prose-only enforcement, that is a repeat — upgrade it to a deterministic Scope 1–4 check in the same wave. Drop a rule once its mistake can no longer happen.

**Reply:** each mistake class with its evidence, the tier and guardrail scope (1–4) you picked, proof that the new check caught a real past mistake, and any Tier 2 team-PR proposals queued.
