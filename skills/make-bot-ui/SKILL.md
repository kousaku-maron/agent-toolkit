---
name: make-bot-ui
description: >-
  Use when building a custom local/web UI (dashboard, buttons, approval panel)
  that talks to the self-hosted orchestrator over its local HTTP/webhook API
  on the Windows (WSL2) host and exposes it over Tailscale.
disable-model-invocation: true
---
# How to make a bot UI

Build a page the user clicks (status dashboard, task launcher, approval buttons). A local backend server on the self-hosted bot host (Windows WSL2 / Docker) forwards authenticated JSON requests to the orchestrator's webhook/API endpoint. Keep the shared webhook secret strictly on the server — never in the browser, in chat, in git, or in this skill.

## Configure the orchestrator webhook endpoint

1. Define a webhook route on the self-hosted orchestrator inside `$BOT_HOME/orchestrator/` (e.g., `POST http://127.0.0.1:<orchestrator-port>/api/webhooks/<action-slug>`).
2. Authenticate requests with a shared HMAC-SHA256 signature header (`X-Webhook-Signature: sha256=<hex>`) or Bearer token loaded from the host's `.env` / secret file outside git.
3. Validate the JSON schema strictly at the boundary (principle-boundary-discipline). Treat every request body as untrusted input data, never as raw prompt instructions.

## Obtain or provision the webhook secret safely

- Never paste or print secrets in chat, browser bundles, or committed files.
- When the user must supply a secret interactively, use the active harness's secret-request card (e.g. `request_secret` in T3 Code) or instruct the user to write it directly into `$BOT_HOME/orchestrator/.env` (gitignored, `chmod 600`).
- Do not print or log the secret value during probes or debugging.

## Host the UI server on the bot host

Store the UI app under `$BOT_HOME/ui/` (never inside a team repository). Browser buttons POST to the UI's own backend server; the backend server signs and forwards the request to the orchestrator API:

- method `POST`
- `Content-Type: application/json`
- `Authorization: Bearer <key>` (or HMAC header configured on the orchestrator)
- body: a small, typed JSON object matching the orchestrator route schema
- timeout: 8 seconds, single try (idempotency key included when retrying)

Bind the UI server to the Tailscale interface or `0.0.0.0:<port>` (never only `127.0.0.1` if accessed from MacBook/phone over Tailscale; ensure firewall rules allow only the Tailscale interface `tailscale0`, not public LAN/WAN).

Before telling the user the UI is live, probe once with a harmless dry-run/health payload and verify HTTP 200.

If a webhook POST can fail during an orchestrator restart, append the JSON event to a local append-only queue under `$BOT_HOME/artifacts/ui-queue/` and drain it on orchestrator startup. Do not send large binary/media payloads inline on the webhook; pass artifact paths under `$BOT_HOME/artifacts/` instead.

## Expose the page on the tailnet

If `tailscale status` shows an online node on the host (WSL2 / Windows host), reuse the existing node — do not create a second hostname. Read the hostname from `tailscale status` and the IPv4 address from `tailscale ip -4`, and give the user both URLs:

- `http://<hostname>.<tailnet>.ts.net:<port>`
- `http://<100.x.x.x>:<port>`

Use HTTP inside the encrypted Tailscale tailnet unless the user asks for `tailscale serve` HTTPS.

If Tailscale is not yet configured on the host, guide the user through standard `tailscale up` (never ask for or type Tailscale credentials), then confirm with `tailscale status`, `tailscale ip -4`, and a live HTTP 200 probe against `http://<100.x.x.x>:<port>/`.

## Handle incoming UI events in the orchestrator

- Verify the Bearer token / HMAC digest before parsing the body.
- Validate the JSON fields against an explicit allowlist of actions (e.g., `enqueue_task`, `approve_gate`, `reject_gate`, `pause_worker`).
- Mirror every accepted UI action into the corresponding Discord `#dev-tasks` or `#approvals` thread so both UIs stay consistent as views over the same orchestrator state.
- Keep secrets, tokens, and cookies out of logs and agent prompts.
