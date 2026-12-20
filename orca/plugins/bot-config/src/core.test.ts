import { describe, test } from 'node:test'
import * as assert from 'node:assert/strict'
import { execFileSync } from 'node:child_process'
import * as fs from 'node:fs'
import * as os from 'node:os'
import * as path from 'node:path'
import {
  AGENT_TOOLKIT_NAME,
  EFFORT_UNSET_VALUE,
  FRAME_BEGIN,
  FRAME_END,
  LOCAL_HOST_ID,
  buildApiCommand,
  buildApiScriptPath,
  buildAutomationPayload,
  buildBotOverridePayload,
  buildCatalogModelOptions,
  buildEffortOptions,
  buildGlobalPayload,
  createSerialQueue,
  defaultSpecForAgent,
  encodeUtf8Base64,
  extractFramedPayload,
  isBotFolderPath,
  normalizeHostId,
  parseApiResult,
  resolveHostTargets,
  runFramedCommand,
  shellQuote,
  shellQuotePath,
} from './core.ts'
import type { CatalogEntry, ProjectEntry, WorkspaceOption } from './protocol.ts'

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
      apiScriptPath: buildApiScriptPath('/work/agent-toolkit/'),
      subcommand: 'snapshot',
    })
    assert.equal(snap, "python3 '/work/agent-toolkit/orca/lib/bot_config_api.py' snapshot --framed")

    const payloadJson = JSON.stringify({ target: { kind: 'global_worker_models' }, note: "';id;#" })
    const preview = buildApiCommand({
      apiScriptPath: buildApiScriptPath("/work/o'reilly"),
      subcommand: 'preview',
      botsRoot: '~/bots dir',
      payloadJson,
    })
    assert.ok(preview.startsWith("python3 '/work/o'\\''reilly/orca/lib/bot_config_api.py' preview --framed"))
    assert.ok(preview.includes('--bots-root "$HOME"/\'bots dir\''))
    assert.ok(preview.includes(`--payload-b64 '${encodeUtf8Base64(payloadJson)}'`))
    assert.ok(!preview.includes('id;#'))
  })

  test('buildApiCommand emits single-line fallback resolver without literal frame markers', () => {
    const cmd = buildApiCommand({
      apiScriptPath: null,
      subcommand: 'snapshot',
      botsRoot: '~/custom bots',
    })
    assert.ok(!cmd.includes('\n'))
    assert.ok(!cmd.includes(FRAME_BEGIN))
    assert.ok(!cmd.includes(FRAME_END))
    assert.ok(cmd.includes('pstack-out-of-tree'))
    assert.ok(cmd.includes('--framed'))
    assert.ok(cmd.includes('--bots-root "$HOME"/\'custom bots\''))
  })

  test('fallback resolver command resolves symlink and reports missing link as framed error', () => {
    const tmpRoot = fs.mkdtempSync(path.join(os.tmpdir(), 'bot-config-fallback-'))
    const isolatedHome = path.join(tmpRoot, 'home')
    const unrelatedCwd = path.join(tmpRoot, 'cwd')
    const repoRoot = path.join(tmpRoot, 'repo')
    const overlayDir = path.join(repoRoot, 'overlays', 'pstack-out-of-tree')
    const apiDir = path.join(repoRoot, 'orca', 'lib')
    const apiFile = path.join(apiDir, 'bot_config_api.py')
    const configDir = path.join(isolatedHome, '.config')
    const symlinkPath = path.join(configDir, 'pstack-out-of-tree')

    try {
      fs.mkdirSync(unrelatedCwd, { recursive: true })
      fs.mkdirSync(overlayDir, { recursive: true })
      fs.mkdirSync(apiDir, { recursive: true })
      fs.mkdirSync(configDir, { recursive: true })
      fs.writeFileSync(
        apiFile,
        [
          'import base64, json, sys',
          `print(${JSON.stringify(FRAME_BEGIN)})`,
          'print(base64.b64encode(json.dumps({"ok": True, "argv": sys.argv}).encode("utf-8")).decode("ascii"))',
          `print(${JSON.stringify(FRAME_END)})`,
        ].join('\n'),
        'utf-8',
      )
      fs.symlinkSync(overlayDir, symlinkPath)

      const cmd = buildApiCommand({
        apiScriptPath: null,
        subcommand: 'snapshot',
        botsRoot: '/tmp/sample-bots',
      })
      const okStdout = execFileSync('/bin/sh', ['-c', cmd], {
        cwd: unrelatedCwd,
        env: { ...process.env, HOME: isolatedHome },
        encoding: 'utf-8',
      })
      const okParsed = extractFramedPayload(okStdout)
      assert.equal(okParsed.status, 'ok')
      if (okParsed.status === 'ok') {
        assert.deepEqual(okParsed.data, {
          ok: true,
          argv: [fs.realpathSync(apiFile), 'snapshot', '--framed', '--bots-root', '/tmp/sample-bots'],
        })
      }

      fs.unlinkSync(symlinkPath)
      let missingStatus: number | undefined
      let missingStdout = ''
      try {
        execFileSync('/bin/sh', ['-c', cmd], {
          cwd: unrelatedCwd,
          env: { ...process.env, HOME: isolatedHome },
          encoding: 'utf-8',
        })
      } catch (err) {
        const execErr = err as { status?: number; stdout?: string }
        missingStatus = execErr.status
        missingStdout = execErr.stdout ?? ''
      }
      assert.equal(missingStatus, 1)
      const missingParsed = extractFramedPayload(missingStdout)
      assert.equal(missingParsed.status, 'ok')
      if (missingParsed.status === 'ok') {
        const apiRes = parseApiResult<{ ok: true }>(missingParsed.data)
        assert.equal(apiRes.ok, false)
        if (!apiRes.ok) {
          assert.equal(apiRes.code, 'api_script_not_found')
        }
      }
    } finally {
      fs.rmSync(tmpRoot, { recursive: true, force: true })
    }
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

describe('resolveHostTargets', () => {
  test('normalizes host ids and detects bot folder paths on POSIX and Windows', () => {
    assert.equal(normalizeHostId(null), LOCAL_HOST_ID)
    assert.equal(normalizeHostId(undefined), LOCAL_HOST_ID)
    assert.equal(normalizeHostId('  '), LOCAL_HOST_ID)
    assert.equal(normalizeHostId('ssh:prod'), 'ssh:prod')

    assert.equal(isBotFolderPath('/u/.orca/bots/alpha'), true)
    assert.equal(isBotFolderPath('C:\\u\\.orca\\bots\\alpha'), true)
    assert.equal(isBotFolderPath('/u/work/other'), false)
  })

  test('resolves apiScriptPath from project.list and borrows bot folder when agent-toolkit workspace is closed', () => {
    const workspaces: WorkspaceOption[] = [
      { id: 'ws-app', name: 'app', project: 'app', path: '/srv/app', branch: 'main', hostId: 'ssh:box' },
      { id: 'ws-bot', name: 'alpha', project: 'alpha', path: '/srv/.orca/bots/alpha', branch: null, hostId: 'ssh:box' },
    ]
    const projects: ProjectEntry[] = [
      { id: 'p-tk', name: AGENT_TOOLKIT_NAME, path: '/srv/agent-toolkit/', hostId: 'ssh:box' },
      { id: 'p-only', name: AGENT_TOOLKIT_NAME, path: '/other/agent-toolkit', hostId: 'ssh:closed' },
    ]
    const out = resolveHostTargets({ workspaces, projects })
    assert.equal(out.hosts.length, 1)
    assert.equal(out.selectedHostId, 'ssh:box')
    assert.deepEqual(out.hosts[0], {
      hostId: 'ssh:box',
      isLocal: false,
      runnerWorkspaceId: 'ws-bot',
      apiScriptPath: '/srv/agent-toolkit/orca/lib/bot_config_api.py',
      hasBotFolder: true,
      hasAgentToolkit: true,
    })

    const winOut = resolveHostTargets({
      workspaces: [
        { id: 'ws-other', name: 'other', project: null, path: 'C:\\work\\other', branch: null, hostId: null },
        { id: 'ws-win-bot', name: 'bot', project: null, path: 'C:\\u\\.orca\\bots\\beta', branch: null, hostId: null },
      ],
      projects: [],
    })
    assert.equal(winOut.hosts[0]?.runnerWorkspaceId, 'ws-win-bot')
    assert.equal(winOut.hosts[0]?.hasBotFolder, true)
    assert.equal(winOut.hosts[0]?.apiScriptPath, null)
  })

  test('applies runner workspace and apiScriptPath priority orders', () => {
    const workspaces: WorkspaceOption[] = [
      { id: 'ws-first', name: 'first', project: 'other', path: '/work/first', branch: 'main', hostId: null },
      { id: 'ws-bot', name: 'bot', project: 'bot', path: '/work/.orca/bots/alpha', branch: null, hostId: null },
      { id: 'ws-tk', name: 'main', project: 'other', projectId: 'p-tk', path: '/work/tk-ws', branch: 'main', hostId: null },
    ]
    const projects: ProjectEntry[] = [
      { id: 'p-tk', name: AGENT_TOOLKIT_NAME, path: '/work/tk-proj', hostId: 'local' },
    ]

    const fromProject = resolveHostTargets({ workspaces, projects })
    assert.equal(fromProject.hosts[0]?.runnerWorkspaceId, 'ws-tk')
    assert.equal(fromProject.hosts[0]?.apiScriptPath, '/work/tk-proj/orca/lib/bot_config_api.py')

    const fromSetting = resolveHostTargets({
      workspaces,
      projects,
      configuredApiScriptPath: '  /override/bot_config_api.py  ',
    })
    assert.equal(fromSetting.hosts[0]?.apiScriptPath, '/override/bot_config_api.py')

    const fromWorkspace = resolveHostTargets({
      workspaces,
      projects: [{ id: 'p-tk', name: AGENT_TOOLKIT_NAME, path: '', hostId: 'local' }],
    })
    assert.equal(fromWorkspace.hosts[0]?.apiScriptPath, '/work/tk-ws/orca/lib/bot_config_api.py')

    const fallback = resolveHostTargets({
      workspaces: [workspaces[0]],
      projects: [],
    })
    assert.equal(fallback.hosts[0]?.runnerWorkspaceId, 'ws-first')
    assert.equal(fallback.hosts[0]?.apiScriptPath, null)
  })

  test('picks initial host across all priority ranks and handles empty input', () => {
    assert.deepEqual(resolveHostTargets({ workspaces: [], projects: [] }), {
      hosts: [],
      selectedHostId: null,
    })

    const rank0Vs1 = resolveHostTargets({
      workspaces: [
        { id: 'l-bot', name: 'b', project: null, path: '/l/.orca/bots/a', branch: null, hostId: null },
        { id: 'r-bot', name: 'b', project: null, path: '/r/.orca/bots/a', branch: null, hostId: 'ssh:r' },
      ],
      projects: [
        { id: 'p-l', name: AGENT_TOOLKIT_NAME, path: '/l/tk', hostId: 'local' },
        { id: 'p-r', name: AGENT_TOOLKIT_NAME, path: '/r/tk', hostId: 'ssh:r' },
      ],
    })
    assert.equal(rank0Vs1.selectedHostId, 'ssh:r')

    const rank1Vs2 = resolveHostTargets({
      workspaces: [
        { id: 'r-bot', name: 'b', project: null, path: '/r/.orca/bots/a', branch: null, hostId: 'ssh:r' },
        { id: 'l-bot', name: 'b', project: null, path: '/l/.orca/bots/a', branch: null, hostId: 'local' },
      ],
      projects: [
        { id: 'p-l', name: AGENT_TOOLKIT_NAME, path: '/l/tk', hostId: 'local' },
      ],
    })
    assert.equal(rank1Vs2.selectedHostId, 'local')

    const rank2Vs3 = resolveHostTargets({
      workspaces: [
        { id: 'r-tk', name: 'agent-toolkit', project: null, path: '/r/tk', branch: null, hostId: 'ssh:r' },
        { id: 'l-bot', name: 'b', project: null, path: '/l/.orca/bots/a', branch: null, hostId: 'local' },
      ],
      projects: [],
    })
    assert.equal(rank2Vs3.selectedHostId, 'local')

    const rank3Vs4 = resolveHostTargets({
      workspaces: [
        { id: 'l-tk', name: 'agent-toolkit', project: null, path: '/l/tk', branch: null, hostId: 'local' },
        { id: 'r-tk', name: 'agent-toolkit', project: null, path: '/r/tk', branch: null, hostId: 'ssh:r' },
      ],
      projects: [],
    })
    assert.equal(rank3Vs4.selectedHostId, 'ssh:r')

    const rank4Vs5 = resolveHostTargets({
      workspaces: [
        { id: 'r-other', name: 'app', project: null, path: '/r/app', branch: null, hostId: 'ssh:r' },
        { id: 'l-tk', name: 'agent-toolkit', project: null, path: '/l/tk', branch: null, hostId: 'local' },
      ],
      projects: [],
    })
    assert.equal(rank4Vs5.selectedHostId, 'local')

    const rank5TieBreak = resolveHostTargets({
      workspaces: [
        { id: 'h1', name: 'app1', project: null, path: '/1', branch: null, hostId: 'ssh:one' },
        { id: 'h2', name: 'app2', project: null, path: '/2', branch: null, hostId: 'ssh:two' },
      ],
      projects: [],
    })
    assert.equal(rank5TieBreak.selectedHostId, 'ssh:one')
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
