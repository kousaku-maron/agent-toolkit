import {
  EFFORT_UNSET_VALUE,
  findBotInSnapshot,
  formatUnknownError,
} from './domain.js'
import {
  addModalFallback,
  apiErrorToPanelError,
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
  isPrefixedValue,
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

const REQUEST_TIMEOUT_MS = 90_000
const SVG_NS = 'http://www.w3.org/2000/svg'

const ICONS = {
  bot: [
    'M12 8V4H8',
    'M4 11a2 2 0 0 1 2-2h12a2 2 0 0 1 2 2v7a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2z',
    'M2 14h2',
    'M20 14h2',
    'M9 13v2',
    'M15 13v2',
  ],
  refresh: [
    'M21 12a9 9 0 0 0-9-9 9.75 9.75 0 0 0-6.74 2.74L3 8',
    'M3 3v5h5',
    'M3 12a9 9 0 0 0 9 9 9.75 9.75 0 0 0 6.74-2.74L21 16',
    'M16 16h5v5',
  ],
  plus: ['M12 5v14', 'M5 12h14'],
  close: ['M18 6 6 18', 'm6 6 12 12'],
  chevronRight: ['m9 18 6-6-6-6'],
  check: ['M20 6 9 17l-5-5'],
  search: ['M11 19a8 8 0 1 0 0-16 8 8 0 0 0 0 16z', 'm21 21-4.3-4.3'],
  up: ['m18 15-6-6-6 6'],
  down: ['m6 9 6 6 6-6'],
  worker: [
    'M12 3a3 3 0 0 0-3 3v1h6V6a3 3 0 0 0-3-3z',
    'M5 11a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2v7a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2z',
    'm9 15 2 2 4-4',
  ],
  claude: [
    'M12 3v18',
    'M3 12h18',
    'm5.6 5.6 12.8 12.8',
    'm18.4 5.6-12.8 12.8',
  ],
  codex: [
    'm7 8-4 4 4 4',
    'm17 8 4 4-4 4',
    'm14 4-4 16',
  ],
  antigravity: [
    'm12 3 2.4 6.6L21 12l-6.6 2.4L12 21l-2.4-6.6L3 12l6.6-2.4z',
  ],
  automation: [
    'M12 2v4',
    'M12 18v4',
    'm4.93 4.93 2.83 2.83',
    'm16.24 16.24 2.83 2.83',
    'M2 12h4',
    'M18 12h4',
    'm4.93 19.07 2.83-2.83',
    'm16.24 7.76 2.83-2.83',
  ],
  bolt: ['M13 2 3 14h9l-1 8 10-12h-9l1-8z'],
}

function svgIcon(name, size = 15, className = '') {
  const svg = document.createElementNS(SVG_NS, 'svg')
  svg.setAttribute('width', String(size))
  svg.setAttribute('height', String(size))
  svg.setAttribute('viewBox', '0 0 24 24')
  svg.setAttribute('fill', 'none')
  svg.setAttribute('stroke', 'currentColor')
  svg.setAttribute('stroke-width', '1.85')
  svg.setAttribute('stroke-linecap', 'round')
  svg.setAttribute('stroke-linejoin', 'round')
  svg.setAttribute('aria-hidden', 'true')
  if (className) {
    svg.setAttribute('class', className)
  }
  const paths = ICONS[name] ?? ICONS.worker
  for (const d of paths) {
    const path = document.createElementNS(SVG_NS, 'path')
    path.setAttribute('d', d)
    svg.appendChild(path)
  }
  return svg
}

function agentIconName(agent) {
  if (agent === 'claude') return 'claude'
  if (agent === 'codex') return 'codex'
  if (agent === 'antigravity') return 'antigravity'
  return 'worker'
}

function el(tag, attrs, ...children) {
  const node = document.createElement(tag)
  let deferredValue
  if (attrs) {
    for (const [key, value] of Object.entries(attrs)) {
      if (value === undefined || value === null || value === false) continue
      if (key === 'className') {
        node.className = value
      } else if (key === 'disabled') {
        node.disabled = Boolean(value)
      } else if (key === 'checked') {
        node.checked = Boolean(value)
      } else if (key === 'value') {
        deferredValue = String(value)
      } else if (key.startsWith('on') && typeof value === 'function') {
        node.addEventListener(key.slice(2).toLowerCase(), value)
      } else {
        node.setAttribute(key, String(value))
      }
    }
  }
  for (const child of children.flat()) {
    if (child === undefined || child === null || child === false) continue
    node.appendChild(typeof child === 'string' ? document.createTextNode(child) : child)
  }
  if (deferredValue !== undefined) {
    node.value = deferredValue
  }
  return node
}

function spinnerEl(small = false) {
  return el('span', {
    className: small ? 'spinner spinner-sm' : 'spinner',
    'aria-hidden': 'true',
  })
}

const orca = window.orca
const rootEl = document.getElementById('app')

const state = {
  loading: false,
  initialized: false,
  deletingKey: null,
  error: null,
  notice: null,
  hosts: [],
  selectedHostId: '',
  snapshotsByHost: {},
  selectedBotDir: '',
  isBotContext: false,
  modal: null,
  latestContext: null,
  hasContextEvent: false,
  lastHandledContextKey: '',
  hostsLoaded: false,
  loadSeq: 0,
  pendingHostLoad: null,
}

function activeSnapshot() {
  return state.selectedHostId ? (state.snapshotsByHost[state.selectedHostId] ?? null) : null
}

function activeBot() {
  return resolveSelectedBot(activeSnapshot(), state.selectedBotDir)
}

function isBusy() {
  return state.loading || state.deletingKey !== null || Boolean(state.modal?.saving)
}

function applySnapshot(hostId, snapshot, botHint) {
  state.snapshotsByHost[hostId] = snapshot
  if (snapshot.bots.length === 0) {
    state.selectedBotDir = ''
    state.isBotContext = false
    return
  }
  if (botHint) {
    const matched = findBotInSnapshot(snapshot, botHint)
    if (matched) {
      state.selectedBotDir = matched.dirName
      state.isBotContext = true
      return
    }
    state.selectedBotDir = snapshot.bots[0].dirName
    state.isBotContext = false
    return
  }
  if (state.latestContext) {
    const action = resolveContextAction(
      state.hosts,
      state.latestContext,
      hostId,
      state.snapshotsByHost,
    )
    if (action.kind === 'reuse-bot') {
      state.selectedBotDir = action.botDir
      state.isBotContext = true
      return
    }
  }
  state.isBotContext = false
  if (!snapshot.bots.some((b) => b.dirName === state.selectedBotDir)) {
    state.selectedBotDir = snapshot.bots[0].dirName
  }
}

async function fetchSnapshotForHost(hostId, options = {}) {
  if (state.loading) {
    state.pendingHostLoad = {
      hostId,
      botHint: options.botHint,
      nonBotSearch: options.nonBotSearch,
    }
    return
  }
  const seq = ++state.loadSeq
  state.loading = true
  state.error = null
  state.notice = null
  state.selectedHostId = hostId
  render()

  try {
    const res = await orca.plugin.request(
      'botConfig.snapshot',
      { hostId },
      { timeoutMs: REQUEST_TIMEOUT_MS },
    )
    if (seq !== state.loadSeq) return
    if (!res.ok) {
      state.error = apiErrorToPanelError(res)
      return
    }
    if (options.nonBotSearch && res.bots.length === 0) {
      state.snapshotsByHost[hostId] = res
      const action = resolveContextAction(
        state.hosts,
        null,
        hostId,
        state.snapshotsByHost,
      )
      if (action.kind === 'fetch-fallback' && action.hostId !== hostId) {
        state.pendingHostLoad = { hostId: action.hostId, nonBotSearch: true }
        return
      }
    }
    applySnapshot(hostId, res, options.botHint)
  } catch (err) {
    if (seq === state.loadSeq) {
      state.error = { kind: 'connection', message: formatUnknownError(err) }
    }
  } finally {
    if (seq === state.loadSeq) {
      state.loading = false
      state.initialized = true
      const next = state.pendingHostLoad
      state.pendingHostLoad = null
      render()
      if (next) {
        void fetchSnapshotForHost(next.hostId, next)
      }
    }
  }
}

async function handleWorkspaceContext(context) {
  const key = contextKey(context)
  const hadEvent = state.hasContextEvent
  state.latestContext = context
  state.hasContextEvent = true
  if (!state.hostsLoaded) return
  if (hadEvent && key === state.lastHandledContextKey) return
  state.lastHandledContextKey = key

  const action = resolveContextAction(
    state.hosts,
    context,
    state.selectedHostId,
    state.snapshotsByHost,
  )

  if (action.kind === 'reuse-bot') {
    state.isBotContext = true
    if (state.selectedBotDir !== action.botDir) {
      state.selectedBotDir = action.botDir
      state.modal = null
      state.notice = null
    }
    state.error = null
    render()
    return
  }

  if (action.kind === 'fetch-bot') {
    state.isBotContext = true
    state.modal = null
    await fetchSnapshotForHost(action.hostId, { botHint: action.botHint })
    return
  }

  state.isBotContext = false
  if (action.kind === 'keep-current') {
    render()
    return
  }
  if (action.kind === 'fetch-fallback') {
    await fetchSnapshotForHost(action.hostId, { nonBotSearch: true })
    return
  }
  render()
}

async function readInitialWorkspaceContext() {
  if (!orca.host.has('workspace.readContext')) {
    return null
  }
  return orca.host.call('workspace.readContext', {}).catch(() => null)
}

async function initializePanel() {
  state.loading = true
  state.error = null
  state.notice = null
  render()

  try {
    const [initialContext, hostInfo] = await Promise.all([
      readInitialWorkspaceContext(),
      orca.plugin.request('botConfig.listHosts', undefined, {
        timeoutMs: REQUEST_TIMEOUT_MS,
      }),
    ])
    state.hosts = hostInfo.hosts
    state.hostsLoaded = true

    if (!state.hasContextEvent) {
      state.latestContext = initialContext
      state.hasContextEvent = true
    }
    state.lastHandledContextKey = contextKey(state.latestContext)

    if (hostInfo.hosts.length === 0) {
      state.selectedHostId = ''
      state.error = { kind: 'connection', message: UI.noHostAvailable }
      state.loading = false
      state.initialized = true
      render()
      return
    }

    const action = resolveContextAction(
      hostInfo.hosts,
      state.latestContext,
      '',
      state.snapshotsByHost,
    )
    state.loading = false

    if (action.kind === 'fetch-bot') {
      state.isBotContext = true
      await fetchSnapshotForHost(action.hostId, { botHint: action.botHint })
      return
    }

    state.isBotContext = false
    const targetHostId =
      action.kind === 'fetch-fallback' ? action.hostId : (hostInfo.selectedHostId ?? '')
    if (!targetHostId) {
      state.selectedHostId = ''
      state.error = { kind: 'connection', message: UI.noHostAvailable }
      state.initialized = true
      render()
      return
    }
    await fetchSnapshotForHost(targetHostId, { nonBotSearch: true })
  } catch (err) {
    state.error = { kind: 'connection', message: formatUnknownError(err) }
    state.loading = false
    state.initialized = true
    render()
  }
}

async function reloadPanel() {
  if (isBusy()) return
  const currentHostId = state.selectedHostId
  if (!currentHostId) {
    await initializePanel()
    return
  }

  state.loading = true
  state.error = null
  state.notice = null
  const seq = ++state.loadSeq
  render()

  try {
    const hostInfo = await orca.plugin.request('botConfig.listHosts', undefined, {
      timeoutMs: REQUEST_TIMEOUT_MS,
    })
    if (seq !== state.loadSeq) return
    state.hosts = hostInfo.hosts
    state.hostsLoaded = true

    let targetHostId = currentHostId
    if (!hostInfo.hosts.some((h) => h.hostId === currentHostId)) {
      const action = resolveContextAction(hostInfo.hosts, null, '', {})
      targetHostId =
        action.kind === 'fetch-fallback' ? action.hostId : (hostInfo.selectedHostId ?? '')
    }
    if (!targetHostId) {
      state.selectedHostId = ''
      state.error = { kind: 'connection', message: UI.noHostAvailable }
      return
    }
    state.selectedHostId = targetHostId
    const res = await orca.plugin.request(
      'botConfig.snapshot',
      { hostId: targetHostId },
      { timeoutMs: REQUEST_TIMEOUT_MS },
    )
    if (seq !== state.loadSeq) return
    if (!res.ok) {
      state.error = apiErrorToPanelError(res)
      return
    }
    applySnapshot(targetHostId, res)
  } catch (err) {
    if (seq === state.loadSeq) {
      state.error = { kind: 'connection', message: formatUnknownError(err) }
    }
  } finally {
    if (seq === state.loadSeq) {
      state.loading = false
      state.initialized = true
      const next = state.pendingHostLoad
      state.pendingHostLoad = null
      render()
      if (next) {
        void fetchSnapshotForHost(next.hostId, next)
      }
    }
  }
}

async function deleteRow(row) {
  if (isBusy()) return
  const snapshot = activeSnapshot()
  const bot = activeBot()
  const hostId = state.selectedHostId
  if (!snapshot || !hostId) return

  const payload = buildDeleteRowPayload(snapshot, bot, row.target)
  if (!payload) return

  state.deletingKey = row.key
  state.error = null
  state.notice = null
  render()

  try {
    const res = await orca.plugin.request(
      'botConfig.save',
      { hostId, payload },
      { timeoutMs: REQUEST_TIMEOUT_MS },
    )
    if (!res.ok) {
      state.error = apiErrorToPanelError(res)
      return
    }
    applySnapshot(hostId, res.snapshot)
    state.notice = UI.saveSuccess(res.path, res.action)
  } catch (err) {
    state.error = { kind: 'connection', message: formatUnknownError(err) }
  } finally {
    state.deletingKey = null
    render()
  }
}

async function saveModal() {
  if (!state.modal || state.modal.saving) return
  const snapshot = activeSnapshot()
  const bot = activeBot()
  const hostId = state.selectedHostId
  if (!snapshot || !hostId) return

  const payload = buildModalSavePayload(state.modal, snapshot, bot)
  if (!payload) {
    state.modal = failModalSave(state.modal, {
      kind: 'validation',
      message: UI.noModelSelected,
    })
    render()
    return
  }

  state.modal = beginModalSave(state.modal)
  state.notice = null
  render()

  try {
    const res = await orca.plugin.request(
      'botConfig.save',
      { hostId, payload },
      { timeoutMs: REQUEST_TIMEOUT_MS },
    )
    if (!res.ok) {
      state.modal = failModalSave(state.modal, apiErrorToPanelError(res))
      render()
      return
    }
    applySnapshot(hostId, res.snapshot)
    state.modal = null
    state.error = null
    state.notice = UI.saveSuccess(res.path, res.action)
    render()
  } catch (err) {
    state.modal = failModalSave(state.modal, {
      kind: 'connection',
      message: formatUnknownError(err),
    })
    render()
  }
}

function requestCloseModal() {
  if (!state.modal) return
  const next = closeModal(state.modal)
  if (next === state.modal) return
  state.modal = null
  render()
}

function renderAlert(alert, kind, onDismiss) {
  const title =
    kind === 'conflict'
      ? UI.conflictTitle
      : kind === 'validation'
        ? UI.validationErrorTitle
        : kind === 'file'
          ? UI.fileErrorTitle
          : kind === 'warning'
            ? ''
            : kind === 'notice'
              ? ''
              : UI.connectionErrorTitle
  const variant =
    kind === 'warning' ? 'alert-warning' : kind === 'notice' ? 'alert-notice' : 'alert-danger'
  return el(
    'div',
    { className: `alert ${variant}`, role: kind === 'notice' ? 'status' : 'alert' },
    el(
      'div',
      { className: 'alert-body' },
      title ? el('div', { className: 'alert-title' }, title) : null,
      el('div', { className: 'alert-message' }, typeof alert === 'string' ? alert : alert.message),
      kind === 'conflict'
        ? el(
            'div',
            { className: 'alert-actions' },
            el(
              'button',
              {
                type: 'button',
                className: 'btn btn-secondary btn-xs',
                disabled: isBusy(),
                onClick: () => {
                  state.modal = null
                  void reloadPanel()
                },
              },
              UI.reload,
            ),
          )
        : null,
    ),
    onDismiss
      ? el(
          'button',
          {
            type: 'button',
            className: 'icon-btn icon-btn-xs',
            'aria-label': UI.dismiss,
            onClick: onDismiss,
          },
          svgIcon('close', 13),
        )
      : null,
  )
}

function renderHeader(snapshot, bot) {
  const hostLabel = state.selectedHostId
    ? hostDisplayLabel(state.selectedHostId, state.hosts)
    : ''
  const title = bot ? bot.name : UI.title

  const showSwitcher = Boolean(snapshot && !state.isBotContext && snapshot.bots.length > 0 && bot)

  return el(
    'header',
    { className: 'header-card' },
    el(
      'div',
      { className: 'header-main' },
      el('div', { className: 'header-avatar' }, svgIcon('bot', 16)),
      el(
        'div',
        { className: 'header-info' },
        el(
          'div',
          { className: 'header-title-row' },
          el('h1', { className: 'header-title' }, title),
          bot?.agent ? el('span', { className: 'badge' }, bot.agent) : null,
        ),
        hostLabel ? el('div', { className: 'header-meta' }, hostLabel) : null,
      ),
      el(
        'button',
        {
          type: 'button',
          className: 'icon-btn',
          title: UI.reload,
          'aria-label': UI.reload,
          disabled: isBusy(),
          onClick: () => {
            void reloadPanel()
          },
        },
        svgIcon('refresh', 14, state.loading ? 'spin' : ''),
      ),
    ),
    showSwitcher
      ? el(
          'select',
          {
            className: 'bot-switcher',
            'aria-label': UI.botSelectLabel,
            disabled: isBusy(),
            value: bot.dirName,
            onChange: (event) => {
              state.selectedBotDir = event.target.value
              state.modal = null
              state.notice = null
              render()
            },
          },
          snapshot.bots.map((item) =>
            el(
              'option',
              { value: item.dirName },
              item.agent ? `${item.name} (${item.agent})` : item.name,
            ),
          ),
        )
      : null,
  )
}

function renderSettingRow(row, iconName) {
  const deleting = state.deletingKey === row.key
  const disabled = isBusy()
  return el(
    'div',
    { className: `setting-row${deleting ? ' setting-row-busy' : ''}` },
    el(
      'button',
      {
        type: 'button',
        className: 'setting-row-main',
        disabled,
        onClick: () => {
          const snapshot = activeSnapshot()
          if (!snapshot || isBusy()) return
          state.modal = openEditModal(snapshot, row)
          render()
        },
      },
      el('span', { className: 'setting-row-icon' }, svgIcon(iconName, 14)),
      el('span', { className: 'setting-row-label' }, row.label),
      el(
        'span',
        { className: 'setting-row-right' },
        el(
          'span',
          { className: 'setting-row-value-wrap' },
          el(
            'span',
            {
              className: `setting-row-value${row.hasUnknownModel ? ' setting-row-value-unknown' : ''}`,
              title: row.valueText,
            },
            row.valueText,
          ),
          row.fallbackSummary
            ? el(
                'span',
                { className: 'setting-row-fallback', title: row.fallbackSummary },
                row.fallbackSummary,
              )
            : null,
        ),
      ),
    ),
    el(
      'span',
      { className: 'setting-row-tail' },
      deleting
        ? spinnerEl(true)
        : [
            el('span', { className: 'setting-row-chevron' }, svgIcon('chevronRight', 13)),
            el(
              'button',
              {
                type: 'button',
                className: 'setting-row-delete',
                title: UI.removeRowLabel(row.label),
                'aria-label': UI.removeRowLabel(row.label),
                disabled,
                onClick: (event) => {
                  event.stopPropagation()
                  void deleteRow(row)
                },
              },
              svgIcon('close', 13),
            ),
          ],
    ),
  )
}

function renderAgentSection(section, addLabel, onAdd) {
  return el(
    'section',
    { className: 'section' },
    el(
      'div',
      { className: 'section-header' },
      el('h2', { className: 'section-title' }, section.title),
      el(
        'button',
        {
          type: 'button',
          className: 'icon-btn icon-btn-xs',
          title: addLabel,
          'aria-label': addLabel,
          disabled: isBusy() || !section.canAdd,
          onClick: onAdd,
        },
        svgIcon('plus', 14),
      ),
    ),
    section.error ? renderAlert(section.error, 'file', null) : null,
    section.rows.length > 0
      ? el(
          'div',
          { className: 'group-card' },
          section.rows.map((row) => renderSettingRow(row, agentIconName(row.agent))),
        )
      : null,
  )
}

async function saveAutomationPatch(busyKey, payload) {
  if (isBusy() || !payload) return
  const hostId = state.selectedHostId
  if (!hostId) return

  state.deletingKey = busyKey
  state.error = null
  state.notice = null
  render()

  try {
    const res = await orca.plugin.request(
      'botConfig.save',
      { hostId, payload },
      { timeoutMs: REQUEST_TIMEOUT_MS },
    )
    if (!res.ok) {
      state.error = apiErrorToPanelError(res)
      return
    }
    applySnapshot(hostId, res.snapshot)
    state.notice = UI.saveSuccess(res.path, res.action)
  } catch (err) {
    state.error = { kind: 'connection', message: formatUnknownError(err) }
  } finally {
    state.deletingKey = null
    render()
  }
}

async function saveSettingModal(overrideValue) {
  if (!state.modal || state.modal.saving || state.modal.modalKind !== 'setting') return
  const snapshot = activeSnapshot()
  const bot = activeBot()
  const hostId = state.selectedHostId
  if (!snapshot || !hostId) return

  const built = buildSettingModalSavePayload(state.modal, snapshot, bot, overrideValue)
  if (!built.payload) {
    state.modal = failModalSave(state.modal, {
      kind: 'validation',
      message: built.error,
    })
    render()
    return
  }

  state.modal = beginModalSave(state.modal)
  state.notice = null
  render()

  try {
    const res = await orca.plugin.request(
      'botConfig.save',
      { hostId, payload: built.payload },
      { timeoutMs: REQUEST_TIMEOUT_MS },
    )
    if (!res.ok) {
      state.modal = failModalSave(state.modal, apiErrorToPanelError(res))
      render()
      return
    }
    applySnapshot(hostId, res.snapshot)
    state.modal = null
    state.error = null
    state.notice = UI.saveSuccess(res.path, res.action)
    render()
  } catch (err) {
    state.modal = failModalSave(state.modal, {
      kind: 'connection',
      message: formatUnknownError(err),
    })
    render()
  }
}

function renderAutomationSettingRow(autoName, row, snapshot, bot) {
  const busy = state.deletingKey === row.key
  const disabled = isBusy()

  if (row.type === 'bool') {
    const checked = Boolean(row.value)
    return el(
      'div',
      { className: `setting-row setting-row-toggle${busy ? ' setting-row-busy' : ''}` },
      el(
        'span',
        { className: 'setting-row-text' },
        el('span', { className: 'setting-row-label' }, row.label),
        row.hint ? el('span', { className: 'field-hint' }, row.hint) : null,
      ),
      el(
        'span',
        { className: 'setting-row-right' },
        busy ? spinnerEl(true) : null,
        el(
          'button',
          {
            type: 'button',
            role: 'switch',
            'aria-checked': String(checked),
            'aria-label': UI.settingToggleLabel(row.label),
            className: `toggle-switch${checked ? ' toggle-switch-on' : ''}`,
            disabled,
            onClick: () => {
              const payload = buildToggleSettingPayload(snapshot, bot, autoName, row.fieldKey, !checked)
              void saveAutomationPatch(row.key, payload)
            },
          },
          el('span', { className: 'toggle-thumb' }),
        ),
      ),
    )
  }

  if (row.type === 'string_list') {
    const items = Array.isArray(row.value) ? row.value : []
    const canDeleteItem = !(row.required && items.length <= 1)
    return [
      el(
        'div',
        { className: 'setting-row setting-row-list-header' },
        el('span', { className: 'setting-row-label' }, row.label),
        el(
          'span',
          { className: 'setting-row-right' },
          items.length === 0 ? el('span', { className: 'setting-row-value' }, UI.settingEmptyList) : null,
          el(
            'button',
            {
              type: 'button',
              className: 'icon-btn icon-btn-xs',
              title: UI.settingAddItemLabel(row.label),
              'aria-label': UI.settingAddItemLabel(row.label),
              disabled,
              onClick: () => {
                if (isBusy()) return
                state.modal = openSettingModal(autoName, row, 'add_list_item')
                render()
              },
            },
            svgIcon('plus', 13),
          ),
        ),
      ),
      ...items.map((item, idx) => {
        const itemKey = `${row.key}:${idx}`
        const itemBusy = state.deletingKey === itemKey
        return el(
          'div',
          { className: `setting-row setting-row-list-item${itemBusy ? ' setting-row-busy' : ''}` },
          el('span', { className: 'setting-list-item-text', title: item }, item),
          el(
            'span',
            { className: 'setting-row-tail' },
            itemBusy
              ? spinnerEl(true)
              : canDeleteItem
                ? el(
                    'button',
                    {
                      type: 'button',
                      className: 'setting-row-delete setting-row-delete-list',
                      title: UI.settingRemoveItemLabel(row.label, item),
                      'aria-label': UI.settingRemoveItemLabel(row.label, item),
                      disabled,
                      onClick: () => {
                        const payload = buildRemoveListItemPayload(snapshot, bot, autoName, row.fieldKey, idx)
                        void saveAutomationPatch(itemKey, payload)
                      },
                    },
                    svgIcon('close', 13),
                  )
                : null,
          ),
        )
      }),
    ]
  }

  if (row.type === 'int_map') {
    const entries = Array.isArray(row.mapEntries) ? row.mapEntries : []
    return [
      el(
        'div',
        { className: 'setting-row setting-row-list-header' },
        el('span', { className: 'setting-row-label' }, row.label),
        el(
          'span',
          { className: 'setting-row-right' },
          entries.length === 0 ? el('span', { className: 'setting-row-value' }, UI.settingEmptyList) : null,
          el(
            'button',
            {
              type: 'button',
              className: 'icon-btn icon-btn-xs',
              title: UI.settingAddMapEntryLabel(row.label),
              'aria-label': UI.settingAddMapEntryLabel(row.label),
              disabled,
              onClick: () => {
                if (isBusy()) return
                state.modal = openSettingModal(autoName, row, 'add_map_entry')
                render()
              },
            },
            svgIcon('plus', 13),
          ),
        ),
      ),
      ...entries.map((entry) => {
        const entryKey = `${row.key}:${entry.key}`
        const entryBusy = state.deletingKey === entryKey
        return el(
          'div',
          { className: `setting-row setting-row-map-item${entryBusy ? ' setting-row-busy' : ''}` },
          el(
            'button',
            {
              type: 'button',
              className: 'setting-row-main',
              'aria-label': UI.settingEditMapEntryLabel(row.label, entry.key),
              disabled,
              onClick: () => {
                if (isBusy()) return
                state.modal = openSettingModal(autoName, row, 'edit_map_entry', entry)
                render()
              },
            },
            el('span', { className: 'setting-list-item-text', title: entry.key }, entry.key),
            el(
              'span',
              { className: 'setting-row-right' },
              el('span', { className: 'setting-row-value' }, String(entry.value)),
            ),
          ),
          el(
            'span',
            { className: 'setting-row-tail' },
            entryBusy
              ? spinnerEl(true)
              : [
                  el('span', { className: 'setting-row-chevron' }, svgIcon('chevronRight', 13)),
                  el(
                    'button',
                    {
                      type: 'button',
                      className: 'setting-row-delete',
                      title: UI.settingRemoveMapEntryLabel(row.label, entry.key),
                      'aria-label': UI.settingRemoveMapEntryLabel(row.label, entry.key),
                      disabled,
                      onClick: (event) => {
                        event.stopPropagation()
                        const payload = buildRemoveMapEntryPayload(
                          snapshot,
                          bot,
                          autoName,
                          row.fieldKey,
                          entry.key,
                        )
                        void saveAutomationPatch(entryKey, payload)
                      },
                    },
                    svgIcon('close', 13),
                  ),
                ],
          ),
        )
      }),
    ]
  }

  const mode = row.type === 'enum' ? 'enum' : 'scalar'
  return el(
    'div',
    { className: `setting-row${busy ? ' setting-row-busy' : ''}` },
    el(
      'button',
      {
        type: 'button',
        className: 'setting-row-main',
        disabled,
        onClick: () => {
          if (isBusy()) return
          state.modal = openSettingModal(autoName, row, mode)
          render()
        },
      },
      el('span', { className: 'setting-row-label' }, row.label),
      el(
        'span',
        { className: 'setting-row-right' },
        row.isDefault
          ? el('span', { className: 'badge setting-row-default-badge' }, UI.settingDefaultHint)
          : null,
        row.notAllowed
          ? el('span', { className: 'badge badge-warning' }, UI.settingNotAllowedBadge)
          : null,
        el(
          'span',
          {
            className: `setting-row-value${row.notAllowed ? ' setting-row-value-unknown' : ''}`,
            title: row.valueText,
          },
          row.valueText,
        ),
      ),
    ),
    el(
      'span',
      { className: 'setting-row-tail' },
      busy
        ? spinnerEl(true)
        : el('span', { className: 'setting-row-chevron' }, svgIcon('chevronRight', 13)),
    ),
  )
}

function renderAutomationsSection(automations, snapshot, bot) {
  if (!automations) return null
  return el(
    'section',
    { className: 'section' },
    el(
      'div',
      { className: 'section-header' },
      el('h2', { className: 'section-title' }, automations.title),
    ),
    automations.supported.map((auto) => {
      const hasCardRows = auto.settingRows.length > 0 || auto.rows.length > 0
      return el(
        'div',
        { className: 'automation-group' },
        el(
          'div',
          { className: 'automation-header' },
          el('span', { className: 'automation-name' }, auto.name),
          auto.supportsWorkerModels
            ? el(
                'button',
                {
                  type: 'button',
                  className: 'icon-btn icon-btn-xs',
                  title: UI.addAutomationSetting(auto.name),
                  'aria-label': UI.addAutomationSetting(auto.name),
                  disabled: isBusy() || !auto.canAdd,
                  onClick: () => {
                    if (isBusy()) return
                    state.modal = openAddAutomationModal(snapshot, bot, auto.name, auto.scopeOptions)
                    render()
                  },
                },
                svgIcon('plus', 14),
              )
            : null,
        ),
        auto.error ? renderAlert(auto.error, 'file', null) : null,
        auto.settingsError ? renderAlert(auto.settingsError, 'warning', null) : null,
        hasCardRows
          ? el(
              'div',
              { className: 'group-card' },
              auto.settingRows.flatMap((row) => renderAutomationSettingRow(auto.name, row, snapshot, bot)),
              auto.rows.map((row) =>
                renderSettingRow(
                  row,
                  row.target.scope === 'default' ? agentIconName(row.agent) : 'bolt',
                ),
              ),
            )
          : null,
      )
    }),
    automations.unsupported.length > 0
      ? el(
          'div',
          { className: 'group-card' },
          automations.unsupported.map((auto) =>
            el(
              'div',
              { className: 'setting-row setting-row-static' },
              el('span', { className: 'setting-row-icon' }, svgIcon('automation', 13)),
              el('span', { className: 'setting-row-label' }, auto.name),
              el(
                'span',
                { className: 'setting-row-right' },
                el('span', { className: 'setting-row-value' }, auto.label),
              ),
            ),
          ),
        )
      : null,
  )
}

function renderPrefixedInput(modal) {
  return el(
    'div',
    { className: 'field-stack' },
    el('label', { className: 'field-label', for: 'setting-modal-input' }, UI.settingSkillNameLabel),
    el(
      'div',
      { className: 'setting-prefixed-input' },
      el('span', { className: 'setting-input-prefix' }, modal.extraPrefix),
      el('input', {
        id: 'setting-modal-input',
        type: 'text',
        className: 'setting-text-input',
        disabled: modal.saving,
        value: modal.value.slice(modal.extraPrefix.length),
        onInput: (event) => {
          state.modal = setSettingModalValue(state.modal, modal.extraPrefix + event.target.value)
        },
      }),
    ),
  )
}

function renderSettingModal(modal) {
  const isEnum = modal.mode === 'enum'
  const isPrefixed = isEnum && isPrefixedValue(modal)
  const isAddItem = modal.mode === 'add_list_item'
  const isAddMapEntry = modal.mode === 'add_map_entry'
  const isEditMapEntry = modal.mode === 'edit_map_entry'
  const isMapModal = isAddMapEntry || isEditMapEntry
  const isNumber = isMapModal || (!isAddItem && modal.fieldType === 'number')
  const submitLabel =
    isAddItem || isAddMapEntry ? UI.settingAddItemButton : UI.saveButton

  return el(
    'div',
    {
      className: 'modal-backdrop',
      onClick: (event) => {
        if (event.target === event.currentTarget) {
          requestCloseModal()
        }
      },
    },
    el(
      'div',
      {
        className: 'modal-dialog modal-dialog-compact',
        role: 'dialog',
        'aria-modal': 'true',
        'aria-label': modal.title,
      },
      el(
        'div',
        { className: 'modal-header' },
        el('h2', { className: 'modal-title' }, modal.title),
        el(
          'button',
          {
            type: 'button',
            className: 'icon-btn icon-btn-xs',
            'aria-label': UI.modalCloseLabel,
            disabled: modal.saving,
            onClick: () => requestCloseModal(),
          },
          svgIcon('close', 14),
        ),
      ),
      isEnum
        ? el(
            'div',
            { className: 'modal-body' },
            modal.notAllowedValue !== null
              ? el(
                  'div',
                  { className: 'modal-notice' },
                  renderAlert(UI.settingNotAllowedNotice(modal.notAllowedValue), 'warning', null),
                )
              : null,
            el(
              'div',
              { className: 'model-list', role: 'listbox' },
              modal.options.map((opt) => {
                const isPrefix = opt.value === modal.extraPrefix
                const selected = isSettingOptionSelected(modal, opt)
                return el(
                  'button',
                  {
                    type: 'button',
                    role: 'option',
                    'aria-selected': String(selected),
                    className: `model-item${selected ? ' model-item-selected' : ''}`,
                    disabled: modal.saving,
                    onClick: () => {
                      if (!isPrefix) {
                        void saveSettingModal(opt.value)
                        return
                      }
                      if (!selected) {
                        state.modal = setSettingModalValue(state.modal, opt.value)
                      }
                      render()
                    },
                  },
                  el(
                    'span',
                    { className: 'model-item-text' },
                    el('span', { className: 'model-item-label' }, opt.label),
                    opt.description
                      ? el('span', { className: 'model-item-description' }, opt.description)
                      : opt.label !== opt.value && !isPrefix
                        ? el('span', { className: 'model-item-id' }, opt.value)
                        : null,
                  ),
                  selected
                    ? el('span', { className: 'model-item-check' }, modal.saving ? spinnerEl(true) : svgIcon('check', 15))
                    : null,
                )
              }),
            ),
          )
        : null,
      !isEnum || isPrefixed
        ? el(
            'form',
            {
              className: 'modal-form',
              onSubmit: (event) => {
                event.preventDefault()
                void saveSettingModal()
              },
            },
            el(
              'div',
              { className: 'modal-controls modal-controls-plain' },
              isAddMapEntry
                ? el(
                    'div',
                    { className: 'field-stack' },
                    el('label', { className: 'field-label', for: 'setting-modal-key-input' }, UI.settingMapKeyLabel),
                    el('input', {
                      id: 'setting-modal-key-input',
                      type: 'text',
                      className: 'setting-text-input',
                      placeholder: UI.settingMapKeyPlaceholder,
                      disabled: modal.saving,
                      value: modal.mapKey,
                      onInput: (event) => {
                        state.modal = setSettingModalMapKey(state.modal, event.target.value)
                      },
                    }),
                    el('div', { className: 'field-hint' }, UI.settingMapKeyHint),
                  )
                : null,
              isEditMapEntry
                ? el(
                    'div',
                    { className: 'field-stack' },
                    el('span', { className: 'field-label' }, UI.settingMapKeyLabel),
                    el('div', { className: 'field-readonly' }, modal.mapKey),
                  )
                : null,
              isPrefixed
                ? renderPrefixedInput(modal)
                : isMapModal
                ? el(
                    'div',
                    { className: 'field-stack' },
                    el('label', { className: 'field-label', for: 'setting-modal-input' }, UI.settingMapValueLabel),
                    el('input', {
                      id: 'setting-modal-input',
                      type: 'number',
                      className: 'setting-text-input',
                      min: modal.min !== null ? String(modal.min) : undefined,
                      step: '1',
                      placeholder: UI.settingMapValuePlaceholder,
                      disabled: modal.saving,
                      value: modal.value,
                      onInput: (event) => {
                        state.modal = setSettingModalValue(state.modal, event.target.value)
                      },
                    }),
                  )
                : el('input', {
                    id: 'setting-modal-input',
                    type: isNumber ? 'number' : 'text',
                    className: 'setting-text-input',
                    min: isNumber && modal.min !== null ? String(modal.min) : undefined,
                    step: isNumber ? '1' : undefined,
                    placeholder: isAddItem ? UI.settingListItemPlaceholder : UI.settingValuePlaceholder,
                    disabled: modal.saving,
                    value: modal.value,
                    onInput: (event) => {
                      state.modal = setSettingModalValue(state.modal, event.target.value)
                    },
                  }),
            ),
            modal.error
              ? el('div', { className: 'modal-error' }, renderAlert(modal.error, modal.error.kind, null))
              : null,
            el(
              'div',
              { className: 'modal-footer' },
              el(
                'button',
                {
                  type: 'button',
                  className: 'btn btn-ghost',
                  disabled: modal.saving,
                  onClick: () => requestCloseModal(),
                },
                UI.cancelButton,
              ),
              el(
                'button',
                {
                  type: 'submit',
                  className: 'btn btn-primary',
                  disabled: modal.saving,
                },
                modal.saving ? [spinnerEl(true), UI.saving] : submitLabel,
              ),
            ),
          )
        : null,
      isEnum && !isPrefixed && modal.error
        ? el('div', { className: 'modal-error' }, renderAlert(modal.error, modal.error.kind, null))
        : null,
    ),
  )
}

function renderModal(snapshot) {
  const modal = state.modal
  if (!modal || !snapshot) return null
  if (modal.modalKind === 'setting') {
    return renderSettingModal(modal)
  }

  const modelList = getModalModelList(modal, snapshot)
  const effortState = getModalEffortState(modal, snapshot)
  const fallbackState = getModalFallbackState(modal, snapshot)
  const catalogEntry = snapshot.catalog[modal.agent]
  const canSave = Boolean(modal.agent && modal.spec.model) && !modal.saving

  const showScopeSelect = modal.mode === 'add' && modal.targetKind === 'automation'
  const showAgentSelect = modal.mode === 'add' && modal.agentOptions.length > 0

  return el(
    'div',
    {
      className: 'modal-backdrop',
      onClick: (event) => {
        if (event.target === event.currentTarget) {
          requestCloseModal()
        }
      },
    },
    el(
      'div',
      {
        className: 'modal-dialog',
        role: 'dialog',
        'aria-modal': 'true',
        'aria-label': modal.title,
      },
      el(
        'div',
        { className: 'modal-header' },
        el('h2', { className: 'modal-title' }, modal.title),
        el(
          'button',
          {
            type: 'button',
            className: 'icon-btn icon-btn-xs',
            'aria-label': UI.modalCloseLabel,
            disabled: modal.saving,
            onClick: () => requestCloseModal(),
          },
          svgIcon('close', 14),
        ),
      ),
      el(
        'div',
        { className: 'modal-controls' },
        showScopeSelect
          ? el(
              'div',
              { className: 'field-row' },
              el('label', { className: 'field-label', for: 'modal-scope' }, UI.modalScopeLabel),
              el(
                'select',
                {
                  id: 'modal-scope',
                  className: 'field-select',
                  disabled: modal.saving,
                  value: modal.scope,
                  onChange: (event) => {
                    state.modal = setModalScope(
                      state.modal,
                      snapshot,
                      activeBot(),
                      event.target.value,
                    )
                    render()
                  },
                },
                modal.scopeOptions.map((opt) =>
                  el('option', { value: opt.scope }, opt.label),
                ),
              ),
            )
          : null,
        showAgentSelect
          ? el(
              'div',
              { className: 'field-row' },
              el('label', { className: 'field-label', for: 'modal-agent' }, UI.modalAgentLabel),
              el(
                'select',
                {
                  id: 'modal-agent',
                  className: 'field-select',
                  disabled: modal.saving || modal.agentOptions.length <= 1,
                  value: modal.agent,
                  onChange: (event) => {
                    state.modal = setModalAgent(state.modal, snapshot, event.target.value)
                    render()
                  },
                },
                modal.agentOptions.map((opt) =>
                  el('option', { value: opt.value }, opt.label),
                ),
              ),
            )
          : null,
        el(
          'div',
          { className: 'search-wrap' },
          el('span', { className: 'search-icon' }, svgIcon('search', 13)),
          el('input', {
            id: 'modal-search',
            type: 'search',
            className: 'search-input',
            placeholder: UI.modalSearchPlaceholder,
            'aria-label': UI.modalSearchLabel,
            disabled: modal.saving,
            value: modal.searchQuery,
            onInput: (event) => {
              state.modal = setModalSearch(state.modal, event.target.value)
              updateModalListOnly(snapshot)
            },
          }),
        ),
        modelList.catalogUnavailable && catalogEntry && !catalogEntry.ok
          ? renderAlert(UI.catalogUnavailable(modal.agent, catalogEntry.error), 'warning', null)
          : null,
      ),
      el(
        'div',
        { className: 'modal-body', id: 'modal-list-container' },
        renderModalModelItems(modelList.items, modal.saving, snapshot),
      ),
      effortState.visible
        ? el(
            'div',
            { className: 'modal-section' },
            el(
              'div',
              { className: 'modal-section-title' },
              UI.modalEffortLabel,
              effortState.hasUnknownCurrent
                ? [' ', el('span', { className: 'badge badge-warning' }, UI.unknownValueBadge)]
                : null,
            ),
            el(
              'div',
              { className: 'effort-bar', role: 'radiogroup', 'aria-label': UI.modalEffortLabel },
              effortState.options.map((opt) => {
                const active = (modal.spec.effort ?? EFFORT_UNSET_VALUE) === opt.value
                return el(
                  'button',
                  {
                    type: 'button',
                    role: 'radio',
                    'aria-checked': String(active),
                    className: `effort-step${active ? ' effort-step-active' : ''}`,
                    disabled: modal.saving,
                    onClick: () => {
                      state.modal = setModalEffort(state.modal, opt.value)
                      render()
                    },
                  },
                  opt.label,
                )
              }),
            ),
          )
        : null,
      fallbackState.visible
        ? el(
            'div',
            { className: 'modal-section' },
            el('div', { className: 'modal-section-title' }, UI.modalFallbackSectionLabel),
            fallbackState.rows.length > 0
              ? el(
                  'div',
                  { className: 'fallback-list' },
                  fallbackState.rows.map((fbRow) =>
                    el(
                      'div',
                      { className: 'fallback-row' },
                      el('span', { className: 'fallback-rank' }, String(fbRow.rank)),
                      el(
                        'select',
                        {
                          className: 'field-select',
                          'aria-label': UI.fallbackModelSelectLabel(fbRow.rank),
                          disabled: modal.saving,
                          value: fbRow.value,
                          onChange: (event) => {
                            state.modal = replaceModalFallback(
                              state.modal,
                              fbRow.index,
                              event.target.value,
                            )
                            render()
                          },
                        },
                        fbRow.options.map((opt) =>
                          el('option', { value: opt.value }, opt.label),
                        ),
                      ),
                      fbRow.hasUnknownCurrent
                        ? el('span', { className: 'badge badge-warning' }, UI.unknownValueBadge)
                        : null,
                      fallbackState.rows.length > 1
                        ? el(
                            'div',
                            { className: 'fallback-actions' },
                            el(
                              'button',
                              {
                                type: 'button',
                                className: 'icon-btn icon-btn-xs',
                                title: UI.moveFallbackUpLabel(fbRow.rank),
                                'aria-label': UI.moveFallbackUpLabel(fbRow.rank),
                                disabled: modal.saving || fbRow.index === 0,
                                onClick: () => {
                                  state.modal = moveModalFallback(state.modal, fbRow.index, -1)
                                  render()
                                },
                              },
                              svgIcon('up', 12),
                            ),
                            el(
                              'button',
                              {
                                type: 'button',
                                className: 'icon-btn icon-btn-xs',
                                title: UI.moveFallbackDownLabel(fbRow.rank),
                                'aria-label': UI.moveFallbackDownLabel(fbRow.rank),
                                disabled:
                                  modal.saving || fbRow.index === fallbackState.rows.length - 1,
                                onClick: () => {
                                  state.modal = moveModalFallback(state.modal, fbRow.index, 1)
                                  render()
                                },
                              },
                              svgIcon('down', 12),
                            ),
                          )
                        : null,
                      el(
                        'button',
                        {
                          type: 'button',
                          className: 'icon-btn icon-btn-xs icon-btn-danger',
                          title: UI.removeFallbackLabel(fbRow.rank),
                          'aria-label': UI.removeFallbackLabel(fbRow.rank),
                          disabled: modal.saving,
                          onClick: () => {
                            state.modal = removeModalFallback(state.modal, fbRow.index)
                            render()
                          },
                        },
                        svgIcon('close', 12),
                      ),
                    ),
                  ),
                )
              : null,
            el(
              'div',
              { className: 'fallback-footer-row' },
              fallbackState.addOptions.length > 0
                ? el(
                    'select',
                    {
                      className: 'field-select',
                      'aria-label': UI.addFallbackLabel,
                      disabled: modal.saving,
                      value: '',
                      onChange: (event) => {
                        if (!event.target.value) return
                        state.modal = addModalFallback(state.modal, event.target.value)
                        render()
                      },
                    },
                    el('option', { value: '' }, UI.addFallbackPlaceholder),
                    fallbackState.addOptions.map((opt) =>
                      el('option', { value: opt.value }, opt.label),
                    ),
                  )
                : null,
              fallbackState.threshold
                ? el(
                    'div',
                    { className: 'threshold-wrap' },
                    el('span', { className: 'threshold-label' }, UI.minRemainingPercentLabel),
                    el(
                      'select',
                      {
                        className: 'field-select',
                        'aria-label': UI.minRemainingPercentLabel,
                        'aria-describedby': 'min-remaining-percent-hint',
                        disabled: modal.saving,
                        value: fallbackState.threshold.value,
                        onChange: (event) => {
                          state.modal = setModalMinRemainingPercent(
                            state.modal,
                            event.target.value,
                          )
                          render()
                        },
                      },
                      fallbackState.threshold.options.map((opt) =>
                        el('option', { value: opt.value }, opt.label),
                      ),
                    ),
                    fallbackState.threshold.hasUnknownCurrent
                      ? el('span', { className: 'badge badge-warning' }, UI.unknownValueBadge)
                      : null,
                  )
                : null,
            ),
            fallbackState.threshold
              ? el(
                  'div',
                  { id: 'min-remaining-percent-hint', className: 'field-hint' },
                  UI.minRemainingPercentHint,
                )
              : null,
          )
        : null,
      modal.error
        ? el('div', { className: 'modal-error' }, renderAlert(modal.error, modal.error.kind, null))
        : null,
      el(
        'div',
        { className: 'modal-footer' },
        el(
          'button',
          {
            type: 'button',
            className: 'btn btn-ghost',
            disabled: modal.saving,
            onClick: () => requestCloseModal(),
          },
          UI.cancelButton,
        ),
        el(
          'button',
          {
            type: 'button',
            className: 'btn btn-primary',
            disabled: !canSave,
            onClick: () => {
              void saveModal()
            },
          },
          modal.saving ? [spinnerEl(true), UI.saving] : UI.saveButton,
        ),
      ),
    ),
  )
}

function renderModalModelItems(items, saving, snapshot) {
  if (items.length === 0) {
    return el('div', { className: 'model-empty' }, UI.modalNoMatches)
  }
  return el(
    'div',
    { className: 'model-list', role: 'listbox' },
    items.map((item) =>
      el(
        'button',
        {
          type: 'button',
          role: 'option',
          'aria-selected': String(item.selected),
          className: `model-item${item.selected ? ' model-item-selected' : ''}`,
          disabled: saving,
          onClick: () => {
            state.modal = selectModalModel(state.modal, snapshot, item.id)
            render()
          },
        },
        el(
          'span',
          { className: 'model-item-text' },
          el(
            'span',
            { className: 'model-item-label-row' },
            el('span', { className: 'model-item-label' }, item.label),
            item.isUnknown
              ? el('span', { className: 'badge badge-warning' }, UI.unknownValueBadge)
              : null,
            item.isDefault
              ? el('span', { className: 'badge badge-accent' }, UI.defaultModelBadge)
              : null,
          ),
          item.label !== item.id ? el('span', { className: 'model-item-id' }, item.id) : null,
        ),
        item.selected
          ? el('span', { className: 'model-item-check' }, svgIcon('check', 15))
          : null,
      ),
    ),
  )
}

function updateModalListOnly(snapshot) {
  const container = document.getElementById('modal-list-container')
  if (!container || !state.modal) {
    render()
    return
  }
  const modelList = getModalModelList(state.modal, snapshot)
  container.replaceChildren(renderModalModelItems(modelList.items, state.modal.saving, snapshot))
}

function renderSkeleton() {
  return el(
    'div',
    { className: 'skeleton-stack', 'aria-label': UI.loadingSnapshot },
    el('div', { className: 'skeleton-heading' }),
    el('div', { className: 'skeleton-card' }),
    el('div', { className: 'skeleton-heading' }),
    el('div', { className: 'skeleton-card' }),
  )
}

function render() {
  if (!rootEl) return
  const snapshot = activeSnapshot()
  const bot = activeBot()

  const searchInputActive = document.activeElement?.id === 'modal-search'
  const searchSelectionStart = searchInputActive ? document.activeElement.selectionStart : null
  const searchSelectionEnd = searchInputActive ? document.activeElement.selectionEnd : null

  const nodes = [renderHeader(snapshot, bot)]

  if (state.error) {
    nodes.push(
      renderAlert(state.error, state.error.kind, () => {
        state.error = null
        render()
      }),
    )
  }

  if (state.notice) {
    nodes.push(
      renderAlert(state.notice, 'notice', () => {
        state.notice = null
        render()
      }),
    )
  }

  if (!snapshot) {
    if (!state.initialized || state.loading) {
      nodes.push(renderSkeleton())
    } else {
      nodes.push(
        el(
          'div',
          { className: 'empty-card' },
          svgIcon('bot', 22),
          el('div', null, UI.emptySnapshot),
          el(
            'button',
            {
              type: 'button',
              className: 'btn btn-secondary btn-xs',
              disabled: isBusy(),
              onClick: () => {
                void reloadPanel()
              },
            },
            UI.reload,
          ),
        ),
      )
    }
  } else {
    const sections = buildViewSections(snapshot, bot)
    const sectionNodes = [
      renderAgentSection(sections.server, UI.addServerSetting, () => {
        if (isBusy()) return
        state.modal = openAddServerModal(snapshot, sections.server.addableAgents)
        render()
      }),
    ]
    if (sections.bot && bot) {
      sectionNodes.push(
        renderAgentSection(sections.bot, UI.addBotSetting, () => {
          if (isBusy()) return
          state.modal = openAddBotModal(snapshot, bot, sections.bot.addableAgents)
          render()
        }),
      )
    } else {
      sectionNodes.push(el('div', { className: 'empty-card' }, UI.emptyBots))
    }
    if (sections.automations) {
      sectionNodes.push(renderAutomationsSection(sections.automations, snapshot, bot))
    }
    nodes.push(el('div', { className: 'sections' }, sectionNodes))
  }

  const modalNode = renderModal(snapshot)
  if (modalNode) {
    nodes.push(modalNode)
  }

  rootEl.replaceChildren(...nodes)

  if (searchInputActive) {
    const nextSearch = document.getElementById('modal-search')
    if (nextSearch) {
      nextSearch.focus()
      if (searchSelectionStart !== null && searchSelectionEnd !== null) {
        nextSearch.setSelectionRange(searchSelectionStart, searchSelectionEnd)
      }
    }
  } else if (state.modal?.mode === 'enum') {
    document.getElementById('setting-modal-input')?.focus()
  }
}

document.addEventListener('keydown', (event) => {
  if (event.key === 'Escape' && state.modal) {
    event.preventDefault()
    requestCloseModal()
  }
})

orca.on('theme', (theme) => {
  if (theme && (theme.colorScheme === 'light' || theme.colorScheme === 'dark')) {
    document.documentElement.dataset.theme = theme.colorScheme
  }
})

orca.on('workspace.changed', ({ context }) => {
  void handleWorkspaceContext(context)
})

render()
void initializePanel()
