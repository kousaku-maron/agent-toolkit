### Autopilot-stack

**Default autonomous playbook in `my-pstack` (T3 Code Primary Harness). You own the verdicts, never the PRs. One owner carries each PR to verified green via `delegate_task(isolation: "worktree")`, independent verifiers prove the change across all 4 guardrail scopes and live behavior, and every PR stops at verified for the operator to review and merge.**

A verdict covers one patch and green CI covers one head. Step 4 runs the full independent verification pipeline once at the code-ready head, and again only for a major change. The patch-id rule in `playbooks/shipping.md` can carry a lane's result across a clean restack, and every new head needs its own green CI. **No unattended auto-merge** (Trust Ladder initial phase).

1. **The operator's gates and risk boundaries come first.**
   - Scope execution strictly to items in the approved queue. A request to state the plan is not a go.
   - Check changed/target paths against high-risk patterns in `$BOT_HOME/profiles/<repo>/profile.yaml` (e.g., auth, billing, DB migrations, public API breaks). When a task touches a high-risk domain or requires a guardrail exception, stop and request explicit human approval (in T3 Code chat or Discord `#approvals`) before proceeding.
   - Enforce circuit breakers configured in `profile.yaml` (max retry rounds, timeout, token/cost cap, and automatic halt after 2 consecutive identical gate failures per `principle-attack-the-premise`).

2. **Spawn one owner per PR via T3 Code `delegate_task(isolation: "worktree")`, with durable state in `$BOT_HOME`.**
   - Ensure `orchestrator_capabilities` has been called once in the root thread. When offloading to the always-on home Windows PC, resolve its `environmentId` via `t3_environment_links` and pass it in `target.environmentId`.
   - Standardize forge operations on GitHub CLI (`gh`). Link every PR created or pushed with `link_pull_request`. Never require Origin CLI or Graphite (`gt`).
   - Each owner runs as an async `delegate_task(isolation: "worktree", mode: "async")` using the role target from `$BOT_HOME/profiles/_global/models.yaml`. Never create a child's worktree manually in the shell. Follow `next` (wait for wakeups; never poll `task_status`).
   - Open the PR early (Draft by default per `profile.yaml`) so team CI runs alongside the work. Code is ready for independent verification only after:
     1. **Layer 1 (Team repo CI)**: the team repo's own typecheck, lint, unit tests, and build pass.
     2. **Layer 2 (Out-of-tree guardrails & cleanliness)**: `$BOT_HOME/tools/guardrail-runner` (Scopes 1–4) and `$BOT_HOME/tools/cleanliness-gate.sh` (zero bot/stray file pollution in the team repo) pass, plus `/no-comments`.
   - Rebase onto the current base branch (trunk for independent PRs, parent PR branch for stacked PRs) and record the code-ready head before independent verification. Fix rounds stay on that base unless the base conflicts, breaks CI, or lands a known concurrent change to the same files.
   - Assume the host may restart. Push early, record the decision trail at `$BOT_HOME/artifacts/<task-id>/decision-log.tsv` per `/show-me-your-work` (never commit TSV logs into the team repo), and push each finished unit before starting the next. Force-push only your own branch with `--force-with-lease` pinned to the last SHA you pushed; on any unexpected push you did not make, stop and report.

3. **Run independent PRs in parallel off trunk; stack only when a PR truly builds on another PR.**
   - Default to parallel branches off trunk so each PR can be reviewed and merged independently.
   - When PR B builds on PR A, base PR B on PR A's branch per `playbooks/opening-a-pr.md`. When PR A moves to a new head, restack PR B onto PR A; if `git patch-id` of PR B is unchanged, PR B retains its verification verdict while awaiting fresh CI.

4. **Run the independent verification pipeline (author never self-approves).**
   - A full independent verification runs once at the code-ready head (and again only for new behavior, a redesign, or a large new diff). A rebase, merge-conflict resolution, or minor fix gets a single fresh verifier at the new head; a wording-only change gets none.
   - Fan out fresh `delegate_task(role: "review", isolation: "worktree", mode: "async")` verifiers (never the author agent) at the code-ready SHA:
     1. **Deterministic Layer 1 + Layer 2 re-check**: Re-run team repo checks, `$BOT_HOME/tools/cleanliness-gate.sh`, and `$BOT_HOME/tools/guardrail-runner` across all 4 scopes (Diff-only, Co-change/completeness, Impact Scope dependency graph, and Domain/Repo-wide invariants with Strict 0 or Baseline/Ratchet). Capture the machine-extracted **unchanged impact-candidate file list**.
     2. **Cross-provider `/blast-radius` & `/interrogate`**: Pass both the diff and the unchanged impact-candidate file list to `/blast-radius` and `/interrogate` (spawning cross-vendor panels via `delegate_task` per `models.yaml`) so omissions in untouched callers/contracts are actively probed and proven by running code.
     3. **Live runtime verification**: Drive the real app through `$BOT_HOME/profiles/<repo>/verify/SKILL.md` (using T3 Code `preview_*` / `device_*` or the repo's CLI/test harness with port/data-dir isolation) and store proof artifacts under `$BOT_HOME/artifacts/<task-id>/evidence/`.
   - The verdict is not clean without the live lane, Layer 2 guardrail pass, cleanliness pass, and audited receipts.
   - Block a PR only for a concrete, reproducible problem at the head (a failing run, a guardrail failure, a verified omission, or a wrong shipped doc). Pre-existing issues already captured in the base-branch baseline do not block unless the PR copies or newly triggers them.

5. **Stop at verified and hand off to the operator (no merge).**
   - The root thread owns any `watch_pull_request` (delegated children never watch). Once each PR has a clean independent verdict, clean Layer 1 + Layer 2 checks, and green CI at its current head, call `unwatch_pull_request` on every watched PR before handback.
   - Post the verification report, proof pointers (`$BOT_HOME/artifacts/<task-id>/`), delegate thread links verbatim, and PR URLs to the operator (and Discord `#dev-tasks` if configured). After handoff, nobody pushes or merges without the operator's explicit go. Every scheduled prompt names this playbook so every run enforces the no-merge rule.

6. **Run the root audit layer via T3 Code `schedule_task`.**
   - Anything that loosens a gate (e.g. a guardrail exception in `$BOT_HOME/profiles/<repo>/guardrails/exceptions.yaml`) requires a verifier's proof and explicit human approval. Never disable or soft-fail a check silently, and never bypass forge-enforced approvals.
   - For long unattended runs, configure a T3 Code `schedule_task` (`{ type: "interval", everyMs: 3600000 }` or `fixed_time`) to inspect running work by actual side effects (commits, artifacts, trail rows) rather than status prose. Cancel stuck delegates via `task_cancel` and replace them with fresh `delegate_task` calls. Catch the operator up via `/ketchup` only when state changed.

7. **Stand down at once on the operator's stop.** Cancel active delegates via `task_cancel` and delete or pause (`enabled: false`) audit `schedule_task` entries. Preserve checkpoints in `$BOT_HOME/artifacts/<task-id>/checkpoints/` until the operator releases the hold.

**Reply:** list each PR with its URL, head SHA, Layer 1 + Layer 2 guardrail verdict, live verification verdict, delegate thread `link`s verbatim, any open human-approval gates, parked follow-ups, and trail path in `$BOT_HOME/artifacts/`.
