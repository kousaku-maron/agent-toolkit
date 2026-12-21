import { describe, mockHost, mountWorker, test } from 'orca/testing'
import * as assert from 'node:assert/strict'
import * as fs from 'node:fs'
import * as os from 'node:os'
import * as path from 'node:path'
import { gzipSync } from 'node:zlib'
import * as worker from './worker'
import { FRAME_BEGIN, FRAME_END } from './core.ts'

function framed(payload: unknown): string[] {
  const b64 = gzipSync(Buffer.from(JSON.stringify(payload), 'utf8')).toString('base64')
  const wrapped = b64.match(/.{1,76}/g) ?? [b64]
  return [
    `\x1b[32m${FRAME_BEGIN}\x1b[0m`,
    ...wrapped.map((line, i) => (i === 0 ? `${line}\r` : line)),
    FRAME_END,
  ]
}

async function withFakeOrcaCli<T>(
  options: {
    envListOk?: boolean
    readOk?: boolean
    snapshot?: unknown
    preview?: unknown
    save?: unknown
  },
  fn: (readCalls: () => string[][]) => Promise<T>,
): Promise<T> {
  const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'bot-config-worker-cli-'))
  const binPath = path.join(tmpDir, 'orca')
  const logPath = path.join(tmpDir, 'calls.jsonl')
  const prevCommand = process.env.ORCA_CLI_COMMAND
  fs.writeFileSync(binPath, makeFakeOrcaScript({ ...options, logPath }), { mode: 0o755 })
  fs.writeFileSync(logPath, '', 'utf8')
  process.env.ORCA_CLI_COMMAND = binPath
  const readCalls = (): string[][] => {
    const content = fs.readFileSync(logPath, 'utf8').trim()
    if (!content) return []
    return content.split('\n').map((line) => JSON.parse(line) as string[])
  }
  try {
    return await fn(readCalls)
  } finally {
    if (prevCommand === undefined) {
      delete process.env.ORCA_CLI_COMMAND
    } else {
      process.env.ORCA_CLI_COMMAND = prevCommand
    }
    fs.rmSync(tmpDir, { recursive: true, force: true })
  }
}

function makeFakeOrcaScript(options: {
  logPath: string
  envListOk?: boolean
  readOk?: boolean
  snapshot?: unknown
  preview?: unknown
  save?: unknown
}): string {
  const envListOk = options.envListOk ?? true
  const readOk = options.readOk ?? true
  const snapshotLines = framed(options.snapshot ?? { ok: true })
  const previewLines = framed(options.preview ?? { ok: true })
  const saveLines = framed(options.save ?? { ok: true })
  return [
    '#!/usr/bin/env node',
    'const fs = require("node:fs")',
    'const args = process.argv.slice(2)',
    `fs.appendFileSync(${JSON.stringify(options.logPath)}, JSON.stringify(args) + "\\n")`,
    'const writeOk = (result) => { process.stdout.write(JSON.stringify({ ok: true, result })); process.exit(0) }',
    'const writeErr = (code, message) => { process.stdout.write(JSON.stringify({ ok: false, error: { code, message } })); process.exit(1) }',
    'if (args[0] === "environment" && args[1] === "list") {',
    envListOk
      ? '  writeOk({ environments: [{ id: "env-1", name: "Paired Host" }] })'
      : '  writeErr("env_list_failed", "cannot list environments")',
    '}',
    'if (args[0] === "repo" && args[1] === "list") {',
    '  writeOk({ repos: [{ id: "r-tk", path: "/srv/agent-toolkit", displayName: "agent-toolkit", hiddenAt: null }] })',
    '}',
    'if (args[0] === "worktree" && args[1] === "ps") {',
    '  writeOk({ worktrees: [',
    '    { worktreeId: "folder:bots-1", repoId: null, path: "/srv/bots", repo: null, displayName: "bots", botHome: true },',
    '    { worktreeId: "r-tk::/srv/agent-toolkit", repoId: "r-tk", path: "/srv/agent-toolkit", repo: "agent-toolkit", displayName: "agent-toolkit" }',
    '  ] })',
    '}',
    'if (args[0] === "terminal" && args[1] === "create") {',
    '  const cmdIdx = args.indexOf("--command")',
    '  const cmd = cmdIdx >= 0 ? args[cmdIdx + 1] : ""',
    '  const handle = cmd.includes(" preview ") ? "t-preview" : cmd.includes(" save ") ? "t-save" : "t-snap"',
    '  writeOk({ terminal: { handle } })',
    '}',
    'if (args[0] === "terminal" && args[1] === "read") {',
    readOk
      ? `  const termIdx = args.indexOf("--terminal"); const handle = termIdx >= 0 ? args[termIdx + 1] : ""; const fullTail = handle === "t-preview" ? ${JSON.stringify(previewLines)} : handle === "t-save" ? ${JSON.stringify(saveLines)} : ${JSON.stringify(snapshotLines)}; const cursorIdx = args.indexOf("--cursor"); if (handle === "t-snap" && cursorIdx === -1) { writeOk({ terminal: { handle, status: "running", tail: fullTail.slice(-1), truncated: false, limited: true, oldestCursor: "0", nextCursor: String(fullTail.length), latestCursor: String(fullTail.length) } }) } else if (handle === "t-snap" && args[cursorIdx + 1] === "0") { writeOk({ terminal: { handle, status: "running", tail: fullTail, truncated: false, limited: false, oldestCursor: "0", nextCursor: String(fullTail.length), latestCursor: String(fullTail.length) } }) } else { writeOk({ terminal: { handle, status: "running", tail: fullTail, truncated: false, limited: false, oldestCursor: "0", nextCursor: String(fullTail.length), latestCursor: String(fullTail.length) } }) }`
      : '  writeErr("read_failed", "terminal read boom")',
    '}',
    'if (args[0] === "terminal" && args[1] === "close") {',
    '  writeOk({ close: { handle: "t-1", tabId: "tab-1", closeMode: "tab", ptyKilled: true } })',
    '}',
    'writeErr("unexpected_args", args.join(" "))',
    '',
  ].join('\n')
}

describe('bot-config worker', () => {
  test('borrows bot folder workspace and resolves apiScriptPath from project.list when agent-toolkit is closed', async () => {
    await withFakeOrcaCli({ envListOk: false }, async () => {
      const sampleSnapshot = {
        ok: true,
        botsRoot: '/bots',
        globalWorkerModels: {
          exists: false,
          path: '/bots/_orca/worker-models.yaml',
          sha256: null,
          raw: '',
          agents: {},
          error: null,
        },
        bots: [],
        catalog: {},
      }
      const host = mockHost({
        settings: { apiScriptPath: '', botsRoot: '' },
        results: {
          'workspace.list': {
            workspaces: [
              {
                id: 'ws-local',
                kind: 'worktree',
                name: 'app',
                project: 'app',
                path: '/local/app',
                branch: 'main',
                hostId: null,
              },
              {
                id: 'ws-bot',
                kind: 'worktree',
                name: 'alpha',
                project: 'alpha',
                path: '/remote/.orca/bots/alpha',
                branch: null,
                hostId: 'ssh:box',
              },
            ],
            truncated: false,
          },
          'project.list': {
            projects: [
              {
                id: 'proj-tk',
                name: 'agent-toolkit',
                kind: 'git',
                path: '/remote/agent-toolkit',
                hostId: 'ssh:box',
              },
            ],
            truncated: false,
          },
          'terminal.create': { terminalId: 't-1' },
          'terminal.read': { lines: framed(sampleSnapshot), truncated: false },
          'terminal.close': { closed: true },
        },
      })
      const w = await mountWorker(worker, { host })

      const hostRes = await w.request('botConfig.listHosts')
      assert.equal(hostRes.selectedHostId, 'ssh:box')
      const remote = hostRes.hosts.find((h) => h.hostId === 'ssh:box')
      assert.equal(remote?.runnerWorkspaceId, 'ws-bot')
      assert.equal(remote?.apiScriptPath, '/remote/agent-toolkit/orca/lib/bot_config_api.py')
      assert.deepEqual(remote?.botWorkspaces, [
        { workspaceId: 'ws-bot', displayName: 'alpha', dirName: 'alpha' },
      ])

      const snap = await w.request('botConfig.snapshot', { hostId: 'ssh:box' })
      assert.deepEqual(snap, sampleSnapshot)
      const createCall = host.callsOf('terminal.create')[0] as { workspaceId?: string; command?: string } | undefined
      assert.equal(createCall?.workspaceId, 'ws-bot')
      assert.ok(
        String(createCall?.command ?? '').includes(
          '/remote/agent-toolkit/orca/lib/bot_config_api.py',
        ),
      )
      assert.equal(host.callsOf('terminal.close').length, 1)
      assert.deepEqual(w.refusals, [])
      await w.deactivate()
    })
  })

  test('returns host_not_found when an explicit hostId has no open workspace', async () => {
    await withFakeOrcaCli({ envListOk: false }, async () => {
      const host = mockHost({
        settings: { apiScriptPath: '', botsRoot: '' },
        results: {
          'workspace.list': {
            workspaces: [
              {
                id: 'ws-local',
                kind: 'worktree',
                name: 'main',
                project: 'agent-toolkit',
                path: '/local/agent-toolkit',
                branch: 'main',
                hostId: 'local',
              },
            ],
            truncated: false,
          },
          'project.list': {
            projects: [
              {
                id: 'proj-closed',
                name: 'agent-toolkit',
                kind: 'git',
                path: '/remote/agent-toolkit',
                hostId: 'ssh:closed',
              },
            ],
            truncated: false,
          },
        },
      })
      const w = await mountWorker(worker, { host })

      const res = await w.request('botConfig.snapshot', { hostId: 'ssh:closed' })
      assert.equal(res.ok, false)
      if (!res.ok) {
        assert.equal(res.code, 'host_not_found')
      }
      assert.equal(host.callsOf('terminal.create').length, 0)
      await w.deactivate()
    })
  })

  test('propagates conflict and validation_error and always closes terminal', async () => {
    await withFakeOrcaCli({ envListOk: false }, async () => {
      const host = mockHost({
        settings: { apiScriptPath: '', botsRoot: '' },
        results: {
          'workspace.list': {
            workspaces: [
              {
                id: 'ws-1',
                kind: 'worktree',
                name: 'agent-toolkit',
                project: 'agent-toolkit',
                path: '/work/agent-toolkit',
                branch: 'main',
                hostId: 'local',
              },
            ],
            truncated: false,
          },
          'project.list': { projects: [], truncated: false },
          'terminal.create': { terminalId: 't-conflict' },
          'terminal.read': {
            lines: framed({ ok: false, code: 'conflict', error: 'file changed on disk' }),
            truncated: false,
          },
          'terminal.close': { closed: true },
        },
      })
      const w = await mountWorker(worker, { host })

      const res = await w.request('botConfig.preview', {
        hostId: 'local',
        payload: {
          target: { kind: 'global_worker_models' },
          expectedSha256: 'a'.repeat(64),
          agents: {},
        },
      })
      assert.equal(res.ok, false)
      if (!res.ok) {
        assert.equal(res.code, 'conflict')
      }
      assert.equal(host.callsOf('terminal.close').length, 1)
      assert.deepEqual(w.refusals, [])
      await w.deactivate()
    })
  })

  test('discovers paired cli-env host and runs snapshot, preview, and save via orca CLI', async () => {
    const sampleSnapshot = {
      ok: true,
      botsRoot: '/srv/bots',
      globalWorkerModels: {
        exists: false,
        path: '/srv/bots/_orca/worker-models.yaml',
        sha256: null,
        raw: '',
        agents: {},
        error: null,
      },
      bots: [],
      catalog: {},
    }
    const samplePreview = {
      ok: true,
      action: 'write',
      path: '/srv/bots/_orca/worker-models.yaml',
      target: { kind: 'global_worker_models' },
      previousSha256: null,
      nextSha256: 'a'.repeat(64),
      changed: true,
      diff: '--- /dev/null\n+++ b/worker-models.yaml\n',
      content: 'claude:\n  model: claude-opus-4\n  effort: high\n',
    }
    const sampleSave = {
      ok: true,
      action: 'write',
      path: '/srv/bots/_orca/worker-models.yaml',
      target: { kind: 'global_worker_models' },
      previousSha256: null,
      sha256: 'a'.repeat(64),
      changed: true,
      deleted: false,
      diff: '--- /dev/null\n+++ b/worker-models.yaml\n',
      snapshot: sampleSnapshot,
    }
    await withFakeOrcaCli(
      { snapshot: sampleSnapshot, preview: samplePreview, save: sampleSave },
      async (readCalls) => {
        const host = mockHost({
          settings: { apiScriptPath: '', botsRoot: '' },
          results: {
            'workspace.list': {
              workspaces: [
                {
                  id: 'ws-local',
                  kind: 'worktree',
                  name: 'app',
                  project: 'app',
                  path: '/local/app',
                  branch: 'main',
                  hostId: null,
                },
              ],
              truncated: false,
            },
            'project.list': { projects: [], truncated: false },
          },
        })
        const w = await mountWorker(worker, { host })

        const hostRes = await w.request('botConfig.listHosts')
        assert.equal(hostRes.selectedHostId, 'env:env-1')
        const paired = hostRes.hosts.find((h) => h.hostId === 'env:env-1')
        assert.ok(paired)
        assert.equal(paired.label, 'Paired Host')
        assert.equal(paired.transport, 'cli-env')
        assert.equal(paired.runnerWorkspaceId, 'r-tk::/srv/agent-toolkit')
        assert.equal(paired.apiScriptPath, '/srv/agent-toolkit/orca/lib/bot_config_api.py')
        assert.deepEqual(paired.botWorkspaces, [
          { workspaceId: 'folder:bots-1', displayName: 'bots', dirName: 'bots' },
        ])

        const snap = await w.request('botConfig.snapshot', { hostId: 'env:env-1' })
        assert.deepEqual(snap, sampleSnapshot)

        const payload = {
          target: { kind: 'global_worker_models' as const },
          expectedSha256: null,
          agents: { claude: { model: 'claude-opus-4', effort: 'high' } },
        }
        const preview = await w.request('botConfig.preview', { hostId: 'env:env-1', payload })
        assert.deepEqual(preview, samplePreview)

        const save = await w.request('botConfig.save', { hostId: 'env:env-1', payload })
        assert.deepEqual(save, sampleSave)

        assert.equal(host.callsOf('terminal.create').length, 0)
        const calls = readCalls()
        const createCalls = calls.filter((c) => c[0] === 'terminal' && c[1] === 'create')
        const closeCalls = calls.filter((c) => c[0] === 'terminal' && c[1] === 'close')
        assert.equal(createCalls.length, 3)
        assert.equal(closeCalls.length, 3)
        assert.ok(closeCalls.every((c) => c.includes('--tab') && c.includes('env-1')))
        assert.ok(
          calls.some(
            (c) =>
              c[0] === 'terminal' &&
              c[1] === 'read' &&
              c.includes('t-snap') &&
              c.includes('--cursor') &&
              c[c.indexOf('--cursor') + 1] === '0',
          ),
        )
        assert.deepEqual(w.refusals, [])
        await w.deactivate()
      },
    )
  })

  test('closes cli-env terminal tab even when terminal read fails', async () => {
    await withFakeOrcaCli({ readOk: false }, async (readCalls) => {
      const host = mockHost({
        settings: { apiScriptPath: '', botsRoot: '' },
        results: {
          'workspace.list': { workspaces: [], truncated: false },
          'project.list': { projects: [], truncated: false },
        },
      })
      const w = await mountWorker(worker, { host })
      const res = await w.request('botConfig.snapshot', { hostId: 'env:env-1' })
      assert.equal(res.ok, false)
      if (!res.ok) {
        assert.equal(res.code, 'read_failed')
      }
      const calls = readCalls()
      assert.ok(
        calls.some(
          (c) =>
            c[0] === 'terminal' &&
            c[1] === 'close' &&
            c.includes('--environment') &&
            c.includes('env-1') &&
            c.includes('--terminal') &&
            c.includes('t-snap') &&
            c.includes('--tab'),
        ),
      )
      await w.deactivate()
    })
  })

  test('falls back to host-api hosts when orca environment list fails', async () => {
    await withFakeOrcaCli({ envListOk: false }, async () => {
      const sampleSnapshot = {
        ok: true,
        botsRoot: '/local/bots',
        globalWorkerModels: {
          exists: false,
          path: '/local/bots/_orca/worker-models.yaml',
          sha256: null,
          raw: '',
          agents: {},
          error: null,
        },
        bots: [],
        catalog: {},
      }
      const host = mockHost({
        settings: { apiScriptPath: '', botsRoot: '' },
        results: {
          'workspace.list': {
            workspaces: [
              {
                id: 'ws-local',
                kind: 'worktree',
                name: 'agent-toolkit',
                project: 'agent-toolkit',
                path: '/local/agent-toolkit',
                branch: 'main',
                hostId: null,
              },
            ],
            truncated: false,
          },
          'project.list': { projects: [], truncated: false },
          'terminal.create': { terminalId: 't-local' },
          'terminal.read': { lines: framed(sampleSnapshot), truncated: false },
          'terminal.close': { closed: true },
        },
      })
      const w = await mountWorker(worker, { host })
      const hostRes = await w.request('botConfig.listHosts')
      assert.equal(hostRes.selectedHostId, 'local')
      assert.equal(hostRes.hosts.length, 1)
      assert.equal(hostRes.hosts[0]?.transport, 'host-api')
      const snap = await w.request('botConfig.snapshot', { hostId: 'local' })
      assert.deepEqual(snap, sampleSnapshot)
      assert.equal(host.callsOf('terminal.create').length, 1)
      assert.equal(host.callsOf('terminal.close').length, 1)
      await w.deactivate()
    })
  })

  test('fails fast and closes terminal when END arrives without BEGIN and truncated is false', async () => {
    await withFakeOrcaCli({ envListOk: false }, async () => {
      const host = mockHost({
        settings: { apiScriptPath: '', botsRoot: '' },
        results: {
          'workspace.list': {
            workspaces: [
              {
                id: 'ws-local',
                kind: 'worktree',
                name: 'agent-toolkit',
                project: 'agent-toolkit',
                path: '/local/agent-toolkit',
                branch: 'main',
                hostId: null,
              },
            ],
            truncated: false,
          },
          'project.list': { projects: [], truncated: false },
          'terminal.create': { terminalId: 't-trunc' },
          'terminal.read': { lines: ['...cut off...', FRAME_END], truncated: false },
          'terminal.close': { closed: true },
        },
      })
      const w = await mountWorker(worker, { host })
      const res = await w.request('botConfig.snapshot', { hostId: 'local' })
      assert.equal(res.ok, false)
      if (!res.ok) {
        assert.match(res.error, /truncated/)
      }
      assert.equal(host.callsOf('terminal.read').length, 1)
      assert.equal(host.callsOf('terminal.close').length, 1)
      await w.deactivate()
    })
  })
})
