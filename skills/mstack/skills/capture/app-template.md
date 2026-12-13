<!-- Copy to .agents/capture.md in the target repository. Never write keys or passwords. -->
# How to capture this app

## Startup

- After: `npm ci && npm run build && PORT=3000 npm start`. Wait until `http://127.0.0.1:3000/healthz` returns 200.
- Before: in the fork-point worktree, run the same command with `PORT=3001`.
- Stopping: stop the processes you started.

## Recapture

Start both after and before, then recapture with the saved scenarios. `--url` is the after URL and `--before-url` the before URL.

```bash
node <skill>/scripts/replay.mjs "$(mktemp -d /var/tmp/capture.XXXXXX)" --url http://127.0.0.1:3000/ --before-url http://127.0.0.1:3001/
```

## Login

Do not use real authentication. Set a test cookie in the scenario's `open`.

```js
await page.context().addCookies([{ name: "session", value: "test-user", url }])
```

## Test data

Load made-up data with `npm run seed:demo`. Use only `@example.com` email addresses.

## Screens you cannot capture

The external payment screen has no stand-in, so do not capture it.
