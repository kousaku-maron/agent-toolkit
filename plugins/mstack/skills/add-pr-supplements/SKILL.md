---
name: add-pr-supplements
description: PR の会話欄に、レビュアー向けの補足コメント（変更のきっかけと、何をしたか）を話題ごとに書く。前回の補足より後の変更だけを扱い、PR にすでにある説明は繰り返さない。既定は下書きだけ出す。
argument-hint: "[PR number or URL] [--repo OWNER/NAME] [--config FILE]"
disable-model-invocation: true
---

# Add PR supplements

User request: $ARGUMENTS

`<skill>` is the absolute path of the folder that holds this SKILL.md.

A supplement is one ordinary PR conversation comment about one topic. It tells a reviewer why a change was made and what was done, so they need not work it out from the diff.

## 1. Collect

```
node <skill>/scripts/supplements.mjs collect [--pr NUMBER|URL] [--repo OWNER/NAME] [--config FILE]
```

Pass the PR and options from the request. Without `--pr`, it uses the PR of the current branch. In a pstack-out-of-tree wrapper, the root is on the wrapper's branch, so pass the PR's URL. The script only reads. It prints a summary and the folder it wrote:

- `context.json`: the PR, the gh user (`viewer`), the settings, the range (`since`), its commits, the discussion (PR body, conversation comments, reviews, review comments and replies, oldest first), the agent sessions it found, and Orca items linked to the PR.
- `range.diff`: the whole PR's diff on the first run; later, each commit in the range, with merge commits left out.
- `sessions/*.md`: user and assistant messages from Claude Code and Codex sessions where a user or assistant message names the PR URL, or that ran on its branch or name it in a checkout of its repository. Read them for why a change was made, and never quote them in a supplement. Each is an excerpt: the messages within 3 of one that names the PR, its branch, or a file changed in the range, or only the user's messages when none does. Its `kept:` line says which, and its `file:` line is the whole session; read that file around a kept message when the reason looks cut off. The turns that ran this skill are left out: from a user message to the next, every message of a turn that starts the skill, calls `supplements.mjs`, or shows its output. They are about supplements, not the change.

The range starts after the newest earlier supplement, so do not write about older commits. If the range has no commits, say so and stop.

## 2. Find the topics

List candidate topics from `range.diff`, the commits, and the sessions. From the sessions, take every problem that was found and fixed in this range, such as a bug a local review or a test run caught, even when the diff alone does not show it. Then group the changes into topics a reviewer would ask about separately. Skip changes that explain themselves, such as renames, formatting, and generated files.

For each topic, find what triggered it: a review comment, an issue, or a problem that was occurring. Take it from the discussion, the commit messages, the sessions, the Orca items, and the code comments in the diff and around the changed lines. A code comment is a source of the reason, but it does not make a supplement unnecessary (see step 3).

- Use a review comment or issue as the trigger only if it was posted before the commit that answers it. Compare its `at` with the commit's `authored` time.
- Say "before this PR" or "previously" only about what is on the base branch. Earlier commits in the same PR are not "before". On the first run, when the trigger is how an earlier commit in this PR did something, do not write "previously": write the problem that way of doing it causes.
- Check whether the triggering problem still occurs at `pr.headSha`. When it no longer does, because a later commit in this PR fixed it, write it as a condition, such as "with X, Y would happen", not as something that happens now.
- Do not write a trigger a reviewer cannot open, such as a local review, a talk with the owner, or an Orca item. Write the problem that was occurring instead. For example, when the owner asked to widen a check from `docs/` to the whole repository, do not write about the request. Write that the check covered only `docs/`, which did not match the PR body's claim that it covers the repository.
- Before you decide that no session explains a change, search each whole session, the file on its excerpt's `file:` line, for the change's path and file name. A reason can sit in a tool result, such as a file the agent read, which the excerpt leaves out. This prints every record that names the text, tool results included:

  ```
  node <skill>/scripts/supplements.mjs around <session file> <path or file name>
  ```

- When no record says why a change was made (the PR body, the discussion, the commit messages, the sessions, the Orca items, and the code comments), do not work out a reason from the code, and write no supplement for it. Add it to `unexplained.md` in the collect folder, outside `drafts/`: a permalink to the change, or its file, and what is unknown about it.

## 3. Drop what the PR already explains

Drop a topic when text a reviewer sees while reading the conversation from the top already explains why that change was made: the PR body, a conversation comment, a review, or a line comment in an open thread. Who wrote it does not matter: the author, a reviewer, an automation that answers AI reviews, or an earlier supplement. A reply that says only "fixed" does not explain why.

An explanation found only where a reviewer is likely to miss it does not count. Write the supplement even though it repeats that explanation. By default, these places are easy to miss:

- a folded `<details>` block in the PR body
- an item in `discussion` with `missable` set: a `hidden comment`, a `resolved thread`, or an `outdated thread`

`settings.rules` can change this list.

A comment in the code never counts as an explanation, even one right above the changed line. Write the supplement.

## 4. Write

Each supplement is one file in a new `drafts/` folder inside the collect folder, `01.md`, `02.md`, and so on.

- Line 1: only a permalink to the code the topic is about, pinned to `pr.headSha`: `https://github.com/<repo>/blob/<headSha>/<path>#L<start>-L<end>`. The next run finds this supplement by that line, so put nothing else on it.
- Then the trigger, with a link, or the problem when the trigger has no link, and then what was done. Keep it to a few sentences.
- Write only facts you checked in a record (the PR, the discussion, the commits, the sessions, the Orca items, the code comments) or in the code at `pr.headSha`. This holds for every fact in a draft, not only the reason. Leave out a claim about the surroundings, such as "this does not happen in CI", that neither shows.
- Follow `settings.rules`. Without them, write in the language of the PR body and comments.
- Never use review line comments, and never edit or delete existing comments.

## 5. Show or post

In both modes, show `unexplained.md` in this conversation as a list of changes whose reason was not found, after the drafts. Never post it.

- `settings.mode` is `draft`: show each draft in this conversation and stop. Write nothing to GitHub.
- `settings.mode` is `post`: post every draft in order, then list the comment URLs it prints:

  ```
  node <skill>/scripts/supplements.mjs post --pr <pr.url> [--config FILE] <folder>/drafts/01.md ...
  ```

  It refuses if the mode is not `post`, if a file is not in a `drafts/` folder, or if a file's first line is not a permalink to the current head. When the head has moved, collect again. If a post fails partway, it names the files left; post only those.
