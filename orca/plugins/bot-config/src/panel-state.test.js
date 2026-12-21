import { describe, test } from 'node:test'
import * as assert from 'node:assert/strict'
import {
  EFFORT_UNSET_VALUE,
  formatAgentDisplayName,
} from './domain.js'
import {
  addModalFallback,
  apiErrorToPanelError,
  availableAgentsFor,
  beginModalSave,
  buildDeleteRowPayload,
  buildModalSavePayload,
  buildViewSections,
  closeModal,
  contextKey,
  failModalSave,
  getModalEffortState,
  getModalFallbackState,
  getModalModelList,
  hostDisplayLabel,
  moveModalFallback,
  openAddAutomationModal,
  openAddBotModal,
  openAddServerModal,
  openEditModal,
  removeModalFallback,
  replaceModalFallback,
  resolveContextAction,
  resolveSelectedBot,
  selectModalModel,
  setModalAgent,
  setModalEffort,
  setModalMinRemainingPercent,
  setModalScope,
  setModalSearch,
} from './panel-state.js'
import { UI } from './ui-text.js'

const SHA_GLOBAL = 'a'.repeat(64)
const SHA_BOT = 'b'.repeat(64)
const SHA_CD = 'c'.repeat(64)
const SHA_AERO = 'd'.repeat(64)

function makeCatalog() {
  return {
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
          efforts: [],
          defaultEffort: null,
        },
      ],
    },
    codex: {
      ok: true,
      supportsEffort: true,
      models: [
        {
          id: 'gpt-5-codex',
          label: 'GPT-5 Codex',
          isDefault: true,
          efforts: [
            { value: 'low', label: 'Low' },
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
      ],
    },
  }
}

function makeSnapshot(overrides = {}) {
  return {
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
        automations: [],
        effective: { default: { agent: 'claude', model: null, effort: null, source: 'default', worker_start_args: [] }, automations: {} },
      },
    ],
    catalog: makeCatalog(),
    ...overrides,
  }
}

function makeHosts() {
  return [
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
        { workspaceId: 'ws-alpha', displayName: 'bot-alpha', dirName: 'bot-alpha' },
        { workspaceId: 'ws-beta', displayName: 'bot-beta', dirName: 'bot-beta' },
      ],
    },
    {
      hostId: 'local',
      label: 'local',
      isLocal: true,
      transport: 'host-api',
      runnerWorkspaceId: 'ws-local',
      apiScriptPath: null,
      hasBotFolder: false,
      hasAgentToolkit: false,
      botWorkspaces: [],
    },
  ]
}

describe('buildViewSections', () => {
  test('renders empty server and bot row lists without dummy entries and hides empty automations', () => {
    const snap = makeSnapshot()
    const sections = buildViewSections(snap, snap.bots[0])

    assert.equal(sections.server.title, UI.serverSectionTitle)
    assert.deepEqual(sections.server.rows, [])
    assert.deepEqual(sections.server.addableAgents, ['claude', 'codex', 'antigravity'])
    assert.equal(sections.server.canAdd, true)

    assert.equal(sections.bot.title, UI.botSectionTitle)
    assert.deepEqual(sections.bot.rows, [])
    assert.deepEqual(sections.bot.addableAgents, ['claude', 'codex', 'antigravity'])
    assert.equal(sections.bot.canAdd, true)

    assert.equal(sections.automations, null)
  })

  test('populates configured server, bot, and automation rows in stable order', () => {
    const snap = makeSnapshot({
      globalWorkerModels: {
        exists: true,
        path: '/srv/bots/_orca/worker-models.yaml',
        sha256: SHA_GLOBAL,
        raw: '',
        agents: {
          antigravity: {
            model: 'gemini-helium-high',
            effort: null,
            fallbacks: ['gemini-helium-low'],
            minRemainingPercent: 10,
          },
          claude: { model: 'claude-opus-4', effort: 'high' },
        },
        error: null,
      },
      bots: [
        {
          dirName: 'bot-alpha',
          name: 'bot-alpha',
          agent: 'claude',
          workerModels: {
            exists: true,
            path: '/srv/bots/bot-alpha/config/worker-models.yaml',
            sha256: SHA_BOT,
            raw: '',
            agents: {
              codex: { model: 'gpt-5-codex', effort: 'low' },
            },
            error: null,
          },
          automations: [
            {
              name: 'crazy-diamond',
              fileName: 'crazy-diamond.yaml',
              path: '/srv/bots/bot-alpha/config/automations/crazy-diamond.yaml',
              sha256: SHA_CD,
              supportsWorkerModels: true,
              supportsByEvent: true,
              supportedEvents: ['conflict', 'ci_failed'],
              workerModels: {
                default: { claude: { model: 'claude-opus-4', effort: 'medium' } },
                by_event: {
                  conflict: { antigravity: { model: 'gemini-helium-high', effort: null } },
                },
              },
              error: null,
            },
            {
              name: 'aerosmith',
              fileName: 'aerosmith.yaml',
              path: '/srv/bots/bot-alpha/config/automations/aerosmith.yaml',
              sha256: SHA_AERO,
              supportsWorkerModels: true,
              supportsByEvent: false,
              supportedEvents: [],
              workerModels: null,
              error: null,
            },
            {
              name: 'harvest',
              fileName: 'harvest.yaml',
              path: '/srv/bots/bot-alpha/config/automations/harvest.yaml',
              sha256: 'e'.repeat(64),
              supportsWorkerModels: false,
              supportsByEvent: false,
              supportedEvents: [],
              workerModels: null,
              error: null,
            },
          ],
          effective: { default: { agent: 'claude', model: null, effort: null, source: 'default', worker_start_args: [] }, automations: {} },
        },
      ],
    })

    const sections = buildViewSections(snap, snap.bots[0])
    assert.deepEqual(
      sections.server.rows.map((r) => ({ agent: r.agent, label: r.label, value: r.valueText, fallback: r.fallbackSummary })),
      [
        {
          agent: 'claude',
          label: UI.workerRowLabel('Claude'),
          value: 'Claude Opus 4 / High',
          fallback: null,
        },
        {
          agent: 'antigravity',
          label: UI.workerRowLabel('Antigravity'),
          value: 'Gemini Helium (High)',
          fallback: '→ Gemini Helium (Low) (<10%)',
        },
      ],
    )
    assert.deepEqual(sections.server.addableAgents, ['codex'])

    assert.deepEqual(
      sections.bot.rows.map((r) => ({ agent: r.agent, value: r.valueText })),
      [{ agent: 'codex', value: 'GPT-5 Codex / Low' }],
    )
    assert.deepEqual(sections.bot.addableAgents, ['claude', 'antigravity'])

    assert.ok(sections.automations)
    assert.equal(sections.automations.supported.length, 2)
    assert.equal(sections.automations.unsupported.length, 1)
    assert.equal(sections.automations.unsupported[0].name, 'harvest')
    assert.equal(sections.automations.unsupported[0].label, UI.automationNoModelConfig)

    const cd = sections.automations.supported[0]
    assert.equal(cd.rows.length, 2)
    assert.equal(cd.rows[0].target.scope, 'default')
    assert.equal(cd.rows[0].label, `${UI.automationDefaultLabel} · Claude`)
    assert.equal(cd.rows[1].target.scope, 'conflict')
    assert.equal(cd.rows[1].label, 'conflict · Antigravity')
    assert.deepEqual(
      cd.scopeOptions.map((o) => ({ scope: o.scope, agents: o.addableAgents })),
      [
        { scope: 'default', agents: ['codex', 'antigravity'] },
        { scope: 'conflict', agents: ['claude', 'codex'] },
        { scope: 'ci_failed', agents: ['claude', 'codex', 'antigravity'] },
      ],
    )

    const aero = sections.automations.supported[1]
    assert.deepEqual(aero.rows, [])
    assert.equal(aero.canAdd, true)
    assert.deepEqual(
      aero.scopeOptions.map((o) => o.scope),
      ['default'],
    )
  })

  test('disables add when all known agents are configured and includes custom agents', () => {
    const snap = makeSnapshot({
      globalWorkerModels: {
        exists: true,
        path: '/srv/bots/_orca/worker-models.yaml',
        sha256: SHA_GLOBAL,
        raw: '',
        agents: {
          claude: { model: 'claude-opus-4', effort: 'high' },
          codex: { model: 'gpt-5-codex', effort: 'high' },
          antigravity: { model: 'gemini-helium-high', effort: null },
        },
        error: null,
      },
    })
    assert.deepEqual(availableAgentsFor(snap), ['claude', 'codex', 'antigravity'])
    const sections = buildViewSections(snap, snap.bots[0])
    assert.equal(sections.server.canAdd, false)
    assert.deepEqual(sections.server.addableAgents, [])
    assert.equal(formatAgentDisplayName('custom-agent'), 'custom-agent')
  })
})

describe('buildDeleteRowPayload', () => {
  test('sets deleteWhenEmpty true when deleting the last bot override row and false when others remain', () => {
    const singleBotSnap = makeSnapshot({
      bots: [
        {
          dirName: 'bot-alpha',
          name: 'bot-alpha',
          agent: 'claude',
          workerModels: {
            exists: true,
            path: '/srv/bots/bot-alpha/config/worker-models.yaml',
            sha256: SHA_BOT,
            raw: '',
            agents: { claude: { model: 'claude-opus-4', effort: 'high' } },
            error: null,
          },
          automations: [],
          effective: { default: { agent: 'claude', model: null, effort: null, source: 'default', worker_start_args: [] }, automations: {} },
        },
      ],
    })
    assert.deepEqual(
      buildDeleteRowPayload(singleBotSnap, singleBotSnap.bots[0], {
        kind: 'bot',
        botDir: 'bot-alpha',
        agent: 'claude',
      }),
      {
        target: { kind: 'bot_worker_models', botDir: 'bot-alpha' },
        expectedSha256: SHA_BOT,
        agents: {},
        deleteWhenEmpty: true,
      },
    )

    const multiBotSnap = makeSnapshot({
      bots: [
        {
          dirName: 'bot-alpha',
          name: 'bot-alpha',
          agent: 'claude',
          workerModels: {
            exists: true,
            path: '/srv/bots/bot-alpha/config/worker-models.yaml',
            sha256: SHA_BOT,
            raw: '',
            agents: {
              claude: { model: 'claude-opus-4', effort: 'high' },
              codex: { model: 'gpt-5-codex', effort: 'low' },
            },
            error: null,
          },
          automations: [],
          effective: { default: { agent: 'claude', model: null, effort: null, source: 'default', worker_start_args: [] }, automations: {} },
        },
      ],
    })
    assert.deepEqual(
      buildDeleteRowPayload(multiBotSnap, multiBotSnap.bots[0], {
        kind: 'bot',
        botDir: 'bot-alpha',
        agent: 'claude',
      }),
      {
        target: { kind: 'bot_worker_models', botDir: 'bot-alpha' },
        expectedSha256: SHA_BOT,
        agents: { codex: { model: 'gpt-5-codex', effort: 'low' } },
        deleteWhenEmpty: false,
      },
    )
  })

  test('removes automation row and sends workerModels null when automation becomes empty', () => {
    const snap = makeSnapshot({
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
              sha256: SHA_CD,
              supportsWorkerModels: true,
              supportsByEvent: true,
              supportedEvents: ['conflict'],
              workerModels: {
                default: {},
                by_event: {
                  conflict: { claude: { model: 'claude-opus-4', effort: 'high' } },
                },
              },
              error: null,
            },
          ],
          effective: { default: { agent: 'claude', model: null, effort: null, source: 'default', worker_start_args: [] }, automations: {} },
        },
      ],
    })
    assert.deepEqual(
      buildDeleteRowPayload(snap, snap.bots[0], {
        kind: 'automation',
        botDir: 'bot-alpha',
        automationName: 'crazy-diamond',
        scope: 'conflict',
        agent: 'claude',
      }),
      {
        target: { kind: 'automation_worker_models', botDir: 'bot-alpha', automation: 'crazy-diamond' },
        expectedSha256: SHA_CD,
        workerModels: null,
      },
    )
  })

  test('deletes global row with optimistic sha256', () => {
    const snap = makeSnapshot({
      globalWorkerModels: {
        exists: true,
        path: '/srv/bots/_orca/worker-models.yaml',
        sha256: SHA_GLOBAL,
        raw: '',
        agents: {
          claude: { model: 'claude-opus-4', effort: 'high' },
          codex: { model: 'gpt-5-codex', effort: 'high' },
        },
        error: null,
      },
    })
    assert.deepEqual(
      buildDeleteRowPayload(snap, snap.bots[0], { kind: 'global', agent: 'claude' }),
      {
        target: { kind: 'global_worker_models' },
        expectedSha256: SHA_GLOBAL,
        agents: { codex: { model: 'gpt-5-codex', effort: 'high' } },
      },
    )
  })
})

describe('modal state machine', () => {
  test('filters models by label or id and pins out-of-catalog current model first', () => {
    const snap = makeSnapshot()
    let modal = openEditModal(snap, {
      key: 'global:claude',
      target: { kind: 'global', agent: 'claude' },
      label: UI.workerRowLabel('Claude'),
      agent: 'claude',
      spec: { model: 'legacy-claude-3', effort: 'high' },
    })

    const initialList = getModalModelList(modal, snap)
    assert.equal(initialList.items[0].id, 'legacy-claude-3')
    assert.equal(initialList.items[0].isUnknown, true)
    assert.equal(initialList.items[0].selected, true)
    assert.equal(initialList.items[1].id, 'claude-opus-4')
    assert.equal(initialList.items[1].isDefault, true)

    modal = setModalSearch(modal, 'sonnet')
    const byLabel = getModalModelList(modal, snap)
    assert.deepEqual(
      byLabel.items.map((item) => item.id),
      ['claude-sonnet-4'],
    )

    modal = setModalSearch(modal, 'OPUS-4')
    const byId = getModalModelList(modal, snap)
    assert.deepEqual(
      byId.items.map((item) => item.id),
      ['claude-opus-4'],
    )
  })

  test('shows effort only when supportsEffort is true and selected model has efforts', () => {
    const snap = makeSnapshot()
    let claudeModal = openAddServerModal(snap, ['claude', 'antigravity'])
    assert.equal(getModalEffortState(claudeModal, snap).visible, true)

    claudeModal = selectModalModel(claudeModal, snap, 'claude-sonnet-4')
    assert.equal(claudeModal.spec.effort, null)
    assert.equal(getModalEffortState(claudeModal, snap).visible, false)

    claudeModal = selectModalModel(claudeModal, snap, 'claude-opus-4')
    assert.equal(getModalEffortState(claudeModal, snap).visible, true)
    claudeModal = setModalEffort(claudeModal, EFFORT_UNSET_VALUE)
    assert.equal(claudeModal.spec.effort, null)

    const agModal = setModalAgent(claudeModal, snap, 'antigravity')
    assert.equal(agModal.agent, 'antigravity')
    assert.equal(getModalEffortState(agModal, snap).visible, false)
  })

  test('manages antigravity fallbacks, reordering, threshold, and primary duplicate removal', () => {
    const snap = makeSnapshot()
    let modal = openAddBotModal(snap, snap.bots[0], ['antigravity', 'codex'])
    assert.equal(modal.agent, 'antigravity')
    assert.equal(getModalFallbackState(modal, snap).visible, true)
    assert.equal(getModalFallbackState(modal, snap).threshold, null)

    modal = addModalFallback(modal, 'gemini-helium-low')
    modal = addModalFallback(modal, 'gemini-neon-high')
    assert.deepEqual(modal.spec.fallbacks, ['gemini-helium-low', 'gemini-neon-high'])
    assert.equal(getModalFallbackState(modal, snap).addOptions.length, 0)

    modal = moveModalFallback(modal, 1, -1)
    assert.deepEqual(modal.spec.fallbacks, ['gemini-neon-high', 'gemini-helium-low'])

    modal = replaceModalFallback(modal, 0, 'gemini-helium-low')
    assert.deepEqual(modal.spec.fallbacks, ['gemini-neon-high', 'gemini-helium-low'])

    modal = setModalMinRemainingPercent(modal, '20')
    assert.equal(modal.spec.minRemainingPercent, 20)

    modal = selectModalModel(modal, snap, 'gemini-neon-high')
    assert.deepEqual(modal.spec.fallbacks, ['gemini-helium-low'])
    assert.equal(modal.spec.minRemainingPercent, 20)

    modal = removeModalFallback(modal, 0)
    assert.equal('fallbacks' in modal.spec, false)
    assert.equal('minRemainingPercent' in modal.spec, false)

    const payload = buildModalSavePayload(modal, snap, snap.bots[0])
    assert.deepEqual(payload, {
      target: { kind: 'bot_worker_models', botDir: 'bot-alpha' },
      expectedSha256: null,
      agents: { antigravity: { model: 'gemini-neon-high', effort: null } },
      deleteWhenEmpty: false,
    })
  })

  test('guards close, edits, and keeps modal open with error while saving or after failure', () => {
    const snap = makeSnapshot()
    let modal = openAddServerModal(snap, ['claude'])
    modal = beginModalSave(modal)
    assert.equal(modal.saving, true)
    assert.equal(closeModal(modal), modal)
    assert.equal(setModalSearch(modal, 'opus'), modal)
    assert.equal(selectModalModel(modal, snap, 'claude-sonnet-4'), modal)

    const conflictErr = apiErrorToPanelError({ ok: false, code: 'conflict', error: 'changed' })
    assert.deepEqual(conflictErr, { kind: 'conflict', message: UI.conflictError })
    modal = failModalSave(modal, conflictErr)
    assert.equal(modal.saving, false)
    assert.deepEqual(modal.error, conflictErr)
    assert.equal(closeModal(modal), null)
  })

  test('switches scope and agent when adding automation overrides', () => {
    const snap = makeSnapshot({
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
              sha256: SHA_CD,
              supportsWorkerModels: true,
              supportsByEvent: true,
              supportedEvents: ['conflict', 'ci_failed'],
              workerModels: null,
              error: null,
            },
          ],
          effective: { default: { agent: 'claude', model: null, effort: null, source: 'default', worker_start_args: [] }, automations: {} },
        },
      ],
    })
    const sections = buildViewSections(snap, snap.bots[0])
    const cd = sections.automations.supported[0]
    let modal = openAddAutomationModal(snap, snap.bots[0], 'crazy-diamond', cd.scopeOptions)
    assert.equal(modal.scope, 'default')
    assert.equal(modal.agent, 'claude')

    modal = setModalScope(modal, snap, snap.bots[0], 'conflict')
    assert.equal(modal.scope, 'conflict')
    assert.equal(modal.agent, 'claude')

    const payload = buildModalSavePayload(modal, snap, snap.bots[0])
    assert.deepEqual(payload, {
      target: { kind: 'automation_worker_models', botDir: 'bot-alpha', automation: 'crazy-diamond' },
      expectedSha256: SHA_CD,
      workerModels: {
        default: {},
        by_event: {
          conflict: { claude: { model: 'claude-opus-4', effort: 'high' } },
        },
      },
    })
  })
})

describe('workspace.changed context and cache resolution', () => {
  test('reuses cached snapshot when switching between bots on the same host', () => {
    const hosts = makeHosts()
    const snap = makeSnapshot({
      bots: [
        { dirName: 'bot-alpha', name: 'bot-alpha', agent: 'claude', workerModels: { exists: false, path: '', sha256: null, raw: '', agents: {}, error: null }, automations: [], effective: { default: { error: 'x' }, automations: {} } },
        { dirName: 'bot-beta', name: 'bot-beta', agent: 'antigravity', workerModels: { exists: false, path: '', sha256: null, raw: '', agents: {}, error: null }, automations: [], effective: { default: { error: 'x' }, automations: {} } },
      ],
    })
    const cache = { 'env:env-1': snap }

    assert.deepEqual(
      resolveContextAction(
        hosts,
        { workspaceId: 'ws-beta', displayName: 'bot-beta', branch: 'main' },
        'env:env-1',
        cache,
      ),
      {
        kind: 'reuse-bot',
        hostId: 'env:env-1',
        botDir: 'bot-beta',
        isBotContext: true,
      },
    )

    assert.deepEqual(
      resolveContextAction(
        hosts,
        { workspaceId: 'ws-beta', displayName: 'bot-beta', branch: 'main' },
        'local',
        cache,
      ),
      {
        kind: 'fetch-bot',
        hostId: 'env:env-1',
        botHint: { dirName: 'bot-beta', displayName: 'bot-beta' },
        isBotContext: true,
      },
    )

    assert.deepEqual(
      resolveContextAction(
        hosts,
        { workspaceId: 'ws-app', displayName: 'app', branch: 'main' },
        'env:env-1',
        cache,
      ),
      {
        kind: 'keep-current',
        isBotContext: false,
      },
    )

    assert.deepEqual(
      resolveContextAction(
        hosts,
        { workspaceId: 'ws-app', displayName: 'app', branch: 'main' },
        '',
        {},
      ),
      {
        kind: 'fetch-fallback',
        hostId: 'env:env-1',
        nonBotSearch: true,
        isBotContext: false,
      },
    )

    assert.equal(hostDisplayLabel('local', hosts), UI.localHostLabel)
    assert.equal(hostDisplayLabel('env:env-1', hosts), 'Paired Host')
    assert.equal(contextKey(null), '__null__')
    assert.equal(resolveSelectedBot(snap, 'missing').dirName, 'bot-alpha')
  })
})
