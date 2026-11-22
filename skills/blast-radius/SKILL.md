---
name: blast-radius
description: "Find what a change could break somewhere else before it ships, beyond the diff, and prove the one fact it's safe because of by running real code instead of writing it up. Supports both interactive use and automated invocation from the independent verifier pipeline with machine-extracted impact candidates. Use for 'blast radius of X', 'what could this break', or reviewing a diff."
---

# Blast radius

Find what a change breaks somewhere else, before it ships. Use for "blast radius of X", "what could this break", reviewing a diff you don't trust yet, or as a standard gate inside the independent verifier pipeline (`playbooks/autopilot-stack.md`).

Companion to `how` and `why`. `how` tells you what the code does. `why` tells you why it's shaped that way. Blast radius tells you what it breaks somewhere else — including **omissions in unchanged files** that should have changed alongside the diff.

Listing the callers is not the job. The agent can grep those in a second. The job is the breakage grep won't show you.

## Don't trust your own writeup

A blast-radius writeup that sounds right is worthless. It reads as convincing whether or not it's true. So don't hand back the writeup. Find the one or two facts the whole thing depends on and prove them by running code.

### How sure are you

For each fact the change's safety depends on, get it as far down this list as is cheap, and say where it stopped.

1. You said so. Worthless on its own.
2. You pointed at the line. A real `file:line`, or the library's own source.
3. You showed the bad case can't happen. You walked the failure step by step and it doesn't reach.
4. You ran it. A script or test that calls the real code and fails loud if you're wrong.
5. You reproduced it in the running app.

Step 4 is usually one small script that imports the same library the app ships and calls the exact function you're worried about. Keep throwaway verification scripts in `$BOT_HOME/artifacts/<task-id>/` or a temp dir, never committed to the team repo.

## Inputs from `guardrail-runner` (Automated Verifier Mode)

When invoked from `playbooks/autopilot-stack.md` or the independent verifier pipeline, consume the structured output produced by `$BOT_HOME/tools/guardrail-runner`:

- **Changed files & diff** against the PR base branch
- **Unchanged impact-candidate files** (Scope 3: dependency/reference graph callers and related domain modules that were *not* modified in the diff)
- **Co-change / invariant context** (Scope 2 & Scope 4 rules from `$BOT_HOME/profiles/<repo>/guardrails/`)

Treat every unchanged impact-candidate file as a potential **omission site**: check whether the contract, enum/union handling, auth policy, schema, or downstream consumer in those unchanged files silently drifted or broke.

## Steps

1. Read the change. The diff, the symbols it adds, changes, and deletes, and what it now does differently, including the part the diff doesn't spell out. Pull the PR and its commits.
2. Audit unchanged impact candidates first. Walk the dependency-graph impact list supplied by `guardrail-runner` (or extract callers/dependents yourself when run standalone) to check for missed counterparts, unupdated switch/map handlers, stale schemas, or broken contracts in untouched files.
3. Find the one fact it's safe because of. Most changes that look risky are safe because of a single fact, like "this call only drops already-dead cache entries and does nothing else". Find that fact. If it holds, most risky cases are cleared at once. Spend your time here, not on a long list of maybes.
4. Look where grep stops. Read the source of the library you call, and check its pinned version and any local patch. Work out when things run: microtasks, unmount and teardown, Solid versus React. Follow what a symbol search misses: the JSON an API returns, a DB column, a wire format, another language reading the same bytes, a feature flag, code three hops downstream.
5. Be honest about each risk. Give it a real chance of happening and a real cost if it does. Keep the risks you confirmed. List the ones you checked and cleared separately. Cite a real `file:line`, a search that finds nothing is still an answer, and never make up a caller or an API.
6. Prove the one fact. Write a script or test that runs the real code, run it, and paste what happened.
7. For a big or wide change, run it as an `arena`. Ask more than one model the same question and merge the answers. Different models catch different real bugs.

## What to hand back

- **What it does.** What changed, including the part that isn't obvious.
- **Unchanged impact & omission check.** Summary of unchanged impact-candidate files inspected and any missed counterpart updates found.
- **The one fact it's safe because of.** State it, say which step you got it to, and show the proof. If you couldn't prove it, write unproven.
- **Risks.** Each names how it breaks, the `file:line`, how likely and how bad, and how to check. Paste the proof for the ones that matter.
- **Cleared.** What you checked and why it's fine.
- **Before you merge.** The cheapest test or repro that catches the real bug, including the script you wrote (and whether this failure class should be promoted to a Scope 2/3/4 rule in `$BOT_HOME/profiles/<repo>/guardrails/`).

Write it through `unslop`, cite real code, and strip anything private before it goes anywhere public.

**Reply:** the writeup above, with the one safety fact either proven or marked unproven.
