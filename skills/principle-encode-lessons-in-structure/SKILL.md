---
name: principle-encode-lessons-in-structure
description: "Apply when you catch yourself writing the same instruction a second time, or notice a recurring correction. Encode the rule first as an out-of-tree deterministic check in `$BOT_HOME/profiles/<repo>/guardrails/` (AST rule, lint, co-change check, or invariant script) instead of more text."
disable-model-invocation: true
---

# Encode Lessons in Structure

When the same mistake happens twice, encode the rule deterministically so future agents cannot repeat it.

- **Default landing target (Zero Team-Repo Pollution):** Encode the check out-of-tree under `$BOT_HOME/profiles/<repo>/guardrails/` using the narrowest scope that catches the real failure class (Diff-only, Co-change / completeness, Impact Scope, or Domain/Repo-wide Invariant with Strict 0 or Baseline/Ratchet). Never add bot-only lint configs, scripts, or `AGENTS.md` prose to a shared team repository without explicit team buy-in.
- **Team-wide promotion (optional):** Only when a structural fix (architecture, type invariant, or behavior test) clearly benefits every human teammate as well, queue it as a clean standalone PR proposal for the team repo.
- If the lesson truly needs judgment and cannot be encoded deterministically, make the instruction more prominent in `$BOT_HOME/profiles/<repo>/context/` and add a concrete example of the failure mode.

**Corollary:** If the fix is structural, only use the structural fix. The instruction is the symptom.
