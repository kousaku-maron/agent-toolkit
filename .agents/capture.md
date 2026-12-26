# How to capture this app

This repository has one app with a screen: the VS Code extension in `apps/vscode-extension-review-desk/`. It is captured in VS Code for the Web, with made-up Orca and GitHub data.

## Startup

- Build the extension and download the test VS Code once:

  ```bash
  cd apps/vscode-extension-review-desk
  npm ci && npm run build
  xvfb-run -a npm run test:integration   # downloads .vscode-test/, needed once
  ```

- Start: `node scripts/serve-web-demo.mjs [port]` (default port 8137). It makes a temporary folder with made-up repositories, worktrees, and a fake `orca` and `gh`, starts `code-tunnel serve-web` there with `VSCODE_CLI_DATA_DIR` inside that folder, and prints `{ url, pid, sandbox }`. Wait until the URL returns 200.
- Never start VS Code or its CLI without a temporary `VSCODE_CLI_DATA_DIR`: the shared one belongs to the owner's tunnel. Check that `systemctl --user show code-tunnel.service -p MainPID -p NRestarts` is the same before and after.
- Stopping: `kill <pid>` with the printed PID, then delete the printed `sandbox` folder.

## Recapture

```bash
node <skill>/scripts/replay.mjs "$(mktemp -d /var/tmp/capture.XXXXXX)" --url http://localhost:8137/ .agents/capture/review-desk-pull-requests.mjs
```

## Login

None. The fake `gh` answers as a made-up user.

## Test data

All made up by `serve-web-demo.mjs`: repositories `example-org/sample-app` (a pstack wrapper) and `example-user/docs-site`, and their PRs.

## Screens you cannot capture

GitHub itself ("Open Pull Request in Browser").
