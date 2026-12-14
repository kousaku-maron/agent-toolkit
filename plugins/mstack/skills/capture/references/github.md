# Attach to a GitHub PR

1. Confirm the target. The PR from `gh pr view <number> --repo <owner>/<repo> --json url,title,headRefName,headRefOid` must be the one for the branch you captured. If the repository is public, anyone can see what you attach.
2. Confirm that `gh pr edit --help` lists `--attach`. If it does not, go to "When `--attach` is unavailable" below.
3. In the folder that holds the files, pull out the current body.

   ```bash
   gh pr view <number> --repo <owner>/<repo> --json body --jq .body > body.md
   ```

4. Add to the verification section of `body.md` (such as `## Verification`). Change no other text.
   - Write the action and result in one sentence, and say where to look.
   - Write the commit you captured. For a comparison, write both before and after.
   - If an earlier `/capture` attached the same content, replace it instead of adding.
   - Below that, add a paragraph holding only the file. A video is `![](./demo.mp4)`, an image `![screen description](./result.png)`. A video placed mid-sentence does not become a player.
5. Attach.

   ```bash
   gh pr edit <number> --repo <owner>/<repo> --body-file body.md --attach ./demo.mp4
   ```

6. Check the published form. A video shows `<video`, an image `<img`. Also check that no local path remains and that the other text is still there.

   ```bash
   gh api repos/<owner>/<repo>/pulls/<number> -H "Accept: application/vnd.github.html+json" --jq .body_html
   ```

7. Give the PR link and ask whether the working folder can be deleted. If you did not play the video in a browser, say so.

## When `--attach` is unavailable

This happens when `gh` is older than 2.99.0, you lack write permission, or the host is not GitHub. Do not update `gh` on your own. Do not upload elsewhere or commit the video.

Hand over the files' absolute paths and the text to paste into the body. Say that dropping the files onto the PR's edit form attaches them.
