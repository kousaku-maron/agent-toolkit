---
name: transcript-healthcheck
description: >-
  Use when auditing Orca bot transcripts for user friction, proposing new
  skills, bots, or automations from repeated corrections, or running the standing
  transcript-healthcheck routine.
---

# Transcript healthcheck

Scan Orca bot transcripts in the authorized scope for user friction in a time window. Propose new skills, bots, or routines only when evidence supports them. Do not create anything until the user picks a proposal.

## When to run

- the standing `transcript-healthcheck` routine fires
- the user asks for a fleet checkup, friction audit, or "what should we automate"
- first run after this skill is imported (offer cadence then)

## Window and corpus

Default window is the last 24 hours. If a routine or the user names another cadence, use that window instead.

Corpus is on this computer:

- the selected bots' chat inventory (`orca bot chats`) and authorized transcripts or exports
- skip worker-only transcripts
- order candidates by real modification time, never by UUID name
- map each bot ID to its name with `orca bot list`

State the window and bot count back before mining.

## How to mine (recall-shaped)

Fan out parallel subagents. Each gets a slice of agent transcript paths. The main thread keeps only their findings.

Each subagent returns one block per bot that had user traffic in the window:

- bot name and id
- user goals in the window (short)
- friction signals with short quotes or paraphrases (cite approx turn or timestamp if present)
- repeated corrections or re-asks
- misunderstandings (bot did X, user wanted Y)
- candidate gaps: skill / bot / routine, one line each, or `none`

Friction to look for:

- frustration, sarcasm, "stop", "wrong", "i said", "undo", "not what i meant"
- same instruction restated
- user doing work the bot should own
- bot asking preference questions an experiment could settle
- quiet failure (user abandons a thread)

Skip bots with no user messages in the window. Null is a finding.

## Report

Lead with a capsule (at most 5 bullets). Then a short list of proposals, each tagged `skill` | `bot` | `routine`, with the evidence line that earned it. Then "no change" bots in one line if useful.

Stay quiet when the routine fires and there is nothing to propose. Do not send "(no change.)".

Offer to implement only after the user picks. Do not offer to create bots, write skills, or create routines from this report alone.

## First-run cadence

On first import, ask once what cadence they want (default weekday morning). Create or update the standing routine named `transcript-healthcheck` to match. Do not ask again every run.
