import { describe, test } from 'node:test'
import * as assert from 'node:assert/strict'
import {
  EFFORT_UNSET_VALUE,
  FRAME_BEGIN,
  FRAME_END,
  buildApiCommand,
  buildAutomationPayload,
  buildBotOverridePayload,
  buildCatalogModelOptions,
  buildEffortOptions,
  buildGlobalPayload,
  createSerialQueue,
  defaultSpecForAgent,
  encodeUtf8Base64,
  extractFramedPayload,
  parseApiResult,
  runFramedCommand,
  selectWorkspaces,
  shellQuote,
  shellQuotePath,
} from './core.ts'
import type { CatalogEntry, WorkspaceOption } from './protocol.ts'

function frame(value: unknown, wrapAt?: number): string {
  const b64 = encodeUtf8Base64(JSON.stringify(value))
  const body = wrapAt
    ? b64.match(new RegExp(`.{1,${wrapAt}}`, 'g'))?.join('\r\n') ?? b64
    : b64
  return `${FRAME_BEGIN}\r\n${body}\r\n${FRAME_END}`
}

describe('extractFramedPayload', () => {
  test('decodes framed UTF-8 JSON with Japanese text', () => {
    const payload = { ok: true, message: 'bot-config-ok', bots: [{ name: 'Bot Alpha' }] }
    const res = extractFramedPayload(`prompt> cmd\r\n${frame(payload)}\r\nprompt>`)
    assert.deepEqual(res, { status: 'ok', data: payload })
  })

  test('handles PTY line wrapping, CRLF, and ANSI escapes inside markers and base64', () => {
    const payload = { ok: true, diff: '--- a/x\n+++ b/x\n@@ -1 +1 @@\n-old\n+new\n' }
    const b64 = encodeUtf8Base64(JSON.stringify(payload))
    const mid = Math.floor(b64.length / 2)
    const noisy = [
      '\x1b]0;Bot Config\x07',
      '\x1b[32m',
      FRAME_BEGIN,
      '\x1b[0m\r\n',
      b64.slice(0, mid),
      '\x1b[1K\r\n',
      b64.slice(mid),
      '\r\n\x1b[33m',
      FRAME_END,
      '\x1b[0m',
    ].join('')
    assert.deepEqual(extractFramedPayload(noisy), { status: 'ok', data: payload })
  })

  test('returns pending when markers are incomplete', () => {
    assert.deepEqual(extractFramedPayload('still running...'), { status: 'pending' })
    assert.deepEqual(extractFramedPayload(`${FRAME_BEGIN}\nYWJj`), { status: 'pending' })
  })

  test('returns error on corrupt base64 or invalid JSON', () => {
    const badB64 = extractFramedPayload(`${FRAME_BEGIN}\n!!!\n${FRAME_END}`)
    assert.equal(badB64.status, 'error')

    const badJson = extractFramedPayload(
      `${FRAME_BEGIN}\n${encodeUtf8Base64('{not-json')}\n${FRAME_END}`,
    )
    assert.equal(badJson.status, 'error')
  })
})

describe('command construction and shell quoting', () => {
  test('shellQuote neutralizes single quotes and shell metacharacters', () => {
    assert.equal(shellQuote("a'b$(rm -rf /)"), "'a'\\''b$(rm -rf /)'")
    assert.equal(shellQuotePath('~/my bots'), '"$HOME"/\'my bots\'')
    assert.equal(shellQuotePath('~'), '"$HOME"')
    assert.equal(shellQuotePath('/srv/bots'), "'/srv/bots'")
  })

  test('buildApiCommand uses --framed, optional --bots-root, and --payload-b64', () => {
    const snap = buildApiCommand({
      workspacePath: '/work/agent-toolkit/',
      subcommand: 'snapshot',
    })
    assert.equal(snap, "python3 '/work/agent-toolkit/orca/lib/bot_config_api.py' snapshot --framed")

    const payloadJson = JSON.stringify({ target: { kind: 'global_worker_models' }, note: "';id;#" })
    const preview = buildApiCommand({
      workspacePath: "/work/o'reilly",
      subcommand: 'preview',
      botsRoot: '~/bots dir',
      payloadJson,
    })
    assert.ok(preview.startsWith("python3 '/work/o'\\''reilly/orca/lib/bot_config_api.py' preview --framed"))
    assert.ok(preview.includes('--bots-root "$HOME"/\'bots dir\''))
    assert.ok(preview.includes(`--payload-b64 '${encodeUtf8Base64(payloadJson)}'`))
    assert.ok(!preview.includes('id;#'))
  })
})

describe('createSerialQueue', () => {
  test('executes tasks strictly one at a time and recovers after rejection', async () => {
    const queue = createSerialQueue()
    const events: string[] = []
    let releaseFirst: (() => void) | undefined
    const firstGate = new Promise<void>((resolve) => {
      releaseFirst = resolve
    })

    const p1 = queue.run(async () => {
      events.push('start-1')
      await firstGate
      events.push('end-1')
      throw new Error('boom')
    })
    const p2 = queue.run(async () => {
      events.push('start-2')
      events.push('end-2')
      return 42
    })

    await Promise.resolve()
    await Promise.resolve()
    assert.deepEqual(events, ['start-1'])

    releaseFirst?.()
    await assert.rejects(p1, /boom/)
    assert.equal(await p2, 42)
    assert.deepEqual(events, ['start-1', 'end-1', 'start-2', 'end-2'])
  })
})

describe('runFramedCommand', () => {
  test('polls until framed payload appears and closes terminal', async () => {
    let reads = 0
    const closed: string[] = []
    const result = await runFramedCommand(
      {
        createTerminal: async () => ({ terminalId: 'term-1' }),
        readTerminal: async () => {
          reads += 1
          if (reads === 1) {
            return { lines: [FRAME_BEGIN, 'eyJvayI6'], truncated: false }
          }
          return { lines: [frame({ ok: true, value: 7 }, 10)], truncated: false }
        },
        closeTerminal: async ({ terminalId }) => {
          closed.push(terminalId)
        },
        sleep: async () => undefined,
        now: () => 0,
      },
      'python3 x --framed',
      'ws-1',
      { pollIntervalMs: 1, timeoutMs: 100 },
    )
    assert.deepEqual(result, { ok: true, value: 7 })
    assert.equal(reads, 2)
    assert.deepEqual(closed, ['term-1'])
  })

  test('always closes terminal when readTerminal throws', async () => {
    const closed: string[] = []
    await assert.rejects(
      runFramedCommand(
        {
          createTerminal: async () => ({ terminalId: 'term-err' }),
          readTerminal: async () => {
            throw new Error('read boom')
          },
          closeTerminal: async ({ terminalId }) => {
            closed.push(terminalId)
          },
          sleep: async () => undefined,
          now: () => 0,
        },
        'cmd',
        'ws-1',
      ),
      /read boom/,
    )
    assert.deepEqual(closed, ['term-err'])
  })

  test('closes terminal and includes tail output on timeout', async () => {
    let tick = 0
    const closed: string[] = []
    await assert.rejects(
      runFramedCommand(
        {
          createTerminal: async () => ({ terminalId: 'term-timeout' }),
          readTerminal: async () => ({ lines: ['python3: command not found'], truncated: false }),
          closeTerminal: async ({ terminalId }) => {
            closed.push(terminalId)
          },
          sleep: async () => undefined,
          now: () => {
            tick += 100
            return tick
          },
        },
        'cmd',
        'ws-1',
        { timeoutMs: 250, pollIntervalMs: 1 },
      ),
      /command not found/,
    )
    assert.deepEqual(closed, ['term-timeout'])
  })

  test('fails fast and closes terminal when output is truncated before begin marker', async () => {
    const closed: string[] = []
    await assert.rejects(
      runFramedCommand(
        {
          createTerminal: async () => ({ terminalId: 'term-trunc' }),
          readTerminal: async () => ({ lines: ['partial...', FRAME_END], truncated: true }),
          closeTerminal: async ({ terminalId }) => {
            closed.push(terminalId)
          },
          sleep: async () => undefined,
          now: () => 0,
        },
        'cmd',
        'ws-1',
        { timeoutMs: 5000, pollIntervalMs: 1 },
      ),
      /truncated/,
    )
    assert.deepEqual(closed, ['term-trunc'])
  })

  test('closes terminal when aborted', async () => {
    const controller = new AbortController()
    const closed: string[] = []
    await assert.rejects(
      runFramedCommand(
        {
          createTerminal: async () => ({ terminalId: 'term-abort' }),
          readTerminal: async () => {
            controller.abort()
            return { lines: [], truncated: false }
          },
          closeTerminal: async ({ terminalId }) => {
            closed.push(terminalId)
          },
          sleep: async () => undefined,
          now: () => 0,
        },
        'cmd',
        'ws-1',
        { signal: controller.signal },
      ),
      /cancelled/,
    )
    assert.deepEqual(closed, ['term-abort'])
  })
})

describe('selectWorkspaces', () => {
  const workspaces: WorkspaceOption[] = [
    { id: 'w1', name: 'main', project: 'agent-toolkit', path: '/a', branch: 'main', hostId: 'local' },
    { id: 'w2', name: 'agent-toolkit', project: 'other', path: '/b', branch: 'dev', hostId: 'local' },
    { id: 'w3', name: 'feat', project: 'unrelated', path: '/c', branch: 'feat', hostId: 'local' },
  ]

  test('matches project or name and respects requestedId', () => {
    const auto = selectWorkspaces(workspaces, 'agent-toolkit')
    assert.deepEqual(
      auto.matches.map((w) => w.id),
      ['w1', 'w2'],
    )
    assert.equal(auto.selected?.id, 'w1')

    const switched = selectWorkspaces(workspaces, 'agent-toolkit', 'w2')
    assert.equal(switched.selected?.id, 'w2')

    const missing = selectWorkspaces(workspaces, 'nope')
    assert.deepEqual(missing.matches, [])
    assert.equal(missing.selected, null)
  })
})

describe('catalog Select expansion', () => {
  const claudeCatalog: CatalogEntry = {
    ok: true,
    supportsEffort: true,
    models: [
      {
        id: 'claude-opus-4',
        label: 'Claude Opus 4',
        isDefault: true,
        efforts: [
          { value: 'medium', label: 'Medium' },
          { value: 'high', label: 'High' },
        ],
        defaultEffort: 'high',
      },
      {
        id: 'claude-haiku-4',
        label: 'Claude Haiku 4',
        isDefault: false,
        efforts: [],
        defaultEffort: null,
      },
    ],
  }

  const antigravityCatalog: CatalogEntry = {
    ok: true,
    supportsEffort: false,
    models: [
      {
        id: 'gemini-helium-high',
        label: 'Gemini Helium (High)',
        isDefault: true,
        efforts: [],
        defaultEffort: null,
      },
      {
        id: 'gemini-helium-low',
        label: 'Gemini Helium (Low)',
        isDefault: false,
        efforts: [],
        defaultEffort: null,
      },
    ],
  }

  test('exposes effort select only when supportsEffort is true and efforts exist', () => {
    const withEffort = buildEffortOptions(claudeCatalog, 'claude-opus-4', 'high')
    assert.equal(withEffort.visible, true)
    assert.deepEqual(
      withEffort.options.map((o) => o.value),
      [EFFORT_UNSET_VALUE, 'medium', 'high'],
    )
    assert.equal(withEffort.hasUnknownCurrent, false)

    const emptyEfforts = buildEffortOptions(claudeCatalog, 'claude-haiku-4', null)
    assert.equal(emptyEfforts.visible, false)

    const ag = buildEffortOptions(antigravityCatalog, 'gemini-helium-high', null)
    assert.equal(ag.visible, false)
    assert.deepEqual(defaultSpecForAgent(antigravityCatalog), {
      model: 'gemini-helium-high',
      effort: null,
    })

    const agInvalidEffort = buildEffortOptions(antigravityCatalog, 'gemini-helium-high', 'high')
    assert.equal(agInvalidEffort.visible, true)
    assert.equal(agInvalidEffort.hasUnknownCurrent, true)
    assert.deepEqual(
      agInvalidEffort.options.map((o) => o.value),
      [EFFORT_UNSET_VALUE, 'high'],
    )
  })

  test('preserves out-of-catalog model and effort with warning flag', () => {
    const modelState = buildCatalogModelOptions(claudeCatalog, 'legacy-model', {
      formatCurrentValue: (v) => `(current: ${v})`,
      defaultModelSuffix: ' (default)',
    })
    assert.equal(modelState.hasUnknownCurrent, true)
    assert.deepEqual(modelState.options[0], {
      value: 'legacy-model',
      label: '(current: legacy-model)',
    })

    const effortState = buildEffortOptions(claudeCatalog, 'claude-opus-4', 'ultra')
    assert.equal(effortState.visible, true)
    assert.equal(effortState.hasUnknownCurrent, true)
    assert.equal(effortState.options[effortState.options.length - 1]?.value, 'ultra')
  })

  test('handles unavailable catalog without dropping existing values', () => {
    const errEntry: CatalogEntry = { ok: false, error: 'probe failed' }
    const modelState = buildCatalogModelOptions(errEntry, 'claude-opus-4')
    assert.equal(modelState.catalogUnavailable, true)
    assert.equal(modelState.hasUnknownCurrent, true)
    assert.equal(modelState.options[0]?.value, 'claude-opus-4')
  })
})

describe('payload builders and parseApiResult', () => {
  const sha = 'a'.repeat(64)

  test('builds global, bot override, and automation payloads', () => {
    assert.deepEqual(
      buildGlobalPayload(sha, {
        claude: { model: 'claude-opus-4', effort: 'high' },
        antigravity: { model: 'gemini-helium-high', effort: null },
      }),
      {
        target: { kind: 'global_worker_models' },
        expectedSha256: sha,
        agents: {
          antigravity: { model: 'gemini-helium-high', effort: null },
          claude: { model: 'claude-opus-4', effort: 'high' },
        },
      },
    )

    assert.deepEqual(
      buildBotOverridePayload('alpha', sha, false, { claude: { model: 'x', effort: null } }),
      {
        target: { kind: 'bot_worker_models', botDir: 'alpha' },
        expectedSha256: sha,
        agents: {},
        deleteWhenEmpty: true,
      },
    )

    assert.deepEqual(
      buildAutomationPayload('alpha', 'crazy-diamond', sha, true, {
        default: { claude: { model: 'claude-opus-4', effort: 'medium' } },
        by_event: {
          ci_failed: {},
          conflict: { antigravity: { model: 'gemini-helium-high', effort: null } },
        },
      }),
      {
        target: { kind: 'automation_worker_models', botDir: 'alpha', automation: 'crazy-diamond' },
        expectedSha256: sha,
        workerModels: {
          default: { claude: { model: 'claude-opus-4', effort: 'medium' } },
          by_event: {
            conflict: { antigravity: { model: 'gemini-helium-high', effort: null } },
          },
        },
      },
    )

    assert.deepEqual(
      buildAutomationPayload('alpha', 'aerosmith', sha, false, {
        default: {},
        by_event: { conflict: { claude: { model: 'x', effort: null } } },
      }),
      {
        target: { kind: 'automation_worker_models', botDir: 'alpha', automation: 'aerosmith' },
        expectedSha256: sha,
        workerModels: null,
      },
    )
  })

  test('parseApiResult distinguishes ok, conflict, and malformed payloads', () => {
    assert.deepEqual(parseApiResult({ ok: true, bots: [] }), { ok: true, bots: [] })
    assert.deepEqual(
      parseApiResult({ ok: false, code: 'conflict', error: 'changed', currentSha256: sha }),
      { ok: false, code: 'conflict', error: 'changed', currentSha256: sha },
    )
    assert.equal(parseApiResult('oops').ok, false)
    assert.equal(parseApiResult({ nope: 1 }).ok, false)
  })
})
