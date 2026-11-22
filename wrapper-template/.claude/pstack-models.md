# pstack model configuration

This project's sheet. In this repository it replaces the user's pstack-models.md; ignore that sheet's lines.

Per-role model overrides for pstack skills inside this wrapper repository. Each pstack SKILL.md names its defaults in a Models section; the values here override those defaults. Delete a line to fall back to the skill default. `session hook: on` enables automatic `poteto-mode` routing inside this wrapper repository while keeping non-wrapper repositories unaffected (`session hook: off` in `~/.claude/pstack-models.md`).

feature, refactoring: opus
bug-fix: opus
perf-issue: opus
hillclimb: opus
judgment and prose: opus
strongest judgment: opus @max
arena runners: opus, sonnet, haiku
arena cross-judge pool: opus, sonnet, haiku
swarm workers: sonnet
interrogate reviewers: opus, sonnet, haiku
thermos reviewers: opus
no-comments reviewer: opus

default effort: high
session hook: on
