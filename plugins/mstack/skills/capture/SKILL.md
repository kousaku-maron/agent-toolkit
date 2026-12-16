---
name: capture
description: 動いているアプリの画面を、操作の動画、スクリーンショット、修正前後の比較にする。UI の変更や直した動きを見せたいとき、PR に画面の証拠を付けたいときに使う。
argument-hint: "[what to show (e.g. what happens after pressing the Save button)]"
disable-model-invocation: true
---

# capture

User request: $ARGUMENTS

If the request is empty, decide what to show from the conversation and the current change. `<skill>` is the absolute path of the folder that holds this SKILL.md. Updates move it, so create no files inside it.

When you are working on a PR, the request includes attaching what you captured and checked to the PR description. You are working on a PR when the current branch has a PR or the user names one. Do not wait for confirmation. Otherwise, or when told "don't attach", "draft only", or "local only", do not attach.

First, check that capturing works.

```bash
node <skill>/scripts/preflight.mjs
```

If it does not print `Ready:`, show the user the printed commands as they are, ask them to install, and stop. Do not install anything yourself.

## 1. Decide what to show

1. Confirm the target repository and the PR or branch. If you are outside the target and cannot settle one of these, ask the user. Once settled, capture in that repository.
2. Read the change. If it does not show on screen, say so and do not capture.
3. Look at the saved scenarios. Line 1 of each `.agents/capture/*.mjs` says what it shows. Pick the ones that fit the request. If they are enough, you are done deciding.
4. For what is missing, first decide the scenario's content in words.
   - Last caption: one sentence on what changed and how. If it does not fit in one sentence, say less. If you cannot write it after reading the change, ask the user.
   - Actions: list only what is needed to reach the last caption.
   - Starting screen: the screen right before the actions, and the made-up data shown on it.
5. Choose the form. If the user names one, use it. Write it in the scenario's `form`.

   | What shows it | Form | `form` |
   |---|---|---|
   | A still screen | One still image | `still` |
   | A still screen, before and after | Before and after stills side by side | `compare-still` |
   | Actions, order, or timing | A video of the actions | `video` |
   | Behavior you fixed | Before and after videos side by side | `compare` |

   For a new feature with nothing to compare against, do not make a before; show only the result.

## 2. Run the app

- If `.agents/capture.md` exists, follow it for startup, login, and data. If not, work these out from the README and similar files, capture, and write `.agents/capture.md` in the shape of `<skill>/app-template.md`. Whether to commit it follows "6. Hand over".
- Use made-up data. Never show production environments, real people's information, or keys.
- For a comparison, follow `.agents/capture.md` if it says how to bring up the before version. If not, check out the fork point with base (`git merge-base`) into a temporary worktree as "before". Between before and after, change only the app version and the captions you split by `side`. Use the same scenario and data.

## 3. Recapture with saved scenarios

If you picked a scenario in step 1, capture with it first. If not, go to step 4. One command produces the take, the video or still, and the check images. Do not delete earlier captures; capture into a new folder each time.

```bash
node <skill>/scripts/replay.mjs "$(mktemp -d /var/tmp/capture.XXXXXX)" --url <after URL> --before-url <before URL> .agents/capture/<name>.mjs ...
```

`--before-url` is needed only when a scenario's `form` is `compare` or `compare-still`. At the end it prints `ok` or `FAIL` for each scenario.

- If all are `ok`, go to "5. Check".
- Treat `FAIL` like a failing test. If the change was supposed to change the screen, follow `<skill>/references/scenario.md` to update that scenario's expectations and captions to the current screen, and recapture only that scenario. If it was not supposed to, something is broken. Tell the user how the app actually behaved.

Do not fake success.

## 4. Write and capture a new scenario

Read `<skill>/references/scenario.md` and write the scenario at `.agents/capture/<name>.mjs` in the target repository. Name it after the screen or feature it shows. Create the dry run folder outside the repository with `mktemp -d /var/tmp/capture.XXXXXX`.

1. Dry-run the scenario with `--dry`. It records nothing and skips the waits for viewers, so it takes seconds. It stops on most problems a real capture stops on, such as a click outside the zoom, a framed element that moves, or a missing `await`. Movement during a skipped wait shows only in the real capture. Fix the scenario as the message says and dry-run again until it prints `Dry run passed`.
2. Open and look at the first screen it saved. Fix a blank page, a loading state, a login screen, or anything you forgot to hide.
3. For the real capture, run only this scenario through `replay.mjs`.

```bash
# Dry run. For a comparison, run it once per side with --url <before URL> --side before and --url <after URL> --side after
node <skill>/scripts/shoot.mjs .agents/capture/<name>.mjs <dry run folder> --url <URL> --dry

# Real capture
node <skill>/scripts/replay.mjs "$(mktemp -d /var/tmp/capture.XXXXXX)" --url <after URL> [--before-url <before URL>] .agents/capture/<name>.mjs
```

If the scenario stops on a result that differs from its expectation, tell the user how the app actually behaved. To show that failure, update the scenario's expectations and captions to the actual behavior and recapture.

## 5. Check

Always do this before attaching. Open every check image `replay.mjs` produced (`<name>-check-*.png`, the video's frames at each second laid out side by side). Open stills as they are.

Look frame by frame at anything hard to read and at the action times `render.mjs` printed.

```bash
node <skill>/scripts/still.mjs <video> <seconds> frame.png
```

- No personal information, keys, or production data appear anywhere, from the first frame (0 seconds) on. None appear in file names either.
- What you want to show is readable and not cut off. The red frame and captions do not get in the way of other parts.
- The captions match what happened on screen.

Also review new and updated scenarios with eyes that do not know the request. If you can use another agent, give it only the images and ask "which screen, what was done, and what happened". If you cannot, answer that yourself without looking at the scenario. If the answer differs from what you decided in step 1, recapture. Scenarios that were `ok` without changes need only the checks above.

## 6. Hand over

1. Stop servers you started, by the PIDs you noted when starting them. Remove temporary worktrees too.
2. When working on a PR, commit the scenarios and `.agents/capture.md` to the same PR. Before that, search with the command below and replace what it finds with made-up values. Then read the files yourself. The command cannot find things like real people's names. Follow the repository's conventions for the commit message.

   ```bash
   node <skill>/scripts/scan.mjs .agents/capture.md .agents/capture/*.mjs
   ```

   When not working on a PR, do not commit; tell the user where the files are.
3. When working on a PR, attach following `<skill>/references/github.md`. In any of these cases, do not attach; ask the user.
   - You cannot judge whether something must not be shown.
   - The PR to attach to, or who can see it, is unclear.
4. After attaching to the PR, give its link. If you did not attach, give the files' absolute paths and show them in the chat if you can. Even without a PR, do not create one yourself.
5. Either way, report the actions and results you showed and anything you could not show.
