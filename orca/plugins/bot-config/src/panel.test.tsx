import { afterEach, describe, mockHost, mount, test, type TestPanel } from 'orca/testing'
import * as assert from 'node:assert/strict'
import * as panelModule from './panel'
import type { ListHostsOutput, Snapshot } from './protocol.ts'
import { UI } from './ui-text.ts'

let panel: TestPanel | undefined
afterEach(() => panel?.unmount())

const singleHostOutput: ListHostsOutput = {
  hosts: [
    {
      hostId: 'env:env-1',
      label: 'Paired Host',
      isLocal: false,
      transport: 'cli-env',
      environmentId: 'env-1',
      runnerWorkspaceId: 'ws-tk',
      apiScriptPath: '/srv/agent-toolkit/orca/lib/bot_config_api.py',
      hasBotFolder: true,
      hasAgentToolkit: true,
      botWorkspaces: [
        { workspaceId: 'ws-bot-alpha', displayName: 'bot-alpha', dirName: 'bot-alpha' },
        { workspaceId: 'ws-bot-beta', displayName: 'bot-beta', dirName: 'bot-beta' },
      ],
    },
  ],
  selectedHostId: 'env:env-1',
}

const multiHostOutput: ListHostsOutput = {
  hosts: [
    {
      hostId: 'local',
      label: 'local',
      isLocal: true,
      transport: 'host-api',
      runnerWorkspaceId: 'ws-local',
      apiScriptPath: '/local/agent-toolkit/orca/lib/bot_config_api.py',
      hasBotFolder: true,
      hasAgentToolkit: true,
      botWorkspaces: [
        { workspaceId: 'ws-local-bot', displayName: 'bot-local', dirName: 'bot-local' },
      ],
    },
    {
      hostId: 'env:env-1',
      label: 'Paired Host',
      isLocal: false,
      transport: 'cli-env',
      environmentId: 'env-1',
      runnerWorkspaceId: 'ws-remote-tk',
      apiScriptPath: '/srv/agent-toolkit/orca/lib/bot_config_api.py',
      hasBotFolder: true,
      hasAgentToolkit: true,
      botWorkspaces: [
        { workspaceId: 'ws-bot-alpha', displayName: 'bot-alpha', dirName: 'bot-alpha' },
        { workspaceId: 'ws-bot-beta', displayName: 'bot-beta', dirName: 'bot-beta' },
      ],
    },
  ],
  selectedHostId: 'env:env-1',
}

function makeRemoteSnapshot(): Snapshot {
  return {
    ok: true,
    botsRoot: '/srv/bots',
    globalWorkerModels: {
      exists: true,
      path: '/srv/bots/_orca/worker-models.yaml',
      sha256: 'a'.repeat(64),
      raw: '',
      agents: {
        claude: { model: 'claude-opus-4', effort: 'high' },
        antigravity: { model: 'gemini-helium-high', effort: null },
      },
      error: null,
    },
    bots: [
      {
        dirName: 'bot-alpha',
        name: 'bot-alpha',
        agent: 'claude',
        workerModels: {
          exists: false,
          path: '/srv/bots/bot-alpha/config/worker-models.yaml',
          sha256: null,
          raw: '',
          agents: {},
          error: null,
        },
        automations: [
          {
            name: 'crazy-diamond',
            fileName: 'crazy-diamond.yaml',
            path: '/srv/bots/bot-alpha/config/automations/crazy-diamond.yaml',
            sha256: 'b'.repeat(64),
            supportsWorkerModels: true,
            supportsByEvent: true,
            supportedEvents: ['conflict', 'ci_failed', 'comment'],
            workerModels: {
              default: {},
              by_event: {
                conflict: { claude: { model: 'claude-opus-4', effort: 'high' } },
              },
            },
            error: null,
          },
          {
            name: 'harvest',
            fileName: 'harvest.yaml',
            path: '/srv/bots/bot-alpha/config/automations/harvest.yaml',
            sha256: 'c'.repeat(64),
            supportsWorkerModels: false,
            supportsByEvent: false,
            supportedEvents: [],
            workerModels: null,
            error: null,
          },
        ],
        effective: {
          default: {
            agent: 'claude',
            model: 'claude-opus-4',
            effort: 'high',
            source: 'global',
            worker_start_args: ['--agent', 'claude', '--model', 'claude-opus-4', '--effort', 'high'],
          },
          automations: {
            'crazy-diamond': {
              default: {
                agent: 'claude',
                model: 'claude-opus-4',
                effort: 'high',
                source: 'global',
                worker_start_args: [],
              },
            },
          },
        },
      },
      {
        dirName: 'bot-beta',
        name: 'bot-beta',
        agent: 'antigravity',
        workerModels: {
          exists: true,
          path: '/srv/bots/bot-beta/config/worker-models.yaml',
          sha256: 'd'.repeat(64),
          raw: '',
          agents: {
            antigravity: { model: 'gemini-helium-low', effort: null },
          },
          error: null,
        },
        automations: [],
        effective: {
          default: {
            agent: 'antigravity',
            model: 'gemini-helium-low',
            effort: null,
            source: 'bot',
            worker_start_args: ['--agent', 'antigravity', '--model', 'gemini-helium-low'],
          },
          automations: {},
        },
      },
    ],
    catalog: {
      claude: {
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
            id: 'claude-sonnet-4',
            label: 'Claude Sonnet 4',
            isDefault: false,
            efforts: [
              { value: 'medium', label: 'Medium' },
              { value: 'high', label: 'High' },
            ],
            defaultEffort: 'medium',
          },
        ],
      },
      antigravity: {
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
      },
    },
  }
}

function makeLocalSnapshot(bots = ['bot-local']): Snapshot {
  return {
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
    bots: bots.map((name) => ({
      dirName: name,
      name,
      agent: 'claude',
      workerModels: {
        exists: false,
        path: `/local/bots/${name}/config/worker-models.yaml`,
        sha256: null,
        raw: '',
        agents: {},
        error: null,
      },
      automations: [],
      effective: {
        default: {
          agent: 'claude',
          model: 'claude-opus-4',
          effort: 'high',
          source: 'default',
          worker_start_args: [],
        },
        automations: {},
      },
    })),
    catalog: makeRemoteSnapshot().catalog,
  }
}

const REMOVED_SERVER_LABEL = '\u5bfe\u8c61\u30b5\u30fc\u30d0\u30fc'

describe('bot-config panel', () => {
  test('renders single-screen inspector without Tabs or server selector and keeps global defaults collapsed', async () => {
    const host = mockHost({
      results: {
        'workspace.readContext': {
          workspaceId: 'ws-bot-alpha',
          displayName: 'bot-alpha',
          branch: 'main',
          terminals: [],
        },
      },
      requests: {
        'botConfig.listHosts': () => singleHostOutput,
        'botConfig.snapshot': () => makeRemoteSnapshot(),
      },
    })
    panel = await mount(panelModule, { host })

    assert.equal(panel.find({ type: 'Tabs' }), null)
    assert.equal(panel.find({ type: 'Select', label: REMOVED_SERVER_LABEL }), null)
    assert.equal(panel.find({ type: 'Select', label: UI.botSelectLabel }), null)

    const heading = panel.find({ type: 'Heading' })
    assert.ok(heading)
    assert.ok(panel.find({ text: UI.defaultWorkerHeading }))
    assert.ok(panel.find({ text: UI.automationsHeading }))
    assert.ok(panel.find({ text: 'crazy-diamond' }))
    assert.ok(panel.find({ text: 'harvest' }))
    assert.ok(panel.find({ text: UI.automationNoModelConfig }))

    const serializedTree = JSON.stringify(panel.tree())
    const workerIdx = serializedTree.indexOf(UI.defaultWorkerHeading)
    const autoIdx = serializedTree.indexOf(UI.automationsHeading)
    const globalIdx = serializedTree.indexOf(UI.globalSectionTitle)
    assert.ok(workerIdx >= 0 && autoIdx > workerIdx && globalIdx > autoIdx)

    const globalCollapsible = panel.find({ type: 'Collapsible', label: UI.globalSectionTitle })
    assert.ok(globalCollapsible)
    assert.equal(globalCollapsible.props?.open, false)
    assert.equal(
      globalCollapsible.props?.description,
      'antigravity: gemini-helium-high · claude: claude-opus-4 / high',
    )

    assert.equal(panel.find({ role: 'button', text: UI.previewButton }), null)
    assert.equal(panel.find({ role: 'button', text: UI.resetButton }), null)
    assert.equal(panel.find({ role: 'button', text: UI.saveButton }), null)
    assert.deepEqual(panel.warnings, [])
    assert.deepEqual(panel.errors, [])
    assert.deepEqual(panel.refusals, [])
  })

  test('switches bots on same host using cached snapshot without extra requests and fetches on host switch', async () => {
    const requestedHosts: string[] = []
    const host = mockHost({
      results: {
        'workspace.readContext': {
          workspaceId: 'ws-bot-alpha',
          displayName: 'bot-alpha',
          branch: 'main',
          terminals: [],
        },
      },
      requests: {
        'botConfig.listHosts': () => multiHostOutput,
        'botConfig.snapshot': (input) => {
          const hostId = input?.hostId ?? ''
          requestedHosts.push(hostId)
          if (hostId === 'local') {
            return makeLocalSnapshot()
          }
          return makeRemoteSnapshot()
        },
      },
    })
    panel = await mount(panelModule, { host })

    assert.deepEqual(requestedHosts, ['env:env-1'])
    assert.ok(panel.find({ type: 'Heading', text: 'bot-alpha' }))

    await panel.emit('workspace.changed', {
      context: {
        workspaceId: 'ws-bot-beta',
        displayName: 'bot-beta',
        branch: 'main',
        terminals: [],
      },
    })

    assert.deepEqual(requestedHosts, ['env:env-1'])
    assert.ok(panel.find({ type: 'Heading', text: 'bot-beta' }))
    assert.equal(panel.find({ type: 'Select', label: UI.botSelectLabel }), null)
    assert.equal(panel.find({ text: UI.automationsHeading }), null)

    await panel.emit('workspace.changed', {
      context: {
        workspaceId: 'ws-local-bot',
        displayName: 'bot-local',
        branch: 'main',
        terminals: [],
      },
    })

    assert.deepEqual(requestedHosts, ['env:env-1', 'local'])
    assert.ok(panel.find({ type: 'Heading', text: 'bot-local' }))
    assert.deepEqual(panel.warnings, [])
    assert.deepEqual(panel.errors, [])
    assert.deepEqual(panel.refusals, [])
  })

  test('shows bot switcher for non-bot workspace and skips hosts with zero bots', async () => {
    const requestedHosts: string[] = []
    const host = mockHost({
      results: {
        'workspace.readContext': {
          workspaceId: 'ws-normal',
          displayName: 'my-app',
          branch: 'main',
          terminals: [],
        },
      },
      requests: {
        'botConfig.listHosts': () => multiHostOutput,
        'botConfig.snapshot': (input) => {
          const hostId = input?.hostId ?? ''
          requestedHosts.push(hostId)
          if (hostId === 'env:env-1') {
            return makeLocalSnapshot([])
          }
          return makeLocalSnapshot(['bot-local'])
        },
      },
    })
    panel = await mount(panelModule, { host })

    assert.deepEqual(requestedHosts, ['env:env-1', 'local'])
    assert.ok(panel.find({ type: 'Select', label: UI.botSelectLabel }))
    assert.ok(panel.find({ type: 'Heading', text: 'bot-local' }))
  })

  test('shows effort select only for effort-capable agents', async () => {
    const host = mockHost({
      results: {
        'workspace.readContext': {
          workspaceId: 'ws-bot-alpha',
          displayName: 'bot-alpha',
          branch: 'main',
          terminals: [],
        },
      },
      requests: {
        'botConfig.listHosts': () => singleHostOutput,
        'botConfig.snapshot': () => makeRemoteSnapshot(),
      },
    })
    panel = await mount(panelModule, { host })

    await panel.toggle({ type: 'Switch', label: UI.overrideSwitchLabel })
    assert.ok(panel.find({ type: 'Select', label: UI.modelSelectLabel('claude') }))
    assert.ok(panel.find({ type: 'Select', label: UI.effortSelectLabel('claude') }))

    await panel.emit('workspace.changed', {
      context: {
        workspaceId: 'ws-bot-beta',
        displayName: 'bot-beta',
        branch: 'main',
        terminals: [],
      },
    })
    assert.ok(panel.find({ type: 'Select', label: UI.modelSelectLabel('antigravity') }))
    assert.equal(panel.find({ type: 'Select', label: UI.effortSelectLabel('antigravity') }), null)
  })

  test('shows action bar only when dirty, supports reset, and runs diff preview then save', async () => {
    const snapshot = makeRemoteSnapshot()
    let saved = false
    const host = mockHost({
      results: {
        'workspace.readContext': {
          workspaceId: 'ws-bot-alpha',
          displayName: 'bot-alpha',
          branch: 'main',
          terminals: [],
        },
      },
      requests: {
        'botConfig.listHosts': () => singleHostOutput,
        'botConfig.snapshot': () => snapshot,
        'botConfig.preview': () => ({
          ok: true,
          action: 'write',
          path: '/srv/bots/bot-alpha/config/worker-models.yaml',
          target: { kind: 'bot_worker_models', botDir: 'bot-alpha' },
          previousSha256: null,
          nextSha256: 'e'.repeat(64),
          changed: true,
          diff: '--- /dev/null\n+++ b/worker-models.yaml\n@@ -0,0 +1,2 @@\n+claude:\n+  model: claude-opus-4\n',
          content: 'claude:\n  model: claude-opus-4\n  effort: high\n',
        }),
        'botConfig.save': () => {
          saved = true
          return {
            ok: true,
            action: 'write',
            path: '/srv/bots/bot-alpha/config/worker-models.yaml',
            target: { kind: 'bot_worker_models', botDir: 'bot-alpha' },
            previousSha256: null,
            sha256: 'e'.repeat(64),
            changed: true,
            deleted: false,
            diff: '--- /dev/null\n+++ b/worker-models.yaml\n',
            snapshot,
          }
        },
      },
    })
    panel = await mount(panelModule, { host })

    assert.equal(panel.find({ role: 'button', text: UI.previewButton }), null)

    await panel.toggle({ type: 'Switch', label: UI.overrideSwitchLabel })
    assert.ok(panel.find({ role: 'button', text: UI.resetButton }))
    assert.ok(panel.find({ role: 'button', text: UI.previewButton }))

    await panel.press({ role: 'button', text: UI.resetButton })
    assert.equal(panel.find({ role: 'button', text: UI.previewButton }), null)

    await panel.toggle({ type: 'Switch', label: UI.overrideSwitchLabel })
    await panel.press({ role: 'button', text: UI.previewButton })

    const codeView = panel.find({ type: 'CodeView' })
    assert.ok(codeView)
    assert.equal(codeView.props?.language, 'diff')
    assert.equal(codeView.props?.maxHeight, 'sm')
    assert.ok(panel.find({ role: 'button', text: UI.cancelButton }))

    await panel.press({ role: 'button', text: UI.saveButton })
    assert.equal(saved, true)
    assert.ok(panel.find({ text: UI.saveSuccess('/srv/bots/bot-alpha/config/worker-models.yaml', 'write') }))
    assert.equal(panel.find({ type: 'CodeView' }), null)
    assert.deepEqual(panel.warnings, [])
    assert.deepEqual(panel.errors, [])
    assert.deepEqual(panel.refusals, [])
  })

  test('shows conflict callout and clears preview when save returns conflict', async () => {
    const snapshot = makeRemoteSnapshot()
    const host = mockHost({
      results: {
        'workspace.readContext': {
          workspaceId: 'ws-bot-alpha',
          displayName: 'bot-alpha',
          branch: 'main',
          terminals: [],
        },
      },
      requests: {
        'botConfig.listHosts': () => singleHostOutput,
        'botConfig.snapshot': () => snapshot,
        'botConfig.preview': () => ({
          ok: true,
          action: 'write',
          path: '/srv/bots/bot-alpha/config/worker-models.yaml',
          target: { kind: 'bot_worker_models', botDir: 'bot-alpha' },
          previousSha256: null,
          nextSha256: 'e'.repeat(64),
          changed: true,
          diff: '--- a/x\n+++ b/x\n@@ -1 +1 @@\n-old\n+new\n',
          content: 'claude:\n  model: claude-opus-4\n  effort: medium\n',
        }),
        'botConfig.save': () => ({
          ok: false,
          code: 'conflict',
          error: 'file changed on disk',
        }),
      },
    })
    panel = await mount(panelModule, { host })

    await panel.toggle({ type: 'Switch', label: UI.overrideSwitchLabel })
    await panel.press({ role: 'button', text: UI.previewButton })
    assert.ok(panel.find({ type: 'CodeView' }))

    await panel.press({ role: 'button', text: UI.saveButton })
    assert.equal(panel.find({ type: 'CodeView' }), null)
    assert.ok(panel.find({ text: UI.conflictError }))
  })

  test('edits crazy-diamond by_event rows and opens collapsed global defaults', async () => {
    let previewPayload: unknown
    const host = mockHost({
      results: {
        'workspace.readContext': {
          workspaceId: 'ws-bot-alpha',
          displayName: 'bot-alpha',
          branch: 'main',
          terminals: [],
        },
      },
      requests: {
        'botConfig.listHosts': () => singleHostOutput,
        'botConfig.snapshot': () => makeRemoteSnapshot(),
        'botConfig.preview': (input) => {
          previewPayload = input?.payload
          return {
            ok: true,
            action: 'write',
            path: '/srv/bots/bot-alpha/config/automations/crazy-diamond.yaml',
            target: {
              kind: 'automation_worker_models',
              botDir: 'bot-alpha',
              automation: 'crazy-diamond',
            },
            previousSha256: 'b'.repeat(64),
            nextSha256: 'f'.repeat(64),
            changed: true,
            diff: '--- a/crazy-diamond.yaml\n+++ b/crazy-diamond.yaml\n',
            content: '',
          }
        },
      },
    })
    panel = await mount(panelModule, { host })

    assert.ok(panel.find({ type: 'Select', label: UI.eventModelSelectLabel('conflict') }))
    await panel.press({ label: UI.removeEventLabel('conflict') })
    assert.equal(panel.find({ type: 'Select', label: UI.eventModelSelectLabel('conflict') }), null)
    assert.ok(panel.find({ role: 'button', text: UI.previewButton }))

    await panel.select({ type: 'Select', label: UI.addEventSelectLabel }, 'ci_failed')
    await panel.press({ role: 'button', text: UI.addEventButton })
    assert.ok(panel.find({ type: 'Select', label: UI.eventModelSelectLabel('ci_failed') }))

    await panel.press({ role: 'button', text: UI.previewButton })
    assert.deepEqual(previewPayload, {
      target: {
        kind: 'automation_worker_models',
        botDir: 'bot-alpha',
        automation: 'crazy-diamond',
      },
      expectedSha256: 'b'.repeat(64),
      workerModels: {
        default: {},
        by_event: {
          ci_failed: { claude: { model: 'claude-opus-4', effort: 'high' } },
        },
      },
    })

    await panel.press({ role: 'button', text: UI.cancelButton })
    await panel.toggle({ type: 'Collapsible', label: UI.globalSectionTitle })
    assert.equal(panel.find({ type: 'Collapsible', label: UI.globalSectionTitle })?.props?.open, true)
    assert.ok(panel.find({ type: 'Select', label: UI.modelSelectLabel('claude') }))
    assert.ok(panel.find({ type: 'Select', label: UI.modelSelectLabel('antigravity') }))
    assert.equal(panel.find({ type: 'Select', label: UI.effortSelectLabel('antigravity') }), null)
    assert.deepEqual(panel.warnings, [])
    assert.deepEqual(panel.errors, [])
    assert.deepEqual(panel.refusals, [])
  })

  test('shows Skeleton blocks while loading an uncached host after workspace switch', async () => {
    let resolveLocal: ((value: Snapshot) => void) | undefined
    let markStarted: (() => void) | undefined
    const started = new Promise<void>((resolve) => {
      markStarted = resolve
    })
    const host = mockHost({
      results: {
        'workspace.readContext': {
          workspaceId: 'ws-bot-alpha',
          displayName: 'bot-alpha',
          branch: 'main',
          terminals: [],
        },
      },
      requests: {
        'botConfig.listHosts': () => multiHostOutput,
        'botConfig.snapshot': (input) => {
          if (input?.hostId === 'local') {
            markStarted?.()
            return new Promise<Snapshot>((resolve) => {
              resolveLocal = resolve
            })
          }
          return makeRemoteSnapshot()
        },
      },
    })
    panel = await mount(panelModule, { host })

    const switchPromise = panel.emit('workspace.changed', {
      context: {
        workspaceId: 'ws-local-bot',
        displayName: 'bot-local',
        branch: 'main',
        terminals: [],
      },
    })
    await started
    await new Promise<void>((resolve) => setTimeout(resolve, 0))
    assert.ok(panel.findAll({ type: 'Skeleton' }).length >= 2)
    resolveLocal?.(makeLocalSnapshot(['bot-local']))
    await switchPromise
    assert.equal(panel.findAll({ type: 'Skeleton' }).length, 0)
    assert.ok(panel.find({ type: 'Heading', text: 'bot-local' }))
  })

  test('manages antigravity bot fallbacks and hides threshold when empty', async () => {
    let previewPayload: unknown
    const host = mockHost({
      results: {
        'workspace.readContext': {
          workspaceId: 'ws-bot-beta',
          displayName: 'bot-beta',
          branch: 'main',
          terminals: [],
        },
      },
      requests: {
        'botConfig.listHosts': () => singleHostOutput,
        'botConfig.snapshot': () => makeRemoteSnapshot(),
        'botConfig.preview': (input) => {
          previewPayload = input?.payload
          return {
            ok: true,
            action: 'write',
            path: '/srv/bots/bot-beta/config/worker-models.yaml',
            target: { kind: 'bot_worker_models', botDir: 'bot-beta' },
            previousSha256: 'd'.repeat(64),
            nextSha256: 'f'.repeat(64),
            changed: true,
            diff: '--- a/worker-models.yaml\n+++ b/worker-models.yaml\n',
            content: '',
          }
        },
      },
    })
    panel = await mount(panelModule, { host })

    // Threshold select is hidden when fallbacks is empty
    assert.ok(panel.find({ type: 'Select', label: UI.addFallbackSelectLabel('antigravity') }))
    assert.equal(
      panel.find({ type: 'Select', label: UI.minRemainingPercentSelectLabel('antigravity') }),
      null,
    )

    // Add two fallbacks
    await panel.select(
      { type: 'Select', label: UI.addFallbackSelectLabel('antigravity') },
      'gemini-helium-high',
    )
    assert.ok(panel.find({ type: 'Select', label: UI.fallbackModelSelectLabel('antigravity', 1) }))
    assert.ok(
      panel.find({ type: 'Select', label: UI.minRemainingPercentSelectLabel('antigravity') }),
    )
    assert.equal(panel.findAll({ role: 'button', text: '↑' }).length, 0)

    await panel.select(
      { type: 'Select', label: UI.addFallbackSelectLabel('antigravity') },
      'gemini-neon-high',
    )
    assert.ok(panel.find({ type: 'Select', label: UI.fallbackModelSelectLabel('antigravity', 2) }))
    const upButtons = panel.findAll({ role: 'button', text: '↑' })
    const downButtons = panel.findAll({ role: 'button', text: '↓' })
    assert.equal(upButtons.length, 2)
    assert.equal(downButtons.length, 2)
    assert.equal(upButtons[0]?.props?.disabled, true)
    assert.equal(downButtons[1]?.props?.disabled, true)

    // Set minRemainingPercent and preview
    await panel.select(
      { type: 'Select', label: UI.minRemainingPercentSelectLabel('antigravity') },
      '15',
    )
    await panel.press({ role: 'button', text: UI.previewButton })
    assert.deepEqual(previewPayload, {
      target: { kind: 'bot_worker_models', botDir: 'bot-beta' },
      expectedSha256: 'd'.repeat(64),
      agents: {
        antigravity: {
          model: 'gemini-helium-low',
          effort: null,
          fallbacks: ['gemini-helium-high', 'gemini-neon-high'],
          minRemainingPercent: 15,
        },
      },
      deleteWhenEmpty: false,
    })

    // Primary model change removes duplicate fallback automatically
    await panel.press({ role: 'button', text: UI.cancelButton })
    await panel.select(
      { type: 'Select', label: UI.modelSelectLabel('antigravity') },
      'gemini-helium-high',
    )
    assert.equal(
      panel.find({ type: 'Select', label: UI.fallbackModelSelectLabel('antigravity', 2) }),
      null,
    )
    await panel.press({ role: 'button', text: UI.previewButton })
    assert.deepEqual(previewPayload, {
      target: { kind: 'bot_worker_models', botDir: 'bot-beta' },
      expectedSha256: 'd'.repeat(64),
      agents: {
        antigravity: {
          model: 'gemini-helium-high',
          effort: null,
          fallbacks: ['gemini-neon-high'],
          minRemainingPercent: 15,
        },
      },
      deleteWhenEmpty: false,
    })

    // Removing the last fallback hides threshold and omits fallback keys from preview
    await panel.press({ role: 'button', text: UI.cancelButton })
    await panel.press({ label: UI.removeFallbackLabel('antigravity', 1) })
    assert.equal(
      panel.find({ type: 'Select', label: UI.minRemainingPercentSelectLabel('antigravity') }),
      null,
    )
    await panel.press({ role: 'button', text: UI.previewButton })
    assert.deepEqual(previewPayload, {
      target: { kind: 'bot_worker_models', botDir: 'bot-beta' },
      expectedSha256: 'd'.repeat(64),
      agents: {
        antigravity: {
          model: 'gemini-helium-high',
          effort: null,
        },
      },
      deleteWhenEmpty: false,
    })
  })

  test('never renders fallback controls or emits fallback keys for claude', async () => {
    let previewPayload: unknown
    const host = mockHost({
      results: {
        'workspace.readContext': {
          workspaceId: 'ws-bot-alpha',
          displayName: 'bot-alpha',
          branch: 'main',
          terminals: [],
        },
      },
      requests: {
        'botConfig.listHosts': () => singleHostOutput,
        'botConfig.snapshot': () => makeRemoteSnapshot(),
        'botConfig.preview': (input) => {
          previewPayload = input?.payload
          return {
            ok: true,
            action: 'write',
            path: '/srv/bots/bot-alpha/config/worker-models.yaml',
            target: { kind: 'bot_worker_models', botDir: 'bot-alpha' },
            previousSha256: null,
            nextSha256: 'f'.repeat(64),
            changed: true,
            diff: '--- /dev/null\n+++ b/worker-models.yaml\n',
            content: '',
          }
        },
      },
    })
    panel = await mount(panelModule, { host })

    await panel.toggle({ type: 'Switch', label: UI.overrideSwitchLabel })
    assert.equal(panel.find({ type: 'Select', label: UI.addFallbackSelectLabel('claude') }), null)
    assert.equal(
      panel.find({ type: 'Select', label: UI.addFallbackSelectLabel('crazy-diamond conflict') }),
      null,
    )
    assert.equal(
      panel.find({
        type: 'Select',
        label: UI.minRemainingPercentSelectLabel('crazy-diamond conflict'),
      }),
      null,
    )

    await panel.press({ role: 'button', text: UI.previewButton })
    assert.deepEqual(previewPayload, {
      target: { kind: 'bot_worker_models', botDir: 'bot-alpha' },
      expectedSha256: null,
      agents: {
        claude: { model: 'claude-opus-4', effort: 'high' },
      },
      deleteWhenEmpty: false,
    })
  })

  test('displays fallback summaries and supports editing global and automation antigravity fallbacks', async () => {
    const snapshot = makeRemoteSnapshot()
    snapshot.globalWorkerModels.agents.antigravity = {
      model: 'gemini-helium-high',
      effort: null,
      fallbacks: ['gemini-helium-low'],
      minRemainingPercent: 10,
    }
    const beta = snapshot.bots.find((b) => b.dirName === 'bot-beta')
    assert.ok(beta)
    beta.effective.default = {
      agent: 'antigravity',
      model: 'gemini-helium-low',
      effort: null,
      source: 'bot',
      worker_start_args: ['--agent', 'antigravity', '--model', 'gemini-helium-low'],
      fallbacks: ['claude-sonnet-4'],
      minRemainingPercent: 20,
    }
    beta.automations = [
      {
        name: 'crazy-diamond',
        fileName: 'crazy-diamond.yaml',
        path: '/srv/bots/bot-beta/config/automations/crazy-diamond.yaml',
        sha256: 'c'.repeat(64),
        supportsWorkerModels: true,
        supportsByEvent: true,
        supportedEvents: ['conflict', 'ci_failed'],
        workerModels: {
          default: {
            antigravity: {
              model: 'gemini-helium-high',
              effort: null,
              fallbacks: ['gemini-neon-high'],
              minRemainingPercent: 10,
            },
          },
          by_event: {
            conflict: {
              antigravity: {
                model: 'gemini-helium-low',
                effort: null,
                fallbacks: ['claude-sonnet-4'],
              },
            },
          },
        },
        error: null,
      },
    ]
    beta.effective.automations = {
      'crazy-diamond': {
        default: {
          agent: 'antigravity',
          model: 'gemini-helium-high',
          effort: null,
          source: 'override',
          worker_start_args: [],
          fallbacks: ['gemini-neon-high'],
          minRemainingPercent: 10,
        },
      },
    }

    let previewPayload: unknown
    const host = mockHost({
      results: {
        'workspace.readContext': {
          workspaceId: 'ws-bot-beta',
          displayName: 'bot-beta',
          branch: 'main',
          terminals: [],
        },
      },
      requests: {
        'botConfig.listHosts': () => singleHostOutput,
        'botConfig.snapshot': () => snapshot,
        'botConfig.preview': (input) => {
          previewPayload = input?.payload
          return {
            ok: true,
            action: 'write',
            path: '/srv/bots/bot-beta/config/automations/crazy-diamond.yaml',
            target: {
              kind: 'automation_worker_models',
              botDir: 'bot-beta',
              automation: 'crazy-diamond',
            },
            previousSha256: 'c'.repeat(64),
            nextSha256: 'e'.repeat(64),
            changed: true,
            diff: '--- a/crazy-diamond.yaml\n+++ b/crazy-diamond.yaml\n',
            content: '',
          }
        },
      },
    })
    panel = await mount(panelModule, { host })

    assert.ok(panel.find({ text: '→ Claude Sonnet 4 (<20%)' }))
    assert.ok(panel.find({ text: '→ Gemini Neon (High) (<10%)' }))

    const globalCollapsible = panel.find({ type: 'Collapsible', label: UI.globalSectionTitle })
    assert.equal(
      globalCollapsible?.props?.description,
      'antigravity: gemini-helium-high → Gemini Helium (Low) (<10%) · claude: claude-opus-4 / high',
    )

    // Automation default and by_event fallback controls are rendered
    assert.ok(
      panel.find({ type: 'Select', label: UI.fallbackModelSelectLabel('crazy-diamond default', 1) }),
    )
    assert.ok(
      panel.find({
        type: 'Select',
        label: UI.fallbackModelSelectLabel('crazy-diamond conflict', 1),
      }),
    )

    await panel.select(
      { type: 'Select', label: UI.minRemainingPercentSelectLabel('crazy-diamond conflict') },
      '30',
    )
    await panel.press({ role: 'button', text: UI.previewButton })
    assert.deepEqual(previewPayload, {
      target: {
        kind: 'automation_worker_models',
        botDir: 'bot-beta',
        automation: 'crazy-diamond',
      },
      expectedSha256: 'c'.repeat(64),
      workerModels: {
        default: {
          antigravity: {
            model: 'gemini-helium-high',
            effort: null,
            fallbacks: ['gemini-neon-high'],
            minRemainingPercent: 10,
          },
        },
        by_event: {
          conflict: {
            antigravity: {
              model: 'gemini-helium-low',
              effort: null,
              fallbacks: ['claude-sonnet-4'],
              minRemainingPercent: 30,
            },
          },
        },
      },
    })

    // Global defaults section exposes antigravity fallback controls when opened
    await panel.press({ role: 'button', text: UI.cancelButton })
    await panel.toggle({ type: 'Collapsible', label: UI.globalSectionTitle })
    const globalScope = `${UI.globalSectionTitle} antigravity`
    assert.ok(panel.find({ type: 'Select', label: UI.fallbackModelSelectLabel(globalScope, 1) }))
    assert.ok(panel.find({ type: 'Select', label: UI.minRemainingPercentSelectLabel(globalScope) }))
  })
})
