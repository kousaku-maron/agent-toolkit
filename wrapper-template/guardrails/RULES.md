# Guardrails Rule Catalog

Track every out-of-tree guardrail rule enforced by `./scripts/guardrail-runner.sh`.
Update this table during dedicated `/correct` runs (never from concurrent feature worktrees).

| Rule ID | Scope (1-4) | Enforcer Script | Mistake Class / Rationale | Status |
| :--- | :---: | :--- | :--- | :--- |
| *(example)* | *1* | *`scope1-diff/no-debug-logs.sh`* | *Prevent leftover debug prints in diff* | *disabled* |

## Scopes

- **Scope 1 (`scope1-diff/`)**: Fast deterministic checks on changed files in the diff.
- **Scope 2 (`scope2-cochange/`)**: Completeness / co-change checks (e.g., schema changed -> migration/types updated).
- **Scope 3 (`scope3-impact/`)**: Emit unchanged affected paths/symbols to stdout for `./artifacts/impact-candidates.txt` (`/blast-radius`, `/interrogate`).
- **Scope 4 (`scope4-invariants/`)**: Repo/domain-wide invariants (Strict 0 or Baseline/Ratchet against `./artifacts/baselines/<merge-base-sha>.json`).
