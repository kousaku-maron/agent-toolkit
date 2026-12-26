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
  buildRemoveListItemPayload,
  buildRemoveMapEntryPayload,
  buildSettingModalSavePayload,
  buildToggleSettingPayload,
  buildViewSections,
  closeModal,
  contextKey,
  failModalSave,
  getModalEffortState,
  getModalFallbackState,
  getModalModelList,
  hostDisplayLabel,
  isSettingOptionSelected,
  moveModalFallback,
  openAddAutomationModal,
  openAddBotModal,
  openAddServerModal,
  openEditModal,
  openSettingModal,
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
  setSettingModalMapKey,
  setSettingModalValue,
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
      apiScriptPath: '/srv/dark-factory/orca/lib/bot_config_api.py',
      hasBotFolder: true,
      hasFactory: true,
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
      hasFactory: false,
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
    assert.equal(sections.automations.unsupported[0].label, UI.automationNoConfig)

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

describe('automation settings sections and controls', () => {
  const SHA_HARVEST = '1'.repeat(64)
  const SHA_HG = '2'.repeat(64)

  function makeFullAutomationsBot() {
    return {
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
          name: 'harvest',
          fileName: 'harvest.yaml',
          path: '/srv/bots/bot-alpha/config/automations/harvest.yaml',
          sha256: SHA_HARVEST,
          supportsWorkerModels: false,
          supportsByEvent: false,
          supportedEvents: [],
          workerModels: null,
          supportsSettings: true,
          settings: {
            'fix_status.github_moved': 'auto',
            'actions.issue_missing': 'ignore',
            follow_parent_pr: true,
            untracked_statuses: ['Deprioritized'],
            ask_from: '2026-12-01',
          },
          settingsSchema: [
            { key: 'fix_status.github_moved', label: 'GitHub moved', group: 'fix_status', type: 'enum', default: 'ask', required: false, options: ['auto', 'ask'], optionLabels: { auto: 'Automatic', ask: 'Ask first' } },
            { key: 'actions.issue_missing', group: 'actions', type: 'enum', default: 'ignore', required: false, options: ['notify', 'ignore'] },
            { key: 'follow_parent_pr', group: 'general', type: 'bool', default: true, required: false },
            { key: 'untracked_statuses', group: 'general', type: 'string_list', default: [], required: false },
            { key: 'ask_from', group: 'general', type: 'string', default: '', required: false, pattern: '^\\d{4}-\\d{2}-\\d{2}$' },
          ],
          settingsError: null,
          error: null,
        },
        {
          name: 'crazy-diamond',
          fileName: 'crazy-diamond.yaml',
          path: '/srv/bots/bot-alpha/config/automations/crazy-diamond.yaml',
          sha256: SHA_CD,
          supportsWorkerModels: true,
          supportsByEvent: true,
          supportedEvents: ['conflict', 'ci_failed', 'comment'],
          workerModels: {
            default: { claude: { model: 'claude-opus-4', effort: 'high' } },
            by_event: {},
          },
          supportsSettings: true,
          settings: {
            repositories: ['example-org/example-app'],
            'actions.comment': 'skill:custom-triage',
            max_parallel_workers: 2,
          },
          settingsSchema: [
            { key: 'repositories', group: 'general', type: 'string_list', default: [], required: true, itemPattern: '^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$' },
            {
              key: 'actions.comment',
              label: 'Comments',
              group: 'actions',
              type: 'enum',
              default: 'triage_fix',
              required: false,
              options: ['triage_fix', 'notify', 'ignore'],
              optionLabels: { triage_fix: 'Triage', notify: 'Notify', ignore: 'Ignore', 'skill:': 'Run a skill' },
              optionDescriptions: { triage_fix: 'Sorts the comments, then fixes', 'skill:': 'Runs the skill you name' },
              extraPattern: '^skill:[A-Za-z0-9_.:-]+$',
              extraPrefix: 'skill:',
              extraNameLabel: 'Skill name',
            },
            { key: 'max_parallel_workers', group: 'general', type: 'number', default: 2, required: false, min: 1 },
          ],
          settingsError: null,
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
          supportsSettings: true,
          settings: {
            'jev.enabled': false,
            'merge.draft': 'auto',
          },
          settingsSchema: [
            { key: 'jev.enabled', group: 'jev', type: 'bool', default: false, required: false },
            { key: 'merge.draft', group: 'merge', type: 'enum', default: 'auto', required: false, options: ['auto', 'ask'] },
          ],
          settingsError: null,
          error: null,
        },
        {
          name: 'hierophant-green',
          fileName: 'hierophant-green.yaml',
          path: '/srv/bots/bot-alpha/config/automations/hierophant-green.yaml',
          sha256: SHA_HG,
          supportsWorkerModels: false,
          supportsByEvent: false,
          supportedEvents: [],
          workerModels: null,
          supportsSettings: true,
          settings: {
            reply_to_owner: false,
            ignore_users: [],
          },
          settingsSchema: [
            { key: 'reply_to_owner', label: 'Reply to me', hint: 'A thread can override this.', group: 'general', type: 'bool', default: false, required: false },
            { key: 'ignore_users', group: 'general', type: 'string_list', default: [], required: false },
          ],
          settingsError: null,
          error: null,
        },
        {
          name: 'custom-auto',
          fileName: 'custom-auto.yaml',
          path: '/srv/bots/bot-alpha/config/automations/custom-auto.yaml',
          sha256: 'f'.repeat(64),
          supportsWorkerModels: false,
          supportsByEvent: false,
          supportedEvents: [],
          workerModels: null,
          supportsSettings: false,
          settings: null,
          settingsSchema: null,
          settingsError: null,
          error: null,
        },
      ],
      effective: { default: { agent: 'claude', model: null, effort: null, source: 'default', worker_start_args: [] }, automations: {} },
    }
  }

  test('builds sections for all 4 known automations and keeps unknown read-only', () => {
    const bot = makeFullAutomationsBot()
    const snap = makeSnapshot({ bots: [bot] })
    const sections = buildViewSections(snap, bot)

    assert.ok(sections.automations)
    assert.deepEqual(
      sections.automations.supported.map((a) => a.name),
      ['harvest', 'crazy-diamond', 'aerosmith', 'hierophant-green'],
    )
    assert.deepEqual(
      sections.automations.unsupported.map((a) => ({ name: a.name, label: a.label })),
      [{ name: 'custom-auto', label: UI.automationNoConfig }],
    )

    const cd = sections.automations.supported[1]
    assert.equal(cd.settingRows.length, 3)
    assert.equal(cd.rows.length, 1)
    assert.equal(cd.canAdd, true)
    const commentRow = cd.settingRows.find((r) => r.fieldKey === 'actions.comment')
    assert.equal(commentRow.label, 'Comments')
    assert.equal(commentRow.valueText, 'Run a skill (skill:custom-triage)')
    assert.deepEqual(
      commentRow.options.map((opt) => [opt.label, opt.description]),
      [
        ['Triage', 'Sorts the comments, then fixes'],
        ['Notify', null],
        ['Ignore', null],
        ['Run a skill (skill:<name>)', 'Runs the skill you name'],
      ],
    )
    assert.equal(openSettingModal('crazy-diamond', commentRow, 'enum').extraNameLabel, 'Skill name')
    assert.equal(commentRow.notAllowed, false)

    const harvest = sections.automations.supported[0]
    assert.equal(harvest.supportsWorkerModels, false)
    assert.equal(harvest.canAdd, false)
    assert.equal(harvest.settingRows.find((r) => r.fieldKey === 'fix_status.github_moved').valueText, 'Automatic')
  })

  test('shows the hint of a setting that has one', () => {
    const bot = makeFullAutomationsBot()
    const { supported } = buildViewSections(makeSnapshot({ bots: [bot] }), bot).automations
    const hinted = supported.flatMap((auto) => auto.settingRows.filter((row) => row.hint))

    assert.deepEqual(hinted.map((row) => [row.fieldKey, row.hint]), [['reply_to_owner', 'A thread can override this.']])
  })

  function openCommentAction(saved) {
    const bot = makeFullAutomationsBot()
    bot.automations.find((a) => a.name === 'crazy-diamond').settings['actions.comment'] = saved
    const snap = makeSnapshot({ bots: [bot] })
    const row = buildViewSections(snap, bot)
      .automations.supported.find((a) => a.name === 'crazy-diamond')
      .settingRows.find((r) => r.fieldKey === 'actions.comment')
    const modal = openSettingModal('crazy-diamond', row, 'enum')
    return { bot, snap, row, modal }
  }
  const selectedValues = (modal) =>
    modal.options.filter((opt) => isSettingOptionSelected(modal, opt)).map((opt) => opt.value)

  test('the skill choice saves skill: plus the typed name, and refuses an empty or bad name', () => {
    const { bot, snap, modal } = openCommentAction('triage_fix')
    assert.deepEqual(selectedValues(modal), ['triage_fix'])
    const type = (name) => setSettingModalValue(modal, `skill:${name}`)

    assert.deepEqual(selectedValues(type('')), ['skill:'])
    assert.deepEqual(selectedValues(type('review')), ['skill:'])
    assert.deepEqual(buildSettingModalSavePayload(type('  review-replies '), snap, bot).payload, {
      target: { kind: 'automation_settings', botDir: 'bot-alpha', automation: 'crazy-diamond' },
      expectedSha256: SHA_CD,
      patch: { 'actions.comment': 'skill:review-replies' },
    })
    assert.equal(buildSettingModalSavePayload(type('  '), snap, bot).error, UI.settingRequiredError)
    assert.equal(
      buildSettingModalSavePayload(type('two words'), snap, bot).error,
      UI.settingPatternError('^skill:[A-Za-z0-9_.:-]+$'),
    )
  })

  test('a saved skill opens with the skill choice selected and its name kept', () => {
    const { modal } = openCommentAction('skill:custom-triage')
    assert.equal(modal.value, 'skill:custom-triage')
    assert.deepEqual(selectedValues(modal), ['skill:'])
    assert.equal(modal.notAllowedValue, null)
  })

  test('a saved value that is not allowed is kept and flagged, and nothing is selected', () => {
    for (const saved of ['merge_base', 'fix', 'skill:', 'skill:two words']) {
      const { bot, snap, row, modal } = openCommentAction(saved)
      assert.equal(row.valueText, saved)
      assert.equal(row.notAllowed, true)
      assert.equal(modal.notAllowedValue, saved)
      assert.deepEqual(modal.options.map((opt) => opt.value), ['triage_fix', 'notify', 'ignore', 'skill:'])
      assert.deepEqual(selectedValues(modal), [])
      assert.deepEqual(buildSettingModalSavePayload(modal, snap, bot, 'notify').payload.patch, {
        'actions.comment': 'notify',
      })
    }
  })

  const REPLY_LABELS = { post: 'Post it', draft: 'Draft it', react: 'React', none: 'No reply' }

  function openAllowed(value, explicit) {
    const key = 'replies.human.wont_fix_allowed'
    const bot = makeFullAutomationsBot()
    const auto = bot.automations.find((a) => a.name === 'crazy-diamond')
    auto.settingsSchema.push({
      key, group: 'replies', type: 'enum', default: 'draft', required: false, options: ['post', 'draft'], inherits: 'replies.human.wont_fix',
      optionLabels: REPLY_LABELS,
    })
    auto.settings[key] = value
    auto.settingsExplicitKeys = explicit ? [key] : []
    const snap = makeSnapshot({ bots: [bot] })
    const row = buildViewSections(snap, bot)
      .automations.supported.find((a) => a.name === 'crazy-diamond')
      .settingRows.find((r) => r.fieldKey === key)
    const modal = openSettingModal('crazy-diamond', row, 'enum')
    const patch = (choice) => buildSettingModalSavePayload(modal, snap, bot, choice).payload?.patch[key]
    return { row, modal, patch }
  }

  test('a setting left out shows the value it takes from another key, and has that as its choice', () => {
    const label = (value) => REPLY_LABELS[value]
    for (const value of ['draft', 'post', 'react', 'none']) {
      const { row, modal, patch } = openAllowed(value, false)
      assert.deepEqual([row.isDefault, row.notAllowed, row.valueText], [true, false, UI.settingInheritedValue('wont_fix', label(value))])
      assert.deepEqual(modal.options.map((opt) => opt.label), [label('post'), label('draft'), UI.settingInheritOption('wont_fix')])
      assert.deepEqual([selectedValues(modal), modal.notAllowedValue], [[''], null])
      assert.deepEqual([patch('post'), patch('draft'), patch('react')], ['post', 'draft', undefined])
    }
  })

  test('a value written for such a setting is shown as itself, and can be taken out again', () => {
    const { row, modal, patch } = openAllowed('post', true)
    assert.deepEqual([row.isDefault, row.valueText, selectedValues(modal)], [false, REPLY_LABELS.post, ['post']])
    assert.equal(patch(''), '')

    const bad = openAllowed('react', true)
    assert.deepEqual([bad.row.notAllowed, bad.row.valueText, selectedValues(bad.modal)], [true, 'react', []])
  })

  test('only a setting that takes another value can be taken out', () => {
    const { bot, snap, modal } = openCommentAction('triage_fix')
    assert.ok(buildSettingModalSavePayload(modal, snap, bot, '').error)
    assert.ok(modal.options.every((opt) => opt.value !== ''))
  })

  test('builds bool toggle payload and validates enum/scalar/list modal saves', () => {
    const bot = makeFullAutomationsBot()
    const snap = makeSnapshot({ bots: [bot] })
    const sections = buildViewSections(snap, bot)

    // Bool toggle (aerosmith jev.enabled)
    const togglePayload = buildToggleSettingPayload(snap, bot, 'aerosmith', 'jev.enabled', true)
    assert.deepEqual(togglePayload, {
      target: { kind: 'automation_settings', botDir: 'bot-alpha', automation: 'aerosmith' },
      expectedSha256: SHA_AERO,
      patch: { 'jev.enabled': true },
    })

    // Enum modal selection (harvest fix_status.github_moved)
    const fixRow = sections.automations.supported[0].settingRows.find((r) => r.fieldKey === 'fix_status.github_moved')
    const enumModal = openSettingModal('harvest', fixRow, 'enum')
    assert.deepEqual(buildSettingModalSavePayload(enumModal, snap, bot, 'ask'), {
      payload: {
        target: { kind: 'automation_settings', botDir: 'bot-alpha', automation: 'harvest' },
        expectedSha256: SHA_HARVEST,
        patch: { 'fix_status.github_moved': 'ask' },
      },
    })

    // Scalar modal validation (number min & date pattern)
    const workersRow = sections.automations.supported[1].settingRows.find((r) => r.fieldKey === 'max_parallel_workers')
    let numModal = openSettingModal('crazy-diamond', workersRow, 'scalar')
    numModal = setSettingModalValue(numModal, '0')
    assert.equal(buildSettingModalSavePayload(numModal, snap, bot).error, UI.settingMinNumberError(1))
    numModal = setSettingModalValue(numModal, '3')
    assert.deepEqual(buildSettingModalSavePayload(numModal, snap, bot).payload.patch, { max_parallel_workers: 3 })

    const askFromRow = sections.automations.supported[0].settingRows.find((r) => r.fieldKey === 'ask_from')
    let dateModal = openSettingModal('harvest', askFromRow, 'scalar')
    dateModal = setSettingModalValue(dateModal, '2026/12/01')
    assert.ok(buildSettingModalSavePayload(dateModal, snap, bot).error)
    dateModal = setSettingModalValue(dateModal, '')
    assert.deepEqual(buildSettingModalSavePayload(dateModal, snap, bot).payload.patch, { ask_from: '' })

    // List add/remove (required list prevents removing last item)
    const repoRow = sections.automations.supported[1].settingRows.find((r) => r.fieldKey === 'repositories')
    assert.equal(buildRemoveListItemPayload(snap, bot, 'crazy-diamond', 'repositories', 0), null)
    let addRepoModal = openSettingModal('crazy-diamond', repoRow, 'add_list_item')
    addRepoModal = setSettingModalValue(addRepoModal, 'example-org/example-app')
    assert.equal(buildSettingModalSavePayload(addRepoModal, snap, bot).error, UI.settingDuplicateError)
    addRepoModal = setSettingModalValue(addRepoModal, 'invalid')
    assert.ok(buildSettingModalSavePayload(addRepoModal, snap, bot).error)
    addRepoModal = setSettingModalValue(addRepoModal, 'example-org/second-app')
    assert.deepEqual(buildSettingModalSavePayload(addRepoModal, snap, bot).payload, {
      target: { kind: 'automation_settings', botDir: 'bot-alpha', automation: 'crazy-diamond' },
      expectedSha256: SHA_CD,
      patch: { repositories: ['example-org/example-app', 'example-org/second-app'] },
    })

    // Optional list removal (harvest untracked_statuses)
    assert.deepEqual(buildRemoveListItemPayload(snap, bot, 'harvest', 'untracked_statuses', 0), {
      target: { kind: 'automation_settings', botDir: 'bot-alpha', automation: 'harvest' },
      expectedSha256: SHA_HARVEST,
      patch: { untracked_statuses: [] },
    })
  })

  test('handles crazy-diamond round_limits defaults and comment.overrides CRUD', () => {
    const bot = {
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
          supportedEvents: ['conflict', 'ci_failed', 'comment'],
          workerModels: null,
          supportsSettings: true,
          settings: {
            'round_limits.conflict': 4,
            'round_limits.ci_failed': 10,
            'round_limits.comment.machine': 5,
            'round_limits.comment.human': 10,
            'round_limits.total': 20,
            'round_limits.comment.overrides': {
              'review-bot': 3,
              alice: 2,
            },
          },
          settingsExplicitKeys: ['round_limits.conflict', 'round_limits.comment.overrides'],
          settingsSchema: [
            { key: 'round_limits.conflict', group: 'round_limits', type: 'number', default: 10, required: false, min: 1 },
            { key: 'round_limits.ci_failed', group: 'round_limits', type: 'number', default: 10, required: false, min: 1 },
            { key: 'round_limits.comment.machine', group: 'round_limits', type: 'number', default: 5, required: false, min: 1 },
            { key: 'round_limits.comment.human', group: 'round_limits', type: 'number', default: 10, required: false, min: 1 },
            { key: 'round_limits.total', group: 'round_limits', type: 'number', default: 20, required: false, min: 1 },
            {
              key: 'round_limits.comment.overrides',
              group: 'round_limits',
              type: 'int_map',
              default: {},
              required: false,
              keyPattern: '^[A-Za-z0-9-]+(\\[bot\\])?$',
              min: 1,
            },
          ],
          settingsError: null,
          error: null,
        },
      ],
      effective: { default: { agent: 'claude', model: null, effort: null, source: 'default', worker_start_args: [] }, automations: {} },
    }
    const snap = makeSnapshot({ bots: [bot] })
    const sections = buildViewSections(snap, bot)
    const cd = sections.automations.supported[0]

    const conflictRow = cd.settingRows.find((r) => r.fieldKey === 'round_limits.conflict')
    const ciRow = cd.settingRows.find((r) => r.fieldKey === 'round_limits.ci_failed')
    const overridesRow = cd.settingRows.find((r) => r.fieldKey === 'round_limits.comment.overrides')

    assert.equal(conflictRow.isDefault, false)
    assert.equal(conflictRow.valueText, '4')
    assert.equal(ciRow.isDefault, true)
    assert.equal(ciRow.valueText, '10')
    assert.deepEqual(overridesRow.mapEntries, [
      { key: 'alice', value: 2 },
      { key: 'review-bot', value: 3 },
    ])

    // Numeric limit modal validates >= 1.
    let limitModal = openSettingModal('crazy-diamond', ciRow, 'scalar')
    limitModal = setSettingModalValue(limitModal, '0')
    assert.equal(buildSettingModalSavePayload(limitModal, snap, bot).error, UI.settingMinNumberError(1))
    limitModal = setSettingModalValue(limitModal, '12')
    assert.deepEqual(buildSettingModalSavePayload(limitModal, snap, bot).payload, {
      target: { kind: 'automation_settings', botDir: 'bot-alpha', automation: 'crazy-diamond' },
      expectedSha256: SHA_CD,
      patch: { 'round_limits.ci_failed': 12 },
    })

    // Add override validates login, duplicates (after normalization), and count >= 1.
    let addModal = openSettingModal('crazy-diamond', overridesRow, 'add_map_entry')
    addModal = setSettingModalValue(addModal, '2')
    assert.equal(buildSettingModalSavePayload(addModal, snap, bot).error, UI.settingRequiredError)

    addModal = setSettingModalMapKey(addModal, 'bad_user')
    assert.ok(buildSettingModalSavePayload(addModal, snap, bot).error)

    addModal = setSettingModalMapKey(addModal, 'org/team')
    assert.ok(buildSettingModalSavePayload(addModal, snap, bot).error)

    addModal = setSettingModalMapKey(addModal, 'Review-Bot[bot]')
    assert.equal(buildSettingModalSavePayload(addModal, snap, bot).error, UI.settingDuplicateError)

    addModal = setSettingModalMapKey(addModal, 'Alice')
    assert.equal(buildSettingModalSavePayload(addModal, snap, bot).error, UI.settingDuplicateError)

    addModal = setSettingModalMapKey(addModal, 'Carol[bot]')
    addModal = setSettingModalValue(addModal, '0')
    assert.equal(buildSettingModalSavePayload(addModal, snap, bot).error, UI.settingMinNumberError(1))

    addModal = setSettingModalValue(addModal, '5')
    assert.deepEqual(buildSettingModalSavePayload(addModal, snap, bot).payload, {
      target: { kind: 'automation_settings', botDir: 'bot-alpha', automation: 'crazy-diamond' },
      expectedSha256: SHA_CD,
      patch: {
        'round_limits.comment.overrides': {
          'review-bot': 3,
          alice: 2,
          carol: 5,
        },
      },
    })

    // Edit existing override updates only that entry.
    let editModal = openSettingModal('crazy-diamond', overridesRow, 'edit_map_entry', { key: 'alice', value: 2 })
    assert.equal(editModal.mapKey, 'alice')
    assert.equal(editModal.value, '2')
    editModal = setSettingModalValue(editModal, '0')
    assert.equal(buildSettingModalSavePayload(editModal, snap, bot).error, UI.settingMinNumberError(1))
    editModal = setSettingModalValue(editModal, '6')
    assert.deepEqual(buildSettingModalSavePayload(editModal, snap, bot).payload, {
      target: { kind: 'automation_settings', botDir: 'bot-alpha', automation: 'crazy-diamond' },
      expectedSha256: SHA_CD,
      patch: {
        'round_limits.comment.overrides': {
          'review-bot': 3,
          alice: 6,
        },
      },
    })

    // Remove override deletes target key and keeps the other; missing key returns null.
    assert.equal(
      buildRemoveMapEntryPayload(snap, bot, 'crazy-diamond', 'round_limits.comment.overrides', 'missing'),
      null,
    )
    assert.deepEqual(
      buildRemoveMapEntryPayload(snap, bot, 'crazy-diamond', 'round_limits.comment.overrides', 'alice'),
      {
        target: { kind: 'automation_settings', botDir: 'bot-alpha', automation: 'crazy-diamond' },
        expectedSha256: SHA_CD,
        patch: {
          'round_limits.comment.overrides': {
            'review-bot': 3,
          },
        },
      },
    )

    // Removing the last entry sends {}.
    const oneEntryBot = {
      ...bot,
      automations: [
        {
          ...bot.automations[0],
          settings: {
            ...bot.automations[0].settings,
            'round_limits.comment.overrides': { alice: 2 },
          },
        },
      ],
    }
    assert.deepEqual(
      buildRemoveMapEntryPayload(makeSnapshot({ bots: [oneEntryBot] }), oneEntryBot, 'crazy-diamond', 'round_limits.comment.overrides', 'alice'),
      {
        target: { kind: 'automation_settings', botDir: 'bot-alpha', automation: 'crazy-diamond' },
        expectedSha256: SHA_CD,
        patch: {
          'round_limits.comment.overrides': {},
        },
      },
    )
  })
})
