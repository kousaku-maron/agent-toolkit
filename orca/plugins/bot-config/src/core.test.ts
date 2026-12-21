import { describe, test } from 'node:test'
import * as assert from 'node:assert/strict'
import { execFileSync } from 'node:child_process'
import * as fs from 'node:fs'
import * as os from 'node:os'
import * as path from 'node:path'
import { fileURLToPath } from 'node:url'
import { gzipSync } from 'node:zlib'
import {
  AGENT_TOOLKIT_NAME,
  ANTIGRAVITY_AGENT,
  DEFAULT_MIN_REMAINING_PERCENT,
  DEFAULT_ORCA_CLI_PATHS,
  EFFORT_UNSET_VALUE,
  ENV_HOST_PREFIX,
  FRAME_BEGIN,
  FRAME_END,
  LOCAL_HOST_ID,
  MIN_REMAINING_PERCENT_PRESETS,
  addFallbackModel,
  applyPrimaryModelChange,
  areAgentMapsEqual,
  buildAddFallbackOptions,
  buildApiCommand,
  buildApiScriptPath,
  buildAutomationPayload,
  buildBotPayload,
  buildCatalogModelOptions,
  buildEffortOptions,
  buildFallbackRowOptions,
  buildGlobalPayload,
  buildMinRemainingPercentOptions,
  cloneModelSpec,
  createCliEnvTerminalDeps,
  createSerialQueue,
  defaultSpecForAgent,
  discoverPairedEnvironmentHosts,
  encodeUtf8Base64,
  extractFramedPayload,
  findBotInSnapshot,
  formatEnvHostId,
  formatFallbackSummary,
  formatGlobalSummary,
  formatModelSpec,
  getOrcaCliCandidates,
  isBotFolderPath,
  matchHostAndBotForContext,
  moveFallbackModel,
  normalizeAgentMap,
  normalizeHostId,
  normalizeModelSpec,
  parseApiResult,
  parseCliRepos,
  parseCliTerminalHandle,
  parseCliTerminalRead,
  parseCliWorktrees,
  parseOrcaCliEnvelope,
  parsePairedEnvironments,
  pathBasename,
  pickDefaultHostForNonBot,
  removeFallbackModel,
  replaceFallbackModel,
  resolveHostTargets,
  resolvePairedEnvironmentHost,
  runFramedCommand,
  setMinRemainingPercent,
  shellQuote,
  shellQuotePath,
  supportsFallbacks,
} from './core.ts'
import type { BotRecord, CatalogEntry, HostOption, ProjectEntry, Snapshot, WorkspaceOption } from './protocol.ts'

const TEST_DIR = path.dirname(fileURLToPath(import.meta.url))
const REAL_API_SCRIPT = path.resolve(TEST_DIR, '../../../lib/bot_config_api.py')

function frame(value: unknown, wrapAt = 76): string {
  const compressed = gzipSync(Buffer.from(JSON.stringify(value), 'utf8'))
  const b64 = compressed.toString('base64')
  const body = b64.match(new RegExp(`.{1,${wrapAt}}`, 'g'))?.join('\r\n') ?? b64
  return `${FRAME_BEGIN}\r\n${body}\r\n${FRAME_END}`
}

function wrapB64Lines(value: unknown, wrapAt = 76): string[] {
  const compressed = gzipSync(Buffer.from(JSON.stringify(value), 'utf8'))
  const b64 = compressed.toString('base64')
  return b64.match(new RegExp(`.{1,${wrapAt}}`, 'g')) ?? [b64]
}

describe('extractFramedPayload', () => {
  test('decodes framed gzip UTF-8 JSON with multibyte text', () => {
    const payload = { ok: true, message: 'bot-config-ok', bots: [{ name: '\u8a2d\u5b9a\u30c6\u30b9\u30c8' }] }
    const res = extractFramedPayload(`prompt> cmd\r\n${frame(payload)}\r\nprompt>`)
    assert.deepEqual(res, { status: 'ok', data: payload })
  })

  test('handles PTY line wrapping, CRLF, and ANSI escapes inside markers and base64', () => {
    const payload = { ok: true, diff: '--- a/x\n+++ b/x\n@@ -1 +1 @@\n-old\n+new\n' }
    const b64 = gzipSync(Buffer.from(JSON.stringify(payload), 'utf8')).toString('base64')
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

  test('decodes real bot_config_api.py --framed output with injected ANSI noise', () => {
    const tmpRoot = fs.mkdtempSync(path.join(os.tmpdir(), 'bot-config-real-framed-'))
    try {
      const botDir = path.join(tmpRoot, 'alpha')
      const autoDir = path.join(botDir, 'config', 'automations')
      fs.mkdirSync(autoDir, { recursive: true })
      fs.writeFileSync(path.join(botDir, 'bot.json'), JSON.stringify({ agent: 'claude', name: '\u8a2d\u5b9a\u30c6\u30b9\u30c8' }), 'utf-8')
      fs.writeFileSync(
        path.join(autoDir, 'harvest.yaml'),
        'tracker:\n  scope:\n    view_url: "https://www.notion.so/00000000000000000000000000000000"\n',
        'utf-8',
      )
      const plainStdout = execFileSync(
        'python3',
        [REAL_API_SCRIPT, 'snapshot', '--bots-root', tmpRoot, '--skip-catalog'],
        { encoding: 'utf-8' },
      )
      const framedStdout = execFileSync(
        'python3',
        [REAL_API_SCRIPT, 'snapshot', '--bots-root', tmpRoot, '--skip-catalog', '--framed'],
        { encoding: 'utf-8' },
      )
      const framedLines = framedStdout.trim().split('\n')
      assert.equal(framedLines[0], FRAME_BEGIN)
      assert.equal(framedLines[framedLines.length - 1], FRAME_END)
      const bodyLines = framedLines.slice(1, -1)
      assert.ok(bodyLines.length > 1)
      assert.ok(bodyLines.every((line) => line.length > 0 && line.length <= 76))

      const noisy = [
        '\x1b]0;Bot Config\x07',
        `\x1b[32m${FRAME_BEGIN}\x1b[0m`,
        ...bodyLines.map((line, i) => (i % 3 === 0 ? `\x1b[1K${line}\r` : line)),
        `\x1b[33m${FRAME_END}\x1b[0m`,
      ].join('\r\n')
      assert.deepEqual(extractFramedPayload(noisy), {
        status: 'ok',
        data: JSON.parse(plainStdout) as unknown,
      })
    } finally {
      fs.rmSync(tmpRoot, { recursive: true, force: true })
    }
  })

  test('returns pending when markers are incomplete and errors immediately when BEGIN is missing', () => {
    assert.deepEqual(extractFramedPayload('still running...'), { status: 'pending' })
    assert.deepEqual(extractFramedPayload(`${FRAME_BEGIN}\nYWJj`), { status: 'pending' })
    const missingBegin = extractFramedPayload(`truncated...\n${FRAME_END}`)
    assert.equal(missingBegin.status, 'error')
    if (missingBegin.status === 'error') {
      assert.match(missingBegin.message, /BEGIN/)
      assert.match(missingBegin.message, /truncated/)
    }
  })

  test('returns error on corrupt base64, uncompressed JSON, or invalid JSON', () => {
    const badB64 = extractFramedPayload(`${FRAME_BEGIN}\n!!!\n${FRAME_END}`)
    assert.equal(badB64.status, 'error')

    const uncompressed = extractFramedPayload(
      `${FRAME_BEGIN}\n${encodeUtf8Base64('{"ok":true}')}\n${FRAME_END}`,
    )
    assert.equal(uncompressed.status, 'error')

    const badJson = extractFramedPayload(
      `${FRAME_BEGIN}\n${gzipSync(Buffer.from('{not-json', 'utf8')).toString('base64')}\n${FRAME_END}`,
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
          'import base64, gzip, json, sys',
          `print(${JSON.stringify(FRAME_BEGIN)})`,
          'raw = json.dumps({"ok": True, "argv": sys.argv}, ensure_ascii=False, separators=(",", ":")).encode("utf-8")',
          'print(base64.encodebytes(gzip.compress(raw, compresslevel=6, mtime=0)).decode("ascii"), end="")',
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
      const missingLines = missingStdout.trim().split('\n')
      assert.equal(missingLines[0], FRAME_BEGIN)
      assert.equal(missingLines[missingLines.length - 1], FRAME_END)
      assert.ok(missingLines.slice(1, -1).every((line) => line.length > 0 && line.length <= 76))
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

  test('fails fast and closes terminal when END marker appears without BEGIN even if truncated is false', async () => {
    let reads = 0
    const closed: string[] = []
    await assert.rejects(
      runFramedCommand(
        {
          createTerminal: async () => ({ terminalId: 'term-trunc' }),
          readTerminal: async () => {
            reads += 1
            return { lines: ['partial...', FRAME_END], truncated: false }
          },
          closeTerminal: async ({ terminalId }) => {
            closed.push(terminalId)
          },
          sleep: async () => undefined,
          now: () => 0,
        },
        'cmd',
        'ws-1',
        { timeoutMs: 75_000, pollIntervalMs: 1 },
      ),
      /truncated/,
    )
    assert.equal(reads, 1)
    assert.deepEqual(closed, ['term-trunc'])
  })

  test('pages from oldestCursor when limited and appends nextCursor chunks', async () => {
    const payload = { ok: true, value: 'a'.repeat(500) }
    const b64Lines = wrapB64Lines(payload, 16)
    const allLines = [FRAME_BEGIN, ...b64Lines, FRAME_END]
    assert.ok(allLines.length >= 6, `expected >= 6 lines, got ${allLines.length}`)
    const split1 = 2
    const split2 = 4
    const total = String(allLines.length)
    const s1 = String(split1)
    const s2 = String(split2)
    const seenCursors: Array<string | undefined> = []
    const closed: string[] = []

    const result = await runFramedCommand(
      {
        createTerminal: async () => ({ terminalId: 'term-page' }),
        readTerminal: async ({ cursor }) => {
          seenCursors.push(cursor)
          if (cursor === undefined) {
            return {
              lines: allLines.slice(split2),
              truncated: false,
              limited: true,
              oldestCursor: '0',
              nextCursor: total,
              latestCursor: total,
            }
          }
          if (cursor === '0') {
            return {
              lines: allLines.slice(0, split1),
              truncated: false,
              limited: true,
              oldestCursor: '0',
              nextCursor: s1,
              latestCursor: total,
            }
          }
          if (cursor === s1) {
            return {
              lines: allLines.slice(split1, split2),
              truncated: false,
              limited: true,
              oldestCursor: '0',
              nextCursor: s2,
              latestCursor: total,
            }
          }
          return {
            lines: allLines.slice(split2),
            truncated: false,
            limited: false,
            oldestCursor: '0',
            nextCursor: total,
            latestCursor: total,
          }
        },
        closeTerminal: async ({ terminalId }) => {
          closed.push(terminalId)
        },
        sleep: async () => undefined,
        now: () => 0,
      },
      'cmd',
      'ws-1',
      { timeoutMs: 5000, pollIntervalMs: 1 },
    )
    assert.deepEqual(result, payload)
    assert.deepEqual(seenCursors, [undefined, '0', s1, s2])
    assert.deepEqual(closed, ['term-page'])
  })

  test('fails fast after draining pages when BEGIN was evicted from scrollback', async () => {
    const closed: string[] = []
    const seenCursors: Array<string | undefined> = []
    await assert.rejects(
      runFramedCommand(
        {
          createTerminal: async () => ({ terminalId: 'term-evicted' }),
          readTerminal: async ({ cursor }) => {
            seenCursors.push(cursor)
            if (cursor === undefined) {
              return {
                lines: ['partial...', FRAME_END],
                truncated: true,
                limited: true,
                oldestCursor: '5',
                nextCursor: '10',
                latestCursor: '10',
              }
            }
            return {
              lines: ['still-missing-begin', FRAME_END],
              truncated: true,
              limited: false,
              oldestCursor: '5',
              nextCursor: '10',
              latestCursor: '10',
            }
          },
          closeTerminal: async ({ terminalId }) => {
            closed.push(terminalId)
          },
          sleep: async () => undefined,
          now: () => 0,
        },
        'cmd',
        'ws-1',
        { timeoutMs: 75_000, pollIntervalMs: 1 },
      ),
      /BEGIN/,
    )
    assert.deepEqual(seenCursors, [undefined, '5'])
    assert.deepEqual(closed, ['term-evicted'])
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
      label: 'ssh:box',
      isLocal: false,
      transport: 'host-api',
      runnerWorkspaceId: 'ws-bot',
      apiScriptPath: '/srv/agent-toolkit/orca/lib/bot_config_api.py',
      hasBotFolder: true,
      hasAgentToolkit: true,
      botWorkspaces: [
        {
          workspaceId: 'ws-bot',
          displayName: 'alpha',
          dirName: 'alpha',
        },
      ],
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

  test('selects paired cli-env host over local host without bot folder', () => {
    const paired = resolvePairedEnvironmentHost({
      env: { id: 'env-1', name: 'Paired Host' },
      repos: [{ id: 'r-tk', path: '/srv/agent-toolkit', displayName: AGENT_TOOLKIT_NAME, hiddenAt: null }],
      worktrees: [
        {
          worktreeId: 'r-tk::/srv/agent-toolkit',
          repoId: 'r-tk',
          path: '/srv/agent-toolkit',
          repo: AGENT_TOOLKIT_NAME,
          displayName: AGENT_TOOLKIT_NAME,
        },
        {
          worktreeId: 'folder:bots-1',
          repoId: null,
          path: '/srv/bots',
          repo: null,
          displayName: 'bots',
          botHome: true,
        },
      ],
    })
    assert.ok(paired)

    const out = resolveHostTargets({
      workspaces: [
        { id: 'ws-local', name: 'app', project: 'app', path: '/local/app', branch: 'main', hostId: null },
      ],
      projects: [],
      pairedHosts: [paired],
    })
    assert.equal(out.hosts.length, 2)
    assert.equal(out.selectedHostId, `${ENV_HOST_PREFIX}env-1`)
    assert.equal(out.hosts[0]?.transport, 'host-api')
    assert.equal(out.hosts[0]?.label, 'local')
    assert.equal(out.hosts[1]?.transport, 'cli-env')
    assert.equal(out.hosts[1]?.label, 'Paired Host')
  })
})

describe('paired Orca CLI helpers and parsers', () => {
  test('getOrcaCliCandidates preserves order, strips trailing HOME slash, and deduplicates', () => {
    assert.equal(formatEnvHostId('abc'), 'env:abc')
    assert.deepEqual(
      getOrcaCliCandidates({ ORCA_CLI_COMMAND: '  /custom/bin/orca  ', HOME: '/u/dev///' }),
      [
        '/custom/bin/orca',
        'orca',
        DEFAULT_ORCA_CLI_PATHS[0],
        DEFAULT_ORCA_CLI_PATHS[1],
        '/u/dev/.local/bin/orca',
        DEFAULT_ORCA_CLI_PATHS[2],
      ],
    )
    assert.deepEqual(getOrcaCliCandidates({ ORCA_CLI_COMMAND: 'orca', HOME: '   ' }), [
      'orca',
      DEFAULT_ORCA_CLI_PATHS[0],
      DEFAULT_ORCA_CLI_PATHS[1],
      DEFAULT_ORCA_CLI_PATHS[2],
    ])
    assert.deepEqual(getOrcaCliCandidates({ ORCA_CLI_COMMAND: '/usr/local/bin/orca' }), [
      '/usr/local/bin/orca',
      'orca',
      DEFAULT_ORCA_CLI_PATHS[0],
      DEFAULT_ORCA_CLI_PATHS[2],
    ])
  })

  test('parseOrcaCliEnvelope unwraps ok results and throws coded errors', () => {
    assert.deepEqual(parseOrcaCliEnvelope({ ok: true, result: { value: 1 } }), { value: 1 })
    assert.throws(
      () => parseOrcaCliEnvelope({ ok: false, error: { code: 'not_found', message: 'missing env' } }),
      (err: unknown) => {
        assert.ok(err instanceof Error)
        assert.equal(err.message, 'missing env')
        assert.equal('code' in err ? err.code : undefined, 'not_found')
        return true
      },
    )
    assert.throws(() => parseOrcaCliEnvelope('not-json'), /JSON object/)
    assert.throws(() => parseOrcaCliEnvelope({ result: {} }), /boolean ok/)
  })

  test('parses measured environment, repo, worktree, and terminal schemas strictly', () => {
    assert.deepEqual(
      parsePairedEnvironments({
        environments: [
          { id: 'env-1', name: '  Paired Host  ' },
          { id: 'env-2', name: '   ' },
          { id: '  ' },
          null,
        ],
      }),
      [
        { id: 'env-1', name: 'Paired Host' },
        { id: 'env-2', name: 'env-2' },
      ],
    )
    assert.throws(() => parsePairedEnvironments({}), /environments array/)

    assert.deepEqual(
      parseCliRepos({
        repos: [
          { id: 'r1', path: '/srv/tk', displayName: 'agent-toolkit', hiddenAt: null },
          { id: 'r2', path: '/srv/tk-old', displayName: 'agent-toolkit', hiddenAt: 123 },
          { id: '', path: '/bad', displayName: 'bad' },
        ],
      }),
      [
        { id: 'r1', path: '/srv/tk', displayName: 'agent-toolkit', hiddenAt: null },
        { id: 'r2', path: '/srv/tk-old', displayName: 'agent-toolkit', hiddenAt: 123 },
      ],
    )
    assert.throws(() => parseCliRepos({ repos: 'bad' }), /repos array/)

    assert.deepEqual(
      parseCliWorktrees({
        worktrees: [
          {
            worktreeId: 'r1::/srv/tk',
            repoId: 'r1',
            path: '/srv/tk',
            repo: 'agent-toolkit',
            displayName: 'agent-toolkit',
          },
          {
            worktreeId: 'folder:bot',
            path: '/srv/bots',
            repo: null,
            displayName: 'bots',
            botHome: true,
          },
          { path: '/missing-id', repo: null, displayName: 'skip' },
        ],
      }),
      [
        {
          worktreeId: 'r1::/srv/tk',
          repoId: 'r1',
          path: '/srv/tk',
          repo: 'agent-toolkit',
          displayName: 'agent-toolkit',
        },
        {
          worktreeId: 'folder:bot',
          path: '/srv/bots',
          repo: null,
          displayName: 'bots',
          botHome: true,
        },
      ],
    )
    assert.throws(() => parseCliWorktrees({}), /worktrees array/)

    assert.equal(parseCliTerminalHandle({ terminal: { handle: 'term:42' } }), 'term:42')
    assert.throws(() => parseCliTerminalHandle({ handle: 'legacy' }), /missing terminal object/)
    assert.throws(() => parseCliTerminalHandle({ terminal: { handle: '' } }), /missing terminal handle/)

    assert.deepEqual(
      parseCliTerminalRead({
        terminal: {
          handle: 't1',
          status: 'running',
          tail: ['a', 'b'],
          truncated: true,
          limited: true,
          oldestCursor: '0',
          nextCursor: '2',
          latestCursor: '10',
        },
      }),
      {
        lines: ['a', 'b'],
        truncated: true,
        limited: true,
        oldestCursor: '0',
        nextCursor: '2',
        latestCursor: '10',
      },
    )
    assert.deepEqual(
      parseCliTerminalRead({ terminal: { tail: ['only'], nextCursor: null } }),
      { lines: ['only'], truncated: false, nextCursor: null },
    )
    assert.throws(() => parseCliTerminalRead({ lines: ['legacy'] }), /missing terminal object/)
    assert.throws(() => parseCliTerminalRead({ terminal: { tail: ['ok', 42] } }), /non-string line/)
    assert.throws(() => parseCliTerminalRead({ terminal: { tail: [], truncated: 'no' } }), /non-boolean/)
    assert.throws(() => parseCliTerminalRead({ terminal: { tail: [], limited: 'yes' } }), /non-boolean/)
    assert.throws(() => parseCliTerminalRead({ terminal: { tail: [], oldestCursor: 0 } }), /oldestCursor/)
    assert.throws(() => parseCliTerminalRead({ terminal: { tail: [], nextCursor: '' } }), /nextCursor/)
  })

  test('resolvePairedEnvironmentHost handles hidden repos, botHome, fallback paths, and empty worktrees', () => {
    assert.equal(
      resolvePairedEnvironmentHost({
        env: { id: 'e1', name: 'Empty' },
        repos: [{ id: 'r1', path: '/srv/tk', displayName: AGENT_TOOLKIT_NAME }],
        worktrees: [],
      }),
      null,
    )

    const preferVisible = resolvePairedEnvironmentHost({
      env: { id: 'e2', name: 'Remote' },
      repos: [
        { id: 'r-hidden', path: '/old/agent-toolkit', displayName: AGENT_TOOLKIT_NAME, hiddenAt: 100 },
        { id: 'r-visible', path: '/new/agent-toolkit/', displayName: AGENT_TOOLKIT_NAME, hiddenAt: null },
      ],
      worktrees: [
        {
          worktreeId: 'folder:other',
          path: '/srv/.orca/bots/alpha',
          repo: null,
          displayName: 'alpha',
        },
        {
          worktreeId: 'r-visible::/new/agent-toolkit',
          repoId: 'r-visible',
          path: '/new/agent-toolkit',
          repo: null,
          displayName: 'main',
        },
      ],
    })
    assert.deepEqual(preferVisible, {
      hostId: 'env:e2',
      label: 'Remote',
      isLocal: false,
      transport: 'cli-env',
      environmentId: 'e2',
      runnerWorkspaceId: 'r-visible::/new/agent-toolkit',
      apiScriptPath: '/new/agent-toolkit/orca/lib/bot_config_api.py',
      hasBotFolder: true,
      hasAgentToolkit: true,
      botWorkspaces: [
        {
          workspaceId: 'folder:other',
          displayName: 'alpha',
          dirName: 'alpha',
        },
      ],
    })

    const withOverride = resolvePairedEnvironmentHost({
      env: { id: 'e3', name: '  ' },
      repos: [],
      worktrees: [
        {
          worktreeId: 'wt-1',
          path: '/srv/other',
          repo: null,
          displayName: 'other',
        },
        {
          worktreeId: 'wt-bot',
          path: '/srv/custom-bots',
          repo: null,
          displayName: 'bots',
          botHome: true,
        },
      ],
      configuredApiScriptPath: '  /custom/bot_config_api.py  ',
    })
    assert.equal(withOverride?.label, 'e3')
    assert.equal(withOverride?.runnerWorkspaceId, 'wt-bot')
    assert.equal(withOverride?.apiScriptPath, '/custom/bot_config_api.py')
    assert.equal(withOverride?.hasBotFolder, true)
    assert.equal(withOverride?.hasAgentToolkit, false)

    const fromWorktreePath = resolvePairedEnvironmentHost({
      env: { id: 'e4', name: 'Fallback' },
      repos: [],
      worktrees: [
        {
          worktreeId: 'wt-tk',
          path: '/ws/agent-toolkit/',
          repo: AGENT_TOOLKIT_NAME,
          displayName: 'main',
        },
      ],
    })
    assert.equal(fromWorktreePath?.apiScriptPath, '/ws/agent-toolkit/orca/lib/bot_config_api.py')
    assert.equal(fromWorktreePath?.hasAgentToolkit, true)
    assert.equal(fromWorktreePath?.hasBotFolder, false)
  })

  test('discoverPairedEnvironmentHosts calls exact CLI args and isolates failures', async () => {
    const calls: string[][] = []
    const warnings: string[] = []
    const failedList = await discoverPairedEnvironmentHosts({
      runOrcaJson: async (args) => {
        calls.push(args)
        throw new Error('daemon offline')
      },
      onWarn: (msg) => warnings.push(msg),
    })
    assert.deepEqual(failedList, [])
    assert.deepEqual(calls, [['environment', 'list', '--json']])
    assert.equal(warnings.length, 1)

    const envCalls: string[][] = []
    const envWarnings: string[] = []
    const partial = await discoverPairedEnvironmentHosts({
      runOrcaJson: async (args) => {
        envCalls.push(args)
        if (args[0] === 'environment') {
          return {
            environments: [
              { id: 'bad', name: 'Broken' },
              { id: 'ok', name: 'Healthy' },
            ],
          }
        }
        if (args.includes('bad')) {
          throw new Error('unreachable')
        }
        if (args[0] === 'repo') {
          return { repos: [{ id: 'r1', path: '/srv/tk', displayName: AGENT_TOOLKIT_NAME }] }
        }
        return {
          worktrees: [
            {
              worktreeId: 'folder:bot',
              path: '/srv/bots',
              repo: null,
              displayName: 'bots',
              botHome: true,
            },
          ],
        }
      },
      onWarn: (msg) => envWarnings.push(msg),
    })
    assert.equal(partial.length, 1)
    assert.equal(partial[0]?.hostId, 'env:ok')
    assert.equal(partial[0]?.label, 'Healthy')
    assert.equal(envWarnings.length, 1)
    assert.deepEqual(envCalls[0], ['environment', 'list', '--json'])
    assert.ok(envCalls.some((c) => c.join(' ') === 'repo list --environment ok --json'))
    assert.ok(envCalls.some((c) => c.join(' ') === 'worktree ps --environment ok --limit 50 --json'))
  })

  test('createCliEnvTerminalDeps drives runFramedCommand with cursor paging and always closes tab', async () => {
    const okCalls: string[][] = []
    const payload = { ok: true, n: 3 }
    const b64Lines = wrapB64Lines(payload, 20)
    const okDeps = createCliEnvTerminalDeps({
      environmentId: 'env-1',
      sleep: async () => undefined,
      now: () => 0,
      runOrcaJson: async (args) => {
        okCalls.push(args)
        if (args[1] === 'create') {
          return { terminal: { handle: 'term-cli-1' } }
        }
        if (args[1] === 'read') {
          const cursorIdx = args.indexOf('--cursor')
          if (cursorIdx === -1) {
            return {
              terminal: {
                handle: 'term-cli-1',
                status: 'running',
                tail: [FRAME_END],
                truncated: false,
                limited: true,
                oldestCursor: '0',
                nextCursor: '3',
                latestCursor: '3',
              },
            }
          }
          const cursor = args[cursorIdx + 1]
          if (cursor === '0') {
            return {
              terminal: {
                handle: 'term-cli-1',
                status: 'running',
                tail: [FRAME_BEGIN, ...b64Lines],
                truncated: false,
                limited: true,
                oldestCursor: '0',
                nextCursor: '2',
                latestCursor: '3',
              },
            }
          }
          return {
            terminal: {
              handle: 'term-cli-1',
              status: 'running',
              tail: [FRAME_END],
              truncated: false,
              limited: false,
              oldestCursor: '0',
              nextCursor: '3',
              latestCursor: '3',
            },
          }
        }
        return { close: { handle: 'term-cli-1', tabId: 'tab-1', closeMode: 'tab', ptyKilled: true } }
      },
    })
    const res = await runFramedCommand(okDeps, 'python3 x --framed', 'repo::/srv/tk', { title: 'Bot Config' })
    assert.deepEqual(res, payload)
    assert.deepEqual(okCalls, [
      [
        'terminal',
        'create',
        '--environment',
        'env-1',
        '--worktree',
        'repo::/srv/tk',
        '--title',
        'Bot Config',
        '--command',
        'python3 x --framed',
        '--json',
      ],
      ['terminal', 'read', '--environment', 'env-1', '--terminal', 'term-cli-1', '--limit', '2000', '--json'],
      ['terminal', 'read', '--environment', 'env-1', '--terminal', 'term-cli-1', '--cursor', '0', '--limit', '2000', '--json'],
      ['terminal', 'read', '--environment', 'env-1', '--terminal', 'term-cli-1', '--cursor', '2', '--limit', '2000', '--json'],
      ['terminal', 'close', '--environment', 'env-1', '--terminal', 'term-cli-1', '--tab', '--json'],
    ])

    const errCalls: string[][] = []
    const errDeps = createCliEnvTerminalDeps({
      environmentId: 'env-1',
      sleep: async () => undefined,
      now: () => 0,
      runOrcaJson: async (args) => {
        errCalls.push(args)
        if (args[1] === 'create') {
          return { terminal: { handle: 'term-cli-err' } }
        }
        if (args[1] === 'read') {
          throw new Error('cli read failed')
        }
        return { close: { handle: 'term-cli-err', tabId: 'tab-2', closeMode: 'tab', ptyKilled: true } }
      },
    })
    await assert.rejects(
      runFramedCommand(errDeps, 'python3 x --framed', 'repo::/srv/tk'),
      /cli read failed/,
    )
    assert.deepEqual(errCalls[2], [
      'terminal',
      'close',
      '--environment',
      'env-1',
      '--terminal',
      'term-cli-err',
      '--tab',
      '--json',
    ])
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
      buildBotPayload('alpha', sha, {}),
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

describe('workspace context matching and inspector helpers', () => {
  const makeBot = (dirName: string, name: string, agents: Record<string, { model: string; effort: string | null }> = {}): BotRecord => ({
    dirName,
    name,
    agent: 'claude',
    workerModels: {
      exists: Object.keys(agents).length > 0,
      path: `/bots/${dirName}/config/worker-models.yaml`,
      sha256: null,
      raw: '',
      agents,
      error: null,
    },
    automations: [],
    effective: {
      default: {
        agent: 'claude',
        model: 'claude-opus-4',
        effort: 'high',
        source: 'global',
        worker_start_args: [],
      },
      automations: {},
    },
  })

  const makeSnap = (bots: BotRecord[]): Snapshot => ({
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
    bots,
    catalog: {},
  })

  test('pathBasename extracts final segment across POSIX and Windows paths', () => {
    assert.equal(pathBasename('/srv/.orca/bots/bot-alpha/'), 'bot-alpha')
    assert.equal(pathBasename('C:\\u\\.orca\\bots\\bot-beta\\'), 'bot-beta')
    assert.equal(pathBasename('bot-gamma'), 'bot-gamma')
    assert.equal(pathBasename('   '), '')
  })

  test('matchHostAndBotForContext matches workspaceId, displayName, and cached snapshots', () => {
    const hosts: HostOption[] = [
      {
        hostId: 'local',
        label: 'local',
        isLocal: true,
        transport: 'host-api',
        runnerWorkspaceId: 'ws-local',
        apiScriptPath: null,
        hasBotFolder: true,
        hasAgentToolkit: false,
        botWorkspaces: [
          { workspaceId: 'ws-a', displayName: 'bot-alpha', dirName: 'alpha-dir' },
        ],
      },
      {
        hostId: 'env:env-1',
        label: 'Paired Host',
        isLocal: false,
        transport: 'cli-env',
        environmentId: 'env-1',
        runnerWorkspaceId: 'ws-remote',
        apiScriptPath: '/srv/tk/orca/lib/bot_config_api.py',
        hasBotFolder: true,
        hasAgentToolkit: true,
        botWorkspaces: [
          { workspaceId: 'ws-b', displayName: 'Bot Beta', dirName: 'bot-beta' },
        ],
      },
    ]

    assert.deepEqual(
      matchHostAndBotForContext(hosts, { workspaceId: 'ws-b', displayName: 'other', branch: 'main' }),
      {
        kind: 'bot',
        hostId: 'env:env-1',
        dirName: 'bot-beta',
        displayName: 'Bot Beta',
        matchedBy: 'workspaceId',
      },
    )

    assert.deepEqual(
      matchHostAndBotForContext(hosts, { displayName: 'bot beta', branch: 'main' }),
      {
        kind: 'bot',
        hostId: 'env:env-1',
        dirName: 'bot-beta',
        displayName: 'Bot Beta',
        matchedBy: 'displayName',
      },
    )

    const cached = { 'env:env-1': makeSnap([makeBot('bot-gamma', 'Bot Gamma')]) }
    assert.deepEqual(
      matchHostAndBotForContext(hosts, { displayName: 'bot-gamma', branch: 'main' }, cached),
      {
        kind: 'bot',
        hostId: 'env:env-1',
        dirName: 'bot-gamma',
        displayName: 'Bot Gamma',
        matchedBy: 'snapshot',
      },
    )

    assert.deepEqual(
      matchHostAndBotForContext(hosts, { displayName: 'my-app', branch: 'main' }, cached),
      { kind: 'non-bot' },
    )
    assert.deepEqual(matchHostAndBotForContext(hosts, null, cached), { kind: 'non-bot' })

    const snap = makeSnap([makeBot('alpha-dir', 'bot-alpha'), makeBot('bot-beta', 'Bot Beta')])
    assert.equal(findBotInSnapshot(snap, { dirName: 'alpha-dir', displayName: 'x' })?.dirName, 'alpha-dir')
    assert.equal(findBotInSnapshot(snap, { dirName: '', displayName: 'bot beta' })?.dirName, 'bot-beta')
    assert.equal(findBotInSnapshot(snap, { dirName: 'missing', displayName: 'missing' }), undefined)
  })

  test('pickDefaultHostForNonBot excludes hosts proven to have zero bots', () => {
    const hosts: HostOption[] = [
      {
        hostId: 'env:empty',
        label: 'Empty Host',
        isLocal: false,
        transport: 'cli-env',
        environmentId: 'empty',
        runnerWorkspaceId: 'ws-empty',
        apiScriptPath: '/srv/tk/orca/lib/bot_config_api.py',
        hasBotFolder: true,
        hasAgentToolkit: true,
        botWorkspaces: [{ workspaceId: 'ws-empty', displayName: 'bots', dirName: 'bots' }],
      },
      {
        hostId: 'local',
        label: 'local',
        isLocal: true,
        transport: 'host-api',
        runnerWorkspaceId: 'ws-local',
        apiScriptPath: '/local/tk/orca/lib/bot_config_api.py',
        hasBotFolder: true,
        hasAgentToolkit: true,
        botWorkspaces: [{ workspaceId: 'ws-a', displayName: 'bot-alpha', dirName: 'bot-alpha' }],
      },
    ]

    assert.equal(pickDefaultHostForNonBot(hosts, {}), 'env:empty')
    assert.equal(
      pickDefaultHostForNonBot(hosts, { 'env:empty': makeSnap([]) }),
      'local',
    )
    assert.equal(
      pickDefaultHostForNonBot(hosts, {
        'env:empty': makeSnap([]),
        local: makeSnap([]),
      }),
      null,
    )
  })

  test('dirty checks and summary formatters handle normalized values', () => {
    assert.equal(
      areAgentMapsEqual(
        { claude: { model: 'm1', effort: 'high' } },
        { claude: { model: 'm1', effort: 'high' } },
      ),
      true,
    )
    assert.equal(
      areAgentMapsEqual(
        { claude: { model: 'm1', effort: 'high' } },
        { claude: { model: 'm1', effort: 'medium' } },
      ),
      false,
    )

    assert.equal(formatModelSpec('claude-opus-4', 'high', 'unset'), 'claude-opus-4 / high')
    assert.equal(formatModelSpec('gemini-helium-high', null, 'unset'), 'gemini-helium-high')
    assert.equal(formatModelSpec(null, null, 'unset'), 'unset')
    assert.equal(
      formatGlobalSummary(
        {
          claude: { model: 'claude-opus-4', effort: 'high' },
          antigravity: { model: 'gemini-helium-high', effort: null },
        },
        'unset',
      ),
      'antigravity: gemini-helium-high · claude: claude-opus-4 / high',
    )
    assert.equal(formatGlobalSummary({}, 'unset'), 'unset')
  })
})

describe('antigravity quota fallback helpers', () => {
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
      {
        id: 'gemini-neon-high',
        label: 'Gemini Neon (High)',
        isDefault: false,
        efforts: [],
        defaultEffort: null,
      },
      {
        id: 'claude-sonnet-4',
        label: 'Claude Sonnet 4',
        isDefault: false,
        efforts: [],
        defaultEffort: null,
      },
    ],
  }

  test('constants and supportsFallbacks identify antigravity only', () => {
    assert.equal(ANTIGRAVITY_AGENT, 'antigravity')
    assert.equal(DEFAULT_MIN_REMAINING_PERCENT, 5)
    assert.deepEqual(MIN_REMAINING_PERCENT_PRESETS, [5, 10, 15, 20, 30, 50])
    assert.equal(supportsFallbacks('antigravity'), true)
    assert.equal(supportsFallbacks('claude'), false)
    assert.equal(supportsFallbacks('codex'), false)
  })

  test('cloneModelSpec copies fallbacks array and preserves non-null threshold', () => {
    const original = {
      model: 'gemini-helium-high',
      effort: null,
      fallbacks: ['gemini-helium-low', 'claude-sonnet-4'],
      minRemainingPercent: 10,
    }
    const cloned = cloneModelSpec(original)
    assert.deepEqual(cloned, original)
    assert.notEqual(cloned.fallbacks, original.fallbacks)
    cloned.fallbacks?.push('gemini-neon-high')
    assert.deepEqual(original.fallbacks, ['gemini-helium-low', 'claude-sonnet-4'])

    const plain = cloneModelSpec({
      model: 'claude-opus-4',
      effort: 'high',
      fallbacks: [],
      minRemainingPercent: null,
    })
    assert.deepEqual(plain, { model: 'claude-opus-4', effort: 'high' })
    assert.equal('fallbacks' in plain, false)
    assert.equal('minRemainingPercent' in plain, false)
  })

  test('adds, replaces, removes, and reorders multi-step fallbacks cleanly', () => {
    const start = { model: 'gemini-helium-high', effort: null }
    const step1 = addFallbackModel('antigravity', start, 'gemini-helium-low')
    assert.deepEqual(step1, {
      model: 'gemini-helium-high',
      effort: null,
      fallbacks: ['gemini-helium-low'],
    })

    // Reject duplicate, primary model, and blank entries
    assert.deepEqual(addFallbackModel('antigravity', step1, 'gemini-helium-low'), step1)
    assert.deepEqual(addFallbackModel('antigravity', step1, 'gemini-helium-high'), step1)
    assert.deepEqual(addFallbackModel('antigravity', step1, '   '), step1)

    const step2 = addFallbackModel('antigravity', step1, ' gemini-neon-high ')
    assert.deepEqual(step2.fallbacks, ['gemini-helium-low', 'gemini-neon-high'])

    const withThreshold = setMinRemainingPercent('antigravity', step2, 15)
    assert.equal(withThreshold.minRemainingPercent, 15)

    // Replace valid row preserves threshold; rejects duplicate/primary/out-of-bounds
    const replaced = replaceFallbackModel('antigravity', withThreshold, 0, 'claude-sonnet-4')
    assert.deepEqual(replaced, {
      model: 'gemini-helium-high',
      effort: null,
      fallbacks: ['claude-sonnet-4', 'gemini-neon-high'],
      minRemainingPercent: 15,
    })
    assert.deepEqual(
      replaceFallbackModel('antigravity', replaced, 0, 'gemini-neon-high'),
      replaced,
    )
    assert.deepEqual(
      replaceFallbackModel('antigravity', replaced, 0, 'gemini-helium-high'),
      replaced,
    )
    assert.deepEqual(
      replaceFallbackModel('antigravity', replaced, 5, 'gemini-helium-low'),
      replaced,
    )

    // Move up / down and out-of-bounds no-ops
    const movedDown = moveFallbackModel('antigravity', replaced, 0, 1)
    assert.deepEqual(movedDown.fallbacks, ['gemini-neon-high', 'claude-sonnet-4'])
    assert.equal(movedDown.minRemainingPercent, 15)
    assert.deepEqual(moveFallbackModel('antigravity', replaced, 0, -1), replaced)
    assert.deepEqual(moveFallbackModel('antigravity', movedDown, 1, 1), movedDown)

    const movedUp = moveFallbackModel('antigravity', movedDown, 1, -1)
    assert.deepEqual(movedUp.fallbacks, ['claude-sonnet-4', 'gemini-neon-high'])

    // Removing one keeps remaining fallback and threshold
    const oneLeft = removeFallbackModel('antigravity', movedUp, 0)
    assert.deepEqual(oneLeft, {
      model: 'gemini-helium-high',
      effort: null,
      fallbacks: ['gemini-neon-high'],
      minRemainingPercent: 15,
    })

    // Removing last clears both fallbacks and minRemainingPercent
    const empty = removeFallbackModel('antigravity', oneLeft, 0)
    assert.deepEqual(empty, { model: 'gemini-helium-high', effort: null })
    assert.equal('fallbacks' in empty, false)
    assert.equal('minRemainingPercent' in empty, false)
  })

  test('excludes primary model and duplicates from add and row options', () => {
    const spec = {
      model: 'gemini-helium-high',
      effort: null,
      fallbacks: ['gemini-helium-low', 'legacy-model'],
    }
    const addOpts = buildAddFallbackOptions(antigravityCatalog, spec)
    assert.deepEqual(
      addOpts.map((o) => o.value),
      ['gemini-neon-high', 'claude-sonnet-4'],
    )

    const row0 = buildFallbackRowOptions(antigravityCatalog, spec, 0)
    assert.equal(row0.hasUnknownCurrent, false)
    assert.deepEqual(
      row0.options.map((o) => o.value),
      ['gemini-helium-low', 'gemini-neon-high', 'claude-sonnet-4'],
    )

    const row1 = buildFallbackRowOptions(antigravityCatalog, spec, 1)
    assert.equal(row1.hasUnknownCurrent, true)
    assert.deepEqual(row1.options[0], {
      value: 'legacy-model',
      label: '(current: legacy-model)',
    })
    assert.deepEqual(
      row1.options.map((o) => o.value),
      ['legacy-model', 'gemini-neon-high', 'claude-sonnet-4'],
    )
  })

  test('primary model change removes duplicate fallback and clears threshold when empty', () => {
    const single = {
      model: 'gemini-helium-high',
      effort: null,
      fallbacks: ['gemini-helium-low'],
      minRemainingPercent: 20,
    }
    const becameEmpty = applyPrimaryModelChange('antigravity', single, {
      model: 'gemini-helium-low',
      effort: null,
    })
    assert.deepEqual(becameEmpty, { model: 'gemini-helium-low', effort: null })
    assert.equal('fallbacks' in becameEmpty, false)
    assert.equal('minRemainingPercent' in becameEmpty, false)

    const multi = {
      model: 'gemini-helium-high',
      effort: null,
      fallbacks: ['gemini-helium-low', 'claude-sonnet-4'],
      minRemainingPercent: 5,
    }
    const filtered = applyPrimaryModelChange('antigravity', multi, {
      model: 'gemini-helium-low',
      effort: null,
    })
    assert.deepEqual(filtered, {
      model: 'gemini-helium-low',
      effort: null,
      fallbacks: ['claude-sonnet-4'],
      minRemainingPercent: 5,
    })
  })

  test('handles explicit minRemainingPercent including 5, non-preset integers, and invalid values', () => {
    const base = {
      model: 'gemini-helium-high',
      effort: null,
      fallbacks: ['gemini-helium-low'],
    }
    const explicitFive = setMinRemainingPercent('antigravity', base, 5)
    assert.equal(explicitFive.minRemainingPercent, 5)

    const cleared = setMinRemainingPercent('antigravity', explicitFive, null)
    assert.equal('minRemainingPercent' in cleared, false)

    // Cannot set threshold when fallbacks is empty
    const noFb = setMinRemainingPercent(
      'antigravity',
      { model: 'gemini-helium-high', effort: null },
      10,
    )
    assert.equal('minRemainingPercent' in noFb, false)

    // Invalid numbers are ignored without corrupting valid threshold
    assert.equal(setMinRemainingPercent('antigravity', explicitFive, -1).minRemainingPercent, 5)
    assert.equal(setMinRemainingPercent('antigravity', explicitFive, 101).minRemainingPercent, 5)
    assert.equal(setMinRemainingPercent('antigravity', explicitFive, 12.5).minRemainingPercent, 5)

    const defaultOpts = buildMinRemainingPercentOptions(undefined)
    assert.equal(defaultOpts.value, '5')
    assert.equal(defaultOpts.hasUnknownCurrent, false)
    assert.deepEqual(
      defaultOpts.options.map((o) => o.value),
      ['5', '10', '15', '20', '30', '50'],
    )

    const customOpts = buildMinRemainingPercentOptions(12)
    assert.equal(customOpts.value, '12')
    assert.equal(customOpts.hasUnknownCurrent, true)
    assert.deepEqual(customOpts.options[0], { value: '12', label: '(current: 12%)' })

    const outOfRange = buildMinRemainingPercentOptions(150)
    assert.equal(outOfRange.value, '5')
    assert.equal(outOfRange.hasUnknownCurrent, false)

    const floatOpts = buildMinRemainingPercentOptions(7.5)
    assert.equal(floatOpts.value, '5')
    assert.equal(floatOpts.hasUnknownCurrent, false)
  })

  test('strips fallbacks and threshold from non-antigravity agents and invalid specs', () => {
    const normalizedClaude = normalizeModelSpec('claude', {
      model: 'claude-opus-4',
      effort: 'high',
      fallbacks: ['claude-sonnet-4'],
      minRemainingPercent: 10,
    })
    assert.deepEqual(normalizedClaude, { model: 'claude-opus-4', effort: 'high' })
    assert.equal('fallbacks' in normalizedClaude, false)
    assert.equal('minRemainingPercent' in normalizedClaude, false)

    const normalizedAg = normalizeModelSpec('antigravity', {
      model: 'gemini-helium-high',
      effort: null,
      fallbacks: ['  ', 'gemini-helium-high', 'gemini-helium-low', 'gemini-helium-low', 'claude-sonnet-4'],
      minRemainingPercent: 12.5,
    })
    assert.deepEqual(normalizedAg, {
      model: 'gemini-helium-high',
      effort: null,
      fallbacks: ['gemini-helium-low', 'claude-sonnet-4'],
    })
    assert.equal('minRemainingPercent' in normalizedAg, false)

    const map = normalizeAgentMap({
      claude: {
        model: 'claude-opus-4',
        effort: 'high',
        fallbacks: ['claude-sonnet-4'],
        minRemainingPercent: 10,
      },
      antigravity: {
        model: 'gemini-helium-high',
        effort: null,
        fallbacks: ['gemini-helium-low'],
        minRemainingPercent: 5,
      },
    })
    assert.deepEqual(map, {
      antigravity: {
        model: 'gemini-helium-high',
        effort: null,
        fallbacks: ['gemini-helium-low'],
        minRemainingPercent: 5,
      },
      claude: { model: 'claude-opus-4', effort: 'high' },
    })

    const sha = 'b'.repeat(64)
    assert.deepEqual(buildGlobalPayload(sha, map), {
      target: { kind: 'global_worker_models' },
      expectedSha256: sha,
      agents: map,
    })
    assert.deepEqual(
      buildBotPayload('bot-beta', sha, {
        claude: {
          model: 'claude-opus-4',
          effort: 'high',
          fallbacks: ['claude-sonnet-4'],
          minRemainingPercent: 20,
        },
      }),
      {
        target: { kind: 'bot_worker_models', botDir: 'bot-beta' },
        expectedSha256: sha,
        agents: { claude: { model: 'claude-opus-4', effort: 'high' } },
        deleteWhenEmpty: false,
      },
    )
    assert.deepEqual(
      buildAutomationPayload('bot-beta', 'crazy-diamond', sha, true, {
        default: {
          antigravity: {
            model: 'gemini-helium-high',
            effort: null,
            fallbacks: ['gemini-helium-low'],
            minRemainingPercent: 10,
          },
        },
        by_event: {
          conflict: {
            claude: {
              model: 'claude-opus-4',
              effort: 'high',
              fallbacks: ['claude-sonnet-4'],
              minRemainingPercent: 10,
            },
          },
        },
      }),
      {
        target: { kind: 'automation_worker_models', botDir: 'bot-beta', automation: 'crazy-diamond' },
        expectedSha256: sha,
        workerModels: {
          default: {
            antigravity: {
              model: 'gemini-helium-high',
              effort: null,
              fallbacks: ['gemini-helium-low'],
              minRemainingPercent: 10,
            },
          },
          by_event: {
            conflict: { claude: { model: 'claude-opus-4', effort: 'high' } },
          },
        },
      },
    )
  })

  test('detects dirty state on fallback reorder and threshold changes', () => {
    const base = {
      antigravity: {
        model: 'gemini-helium-high',
        effort: null,
        fallbacks: ['gemini-helium-low', 'claude-sonnet-4'],
        minRemainingPercent: 10,
      },
    }
    const reordered = {
      antigravity: {
        model: 'gemini-helium-high',
        effort: null,
        fallbacks: ['claude-sonnet-4', 'gemini-helium-low'],
        minRemainingPercent: 10,
      },
    }
    const thresholdChanged = {
      antigravity: {
        model: 'gemini-helium-high',
        effort: null,
        fallbacks: ['gemini-helium-low', 'claude-sonnet-4'],
        minRemainingPercent: 20,
      },
    }
    assert.equal(areAgentMapsEqual(base, reordered), false)
    assert.equal(areAgentMapsEqual(base, thresholdChanged), false)
    assert.equal(
      areAgentMapsEqual(
        { antigravity: { model: 'gemini-helium-high', effort: null, fallbacks: ['gemini-helium-low'] } },
        { antigravity: { model: 'gemini-helium-high', effort: null, fallbacks: ['gemini-helium-low'], minRemainingPercent: 5 } },
      ),
      false,
    )
  })

  test('formats fallback summary and global summary with catalog labels', () => {
    assert.equal(formatFallbackSummary({ fallbacks: [] }, antigravityCatalog), null)
    assert.equal(formatFallbackSummary({}, antigravityCatalog), null)
    assert.equal(
      formatFallbackSummary(
        { fallbacks: ['gemini-helium-low', 'unknown-model'] },
        antigravityCatalog,
      ),
      '→ Gemini Helium (Low) → unknown-model (<5%)',
    )
    assert.equal(
      formatFallbackSummary(
        { fallbacks: ['gemini-helium-low', 'claude-sonnet-4'], minRemainingPercent: 15 },
        antigravityCatalog,
      ),
      '→ Gemini Helium (Low) → Claude Sonnet 4 (<15%)',
    )

    assert.equal(
      formatGlobalSummary(
        {
          claude: { model: 'claude-opus-4', effort: 'high' },
          antigravity: {
            model: 'gemini-helium-high',
            effort: null,
            fallbacks: ['gemini-helium-low', 'claude-sonnet-4'],
            minRemainingPercent: 10,
          },
        },
        'unset',
        { antigravity: antigravityCatalog },
      ),
      'antigravity: gemini-helium-high → Gemini Helium (Low) → Claude Sonnet 4 (<10%) · claude: claude-opus-4 / high',
    )
  })
})
