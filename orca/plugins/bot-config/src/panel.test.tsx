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
      hostId: 'local',
      label: 'local',
      isLocal: true,
      transport: 'host-api',
      runnerWorkspaceId: 'ws-1',
      apiScriptPath: '/work/agent-toolkit/orca/lib/bot_config_api.py',
      hasBotFolder: true,
      hasAgentToolkit: true,
    },
  ],
  selectedHostId: 'local',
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
      hasBotFolder: false,
      hasAgentToolkit: true,
    },
    {
      hostId: 'ssh:box',
      label: 'ssh:box',
      isLocal: false,
      transport: 'host-api',
      runnerWorkspaceId: 'ws-bot',
      apiScriptPath: '/remote/agent-toolkit/orca/lib/bot_config_api.py',
      hasBotFolder: true,
      hasAgentToolkit: true,
    },
  ],
  selectedHostId: 'ssh:box',
}

const pairedHostOutput: ListHostsOutput = {
  hosts: [
    {
      hostId: 'local',
      label: 'local',
      isLocal: true,
      transport: 'host-api',
      runnerWorkspaceId: 'ws-local',
      apiScriptPath: '/local/agent-toolkit/orca/lib/bot_config_api.py',
      hasBotFolder: false,
      hasAgentToolkit: true,
    },
    {
      hostId: 'env:env-1',
      label: 'Paired Host',
      isLocal: false,
      transport: 'cli-env',
      environmentId: 'env-1',
      runnerWorkspaceId: 'r-tk::/srv/agent-toolkit',
      apiScriptPath: '/srv/agent-toolkit/orca/lib/bot_config_api.py',
      hasBotFolder: true,
      hasAgentToolkit: true,
    },
  ],
  selectedHostId: 'env:env-1',
}

function makeSnapshot(): Snapshot {
  return {
    ok: true,
    botsRoot: '/work/bots',
    globalWorkerModels: {
      exists: true,
      path: '/work/bots/_orca/worker-models.yaml',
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
        dirName: 'alpha',
        name: 'Alpha',
        agent: 'claude',
        workerModels: {
          exists: false,
          path: '/work/bots/alpha/config/worker-models.yaml',
          sha256: null,
          raw: '',
          agents: {},
          error: null,
        },
        automations: [
          {
            name: 'crazy-diamond',
            fileName: 'crazy-diamond.yaml',
            path: '/work/bots/alpha/config/automations/crazy-diamond.yaml',
            sha256: 'b'.repeat(64),
            supportsWorkerModels: true,
            supportsByEvent: true,
            supportedEvents: ['conflict', 'ci_failed', 'comment'],
            workerModels: { default: {}, by_event: {} },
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
        ],
      },
    },
  }
}

const REMOVED_WORKSPACE_LABEL = '\u5b9f\u884c\u30ef\u30fc\u30af\u30b9\u30da\u30fc\u30b9'

describe('bot-config panel', () => {
  test('hides server and workspace selectors when only one host exists', async () => {
    const host = mockHost({
      requests: {
        'botConfig.listHosts': () => singleHostOutput,
        'botConfig.snapshot': () => makeSnapshot(),
      },
    })
    panel = await mount(panelModule, { host })

    assert.equal(panel.find({ type: 'Select', label: UI.hostLabel }), null)
    assert.equal(panel.find({ type: 'Select', label: REMOVED_WORKSPACE_LABEL }), null)
  })

  test('shows server selector with auto-selected remote host when multiple hosts exist', async () => {
    let requestedHostId: string | undefined
    const host = mockHost({
      requests: {
        'botConfig.listHosts': () => multiHostOutput,
        'botConfig.snapshot': (input) => {
          requestedHostId = input?.hostId
          return makeSnapshot()
        },
      },
    })
    panel = await mount(panelModule, { host })

    assert.ok(panel.find({ type: 'Select', label: UI.hostLabel }))
    assert.equal(requestedHostId, 'ssh:box')
    assert.equal(panel.find({ type: 'Select', label: REMOVED_WORKSPACE_LABEL }), null)
  })

  test('displays paired environment label and auto-selects env host when local has no bot folder', async () => {
    let requestedHostId: string | undefined
    const host = mockHost({
      requests: {
        'botConfig.listHosts': () => pairedHostOutput,
        'botConfig.snapshot': (input) => {
          requestedHostId = input?.hostId
          return makeSnapshot()
        },
      },
    })
    panel = await mount(panelModule, { host })

    const select = panel.find({ type: 'Select', label: UI.hostLabel })
    assert.ok(select)
    assert.equal(requestedHostId, 'env:env-1')
    assert.equal(select.props?.value, 'env:env-1')
    const options = Array.isArray(select.props?.options) ? select.props.options : []
    assert.deepEqual(options, [
      { value: 'local', label: UI.localHostLabel },
      { value: 'env:env-1', label: 'Paired Host' },
    ])
  })

  test('renders model and effort selects for claude and model-only for antigravity', async () => {
    const host = mockHost({
      requests: {
        'botConfig.listHosts': () => singleHostOutput,
        'botConfig.snapshot': () => makeSnapshot(),
      },
    })
    panel = await mount(panelModule, { host })

    assert.ok(panel.find({ type: 'Select', label: UI.modelSelectLabel('claude') }))
    assert.ok(panel.find({ type: 'Select', label: UI.effortSelectLabel('claude') }))
    assert.ok(panel.find({ type: 'Select', label: UI.modelSelectLabel('antigravity') }))
    assert.equal(panel.find({ type: 'Select', label: UI.effortSelectLabel('antigravity') }), null)
    assert.deepEqual(panel.warnings, [])
    assert.deepEqual(panel.errors, [])
    assert.deepEqual(panel.refusals, [])
  })

  test('shows conflict callout when backend returns conflict', async () => {
    const host = mockHost({
      requests: {
        'botConfig.listHosts': () => singleHostOutput,
        'botConfig.snapshot': () => ({
          ok: false,
          code: 'conflict',
          error: 'file changed on disk',
        }),
      },
    })
    panel = await mount(panelModule, { host })

    assert.ok(panel.find({ text: UI.conflictError }))
    assert.deepEqual(panel.errors, [])
  })

  test('runs preview then save flow and refreshes snapshot', async () => {
    const snapshot = makeSnapshot()
    let saved = false
    const host = mockHost({
      requests: {
        'botConfig.listHosts': () => singleHostOutput,
        'botConfig.snapshot': () => snapshot,
        'botConfig.preview': () => ({
          ok: true,
          action: 'write',
          path: '/work/bots/_orca/worker-models.yaml',
          target: { kind: 'global_worker_models' },
          previousSha256: 'a'.repeat(64),
          nextSha256: 'c'.repeat(64),
          changed: true,
          diff: '--- a/x\n+++ b/x\n@@ -1 +1 @@\n-old\n+new\n',
          content: 'claude:\n  model: claude-opus-4\n  effort: medium\n',
        }),
        'botConfig.save': () => {
          saved = true
          return {
            ok: true,
            action: 'write',
            path: '/work/bots/_orca/worker-models.yaml',
            target: { kind: 'global_worker_models' },
            previousSha256: 'a'.repeat(64),
            sha256: 'c'.repeat(64),
            changed: true,
            deleted: false,
            diff: '--- a/x\n+++ b/x\n@@ -1 +1 @@\n-old\n+new\n',
            snapshot,
          }
        },
      },
    })
    panel = await mount(panelModule, { host })

    const previewButtons = panel.findAll({ role: 'button', text: UI.previewButton })
    assert.ok(previewButtons.length >= 1)
    await panel.press({ role: 'button', text: UI.previewButton })
    assert.ok(panel.find({ type: 'Card', label: UI.previewTitle }))

    await panel.press({ role: 'button', text: UI.saveButton })
    assert.equal(saved, true)
    assert.ok(panel.find({ text: UI.saveSuccess('/work/bots/_orca/worker-models.yaml', 'write') }))
    assert.deepEqual(panel.warnings, [])
    assert.deepEqual(panel.errors, [])
    assert.deepEqual(panel.refusals, [])
  })

  test('clears preview card when save returns conflict', async () => {
    const snapshot = makeSnapshot()
    const host = mockHost({
      requests: {
        'botConfig.listHosts': () => singleHostOutput,
        'botConfig.snapshot': () => snapshot,
        'botConfig.preview': () => ({
          ok: true,
          action: 'write',
          path: '/work/bots/_orca/worker-models.yaml',
          target: { kind: 'global_worker_models' },
          previousSha256: 'a'.repeat(64),
          nextSha256: 'c'.repeat(64),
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

    await panel.press({ role: 'button', text: UI.previewButton })
    assert.ok(panel.find({ type: 'Card', label: UI.previewTitle }))

    await panel.press({ role: 'button', text: UI.saveButton })
    assert.equal(panel.find({ type: 'Card', label: UI.previewTitle }), null)
    assert.ok(panel.find({ text: UI.conflictError }))
  })

  test('shows loading spinner while reload snapshot is pending', async () => {
    let calls = 0
    let resolveReload: ((value: Snapshot) => void) | undefined
    let markStarted: (() => void) | undefined
    const started = new Promise<void>((resolve) => {
      markStarted = resolve
    })
    const host = mockHost({
      requests: {
        'botConfig.listHosts': () => singleHostOutput,
        'botConfig.snapshot': () => {
          calls += 1
          if (calls === 1) {
            return makeSnapshot()
          }
          markStarted?.()
          return new Promise<Snapshot>((resolve) => {
            resolveReload = resolve
          })
        },
      },
    })
    panel = await mount(panelModule, { host })
    const reloadPromise = panel.press({ label: UI.reload })
    await started
    await new Promise<void>((resolve) => setTimeout(resolve, 0))
    assert.ok(panel.find({ text: UI.loadingSnapshot }))
    assert.ok(panel.find({ label: UI.loadingSnapshot }))
    resolveReload?.(makeSnapshot())
    await reloadPromise
    assert.equal(panel.find({ text: UI.loadingSnapshot }), null)
    assert.ok(panel.find({ type: 'Select', label: UI.modelSelectLabel('claude') }))
  })
})
