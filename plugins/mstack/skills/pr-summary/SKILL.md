---
name: pr-summary
description: 自分の open PR を全部、積み順や CI・レビューの状況つきの決まった形の一覧で出す。
argument-hint: "[--repo OWNER/NAME]... [--author LOGIN] [--trunk BRANCH]..."
disable-model-invocation: true
---

# Status of all PRs

User request: $ARGUMENTS

`<skill>` is the absolute path of the folder that holds this SKILL.md.

The script prints the list in Japanese. Write everything you add in Japanese too.

1. Build the list (it only reads; it writes nothing to GitHub). Do not reuse an earlier list; run it every time. Pass the arguments in the request through as they are.

   ```
   node <skill>/scripts/pr-summary.mjs [--repo OWNER/NAME]... [--author LOGIN] [--trunk BRANCH]...
   ```

   - `--repo`: can be given any number of times. Defaults to the current git repository.
   - `--author`: defaults to you, the user logged in to gh.
   - `--trunk`: adds a branch to treat as the bottom of a stack. Ending it with `/`, as in `release/`, covers every branch under it. main and the repository's default branch are always included.

2. If the conversation or your local notes hold context on the PRs, add what GitHub alone cannot tell.
   - Each PR's summary: who is waiting on what, checks needed before merging or shipping to production, and whether AI review comments have been handled.
   - Headings: reword them in terms the user understands (for example, "waiting on your review: the payment rework" or "drafts to leave as they are"). The script's first group, the PRs that need action, always stays first.
   - For a PR that needs action, look at the failing checks and review comments, and write who does what.
3. Start with the overall conclusion in one or two lines (the PR count, whether any CI failed or anything conflicts, and where things are stuck now), and end with one or two lines on what to do next.

## Format

- List every open PR. Do not collapse them into "N more".
- Each PR is one line that is wholly a link, with a one-line summary indented below it. Mark drafts with `[Draft]`.

  ```
  - [[Draft] PR title (#number)](URL)
    - one-line status summary
  ```

- When the summary or the surrounding text mentions another PR, write "[Draft] PR title (#number)", not just the number.
- Do not rewrite the titles, links, or stack-order text the script printed.
