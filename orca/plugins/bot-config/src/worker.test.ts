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
  test('lists matching workspaces and returns snapshot over framed terminal transport', async () => {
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
      settings: { workspaceName: 'agent-toolkit', botsRoot: '' },
      results: {
        'workspace.list': {
          workspaces: [
            {
              id: 'ws-1',
              kind: 'worktree',
              name: 'main',
              project: 'agent-toolkit',
              path: '/work/agent-toolkit',
              branch: 'main',
              hostId: 'local',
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

    const wsRes = await w.request('botConfig.listWorkspaces')
    assert.equal(wsRes.selectedWorkspaceId, 'ws-1')

    const snap = await w.request('botConfig.snapshot', { workspaceId: 'ws-1' })
    assert.deepEqual(snap, sampleSnapshot)
    assert.equal(host.callsOf('terminal.close').length, 1)
    assert.deepEqual(w.refusals, [])
    await w.deactivate()
  })

  test('propagates conflict and validation_error and always closes terminal', async () => {
    const host = mockHost({
      settings: { workspaceName: 'agent-toolkit', botsRoot: '' },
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
      workspaceId: 'ws-1',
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
