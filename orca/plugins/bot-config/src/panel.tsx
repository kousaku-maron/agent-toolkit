import {
  Badge,
  Box,
  Button,
  Callout,
  Code,
  CodeView,
  Collapsible,
  EmptyState,
  Heading,
  IconButton,
  Row,
  Select,
  Separator,
  Skeleton,
  Spinner,
  Stack,
  Switch,
  Text,
  atom,
  derived,
  host,
  on,
  plugin,
  read,
  set,
  update,
  type PanelContext,
} from 'orca'
import './protocol.ts'
import type {
  AgentModelsMap,
  ApiErrorResult,
  AutomationEntry,
  AutomationWorkerModels,
  BotRecord,
  CatalogEntry,
  EffectiveResolution,
  EditPayload,
  HostOption,
  ModelSpec,
  PreviewResult,
  Snapshot,
  WorkspaceContextSummary,
} from './protocol.ts'
import {
  EFFORT_UNSET_VALUE,
  INHERIT_MODEL_VALUE,
  addFallbackModel,
  applyPrimaryModelChange,
  areAgentMapsEqual,
  buildAddFallbackOptions,
  buildAutomationPayload,
  buildBotOverridePayload,
  buildCatalogModelOptions,
  buildEffortOptions,
  buildFallbackRowOptions,
  buildGlobalPayload,
  buildMinRemainingPercentOptions,
  cloneModelSpec,
  defaultSpecForAgent,
  findBotInSnapshot,
  formatFallbackSummary,
  formatGlobalSummary,
  formatModelSpec,
  formatUnknownError,
  isAutomationDraftDirty,
  isBotOverrideDirty,
  matchHostAndBotForContext,
  moveFallbackModel,
  normalizeModelSpec,
  pickDefaultHostForNonBot,
  removeFallbackModel,
  replaceFallbackModel,
  setMinRemainingPercent,
  supportsFallbacks,
} from './core.ts'
import { UI } from './ui-text.ts'

const REQUEST_TIMEOUT_MS = 90_000
const DIFF_MAX_CHARS = 14_000
const DEFAULT_AGENTS = ['claude', 'antigravity', 'codex']

type PanelPhase = 'idle' | 'loading' | 'previewing' | 'saving'
type PanelError = { kind: 'conflict' | 'validation' | 'connection'; message: string }

interface BotOverrideDraft {
  enabled: boolean
  agents: AgentModelsMap
}

interface BotSelectionHint {
  dirName: string
  displayName: string
}

interface PreviewState {
  payload: EditPayload
  result: PreviewResult
}

const phaseAtom = atom<PanelPhase>('idle')
const initializedAtom = atom<boolean>(false)
const errorAtom = atom<PanelError | null>(null)
const noticeAtom = atom<string | null>(null)

const hostsAtom = atom<HostOption[]>([])
const selectedHostIdAtom = atom<string>('')
const snapshotsByHostAtom = atom<Record<string, Snapshot>>({})
const selectedBotDirAtom = atom<string>('')
const isBotContextAtom = atom<boolean>(false)

const globalDraftAtom = atom<AgentModelsMap>({})
const botDraftsAtom = atom<Record<string, BotOverrideDraft>>({})
const automationDraftsAtom = atom<Record<string, AutomationWorkerModels>>({})

const addGlobalAgentAtom = atom<string>('')
const addEventSelectionsAtom = atom<Record<string, string>>({})
const globalOpenAtom = atom<boolean>(false)

const previewAtom = atom<PreviewState | null>(null)

const busyAtom = derived(() => read(phaseAtom) !== 'idle')
const activeSnapshotAtom = derived<Snapshot | null>(() => {
  const hostId = read(selectedHostIdAtom)
  return hostId ? (read(snapshotsByHostAtom)[hostId] ?? null) : null
})

let latestContext: WorkspaceContextSummary | null = null
let hasContextEvent = false
let lastHandledContextKey = ''
let hostsLoaded = false
let loadSeq = 0
let pendingHostLoad: { hostId: string; botHint?: BotSelectionHint; nonBotSearch?: boolean } | null = null

function contextKey(context: WorkspaceContextSummary | null): string {
  if (!context) {
    return '__null__'
  }
  return `${context.workspaceId ?? ''}\0${context.displayName}\0${context.branch}`
}

function resetRuntimeTracking(): void {
  latestContext = null
  hasContextEvent = false
  lastHandledContextKey = ''
  hostsLoaded = false
  loadSeq = 0
  pendingHostLoad = null
}

function cloneAgentMap(source: AgentModelsMap): AgentModelsMap {
  const out: AgentModelsMap = {}
  for (const key of Object.keys(source)) {
    out[key] = cloneModelSpec(source[key])
  }
  return out
}

function cloneAutomationModels(source: AutomationWorkerModels | null): AutomationWorkerModels {
  const byEvent: Record<string, AgentModelsMap> = {}
  if (source?.by_event) {
    for (const ev of Object.keys(source.by_event)) {
      byEvent[ev] = cloneAgentMap(source.by_event[ev])
    }
  }
  return {
    default: source ? cloneAgentMap(source.default) : {},
    by_event: byEvent,
  }
}

function automationDraftKey(botDir: string, automationName: string): string {
  return `${botDir}:${automationName}`
}

function makeBotDraft(bot: BotRecord): BotOverrideDraft {
  return {
    enabled: bot.workerModels.exists && Object.keys(bot.workerModels.agents).length > 0,
    agents: cloneAgentMap(bot.workerModels.agents),
  }
}

function hydrateDraftsFromSnapshot(snapshot: Snapshot, botHint?: BotSelectionHint): void {
  set(globalDraftAtom, cloneAgentMap(snapshot.globalWorkerModels.agents))

  const nextBotDrafts: Record<string, BotOverrideDraft> = {}
  const nextAutoDrafts: Record<string, AutomationWorkerModels> = {}
  for (const bot of snapshot.bots) {
    nextBotDrafts[bot.dirName] = makeBotDraft(bot)
    for (const auto of bot.automations) {
      if (auto.supportsWorkerModels) {
        nextAutoDrafts[automationDraftKey(bot.dirName, auto.name)] = cloneAutomationModels(
          auto.workerModels,
        )
      }
    }
  }
  set(botDraftsAtom, nextBotDrafts)
  set(automationDraftsAtom, nextAutoDrafts)

  if (snapshot.bots.length === 0) {
    set(selectedBotDirAtom, '')
    set(isBotContextAtom, false)
    return
  }

  if (botHint) {
    const matched = findBotInSnapshot(snapshot, botHint)
    if (matched) {
      set(selectedBotDirAtom, matched.dirName)
      set(isBotContextAtom, true)
      return
    }
    set(selectedBotDirAtom, snapshot.bots[0].dirName)
    set(isBotContextAtom, false)
    return
  }

  const currentBot = read(selectedBotDirAtom)
  if (!snapshot.bots.some((b) => b.dirName === currentBot)) {
    set(selectedBotDirAtom, snapshot.bots[0].dirName)
  }
}

function applySnapshotForCurrentContext(hostId: string, snapshot: Snapshot, botHint?: BotSelectionHint): void {
  update(snapshotsByHostAtom, (prev) => ({ ...prev, [hostId]: snapshot }))
  if (botHint) {
    hydrateDraftsFromSnapshot(snapshot, botHint)
    return
  }
  const hosts = read(hostsAtom)
  const match = matchHostAndBotForContext(hosts, latestContext, read(snapshotsByHostAtom))
  if (match.kind === 'bot' && match.hostId === hostId) {
    hydrateDraftsFromSnapshot(snapshot, { dirName: match.dirName, displayName: match.displayName })
    return
  }
  set(isBotContextAtom, false)
  hydrateDraftsFromSnapshot(snapshot)
}

function apiErrorToPanelError(res: ApiErrorResult): PanelError {
  if (res.code === 'conflict') {
    return { kind: 'conflict', message: UI.conflictError }
  }
  if (res.code === 'validation_error') {
    return { kind: 'validation', message: res.error }
  }
  return { kind: 'connection', message: `${res.code}: ${res.error}` }
}

function availableAgentsFor(snapshot: Snapshot): string[] {
  const seen = new Set<string>(DEFAULT_AGENTS)
  for (const agent of Object.keys(snapshot.catalog)) {
    seen.add(agent)
  }
  for (const agent of Object.keys(snapshot.globalWorkerModels.agents)) {
    seen.add(agent)
  }
  for (const bot of snapshot.bots) {
    if (bot.agent) {
      seen.add(bot.agent)
    }
  }
  return Array.from(seen).sort()
}

function nextSpecForModelChange(
  snapshot: Snapshot,
  agent: string,
  currentSpec: ModelSpec,
  newModel: string,
): ModelSpec {
  const entry = snapshot.catalog[agent]
  let nextEffort: string | null = null
  if (entry && entry.ok && entry.supportsEffort) {
    const model = entry.models.find((m) => m.id === newModel)
    if (model && model.efforts.length > 0) {
      nextEffort =
        currentSpec.effort && model.efforts.some((e) => e.value === currentSpec.effort)
          ? currentSpec.effort
          : model.defaultEffort
    }
  }
  return applyPrimaryModelChange(agent, currentSpec, { model: newModel, effort: nextEffort })
}

function updateBotDraft(botDir: string, updater: (prev: BotOverrideDraft) => BotOverrideDraft): void {
  update(botDraftsAtom, (prev) => {
    const existing = prev[botDir] ?? { enabled: false, agents: {} }
    return { ...prev, [botDir]: updater(existing) }
  })
}

function updateAutomationDraft(
  botDir: string,
  automationName: string,
  updater: (prev: AutomationWorkerModels) => AutomationWorkerModels,
): void {
  const key = automationDraftKey(botDir, automationName)
  update(automationDraftsAtom, (prev) => {
    const existing = prev[key] ?? { default: {}, by_event: {} }
    return { ...prev, [key]: updater(existing) }
  })
}

function clearPreviewIfTarget(matches: (payload: EditPayload) => boolean): void {
  const current = read(previewAtom)
  if (current && matches(current.payload)) {
    set(previewAtom, null)
  }
}

function addDefaultEntry(
  snapshot: Snapshot,
  prev: AgentModelsMap,
  agent: string,
): AgentModelsMap {
  if (!agent || agent in prev) {
    return prev
  }
  const spec = defaultSpecForAgent(snapshot.catalog[agent])
  if (!spec) {
    return prev
  }
  return { ...prev, [agent]: spec }
}

function effectiveSummaryParts(
  res: EffectiveResolution | undefined,
  catalog?: Readonly<Record<string, CatalogEntry>>,
): {
  text: string
  fallbackText: string | null
  source: 'override' | 'bot' | 'global' | 'default' | null
  isError: boolean
} {
  if (!res) {
    return { text: UI.noModelSet, fallbackText: null, source: null, isError: false }
  }
  if ('error' in res) {
    return { text: res.error, fallbackText: null, source: null, isError: true }
  }
  return {
    text: formatModelSpec(res.model, res.effort, UI.noModelSet),
    fallbackText: formatFallbackSummary(res, catalog?.[res.agent]),
    source: res.source,
    isError: false,
  }
}

function hostDisplayLabel(hostId: string, hosts: readonly HostOption[]): string {
  const found = hosts.find((h) => h.hostId === hostId)
  if (!found) {
    return hostId
  }
  return found.isLocal ? UI.localHostLabel : found.label
}

async function fetchSnapshotForHost(
  hostId: string,
  options: { botHint?: BotSelectionHint; nonBotSearch?: boolean } = {},
): Promise<void> {
  if (read(busyAtom)) {
    pendingHostLoad = {
      hostId,
      botHint: options.botHint,
      nonBotSearch: options.nonBotSearch,
    }
    return
  }

  const seq = ++loadSeq
  set(phaseAtom, 'loading')
  set(errorAtom, null)
  set(noticeAtom, null)
  set(previewAtom, null)
  set(selectedHostIdAtom, hostId)

  try {
    const res = await plugin.request(
      'botConfig.snapshot',
      { hostId },
      { timeoutMs: REQUEST_TIMEOUT_MS },
    )
    if (seq !== loadSeq) {
      return
    }
    if (!res.ok) {
      set(errorAtom, apiErrorToPanelError(res))
      return
    }
    if (options.nonBotSearch && res.bots.length === 0) {
      update(snapshotsByHostAtom, (prev) => ({ ...prev, [hostId]: res }))
      const nextHostId = pickDefaultHostForNonBot(read(hostsAtom), read(snapshotsByHostAtom))
      if (nextHostId && nextHostId !== hostId) {
        pendingHostLoad = { hostId: nextHostId, nonBotSearch: true }
        return
      }
    }
    applySnapshotForCurrentContext(hostId, res, options.botHint)
  } catch (err) {
    if (seq === loadSeq) {
      set(errorAtom, { kind: 'connection', message: formatUnknownError(err) })
    }
  } finally {
    if (seq === loadSeq) {
      set(phaseAtom, 'idle')
      set(initializedAtom, true)
      const next = pendingHostLoad
      pendingHostLoad = null
      if (next) {
        void fetchSnapshotForHost(next.hostId, next)
      }
    }
  }
}

async function handleWorkspaceContext(context: WorkspaceContextSummary | null): Promise<void> {
  const key = contextKey(context)
  const hadEvent = hasContextEvent
  latestContext = context
  hasContextEvent = true
  if (!hostsLoaded) {
    return
  }
  if (hadEvent && key === lastHandledContextKey) {
    return
  }
  lastHandledContextKey = key

  const hosts = read(hostsAtom)
  const cache = read(snapshotsByHostAtom)
  const match = matchHostAndBotForContext(hosts, context, cache)

  if (match.kind === 'bot') {
    const currentHostId = read(selectedHostIdAtom)
    const cached = cache[match.hostId]
    const botHint: BotSelectionHint = {
      dirName: match.dirName,
      displayName: match.displayName,
    }

    if (match.hostId === currentHostId && cached) {
      const matchedBot = findBotInSnapshot(cached, botHint)
      if (matchedBot) {
        set(isBotContextAtom, true)
        if (read(selectedBotDirAtom) !== matchedBot.dirName) {
          set(selectedBotDirAtom, matchedBot.dirName)
          set(previewAtom, null)
          set(noticeAtom, null)
        }
      } else {
        set(isBotContextAtom, false)
      }
      set(errorAtom, null)
      return
    }

    set(isBotContextAtom, true)
    await fetchSnapshotForHost(match.hostId, { botHint })
    return
  }

  set(isBotContextAtom, false)
  const currentHostId = read(selectedHostIdAtom)
  const currentSnapshot = currentHostId ? cache[currentHostId] : undefined
  if (currentSnapshot && currentSnapshot.bots.length > 0) {
    return
  }
  const fallbackHostId = pickDefaultHostForNonBot(hosts, cache)
  if (!fallbackHostId) {
    return
  }
  await fetchSnapshotForHost(fallbackHostId, { nonBotSearch: true })
}

async function initializePanel(): Promise<void> {
  set(phaseAtom, 'loading')
  set(errorAtom, null)
  set(noticeAtom, null)
  set(previewAtom, null)

  let initialContext: WorkspaceContextSummary | null = null
  try {
    const [ctxRes, hostInfo] = await Promise.all([
      host.call('workspace.readContext').catch(() => null),
      plugin.request('botConfig.listHosts', undefined, { timeoutMs: REQUEST_TIMEOUT_MS }),
    ])
    initialContext = ctxRes
    set(hostsAtom, hostInfo.hosts)
    hostsLoaded = true

    if (!hasContextEvent) {
      latestContext = initialContext
      hasContextEvent = true
    }
    lastHandledContextKey = contextKey(latestContext)

    if (hostInfo.hosts.length === 0) {
      set(selectedHostIdAtom, '')
      set(errorAtom, { kind: 'connection', message: UI.noHostAvailable })
      set(phaseAtom, 'idle')
      set(initializedAtom, true)
      return
    }

    const match = matchHostAndBotForContext(hostInfo.hosts, latestContext)
    set(phaseAtom, 'idle')
    if (match.kind === 'bot') {
      set(isBotContextAtom, true)
      await fetchSnapshotForHost(match.hostId, {
        botHint: { dirName: match.dirName, displayName: match.displayName },
      })
      return
    }

    set(isBotContextAtom, false)
    const targetHostId =
      pickDefaultHostForNonBot(hostInfo.hosts) ?? hostInfo.selectedHostId ?? ''
    if (!targetHostId) {
      set(selectedHostIdAtom, '')
      set(errorAtom, { kind: 'connection', message: UI.noHostAvailable })
      set(initializedAtom, true)
      return
    }
    await fetchSnapshotForHost(targetHostId, { nonBotSearch: true })
  } catch (err) {
    set(errorAtom, { kind: 'connection', message: formatUnknownError(err) })
    set(phaseAtom, 'idle')
    set(initializedAtom, true)
  }
}

async function reloadPanel(): Promise<void> {
  if (read(busyAtom)) {
    return
  }
  const currentHostId = read(selectedHostIdAtom)
  if (!currentHostId) {
    await initializePanel()
    return
  }

  set(phaseAtom, 'loading')
  set(errorAtom, null)
  set(noticeAtom, null)
  set(previewAtom, null)
  const seq = ++loadSeq

  try {
    const hostInfo = await plugin.request('botConfig.listHosts', undefined, {
      timeoutMs: REQUEST_TIMEOUT_MS,
    })
    if (seq !== loadSeq) {
      return
    }
    set(hostsAtom, hostInfo.hosts)
    hostsLoaded = true

    const targetHostId = hostInfo.hosts.some((h) => h.hostId === currentHostId)
      ? currentHostId
      : (pickDefaultHostForNonBot(hostInfo.hosts) ?? hostInfo.selectedHostId ?? '')
    if (!targetHostId) {
      set(selectedHostIdAtom, '')
      set(errorAtom, { kind: 'connection', message: UI.noHostAvailable })
      return
    }
    set(selectedHostIdAtom, targetHostId)
    const res = await plugin.request(
      'botConfig.snapshot',
      { hostId: targetHostId },
      { timeoutMs: REQUEST_TIMEOUT_MS },
    )
    if (seq !== loadSeq) {
      return
    }
    if (!res.ok) {
      set(errorAtom, apiErrorToPanelError(res))
      return
    }
    applySnapshotForCurrentContext(targetHostId, res)
  } catch (err) {
    if (seq === loadSeq) {
      set(errorAtom, { kind: 'connection', message: formatUnknownError(err) })
    }
  } finally {
    if (seq === loadSeq) {
      set(phaseAtom, 'idle')
      set(initializedAtom, true)
      const next = pendingHostLoad
      pendingHostLoad = null
      if (next) {
        void fetchSnapshotForHost(next.hostId, next)
      }
    }
  }
}

async function requestPreview(payload: EditPayload): Promise<void> {
  if (read(busyAtom)) {
    return
  }
  const hostId = read(selectedHostIdAtom)
  if (!hostId) {
    set(errorAtom, { kind: 'connection', message: UI.noHostAvailable })
    return
  }
  set(phaseAtom, 'previewing')
  set(errorAtom, null)
  set(noticeAtom, null)
  try {
    const res = await plugin.request(
      'botConfig.preview',
      { hostId, payload },
      { timeoutMs: REQUEST_TIMEOUT_MS },
    )
    if (!res.ok) {
      if (res.code === 'conflict') {
        set(previewAtom, null)
      }
      set(errorAtom, apiErrorToPanelError(res))
      return
    }
    set(previewAtom, { payload, result: res })
  } catch (err) {
    set(errorAtom, { kind: 'connection', message: formatUnknownError(err) })
  } finally {
    set(phaseAtom, 'idle')
  }
}

async function confirmSave(): Promise<void> {
  const pending = read(previewAtom)
  if (!pending || read(busyAtom)) {
    return
  }
  const hostId = read(selectedHostIdAtom)
  if (!hostId) {
    set(errorAtom, { kind: 'connection', message: UI.noHostAvailable })
    return
  }
  set(phaseAtom, 'saving')
  set(errorAtom, null)
  set(noticeAtom, null)
  try {
    const res = await plugin.request(
      'botConfig.save',
      { hostId, payload: pending.payload },
      { timeoutMs: REQUEST_TIMEOUT_MS },
    )
    if (!res.ok) {
      if (res.code === 'conflict') {
        set(previewAtom, null)
      }
      set(errorAtom, apiErrorToPanelError(res))
      return
    }
    applySnapshotForCurrentContext(hostId, res.snapshot)
    set(previewAtom, null)
    set(noticeAtom, UI.saveSuccess(res.path, res.action))
  } catch (err) {
    set(errorAtom, { kind: 'connection', message: formatUnknownError(err) })
  } finally {
    set(phaseAtom, 'idle')
  }
}

function ActionBar(props: {
  busy: boolean
  onReset: () => void
  onPreview: () => void
}) {
  const { busy, onReset, onPreview } = props
  return (
    <Row justify="end" gap="xs">
      <Button variant="ghost" size="sm" disabled={busy} onPress={onReset}>
        {UI.resetButton}
      </Button>
      <Button variant="solid" tone="accent" size="sm" disabled={busy} onPress={onPreview}>
        {UI.previewButton}
      </Button>
    </Row>
  )
}

function FallbackControls(props: {
  snapshot: Snapshot
  agent: string
  scopeLabel: string
  spec: ModelSpec
  disabled: boolean
  onChangeSpec: (next: ModelSpec) => void
}) {
  const { snapshot, agent, scopeLabel, spec, disabled, onChangeSpec } = props
  if (!supportsFallbacks(agent) || !spec.model) {
    return null
  }
  const entry = snapshot.catalog[agent]
  const fallbacks = spec.fallbacks ?? []
  const labelFormatters = {
    formatCurrentValue: UI.currentValueOption,
    defaultModelSuffix: UI.defaultModelSuffix,
  }
  const addOptions = buildAddFallbackOptions(entry, spec, labelFormatters)
  if (addOptions.length === 0 && fallbacks.length === 0) {
    return null
  }
  const thresholdState = buildMinRemainingPercentOptions(spec.minRemainingPercent, {
    formatCurrentValue: UI.currentValueOption,
    defaultPercentLabel: UI.minRemainingPercentDefaultOption,
    percentLabel: UI.minRemainingPercentOption,
  })

  return (
    <Stack gap="xs">
      {fallbacks.map((fb, index) => {
        const rowState = buildFallbackRowOptions(entry, spec, index, labelFormatters)
        const rank = index + 1
        return (
          <Row gap="xs" align="center">
            <Badge tone="neutral">{String(rank)}</Badge>
            <Box grow>
              <Select
                label={UI.fallbackModelSelectLabel(scopeLabel, rank)}
                labelHidden
                value={fb}
                options={rowState.options}
                disabled={disabled}
                onChange={(nextModel) => {
                  onChangeSpec(replaceFallbackModel(agent, spec, index, nextModel))
                }}
              />
            </Box>
            {rowState.hasUnknownCurrent ? (
              <Badge tone="warning">{UI.unknownValueBadge}</Badge>
            ) : null}
            {fallbacks.length > 1 ? (
              <Row gap="xs" align="center">
                <Button
                  variant="ghost"
                  size="xs"
                  tooltip={UI.moveFallbackUpTooltip(scopeLabel, rank)}
                  disabled={disabled || index === 0}
                  onPress={() => {
                    onChangeSpec(moveFallbackModel(agent, spec, index, -1))
                  }}
                >
                  ↑
                </Button>
                <Button
                  variant="ghost"
                  size="xs"
                  tooltip={UI.moveFallbackDownTooltip(scopeLabel, rank)}
                  disabled={disabled || index === fallbacks.length - 1}
                  onPress={() => {
                    onChangeSpec(moveFallbackModel(agent, spec, index, 1))
                  }}
                >
                  ↓
                </Button>
              </Row>
            ) : null}
            <IconButton
              icon="delete"
              label={UI.removeFallbackLabel(scopeLabel, rank)}
              tooltip={UI.removeFallbackLabel(scopeLabel, rank)}
              variant="ghost"
              size="xs"
              tone="danger"
              disabled={disabled}
              onPress={() => {
                onChangeSpec(removeFallbackModel(agent, spec, index))
              }}
            />
          </Row>
        )
      })}

      <Row gap="xs" align="center" wrap>
        {addOptions.length > 0 ? (
          <Box grow>
            <Select
              label={UI.addFallbackSelectLabel(scopeLabel)}
              labelHidden
              value=""
              placeholder={UI.addFallbackPlaceholder}
              options={addOptions}
              disabled={disabled}
              onChange={(nextModel) => {
                if (!nextModel) return
                onChangeSpec(addFallbackModel(agent, spec, nextModel))
              }}
            />
          </Box>
        ) : null}
        {fallbacks.length > 0 ? (
          <Row gap="xs" align="center">
            <Text size="xs" muted>
              {UI.minRemainingPercentLabel}
            </Text>
            <Select
              label={UI.minRemainingPercentSelectLabel(scopeLabel)}
              labelHidden
              value={thresholdState.value}
              options={thresholdState.options}
              disabled={disabled}
              onChange={(nextValue) => {
                if (nextValue.trim() === '') return
                const parsed = Number(nextValue)
                if (!Number.isInteger(parsed)) return
                onChangeSpec(setMinRemainingPercent(agent, spec, parsed))
              }}
            />
            {thresholdState.hasUnknownCurrent ? (
              <Badge tone="warning">{UI.unknownValueBadge}</Badge>
            ) : null}
          </Row>
        ) : null}
      </Row>
    </Stack>
  )
}

function ModelEffortControls(props: {
  snapshot: Snapshot
  agent: string
  spec: ModelSpec
  modelLabel: string
  effortLabel: string
  fallbackScopeLabel?: string
  disabled: boolean
  includeInherit?: boolean
  onChangeSpec: (next: ModelSpec | null) => void
}) {
  const {
    snapshot,
    agent,
    spec,
    modelLabel,
    effortLabel,
    fallbackScopeLabel,
    disabled,
    includeInherit = false,
    onChangeSpec,
  } = props
  const entry = snapshot.catalog[agent]
  const modelState = buildCatalogModelOptions(entry, spec.model || null, {
    formatCurrentValue: UI.currentValueOption,
    defaultModelSuffix: UI.defaultModelSuffix,
  })
  const options = includeInherit
    ? [{ value: INHERIT_MODEL_VALUE, label: UI.inheritOption }, ...modelState.options]
    : modelState.options
  const isInherited = includeInherit && !spec.model
  const effortState = isInherited
    ? { visible: false, options: [], hasUnknownCurrent: false, defaultEffort: null }
    : buildEffortOptions(entry, spec.model, spec.effort, {
        formatCurrentValue: UI.currentValueOption,
        effortUnsetLabel: UI.effortUnset,
      })

  return (
    <Stack gap="xs">
      {entry && !entry.ok ? (
        <Callout tone="warning" icon="warning">
          {UI.catalogUnavailable(agent, entry.error)}
        </Callout>
      ) : null}
      <Row gap="xs" align="center" wrap>
        <Box grow>
          <Select
            label={modelLabel}
            labelHidden
            value={isInherited ? INHERIT_MODEL_VALUE : spec.model}
            placeholder={UI.noModelSelected}
            options={options}
            disabled={disabled || options.length === 0}
            onChange={(nextModel) => {
              if (includeInherit && nextModel === INHERIT_MODEL_VALUE) {
                onChangeSpec(null)
                return
              }
              onChangeSpec(nextSpecForModelChange(snapshot, agent, spec, nextModel))
            }}
          />
        </Box>
        {effortState.visible ? (
          <Select
            label={effortLabel}
            labelHidden
            value={spec.effort ?? EFFORT_UNSET_VALUE}
            options={effortState.options}
            disabled={disabled}
            onChange={(nextEffort) => {
              onChangeSpec(
                normalizeModelSpec(agent, {
                  ...spec,
                  effort: nextEffort === EFFORT_UNSET_VALUE ? null : nextEffort,
                }),
              )
            }}
          />
        ) : null}
        {modelState.hasUnknownCurrent || effortState.hasUnknownCurrent ? (
          <Badge tone="warning">{UI.unknownValueBadge}</Badge>
        ) : null}
      </Row>
      {!isInherited && fallbackScopeLabel ? (
        <FallbackControls
          snapshot={snapshot}
          agent={agent}
          scopeLabel={fallbackScopeLabel}
          spec={spec}
          disabled={disabled}
          onChangeSpec={(next) => onChangeSpec(next)}
        />
      ) : null}
    </Stack>
  )
}

function DefaultWorkerSection(props: { snapshot: Snapshot; bot: BotRecord; busy: boolean }) {
  const { snapshot, bot, busy } = props
  const botDrafts = read(botDraftsAtom)
  const draft: BotOverrideDraft = botDrafts[bot.dirName] ?? makeBotDraft(bot)
  const dirty = isBotOverrideDirty(bot, draft.enabled, draft.agents)
  const eff = effectiveSummaryParts(bot.effective.default, snapshot.catalog)
  const agentKey = bot.agent
  const activeSpec = agentKey ? draft.agents[agentKey] : undefined
  const fallbackKeys = !agentKey ? Object.keys(draft.agents).sort() : []

  return (
    <Stack gap="sm">
      <Text size="xs" weight="semibold" muted>
        {UI.defaultWorkerHeading}
      </Text>

      <Box background="muted" radius="md" padding="sm">
        <Stack gap="xs">
          <Row justify="between" align="center" gap="xs">
            <Text
              size="sm"
              weight="medium"
              tone={eff.isError ? 'danger' : 'neutral'}
              truncate
            >
              {eff.text}
            </Text>
            {eff.source ? (
              <Badge
                tone={eff.source === 'bot' || eff.source === 'override' ? 'accent' : 'neutral'}
              >
                {UI.sourceLabels[eff.source]}
              </Badge>
            ) : (
              <Badge tone="danger">{UI.fileErrorTitle}</Badge>
            )}
          </Row>
          {eff.fallbackText ? (
            <Text size="xs" muted truncate>
              {eff.fallbackText}
            </Text>
          ) : null}
        </Stack>
      </Box>

      {bot.workerModels.error ? (
        <Callout tone="danger" title={UI.fileErrorTitle} icon="error">
          {bot.workerModels.error}
        </Callout>
      ) : null}

      {bot.agentError ? (
        <Callout tone="warning" icon="warning">
          {bot.agentError}
        </Callout>
      ) : null}

      <Switch
        label={UI.overrideSwitchLabel}
        checked={draft.enabled}
        disabled={busy}
        onChange={(checked) => {
          updateBotDraft(bot.dirName, (prev) => {
            if (!checked) {
              return { ...prev, enabled: false }
            }
            if (agentKey && !prev.agents[agentKey]) {
              const initial = defaultSpecForAgent(snapshot.catalog[agentKey])
              if (initial) {
                return { enabled: true, agents: { ...prev.agents, [agentKey]: initial } }
              }
            }
            return { ...prev, enabled: true }
          })
        }}
      />

      {draft.enabled ? (
        agentKey ? (
          activeSpec ? (
            <ModelEffortControls
              snapshot={snapshot}
              agent={agentKey}
              spec={activeSpec}
              modelLabel={UI.modelSelectLabel(agentKey)}
              effortLabel={UI.effortSelectLabel(agentKey)}
              fallbackScopeLabel={agentKey}
              disabled={busy}
              onChangeSpec={(next) => {
                if (!next) return
                updateBotDraft(bot.dirName, (prev) => ({
                  ...prev,
                  agents: { ...prev.agents, [agentKey]: next },
                }))
              }}
            />
          ) : (
            <Callout tone="warning" icon="warning">
              {UI.catalogUnavailable(agentKey, UI.noModelSet)}
            </Callout>
          )
        ) : fallbackKeys.length === 0 ? (
          <Callout tone="warning" icon="warning">
            {UI.botAgentMissing}
          </Callout>
        ) : (
          <Stack gap="xs">
            {fallbackKeys.map((agent) => (
              <Stack gap="xs">
                <Text size="xs" weight="semibold" muted>
                  {agent}
                </Text>
                <ModelEffortControls
                  snapshot={snapshot}
                  agent={agent}
                  spec={draft.agents[agent]}
                  modelLabel={UI.modelSelectLabel(agent)}
                  effortLabel={UI.effortSelectLabel(agent)}
                  fallbackScopeLabel={agent}
                  disabled={busy}
                  onChangeSpec={(next) => {
                    if (!next) return
                    updateBotDraft(bot.dirName, (prev) => ({
                      ...prev,
                      agents: { ...prev.agents, [agent]: next },
                    }))
                  }}
                />
              </Stack>
            ))}
          </Stack>
        )
      ) : null}

      {dirty ? (
        <ActionBar
          busy={busy}
          onReset={() => {
            update(botDraftsAtom, (prev) => ({ ...prev, [bot.dirName]: makeBotDraft(bot) }))
            clearPreviewIfTarget(
              (payload) =>
                payload.target.kind === 'bot_worker_models' &&
                payload.target.botDir === bot.dirName,
            )
          }}
          onPreview={() => {
            const latest = read(botDraftsAtom)[bot.dirName] ?? makeBotDraft(bot)
            void requestPreview(
              buildBotOverridePayload(
                bot.dirName,
                bot.workerModels.sha256,
                latest.enabled,
                latest.agents,
              ),
            )
          }}
        />
      ) : null}
    </Stack>
  )
}

function EditableAutomationBlock(props: {
  snapshot: Snapshot
  bot: BotRecord
  automation: AutomationEntry
  busy: boolean
}) {
  const { snapshot, bot, automation, busy } = props
  const autoDrafts = read(automationDraftsAtom)
  const addEventSelections = read(addEventSelectionsAtom)
  const key = automationDraftKey(bot.dirName, automation.name)
  const draft: AutomationWorkerModels = autoDrafts[key] ?? cloneAutomationModels(automation.workerModels)
  const dirty = isAutomationDraftDirty(automation.workerModels, draft, automation.supportsByEvent)
  const agentKey = bot.agent ?? Object.keys(draft.default)[0] ?? null
  const effDefault = effectiveSummaryParts(
    bot.effective.automations[automation.name]?.default,
    snapshot.catalog,
  )

  const currentDefaultSpec: ModelSpec =
    (agentKey ? draft.default[agentKey] : undefined) ?? { model: '', effort: null }

  const draftEvents = Object.keys(draft.by_event ?? {}).sort()
  const addableEvents = automation.supportsByEvent
    ? automation.supportedEvents.filter((ev) => !draftEvents.includes(ev))
    : []
  const selectedAddEvent = addEventSelections[key] ?? ''
  const effectiveAddEvent = addableEvents.includes(selectedAddEvent)
    ? selectedAddEvent
    : (addableEvents[0] ?? '')
  const canAddEvent =
    effectiveAddEvent !== '' &&
    agentKey !== null &&
    defaultSpecForAgent(snapshot.catalog[agentKey]) !== null

  return (
    <Box border radius="md" padding="sm" gap="sm">
      <Stack gap="xs">
        <Row justify="between" align="center" gap="xs">
          <Text size="sm" weight="semibold">
            {automation.name}
          </Text>
          <Badge tone={effDefault.isError ? 'danger' : 'neutral'}>{effDefault.text}</Badge>
        </Row>
        {effDefault.fallbackText ? (
          <Text size="xs" muted truncate>
            {effDefault.fallbackText}
          </Text>
        ) : null}
      </Stack>

      {automation.error ? (
        <Callout tone="danger" title={UI.fileErrorTitle} icon="error">
          {automation.error}
        </Callout>
      ) : null}

      {agentKey ? (
        <ModelEffortControls
          snapshot={snapshot}
          agent={agentKey}
          spec={currentDefaultSpec}
          modelLabel={UI.automationDefaultModelSelectLabel(automation.name)}
          effortLabel={UI.automationDefaultEffortSelectLabel(automation.name)}
          fallbackScopeLabel={`${automation.name} default`}
          disabled={busy}
          includeInherit
          onChangeSpec={(next) => {
            updateAutomationDraft(bot.dirName, automation.name, (prev) => {
              const nextDefault = cloneAgentMap(prev.default)
              if (next === null) {
                delete nextDefault[agentKey]
              } else {
                nextDefault[agentKey] = next
              }
              return { ...prev, default: nextDefault }
            })
          }}
        />
      ) : (
        <Text size="xs" muted>
          {UI.botAgentMissing}
        </Text>
      )}

      {automation.supportsByEvent ? (
        <Stack gap="xs">
          {draftEvents.map((ev) => {
            const evAgents = draft.by_event?.[ev] ?? {}
            const evAgentKey = agentKey ?? Object.keys(evAgents)[0] ?? null
            const evSpec = evAgentKey ? evAgents[evAgentKey] : undefined
            const evEntry = evAgentKey ? snapshot.catalog[evAgentKey] : undefined
            const evModelState = evAgentKey
              ? buildCatalogModelOptions(evEntry, evSpec?.model || null, {
                  formatCurrentValue: UI.currentValueOption,
                  defaultModelSuffix: UI.defaultModelSuffix,
                })
              : null
            const evEffortState =
              evAgentKey && evSpec?.model
                ? buildEffortOptions(evEntry, evSpec.model, evSpec.effort, {
                    formatCurrentValue: UI.currentValueOption,
                    effortUnsetLabel: UI.effortUnset,
                  })
                : null

            return (
              <Stack gap="xs">
                <Row gap="xs" align="center" wrap>
                  <Badge tone="neutral">{ev}</Badge>
                  {evAgentKey && evModelState ? (
                    <Box grow>
                      <Select
                        label={UI.eventModelSelectLabel(ev)}
                        labelHidden
                        value={evSpec?.model ?? ''}
                        placeholder={UI.noModelSelected}
                        options={evModelState.options}
                        disabled={busy || evModelState.options.length === 0}
                        onChange={(nextModel) => {
                          const nextSpec = nextSpecForModelChange(
                            snapshot,
                            evAgentKey,
                            evSpec ?? { model: '', effort: null },
                            nextModel,
                          )
                          updateAutomationDraft(bot.dirName, automation.name, (prev) => ({
                            ...prev,
                            by_event: {
                              ...(prev.by_event ?? {}),
                              [ev]: { ...(prev.by_event?.[ev] ?? {}), [evAgentKey]: nextSpec },
                            },
                          }))
                        }}
                      />
                    </Box>
                  ) : null}
                  {evAgentKey && evSpec?.model && evEffortState?.visible ? (
                    <Select
                      label={UI.eventEffortSelectLabel(ev)}
                      labelHidden
                      value={evSpec.effort ?? EFFORT_UNSET_VALUE}
                      options={evEffortState.options}
                      disabled={busy}
                      onChange={(nextEffort) => {
                        const nextSpec = normalizeModelSpec(evAgentKey, {
                          ...evSpec,
                          effort: nextEffort === EFFORT_UNSET_VALUE ? null : nextEffort,
                        })
                        updateAutomationDraft(bot.dirName, automation.name, (prev) => ({
                          ...prev,
                          by_event: {
                            ...(prev.by_event ?? {}),
                            [ev]: {
                              ...(prev.by_event?.[ev] ?? {}),
                              [evAgentKey]: nextSpec,
                            },
                          },
                        }))
                      }}
                    />
                  ) : null}
                  <IconButton
                    icon="delete"
                    label={UI.removeEventLabel(ev)}
                    tooltip={UI.removeEventLabel(ev)}
                    variant="ghost"
                    size="xs"
                    tone="danger"
                    disabled={busy}
                    onPress={() => {
                      updateAutomationDraft(bot.dirName, automation.name, (prev) => {
                        const nextByEvent = { ...(prev.by_event ?? {}) }
                        delete nextByEvent[ev]
                        return { ...prev, by_event: nextByEvent }
                      })
                    }}
                  />
                </Row>
                {evAgentKey && evSpec?.model ? (
                  <FallbackControls
                    snapshot={snapshot}
                    agent={evAgentKey}
                    scopeLabel={`${automation.name} ${ev}`}
                    spec={evSpec}
                    disabled={busy}
                    onChangeSpec={(nextSpec) => {
                      updateAutomationDraft(bot.dirName, automation.name, (prev) => ({
                        ...prev,
                        by_event: {
                          ...(prev.by_event ?? {}),
                          [ev]: { ...(prev.by_event?.[ev] ?? {}), [evAgentKey]: nextSpec },
                        },
                      }))
                    }}
                  />
                ) : null}
              </Stack>
            )
          })}

          {addableEvents.length > 0 ? (
            <Row gap="xs" align="center">
              <Box grow>
                <Select
                  label={UI.addEventSelectLabel}
                  labelHidden
                  value={effectiveAddEvent}
                  options={addableEvents.map((ev) => ({ value: ev, label: ev }))}
                  disabled={busy}
                  onChange={(val) => {
                    update(addEventSelectionsAtom, (prev) => ({ ...prev, [key]: val }))
                  }}
                />
              </Box>
              <Button
                icon="add"
                size="xs"
                variant="outline"
                disabled={busy || !canAddEvent}
                onPress={() => {
                  if (!agentKey) return
                  const spec = defaultSpecForAgent(snapshot.catalog[agentKey])
                  if (!spec) return
                  updateAutomationDraft(bot.dirName, automation.name, (prev) => ({
                    ...prev,
                    by_event: {
                      ...(prev.by_event ?? {}),
                      [effectiveAddEvent]: {
                        ...(prev.by_event?.[effectiveAddEvent] ?? {}),
                        [agentKey]: spec,
                      },
                    },
                  }))
                }}
              >
                {UI.addEventButton}
              </Button>
            </Row>
          ) : null}
        </Stack>
      ) : null}

      {dirty ? (
        <ActionBar
          busy={busy}
          onReset={() => {
            update(automationDraftsAtom, (prev) => ({
              ...prev,
              [key]: cloneAutomationModels(automation.workerModels),
            }))
            clearPreviewIfTarget(
              (payload) =>
                payload.target.kind === 'automation_worker_models' &&
                payload.target.botDir === bot.dirName &&
                payload.target.automation === automation.name,
            )
          }}
          onPreview={() => {
            const latest =
              read(automationDraftsAtom)[key] ?? cloneAutomationModels(automation.workerModels)
            void requestPreview(
              buildAutomationPayload(
                bot.dirName,
                automation.name,
                automation.sha256,
                automation.supportsByEvent,
                latest,
              ),
            )
          }}
        />
      ) : null}
    </Box>
  )
}

function AutomationsSection(props: { snapshot: Snapshot; bot: BotRecord; busy: boolean }) {
  const { snapshot, bot, busy } = props
  if (bot.automations.length === 0) {
    return null
  }

  return (
    <Stack gap="sm">
      <Separator />
      <Text size="xs" weight="semibold" muted>
        {UI.automationsHeading}
      </Text>
      {bot.automations.map((auto) =>
        auto.supportsWorkerModels ? (
          <EditableAutomationBlock
            snapshot={snapshot}
            bot={bot}
            automation={auto}
            busy={busy}
          />
        ) : (
          <Stack gap="xs">
            <Row justify="between" align="center" gap="xs">
              <Text size="sm">{auto.name}</Text>
              <Text size="xs" muted>
                {UI.automationNoModelConfig}
              </Text>
            </Row>
            {auto.error ? (
              <Callout tone="danger" title={UI.fileErrorTitle} icon="error">
                {auto.error}
              </Callout>
            ) : null}
          </Stack>
        ),
      )}
    </Stack>
  )
}

function GlobalDefaultsSection(props: { snapshot: Snapshot; busy: boolean }) {
  const { snapshot, busy } = props
  const globalDraft = read(globalDraftAtom)
  const addAgentSelection = read(addGlobalAgentAtom)
  const isOpen = read(globalOpenAtom)
  const dirty = !areAgentMapsEqual(snapshot.globalWorkerModels.agents, globalDraft)
  const currentAgents = Object.keys(globalDraft).sort()
  const addable = availableAgentsFor(snapshot).filter((a) => !(a in globalDraft))
  const effectiveAddAgent = addable.includes(addAgentSelection)
    ? addAgentSelection
    : (addable[0] ?? '')
  const canAddSelected =
    effectiveAddAgent !== '' && defaultSpecForAgent(snapshot.catalog[effectiveAddAgent]) !== null
  const summary = formatGlobalSummary(
    snapshot.globalWorkerModels.agents,
    UI.globalEmpty,
    snapshot.catalog,
  )

  return (
    <Stack gap="sm">
      <Separator />
      <Collapsible
        title={UI.globalSectionTitle}
        description={summary}
        open={isOpen}
        onChange={(nextOpen) => set(globalOpenAtom, nextOpen)}
      >
        <Stack gap="sm">
          {snapshot.globalWorkerModels.error ? (
            <Callout tone="danger" title={UI.fileErrorTitle} icon="error">
              {snapshot.globalWorkerModels.error}
            </Callout>
          ) : null}

          {currentAgents.length === 0 ? (
            <Text size="sm" muted>
              {UI.globalEmpty}
            </Text>
          ) : (
            currentAgents.map((agent) => (
              <Box background="muted" radius="sm" padding="xs" gap="xs">
                <Row justify="between" align="center" gap="xs">
                  <Text size="xs" weight="semibold">
                    {agent}
                  </Text>
                  <IconButton
                    icon="delete"
                    label={`${agent} ${UI.removeAgent}`}
                    tooltip={UI.removeAgent}
                    size="xs"
                    variant="ghost"
                    tone="danger"
                    disabled={busy}
                    onPress={() => {
                      update(globalDraftAtom, (prev) => {
                        const next = cloneAgentMap(prev)
                        delete next[agent]
                        return next
                      })
                    }}
                  />
                </Row>
                <ModelEffortControls
                  snapshot={snapshot}
                  agent={agent}
                  spec={globalDraft[agent]}
                  modelLabel={UI.modelSelectLabel(agent)}
                  effortLabel={UI.effortSelectLabel(agent)}
                  fallbackScopeLabel={`${UI.globalSectionTitle} ${agent}`}
                  disabled={busy}
                  onChangeSpec={(next) => {
                    if (!next) return
                    update(globalDraftAtom, (prev) => ({ ...prev, [agent]: next }))
                  }}
                />
              </Box>
            ))
          )}

          {addable.length > 0 ? (
            <Row gap="xs" align="center">
              <Box grow>
                <Select
                  label={UI.addAgentSelectLabel}
                  labelHidden
                  value={effectiveAddAgent}
                  options={addable.map((a) => ({ value: a, label: a }))}
                  disabled={busy}
                  onChange={(val) => set(addGlobalAgentAtom, val)}
                />
              </Box>
              <Button
                icon="add"
                size="xs"
                variant="outline"
                disabled={busy || !canAddSelected}
                onPress={() => {
                  update(globalDraftAtom, (prev) =>
                    addDefaultEntry(snapshot, prev, effectiveAddAgent),
                  )
                }}
              >
                {UI.addAgentButton}
              </Button>
            </Row>
          ) : null}

          {dirty ? (
            <ActionBar
              busy={busy}
              onReset={() => {
                set(globalDraftAtom, cloneAgentMap(snapshot.globalWorkerModels.agents))
                clearPreviewIfTarget((payload) => payload.target.kind === 'global_worker_models')
              }}
              onPreview={() => {
                void requestPreview(
                  buildGlobalPayload(snapshot.globalWorkerModels.sha256, read(globalDraftAtom)),
                )
              }}
            />
          ) : null}
        </Stack>
      </Collapsible>
    </Stack>
  )
}

function PreviewBlock(props: { preview: PreviewState; busy: boolean }) {
  const { preview, busy } = props
  const { result } = preview
  const actionLabel =
    result.action === 'delete'
      ? UI.previewActionDelete
      : result.action === 'noop'
        ? UI.previewActionNoop
        : UI.previewActionWrite
  const actionTone =
    result.action === 'delete' ? 'danger' : result.action === 'noop' ? 'neutral' : 'accent'
  const truncated = result.diff.length > DIFF_MAX_CHARS
  const displayDiff = truncated ? result.diff.slice(0, DIFF_MAX_CHARS) : result.diff

  return (
    <Box border="accent" radius="md" padding="sm" gap="sm">
      <Row justify="between" align="center" gap="xs" wrap>
        <Code>{result.path}</Code>
        <Badge tone={actionTone}>{actionLabel}</Badge>
      </Row>
      {result.changed ? (
        <Stack gap="xs">
          <CodeView
            code={displayDiff}
            language="diff"
            label={UI.previewTitle}
            lineNumbers
            maxHeight="sm"
          />
          {truncated ? (
            <Text muted size="xs">
              {UI.previewTruncated}
            </Text>
          ) : null}
        </Stack>
      ) : (
        <Text muted size="sm">
          {UI.previewNoChange}
        </Text>
      )}
      <Row justify="end" gap="xs">
        <Button
          variant="ghost"
          size="sm"
          disabled={busy}
          onPress={() => set(previewAtom, null)}
        >
          {UI.cancelButton}
        </Button>
        <Button
          variant="solid"
          tone={result.action === 'delete' ? 'danger' : 'accent'}
          size="sm"
          disabled={busy || !result.changed}
          onPress={() => {
            void confirmSave()
          }}
        >
          {UI.saveButton}
        </Button>
      </Row>
    </Box>
  )
}

export function setup(ctx: PanelContext): void {
  resetRuntimeTracking()
  const sub = on('workspace.changed', ({ context }) => {
    void handleWorkspaceContext(context)
  })
  ctx.subscriptions.push(sub)
  void initializePanel()
}

export default function BotConfigPanel() {
  const phase = read(phaseAtom)
  const initialized = read(initializedAtom)
  const busy = read(busyAtom)
  const error = read(errorAtom)
  const notice = read(noticeAtom)
  const hosts = read(hostsAtom)
  const selectedHostId = read(selectedHostIdAtom)
  const snapshot = read(activeSnapshotAtom)
  const selectedBotDir = read(selectedBotDirAtom)
  const isBotContext = read(isBotContextAtom)
  const preview = read(previewAtom)

  const selectedBot =
    snapshot && snapshot.bots.length > 0
      ? (snapshot.bots.find((b) => b.dirName === selectedBotDir) ?? snapshot.bots[0])
      : undefined

  const headerTitle = selectedBot ? selectedBot.name : UI.title
  const headerHost = selectedHostId ? hostDisplayLabel(selectedHostId, hosts) : ''

  return (
    <Box padding="sm" gap="md">
      <Row justify="between" align="center" gap="xs">
        <Row gap="xs" align="center">
          <Heading level={2}>{headerTitle}</Heading>
          {selectedBot?.agent ? <Badge tone="neutral">{selectedBot.agent}</Badge> : null}
        </Row>
        <Row gap="xs" align="center">
          {headerHost ? (
            <Text size="xs" muted>
              {headerHost}
            </Text>
          ) : null}
          {phase === 'loading' && snapshot !== null ? (
            <Spinner label={UI.loadingSnapshot} labelHidden />
          ) : (
            <IconButton
              icon="refresh"
              label={UI.reload}
              tooltip={UI.reload}
              size="xs"
              variant="ghost"
              disabled={busy}
              onPress={() => {
                void reloadPanel()
              }}
            />
          )}
        </Row>
      </Row>

      {snapshot && !isBotContext && snapshot.bots.length > 0 && selectedBot ? (
        <Select
          label={UI.botSelectLabel}
          labelHidden
          value={selectedBot.dirName}
          placeholder={UI.botSelectPlaceholder}
          options={snapshot.bots.map((b) => ({
            value: b.dirName,
            label: b.agent ? `${b.name} (${b.agent})` : b.name,
          }))}
          disabled={busy}
          onChange={(val) => {
            set(selectedBotDirAtom, val)
            set(previewAtom, null)
            set(noticeAtom, null)
          }}
        />
      ) : null}

      {phase === 'previewing' || phase === 'saving' ? (
        <Row gap="xs" align="center">
          <Spinner
            label={phase === 'previewing' ? UI.loadingPreview : UI.saving}
            labelHidden
          />
          <Text size="xs" muted>
            {phase === 'previewing' ? UI.loadingPreview : UI.saving}
          </Text>
        </Row>
      ) : null}

      {error ? (
        <Callout
          tone="danger"
          icon="error"
          title={
            error.kind === 'conflict'
              ? UI.conflictTitle
              : error.kind === 'validation'
                ? UI.validationErrorTitle
                : UI.connectionErrorTitle
          }
        >
          <Stack gap="xs">
            <Text size="sm">{error.message}</Text>
            {error.kind === 'conflict' ? (
              <Row justify="start">
                <Button
                  size="xs"
                  variant="outline"
                  icon="refresh"
                  disabled={busy}
                  onPress={() => {
                    void reloadPanel()
                  }}
                >
                  {UI.reload}
                </Button>
              </Row>
            ) : null}
          </Stack>
        </Callout>
      ) : null}

      {notice ? (
        <Callout tone="success" icon="check">
          {notice}
        </Callout>
      ) : null}

      {preview ? <PreviewBlock preview={preview} busy={busy} /> : null}

      {!snapshot ? (
        !initialized || phase === 'loading' ? (
          <Stack gap="sm">
            <Skeleton shape="text" lines={1} label={UI.loadingSnapshot} />
            <Skeleton shape="block" />
            <Skeleton shape="block" />
          </Stack>
        ) : (
          <EmptyState title={UI.emptySnapshot} icon="bot">
            <Button
              size="sm"
              variant="outline"
              icon="refresh"
              disabled={busy}
              onPress={() => {
                void reloadPanel()
              }}
            >
              {UI.reload}
            </Button>
          </EmptyState>
        )
      ) : !selectedBot ? (
        <Stack gap="md">
          <EmptyState title={UI.emptyBots} icon="bot" />
          <GlobalDefaultsSection snapshot={snapshot} busy={busy} />
        </Stack>
      ) : (
        <Stack gap="md">
          <DefaultWorkerSection snapshot={snapshot} bot={selectedBot} busy={busy} />
          <AutomationsSection snapshot={snapshot} bot={selectedBot} busy={busy} />
          <GlobalDefaultsSection snapshot={snapshot} busy={busy} />
        </Stack>
      )}
    </Box>
  )
}
