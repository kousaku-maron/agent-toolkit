---
name: create-verification-skill
description: "Generate an out-of-tree verification skill under `$BOT_HOME/profiles/<repo>/verify/` that drives your app the way a user does without polluting the team repo — any language, framework, or platform. Use for /create-verification-skill, \"make a control skill for this repo\", or when a project has no scripted way to prove UI/CLI/service behavior."
disable-model-invocation: true
---

# Create a verification skill

Every serious project needs a scripted way to drive the real app and prove behavior: launch it, exercise a feature the way a user would, and capture evidence. This skill generates that as an **out-of-tree** skill at `$BOT_HOME/profiles/<repo>/verify/` (never inside the team repository). You write the generator's output for the next agent, not for a human: it will be read cold, mid-task, by an agent that has never seen the app.

`<repo>` defaults to the repository directory name (or the slug configured in `$BOT_HOME/profiles/<repo>/profile.yaml`). Keep the team repo's `git status` completely clean throughout.

## 1. Interview the repo, not the user

Answer these from the codebase and only ask the user what you cannot observe:

- **Surface:** what does a user actually touch? A web UI, a CLI/TUI, a desktop app, an API, a mobile app, a library? A repo can have several; pick the primary one and note the rest.
- **Run:** how does the app start locally? Prefer the repo's own documented dev command (package scripts, Makefile, README quickstart). Note ports, env vars, seed data, auth.
- **Drive:** how can an agent interact with it programmatically? Existing harnesses first — Playwright/Cypress specs, expect scripts, PTY helpers, curl-able endpoints, a debug port. In **T3 Code**, prefer native `preview_*` tools (`preview_status`, `preview_open`, `preview_snapshot`, `preview_act`, `preview_recording_start`/`stop`) for web UI verification and `device_*` + `agent-device` CLI for iOS Simulator / Android Emulator verification, falling back to generic browser/CDP, tmux/PTY, or plain HTTP when running outside T3 Code.
- **Observe:** what evidence can be captured? Screenshots (`preview_snapshot(save=true)` / `device_screenshot`), recordings (`preview_recording_stop`), terminal transcripts, response bodies, logs, exit codes, DB state.
- **Isolate:** can two instances run side by side across parallel worktrees or containers (dynamic ports, isolated data dirs, isolated browser profiles/DB schemas)? Define an Isolation Wrapper contract (e.g., `VERIFY_PORT`, `VERIFY_DATA_DIR`, `VERIFY_WORKTREE`) so parallel verifier runs never collide (parallel subagents in T3 Code using `preview_open` must pass `reuseExistingTab: false` and track their own `tabId`). If the app truly cannot isolate, state that explicitly: refusing to double-drive a shared instance beats corrupting a session.

If the checkout doesn't build or start as-is, fix that first (or report it precisely) before generating; a skill written against a broken base teaches wrong steps. When an irrelevant missing asset blocks startup (a static dir the API never serves, a sample config), the generated skill may create it in a temporary directory outside git tracking (or clean it up and verify `git status` is spotless).

## 2. Generate the skill

Write `$BOT_HOME/profiles/<repo>/verify/SKILL.md` with YAML frontmatter (`name: verify-<repo>` and a `description` that names the app, the surface, and when to reach for it) and these sections, each grounded in what the interview actually found (no placeholders left):

- **Launch & Isolation:** the exact command that starts the app for verification from a given worktree path, how dynamic ports / data dirs / DB instances are allocated per run (`Isolation Wrapper`), and how to tell it's ready (a log line, a prompt). Launch must reach a usable state from an empty data dir, including any migrations and seed data. Ready means usable, not just that a process answers. A database health check can pass while its init scripts are still running. Include teardown. For a short-lived CLI or TUI there is no server to keep alive: launch means build the binary (or install deps) once, then start each drive in its own isolated PTY or tmux session.
- **Doctor:** one read-only check that answers "is this instance worth driving?" — process up, right version/build, port owned by us, auth valid. An agent runs this first whenever anything looks off.
- **Drive:** the harness recipe with real selectors/commands from this repo, not examples. Prefer stable handles (ARIA labels, data attributes, prompt strings, route paths) over coordinates and tab order.
- **Evidence:** what to capture for a proof and where it goes — always under `$BOT_HOME/artifacts/<task-id>/evidence/` (never inside the team repo). State the proof standards: exercise the real user path, not internal setters or test-only endpoints; capture the action and the resulting state, not just the final screen; verify side effects (files written, rows inserted, messages sent) alongside what's visible; mocks only where a production boundary already isolates the external system. When the safe path is a dry-run or test mode, verify what it actually skips by observing (files, network, git refs) rather than trusting its name: some dry-runs still touch the network or open a browser.
- **Cleanup:** how to tear down instances the run created. Never kill by process name; kill what you started (by recorded PID / container ID), close any preview tabs opened for verification (`t3_preview_close`), and close any device opened solely for the run (`device_close`). Cleanup removes instances and scratch state, verifies the team repo has zero untracked/modified verification artifacts, and never deletes `$BOT_HOME/artifacts/<task-id>/evidence/`.
- **Helpers:** any helper script lives under `$BOT_HOME/profiles/<repo>/verify/scripts/`, is executable, and its invocation is shown in the skill body. A helper the reader has to reverse-engineer is not a helper.

## 3. Seed the feature map

Create `$BOT_HOME/profiles/<repo>/verify/features/README.md` plus one file per user-facing feature you can identify (aim for the top 3-5 to start, from routes, commands, menus, or docs). Follow the shape in [`references/feature-map-example/`](references/feature-map-example/), with a README index and one file per feature. Each file answers, from the user's point of view: what the feature is, how to reach it, how to drive it with the harness, and what observable end state proves it works. The four H2s are `Sub-features`, `How to get to it (user POV)`, `Driving it with <harness>`, and `Gotchas`. If the seed data lacks a precondition that a journey needs, the journey reports a failure and the reason goes in that feature's `Gotchas`. Never weaken the journey to make it pass. The map is the maintained out-of-tree verification source; a proof that drives one convenient entry point is incomplete when the map lists others.

## 4. Prove the generated skill before handing it over

Run its own instructions end to end once: launch, doctor, drive ONE mapped feature (one is enough; the map exists so later runs can cover the rest), capture evidence under `$BOT_HOME/artifacts/`, clean up. After cleanup, confirm (a) the evidence still exists at the named location — a cleanup that eats the proof fails this step — and (b) the team repo's `git status` is completely clean. Fix what fails, and run the generated cleanup after every failed iteration too, so broken attempts don't strand processes and ports. A generated skill that was never executed is a draft, not a deliverable. If you proved it in a stand-in for the real target (a container in place of a fresh VM, a local stack in place of a remote one), list every setup step the stand-in did that the target will not. Those steps stay unverified until a run on the real target covers them.

Commit the generated files inside `$BOT_HOME` (never inside the team repository).

## 5. Offer the maintenance loop

Point the user at `/maintain-verification-skill` for keeping `$BOT_HOME/profiles/<repo>/verify/` honest as the app changes. Suggest a cadence only if they ask.
