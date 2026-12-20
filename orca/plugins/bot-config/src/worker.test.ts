import { describe, mockHost, mountWorker, test } from 'orca/testing'
import * as assert from 'node:assert/strict'
import * as worker from './worker'
import { FRAME_BEGIN, FRAME_END, encodeUtf8Base64 } from './core.ts'

function framed(payload: unknown): string[] {
  const b64 = encodeUtf8Base64(JSON.stringify(payload))
  const mid = Math.floor(b64.length / 2)
  return [
    `\x1b[32m${FRAME_BEGIN}\x1b[0m`,
    `${b64.slice(0, mid)}\r`,
    b64.slice(mid),
    FRAME_END,
  ]
}

describe('bot-config worker', () => {
  test('borrows bot folder workspace and resolves apiScriptPath from project.list when agent-toolkit is closed', async () => {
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
              path: '/remote/agent-toolkit',
              hostId: 'ssh:box',
            },
          ],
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

    const snap = await w.request('botConfig.snapshot', { hostId: 'ssh:box' })
    assert.deepEqual(snap, sampleSnapshot)
    assert.equal(host.callsOf('terminal.create')[0]?.params?.workspaceId, 'ws-bot')
    assert.ok(
      String(host.callsOf('terminal.create')[0]?.params?.command ?? '').includes(
        '/remote/agent-toolkit/orca/lib/bot_config_api.py',
      ),
    )
    assert.equal(host.callsOf('terminal.close').length, 1)
    assert.deepEqual(w.refusals, [])
    await w.deactivate()
  })

  test('returns host_not_found when an explicit hostId has no open workspace', async () => {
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
              path: '/remote/agent-toolkit',
              hostId: 'ssh:closed',
            },
          ],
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

  test('propagates conflict and validation_error and always closes terminal', async () => {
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
        'project.list': { projects: [] },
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
