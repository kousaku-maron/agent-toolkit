### Autopilot-stack

**You own the verdicts, never the PRs. One owner carries each PR to verified green, independent verifiers prove the code across Layer 1 + Layer 2 + live behavior, and every PR stops at verified for the operator to review and merge (no unattended auto-merge).**

A verdict covers one patch and green CI covers one head. Step 4 runs a full verification pass once at the code-ready head, and again only for a major change. The patch-id rule in `playbooks/shipping.md` can carry a lane's result across a clean restack, and every new head needs its own green CI.

1. **The operator's gates come first.** Scope execution to the approved queue; a request to state the plan is not a go. Pause for human approval whenever a task touches high-risk paths in `$BOT_HOME/profiles/<repo>/profile.yaml` (auth, billing, DB migrations, public API breaks) or needs a guardrail exception.
2. **Spawn one owner per PR in an isolated worktree (`delegate_task` with `isolation: "worktree"`).** Standardize on `gh`. Each owner builds, opens its PR per `playbooks/opening-a-pr.md`, proves the change on the real artifact, and babysits to green per `playbooks/babysit.md` (rebasing onto its base with `--force-with-lease` when needed).
   - Code is ready for independent verification only after Layer 1 (team checks), Layer 2 (`$BOT_HOME/tools/guardrail-runner` across all 4 scopes + `$BOT_HOME/tools/cleanliness-gate.sh`), and `/no-comments` pass.
   - Push early and log decisions to `$BOT_HOME/artifacts/<task-id>/decision-log.tsv` per **show-me-your-work** (never commit TSV logs to the team repo).
3. **Run independent PRs in parallel off trunk; stack only when a PR builds on another PR.** Base a stacked PR on its parent PR's branch per `playbooks/opening-a-pr.md`. When the lower PR moves to a new head, restack PRs above it; a PR whose `git patch-id` is unchanged keeps its verdict while awaiting fresh CI.
4. **Independently verify once at the code-ready head.** Fan out fresh verifiers (never the author) to:
   - Re-run Layer 1 team checks, `$BOT_HOME/tools/cleanliness-gate.sh`, and `$BOT_HOME/tools/guardrail-runner` (Scopes 1–4), capturing the unchanged impact-candidate file list.
   - Run `/blast-radius` and `/interrogate` with both the diff and the unchanged impact-candidate list so omissions in untouched files are proven or ruled out.
   - Drive the real app via `$BOT_HOME/profiles/<repo>/verify/SKILL.md` and save proof artifacts under `$BOT_HOME/artifacts/<task-id>/evidence/`.
   Block a PR only for a concrete, reproducible failure at the head (a failing check, guardrail violation, verified omission, or wrong shipped doc).
5. **Stop at verified (never merge).** Once each PR is verified and green at its current head, hand the PRs to the operator with their verdicts and proof pointers. After handoff, nobody pushes without the operator's go. Every scheduled audit prompt names this file so each tick enforces the no-merge rule.
6. **Run the root audit layer.** Anything that loosens a gate needs a verifier's proof and explicit human approval. For long unattended runs, use T3 Code `schedule_task` to probe owners by actual side effects (commits, artifacts, trail rows), cancel/replace stuck delegates, and report changes via **ketchup**.
7. **Stand down at once on the operator's stop.** Cancel active delegates, pause audit schedules, and leave clean checkpoints under `$BOT_HOME/artifacts/<task-id>/checkpoints/`.

**Reply:** list each PR with its URL, head SHA, Layer 1 + Layer 2 + live verdict, open approval gates, parked follow-ups, and trail path.
