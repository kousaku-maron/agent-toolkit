import {
  Badge,
  Box,
  Button,
  Callout,
  Card,
  Code,
  CodeView,
  Collapsible,
  EmptyState,
  Field,
  Heading,
  IconButton,
  Row,
  Select,
  Separator,
  Spinner,
  Stack,
  Switch,
  Tab,
  Tabs,
  Text,
  atom,
  derived,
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
  EffectiveResolution,
  EditPayload,
  ModelSpec,
  PreviewResult,
  Snapshot,
  WorkspaceOption,
} from './protocol.ts'
import {
  EFFORT_UNSET_VALUE,
  buildAutomationPayload,
  buildBotOverridePayload,
  buildCatalogModelOptions,
  buildEffortOptions,
  buildGlobalPayload,
  defaultSpecForAgent,
  formatUnknownError,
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

interface PreviewState {
  payload: EditPayload
  result: PreviewResult
}

const phaseAtom = atom<PanelPhase>('idle')
const errorAtom = atom<PanelError | null>(null)
const noticeAtom = atom<string | null>(null)

const workspacesAtom = atom<WorkspaceOption[]>([])
const configuredWorkspaceNameAtom = atom<string>('agent-toolkit')
const selectedWorkspaceIdAtom = atom<string>('')
const snapshotAtom = atom<Snapshot | null>(null)

const activeTabAtom = atom('activeTab', 'workers')
const selectedBotDirAtom = atom('selectedBotDir', '')
const selectedAutomationAtom = atom('selectedAutomation', '')

const globalDraftAtom = atom<AgentModelsMap>({})
const botDraftsAtom = atom<Record<string, BotOverrideDraft>>({})
const automationDraftsAtom = atom<Record<string, AutomationWorkerModels>>({})

const addGlobalAgentAtom = atom<string>('')
const addBotAgentAtom = atom<string>('')
const addAutoDefaultAgentAtom = atom<string>('')
const addAutoEventAtom = atom<string>('')
const addAutoEventAgentAtom = atom<Record<string, string>>({})

const previewAtom = atom<PreviewState | null>(null)

const busyAtom = derived(() => read(phaseAtom) !== 'idle')

function cloneAgentMap(source: AgentModelsMap): AgentModelsMap {
  const out: AgentModelsMap = {}
  for (const key of Object.keys(source)) {
    const spec = source[key]
    out[key] = { model: spec.model, effort: spec.effort }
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

function hydrateDraftsFromSnapshot(snapshot: Snapshot): void {
  set(globalDraftAtom, cloneAgentMap(snapshot.globalWorkerModels.agents))

  const nextBotDrafts: Record<string, BotOverrideDraft> = {}
  const nextAutoDrafts: Record<string, AutomationWorkerModels> = {}
  for (const bot of snapshot.bots) {
    nextBotDrafts[bot.dirName] = {
      enabled: bot.workerModels.exists && Object.keys(bot.workerModels.agents).length > 0,
      agents: cloneAgentMap(bot.workerModels.agents),
    }
    for (const auto of bot.automations) {
      if (auto.supportsWorkerModels) {
        nextAutoDrafts[automationDraftKey(bot.dirName, auto.name)] = cloneAutomationModels(auto.workerModels)
      }
    }
  }
  set(botDraftsAtom, nextBotDrafts)
  set(automationDraftsAtom, nextAutoDrafts)

  const currentBot = read(selectedBotDirAtom)
  if (snapshot.bots.length === 0) {
    set(selectedBotDirAtom, '')
    set(selectedAutomationAtom, '')
  } else if (!snapshot.bots.some((b) => b.dirName === currentBot)) {
    const firstBot = snapshot.bots[0]
    set(selectedBotDirAtom, firstBot.dirName)
    const firstEditable = firstBot.automations.find((a) => a.supportsWorkerModels)
    set(selectedAutomationAtom, firstEditable?.name ?? '')
  } else {
    const bot = snapshot.bots.find((b) => b.dirName === currentBot)
    const currentAuto = read(selectedAutomationAtom)
    if (bot && !bot.automations.some((a) => a.supportsWorkerModels && a.name === currentAuto)) {
      const firstEditable = bot.automations.find((a) => a.supportsWorkerModels)
      set(selectedAutomationAtom, firstEditable?.name ?? '')
    }
  }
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

function getEffectiveText(res: EffectiveResolution | undefined): { label: string; isError: boolean } {
  if (!res) {
    return { label: UI.noModelSet, isError: false }
  }
  if ('error' in res) {
    return { label: res.error, isError: true }
  }
  const modelText = res.model ?? UI.noModelSet
  const effortText = res.effort ? ` / ${res.effort}` : ''
  return { label: `${res.agent}: ${modelText}${effortText}`, isError: false }
}

function nextSpecForModelChange(
  snapshot: Snapshot,
  agent: string,
  currentEffort: string | null,
  newModel: string,
): ModelSpec {
  const entry = snapshot.catalog[agent]
  if (!entry || !entry.ok || !entry.supportsEffort) {
    return { model: newModel, effort: null }
  }
  const model = entry.models.find((m) => m.id === newModel)
  if (!model || model.efforts.length === 0) {
    return { model: newModel, effort: null }
  }
  if (currentEffort && model.efforts.some((e) => e.value === currentEffort)) {
    return { model: newModel, effort: currentEffort }
  }
  return { model: newModel, effort: model.defaultEffort }
}

function updateSelectedBotDraft(botDir: string, updater: (prev: BotOverrideDraft) => BotOverrideDraft): void {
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

async function loadSnapshot(workspaceIdOverride?: string): Promise<void> {
  if (read(busyAtom)) {
    return
  }
  set(phaseAtom, 'loading')
  set(errorAtom, null)
  set(noticeAtom, null)
  set(previewAtom, null)
  try {
    let targetWorkspaceId = workspaceIdOverride ?? ''
    if (!targetWorkspaceId) {
      const previousWorkspaceId = read(selectedWorkspaceIdAtom)
      const wsInfo = await plugin.request('botConfig.listWorkspaces', undefined, {
        timeoutMs: REQUEST_TIMEOUT_MS,
      })
      set(workspacesAtom, wsInfo.workspaces)
      set(configuredWorkspaceNameAtom, wsInfo.configuredWorkspaceName)
      const keepPrevious =
        previousWorkspaceId !== '' &&
        wsInfo.workspaces.some((ws) => ws.id === previousWorkspaceId)
      targetWorkspaceId = keepPrevious ? previousWorkspaceId : (wsInfo.selectedWorkspaceId ?? '')
      set(selectedWorkspaceIdAtom, targetWorkspaceId)
      if (!targetWorkspaceId) {
        set(errorAtom, {
          kind: 'connection',
          message: UI.noWorkspaceMatch(wsInfo.configuredWorkspaceName),
        })
        return
      }
    }
    const res = await plugin.request(
      'botConfig.snapshot',
      { workspaceId: targetWorkspaceId },
      { timeoutMs: REQUEST_TIMEOUT_MS },
    )
    if (!res.ok) {
      set(errorAtom, apiErrorToPanelError(res))
      return
    }
    set(snapshotAtom, res)
    hydrateDraftsFromSnapshot(res)
  } catch (err) {
    set(errorAtom, { kind: 'connection', message: formatUnknownError(err) })
  } finally {
    set(phaseAtom, 'idle')
  }
}

async function requestPreview(payload: EditPayload): Promise<void> {
  if (read(busyAtom)) {
    return
  }
  const workspaceId = read(selectedWorkspaceIdAtom)
  if (!workspaceId) {
    set(errorAtom, { kind: 'connection', message: UI.noWorkspaceMatch(read(configuredWorkspaceNameAtom)) })
    return
  }
  set(phaseAtom, 'previewing')
  set(errorAtom, null)
  set(noticeAtom, null)
  try {
    const res = await plugin.request(
      'botConfig.preview',
      { workspaceId, payload },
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
  const workspaceId = read(selectedWorkspaceIdAtom)
  if (!workspaceId) {
    set(errorAtom, { kind: 'connection', message: UI.noWorkspaceMatch(read(configuredWorkspaceNameAtom)) })
    return
  }
  set(phaseAtom, 'saving')
  set(errorAtom, null)
  set(noticeAtom, null)
  try {
    const res = await plugin.request(
      'botConfig.save',
      { workspaceId, payload: pending.payload },
      { timeoutMs: REQUEST_TIMEOUT_MS },
    )
    if (!res.ok) {
      if (res.code === 'conflict') {
        set(previewAtom, null)
      }
      set(errorAtom, apiErrorToPanelError(res))
      return
    }
    set(snapshotAtom, res.snapshot)
    hydrateDraftsFromSnapshot(res.snapshot)
    set(previewAtom, null)
    set(noticeAtom, UI.saveSuccess(res.path, res.action))
  } catch (err) {
    set(errorAtom, { kind: 'connection', message: formatUnknownError(err) })
  } finally {
    set(phaseAtom, 'idle')
  }
}

function AgentSpecRow(props: {
  snapshot: Snapshot
  agent: string
  spec: ModelSpec
  disabled: boolean
  onChangeSpec: (next: ModelSpec) => void
  onRemove: () => void
}) {
  const { snapshot, agent, spec, disabled, onChangeSpec, onRemove } = props
  const entry = snapshot.catalog[agent]
  const modelState = buildCatalogModelOptions(entry, spec.model, {
    formatCurrentValue: UI.currentValueOption,
    defaultModelSuffix: UI.defaultModelSuffix,
  })
  const effortState = buildEffortOptions(entry, spec.model, spec.effort, {
    formatCurrentValue: UI.currentValueOption,
    effortUnsetLabel: UI.effortUnset,
  })

  return (
    <Box border radius="md" padding="sm" gap="xs">
      <Row justify="between" align="center" gap="xs">
        <Row gap="xs" align="center">
          <Text weight="semibold">{agent}</Text>
          {modelState.hasUnknownCurrent || effortState.hasUnknownCurrent ? (
            <Badge tone="warning">{UI.unknownValueBadge}</Badge>
          ) : null}
        </Row>
        <IconButton
          icon="delete"
          label={`${agent} ${UI.removeAgent}`}
          tooltip={UI.removeAgent}
          size="xs"
          variant="ghost"
          tone="danger"
          disabled={disabled}
          onPress={onRemove}
        />
      </Row>
      {entry && !entry.ok ? (
        <Callout tone="warning" icon="warning">
          {UI.catalogUnavailable(agent, entry.error)}
        </Callout>
      ) : null}
      <Field label={UI.modelSelectLabel(agent)}>
        <Select
          label={UI.modelSelectLabel(agent)}
          labelHidden
          value={spec.model}
          placeholder={UI.noModelSelected}
          options={modelState.options}
          disabled={disabled || modelState.options.length === 0}
          onChange={(nextModel) => {
            onChangeSpec(nextSpecForModelChange(snapshot, agent, spec.effort, nextModel))
          }}
        />
      </Field>
      {effortState.visible ? (
        <Field label={UI.effortSelectLabel(agent)}>
          <Select
            label={UI.effortSelectLabel(agent)}
            labelHidden
            value={spec.effort ?? EFFORT_UNSET_VALUE}
            options={effortState.options}
            disabled={disabled}
            onChange={(nextEffort) => {
              onChangeSpec({
                model: spec.model,
                effort: nextEffort === EFFORT_UNSET_VALUE ? null : nextEffort,
              })
            }}
          />
        </Field>
      ) : null}
    </Box>
  )
}

function AgentMapEditor(props: {
  snapshot: Snapshot
  agents: AgentModelsMap
  addSelection: string
  emptyText: string
  disabled: boolean
  onSelectAddAgent: (agent: string) => void
  onChangeAgent: (agent: string, spec: ModelSpec) => void
  onRemoveAgent: (agent: string) => void
  onAddAgent: (agent: string) => void
}) {
  const {
    snapshot,
    agents,
    addSelection,
    emptyText,
    disabled,
    onSelectAddAgent,
    onChangeAgent,
    onRemoveAgent,
    onAddAgent,
  } = props
  const currentAgents = Object.keys(agents).sort()
  const addable = availableAgentsFor(snapshot).filter((a) => !(a in agents))
  const effectiveAddAgent = addable.includes(addSelection) ? addSelection : (addable[0] ?? '')
  const canAddSelected = effectiveAddAgent !== '' && defaultSpecForAgent(snapshot.catalog[effectiveAddAgent]) !== null

  return (
    <Stack gap="sm">
      {currentAgents.length === 0 ? (
        <Text muted size="sm">
          {emptyText}
        </Text>
      ) : (
        currentAgents.map((agent) => (
          <AgentSpecRow
            snapshot={snapshot}
            agent={agent}
            spec={agents[agent]}
            disabled={disabled}
            onChangeSpec={(next) => onChangeAgent(agent, next)}
            onRemove={() => onRemoveAgent(agent)}
          />
        ))
      )}
      {addable.length > 0 ? (
        <Row gap="xs" align="end" wrap>
          <Box grow>
            <Select
              label={UI.addAgentSelectLabel}
              labelHidden
              value={effectiveAddAgent}
              options={addable.map((a) => ({ value: a, label: a }))}
              disabled={disabled}
              onChange={onSelectAddAgent}
            />
          </Box>
          <Button
            icon="add"
            size="sm"
            variant="outline"
            disabled={disabled || !canAddSelected}
            onPress={() => onAddAgent(effectiveAddAgent)}
          >
            {UI.addAgentButton}
          </Button>
        </Row>
      ) : null}
    </Stack>
  )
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

function WorkersTab(props: { snapshot: Snapshot; busy: boolean }) {
  const { snapshot, busy } = props
  const globalDraft = read(globalDraftAtom)
  const addGlobalAgent = read(addGlobalAgentAtom)
  const selectedBotDir = read(selectedBotDirAtom)
  const botDrafts = read(botDraftsAtom)
  const addBotAgent = read(addBotAgentAtom)

  const selectedBot: BotRecord | undefined =
    snapshot.bots.find((b) => b.dirName === selectedBotDir) ?? snapshot.bots[0]
  const activeBotDraft: BotOverrideDraft = selectedBot
    ? (botDrafts[selectedBot.dirName] ?? { enabled: false, agents: {} })
    : { enabled: false, agents: {} }

  return (
    <Stack gap="md">
      <Card title={UI.globalSectionTitle} description={UI.globalSectionDesc}>
        <Stack gap="sm">
          {snapshot.globalWorkerModels.error ? (
            <Callout tone="danger" title={UI.fileErrorTitle} icon="error">
              {snapshot.globalWorkerModels.error}
            </Callout>
          ) : null}
          <AgentMapEditor
            snapshot={snapshot}
            agents={globalDraft}
            addSelection={addGlobalAgent}
            emptyText={UI.globalEmpty}
            disabled={busy}
            onSelectAddAgent={(val) => set(addGlobalAgentAtom, val)}
            onChangeAgent={(agent, spec) => {
              update(globalDraftAtom, (prev) => ({ ...prev, [agent]: spec }))
            }}
            onRemoveAgent={(agent) => {
              update(globalDraftAtom, (prev) => {
                const next = cloneAgentMap(prev)
                delete next[agent]
                return next
              })
            }}
            onAddAgent={(agent) => {
              update(globalDraftAtom, (prev) => addDefaultEntry(snapshot, prev, agent))
            }}
          />
          <Row justify="end">
            <Button
              variant="solid"
              tone="accent"
              size="sm"
              disabled={busy}
              onPress={() => {
                void requestPreview(
                  buildGlobalPayload(snapshot.globalWorkerModels.sha256, read(globalDraftAtom)),
                )
              }}
            >
              {UI.previewButton}
            </Button>
          </Row>
        </Stack>
      </Card>

      <Card title={UI.botOverrideTitle}>
        {snapshot.bots.length === 0 ? (
          <Text muted size="sm">
            {UI.emptyBots}
          </Text>
        ) : selectedBot ? (
          <Stack gap="sm">
            <Field label={UI.botSelectLabel}>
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
                  const nextBot = snapshot.bots.find((b) => b.dirName === val)
                  const firstEditable = nextBot?.automations.find((a) => a.supportsWorkerModels)
                  set(selectedAutomationAtom, firstEditable?.name ?? '')
                }}
              />
            </Field>
            {selectedBot.workerModels.error ? (
              <Callout tone="danger" title={UI.fileErrorTitle} icon="error">
                {selectedBot.workerModels.error}
              </Callout>
            ) : null}
            <Switch
              label={UI.overrideSwitchLabel}
              checked={activeBotDraft.enabled}
              disabled={busy}
              onChange={(checked) => {
                updateSelectedBotDraft(selectedBot.dirName, (prev) => {
                  if (!checked) {
                    return { ...prev, enabled: false }
                  }
                  const hasAgents = Object.keys(prev.agents).length > 0
                  if (!hasAgents && selectedBot.agent) {
                    const initial = defaultSpecForAgent(snapshot.catalog[selectedBot.agent])
                    if (initial) {
                      return { enabled: true, agents: { [selectedBot.agent]: initial } }
                    }
                  }
                  return { ...prev, enabled: true }
                })
              }}
            />
            <Text muted size="xs">
              {activeBotDraft.enabled ? UI.overrideOnDesc : UI.overrideOffDesc}
            </Text>
            {activeBotDraft.enabled ? (
              <AgentMapEditor
                snapshot={snapshot}
                agents={activeBotDraft.agents}
                addSelection={addBotAgent}
                emptyText={UI.globalEmpty}
                disabled={busy}
                onSelectAddAgent={(val) => set(addBotAgentAtom, val)}
                onChangeAgent={(agent, spec) => {
                  updateSelectedBotDraft(selectedBot.dirName, (prev) => ({
                    ...prev,
                    agents: { ...prev.agents, [agent]: spec },
                  }))
                }}
                onRemoveAgent={(agent) => {
                  updateSelectedBotDraft(selectedBot.dirName, (prev) => {
                    const next = cloneAgentMap(prev.agents)
                    delete next[agent]
                    return { ...prev, agents: next }
                  })
                }}
                onAddAgent={(agent) => {
                  updateSelectedBotDraft(selectedBot.dirName, (prev) => ({
                    ...prev,
                    agents: addDefaultEntry(snapshot, prev.agents, agent),
                  }))
                }}
              />
            ) : null}
            <Row justify="end">
              <Button
                variant="solid"
                tone="accent"
                size="sm"
                disabled={busy}
                onPress={() => {
                  const latest = read(botDraftsAtom)[selectedBot.dirName] ?? { enabled: false, agents: {} }
                  void requestPreview(
                    buildBotOverridePayload(
                      selectedBot.dirName,
                      selectedBot.workerModels.sha256,
                      latest.enabled,
                      latest.agents,
                    ),
                  )
                }}
              >
                {UI.previewButton}
              </Button>
            </Row>
          </Stack>
        ) : null}
      </Card>

      <Card title={UI.effectiveTitle}>
        {snapshot.bots.length === 0 ? (
          <Text muted size="sm">
            {UI.effectiveEmpty}
          </Text>
        ) : (
          <Stack gap="xs">
            {snapshot.bots.map((bot) => {
              const eff = getEffectiveText(bot.effective.default)
              const source = 'source' in bot.effective.default ? bot.effective.default.source : null
              return (
                <Box border radius="sm" padding="xs" gap="xs">
                  <Row justify="between" align="center" gap="xs">
                    <Text weight="medium" size="sm">
                      {bot.name}
                    </Text>
                    {source ? (
                      <Badge tone={source === 'bot' ? 'accent' : source === 'global' ? 'success' : 'neutral'}>
                        {UI.sourceLabels[source]}
                      </Badge>
                    ) : (
                      <Badge tone="danger">{UI.fileErrorTitle}</Badge>
                    )}
                  </Row>
                  <Text size="xs" muted={!eff.isError} tone={eff.isError ? 'danger' : 'neutral'}>
                    {eff.label}
                  </Text>
                </Box>
              )
            })}
          </Stack>
        )}
      </Card>
    </Stack>
  )
}

function AutomationsTab(props: { snapshot: Snapshot; busy: boolean }) {
  const { snapshot, busy } = props
  const selectedBotDir = read(selectedBotDirAtom)
  const selectedAutoName = read(selectedAutomationAtom)
  const autoDrafts = read(automationDraftsAtom)
  const addAutoDefaultAgent = read(addAutoDefaultAgentAtom)
  const addAutoEvent = read(addAutoEventAtom)
  const addAutoEventAgents = read(addAutoEventAgentAtom)

  const selectedBot = snapshot.bots.find((b) => b.dirName === selectedBotDir) ?? snapshot.bots[0]
  if (!selectedBot) {
    return (
      <EmptyState title={UI.emptyBots} icon="bot" />
    )
  }

  const editableAutos = selectedBot.automations.filter((a) => a.supportsWorkerModels)
  const activeAuto: AutomationEntry | undefined =
    editableAutos.find((a) => a.name === selectedAutoName) ?? editableAutos[0]
  const draft: AutomationWorkerModels = activeAuto
    ? (autoDrafts[automationDraftKey(selectedBot.dirName, activeAuto.name)] ?? { default: {}, by_event: {} })
    : { default: {}, by_event: {} }

  const draftEvents = Object.keys(draft.by_event ?? {}).sort()
  const addableEvents = activeAuto
    ? activeAuto.supportedEvents.filter((ev) => !draftEvents.includes(ev))
    : []
  const effectiveAddEvent = addableEvents.includes(addAutoEvent) ? addAutoEvent : (addableEvents[0] ?? '')

  return (
    <Stack gap="md">
      <Field label={UI.botSelectLabel}>
        <Select
          label={UI.botSelectLabel}
          labelHidden
          value={selectedBot.dirName}
          options={snapshot.bots.map((b) => ({
            value: b.dirName,
            label: b.agent ? `${b.name} (${b.agent})` : b.name,
          }))}
          disabled={busy}
          onChange={(val) => {
            set(selectedBotDirAtom, val)
            const nextBot = snapshot.bots.find((b) => b.dirName === val)
            const firstEditable = nextBot?.automations.find((a) => a.supportsWorkerModels)
            set(selectedAutomationAtom, firstEditable?.name ?? '')
          }}
        />
      </Field>

      <Card title={UI.automationListTitle}>
        {selectedBot.automations.length === 0 ? (
          <Text muted size="sm">
            {UI.automationEmpty}
          </Text>
        ) : (
          <Stack gap="xs">
            {selectedBot.automations.map((auto) => (
              <Box border radius="sm" padding="xs" gap="xs">
                <Row justify="between" align="center" gap="xs">
                  <Text weight="medium" size="sm">
                    {auto.name}
                  </Text>
                  <Badge tone={auto.supportsWorkerModels ? 'accent' : 'neutral'}>
                    {auto.supportsWorkerModels ? UI.automationEditableBadge : UI.automationReadOnlyBadge}
                  </Badge>
                </Row>
                <Text muted size="xs">
                  {auto.fileName}
                  {!auto.supportsWorkerModels ? ` — ${UI.automationReadOnlyDesc}` : ''}
                </Text>
                {auto.error ? (
                  <Text tone="danger" size="xs">
                    {auto.error}
                  </Text>
                ) : null}
              </Box>
            ))}
          </Stack>
        )}
      </Card>

      {activeAuto ? (
        <Card title={activeAuto.name} description={activeAuto.fileName}>
          <Stack gap="md">
            {editableAutos.length > 1 ? (
              <Field label={UI.automationSelectLabel}>
                <Select
                  label={UI.automationSelectLabel}
                  labelHidden
                  value={activeAuto.name}
                  options={editableAutos.map((a) => ({ value: a.name, label: a.name }))}
                  disabled={busy}
                  onChange={(val) => set(selectedAutomationAtom, val)}
                />
              </Field>
            ) : null}
            {activeAuto.error ? (
              <Callout tone="danger" title={UI.fileErrorTitle} icon="error">
                {activeAuto.error}
              </Callout>
            ) : null}

            <Stack gap="sm">
              <Heading level={3}>{UI.automationDefaultTitle}</Heading>
              <AgentMapEditor
                snapshot={snapshot}
                agents={draft.default}
                addSelection={addAutoDefaultAgent}
                emptyText={UI.automationDefaultEmpty}
                disabled={busy}
                onSelectAddAgent={(val) => set(addAutoDefaultAgentAtom, val)}
                onChangeAgent={(agent, spec) => {
                  updateAutomationDraft(selectedBot.dirName, activeAuto.name, (prev) => ({
                    ...prev,
                    default: { ...prev.default, [agent]: spec },
                  }))
                }}
                onRemoveAgent={(agent) => {
                  updateAutomationDraft(selectedBot.dirName, activeAuto.name, (prev) => {
                    const next = cloneAgentMap(prev.default)
                    delete next[agent]
                    return { ...prev, default: next }
                  })
                }}
                onAddAgent={(agent) => {
                  updateAutomationDraft(selectedBot.dirName, activeAuto.name, (prev) => ({
                    ...prev,
                    default: addDefaultEntry(snapshot, prev.default, agent),
                  }))
                }}
              />
            </Stack>

            {activeAuto.supportsByEvent ? (
              <Stack gap="sm">
                <Separator />
                <Heading level={3}>{UI.automationByEventTitle}</Heading>
                {draftEvents.length === 0 ? (
                  <Text muted size="sm">
                    {UI.automationByEventEmpty}
                  </Text>
                ) : (
                  draftEvents.map((ev) => {
                    const evAgents = draft.by_event?.[ev] ?? {}
                    const evAgentSelection = addAutoEventAgents[ev] ?? ''
                    return (
                      <Collapsible title={ev} defaultOpen>
                        <Stack gap="sm">
                          <AgentMapEditor
                            snapshot={snapshot}
                            agents={evAgents}
                            addSelection={evAgentSelection}
                            emptyText={UI.eventEntryEmpty}
                            disabled={busy}
                            onSelectAddAgent={(val) => {
                              update(addAutoEventAgentAtom, (prev) => ({ ...prev, [ev]: val }))
                            }}
                            onChangeAgent={(agent, spec) => {
                              updateAutomationDraft(selectedBot.dirName, activeAuto.name, (prev) => ({
                                ...prev,
                                by_event: {
                                  ...(prev.by_event ?? {}),
                                  [ev]: { ...(prev.by_event?.[ev] ?? {}), [agent]: spec },
                                },
                              }))
                            }}
                            onRemoveAgent={(agent) => {
                              updateAutomationDraft(selectedBot.dirName, activeAuto.name, (prev) => {
                                const nextEv = cloneAgentMap(prev.by_event?.[ev] ?? {})
                                delete nextEv[agent]
                                return {
                                  ...prev,
                                  by_event: { ...(prev.by_event ?? {}), [ev]: nextEv },
                                }
                              })
                            }}
                            onAddAgent={(agent) => {
                              updateAutomationDraft(selectedBot.dirName, activeAuto.name, (prev) => ({
                                ...prev,
                                by_event: {
                                  ...(prev.by_event ?? {}),
                                  [ev]: addDefaultEntry(snapshot, prev.by_event?.[ev] ?? {}, agent),
                                },
                              }))
                            }}
                          />
                          <Row justify="end">
                            <Button
                              variant="ghost"
                              tone="danger"
                              size="xs"
                              icon="delete"
                              disabled={busy}
                              onPress={() => {
                                updateAutomationDraft(selectedBot.dirName, activeAuto.name, (prev) => {
                                  const nextByEvent = { ...(prev.by_event ?? {}) }
                                  delete nextByEvent[ev]
                                  return { ...prev, by_event: nextByEvent }
                                })
                              }}
                            >
                              {UI.removeEventButton}
                            </Button>
                          </Row>
                        </Stack>
                      </Collapsible>
                    )
                  })
                )}
                {addableEvents.length > 0 ? (
                  <Row gap="xs" align="end" wrap>
                    <Box grow>
                      <Select
                        label={UI.addEventSelectLabel}
                        labelHidden
                        value={effectiveAddEvent}
                        options={addableEvents.map((ev) => ({ value: ev, label: ev }))}
                        disabled={busy}
                        onChange={(val) => set(addAutoEventAtom, val)}
                      />
                    </Box>
                    <Button
                      icon="add"
                      size="sm"
                      variant="outline"
                      disabled={busy || !effectiveAddEvent}
                      onPress={() => {
                        updateAutomationDraft(selectedBot.dirName, activeAuto.name, (prev) => ({
                          ...prev,
                          by_event: { ...(prev.by_event ?? {}), [effectiveAddEvent]: {} },
                        }))
                      }}
                    >
                      {UI.addEventButton}
                    </Button>
                  </Row>
                ) : null}
              </Stack>
            ) : null}

            <Row justify="end">
              <Button
                variant="solid"
                tone="accent"
                size="sm"
                disabled={busy}
                onPress={() => {
                  const latestDraft = read(automationDraftsAtom)[
                    automationDraftKey(selectedBot.dirName, activeAuto.name)
                  ] ?? { default: {}, by_event: {} }
                  void requestPreview(
                    buildAutomationPayload(
                      selectedBot.dirName,
                      activeAuto.name,
                      activeAuto.sha256,
                      activeAuto.supportsByEvent,
                      latestDraft,
                    ),
                  )
                }}
              >
                {UI.previewButton}
              </Button>
            </Row>
          </Stack>
        </Card>
      ) : null}
    </Stack>
  )
}

function PreviewCard(props: { preview: PreviewState; busy: boolean }) {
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
    <Card title={UI.previewTitle}>
      <Stack gap="sm">
        <Row justify="between" align="center" gap="xs" wrap>
          <Code>{result.path}</Code>
          <Badge tone={actionTone}>{actionLabel}</Badge>
        </Row>
        {result.changed ? (
          <Stack gap="xs">
            <CodeView code={displayDiff} language="diff" label={UI.previewTitle} lineNumbers />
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
            variant="outline"
            size="sm"
            disabled={busy}
            onPress={() => set(previewAtom, null)}
          >
            {UI.closePreview}
          </Button>
          <Button
            variant="solid"
            tone={result.action === 'delete' ? 'danger' : 'success'}
            size="sm"
            icon="check"
            disabled={busy || !result.changed}
            onPress={() => {
              void confirmSave()
            }}
          >
            {UI.saveButton}
          </Button>
        </Row>
      </Stack>
    </Card>
  )
}

export function setup(_ctx: PanelContext): void {
  void loadSnapshot()
}

export default function BotConfigPanel() {
  const phase = read(phaseAtom)
  const busy = read(busyAtom)
  const error = read(errorAtom)
  const notice = read(noticeAtom)
  const workspaces = read(workspacesAtom)
  const selectedWorkspaceId = read(selectedWorkspaceIdAtom)
  const snapshot = read(snapshotAtom)
  const activeTab = read(activeTabAtom)
  const preview = read(previewAtom)

  const statusText =
    phase === 'loading'
      ? UI.loadingSnapshot
      : phase === 'previewing'
        ? UI.loadingPreview
        : phase === 'saving'
          ? UI.saving
          : null

  return (
    <Box padding="sm" gap="md">
      <Row justify="between" align="center" gap="xs">
        <Stack gap="none">
          <Heading level={2}>{UI.title}</Heading>
          <Text muted size="xs">
            {UI.subtitle}
          </Text>
        </Stack>
        <IconButton
          icon="refresh"
          label={UI.reload}
          tooltip={UI.reload}
          size="sm"
          variant="outline"
          disabled={busy}
          onPress={() => {
            void loadSnapshot()
          }}
        />
      </Row>

      {workspaces.length > 1 || (workspaces.length > 0 && !selectedWorkspaceId) ? (
        <Field label={UI.workspaceLabel}>
          <Select
            label={UI.workspaceLabel}
            labelHidden
            value={selectedWorkspaceId}
            placeholder={UI.workspacePlaceholder}
            options={workspaces.map((ws) => ({
              value: ws.id,
              label: ws.project ? `${ws.project} / ${ws.name}` : ws.name,
            }))}
            disabled={busy}
            onChange={(val) => {
              set(selectedWorkspaceIdAtom, val)
              void loadSnapshot(val)
            }}
          />
        </Field>
      ) : null}

      {statusText ? (
        <Row gap="xs" align="center">
          <Spinner label={statusText} labelHidden />
          <Text muted size="sm">
            {statusText}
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
                    void loadSnapshot()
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

      {preview ? <PreviewCard preview={preview} busy={busy} /> : null}

      {!snapshot ? (
        busy ? null : (
          <EmptyState title={UI.emptySnapshot} icon="bot">
            <Button
              size="sm"
              variant="outline"
              icon="refresh"
              disabled={busy}
              onPress={() => {
                void loadSnapshot()
              }}
            >
              {UI.reload}
            </Button>
          </EmptyState>
        )
      ) : (
        <Stack gap="sm">
          <Text muted size="xs">
            {UI.botsRootLabel}: {snapshot.botsRoot}
          </Text>
          <Tabs
            label={UI.tabsLabel}
            value={activeTab}
            onChange={(val) => set(activeTabAtom, val)}
          >
            <Tab value="workers" label={UI.tabWorkers} icon="bot">
              <WorkersTab snapshot={snapshot} busy={busy} />
            </Tab>
            <Tab value="automations" label={UI.tabAutomations} icon="wrench">
              <AutomationsTab snapshot={snapshot} busy={busy} />
            </Tab>
          </Tabs>
        </Stack>
      )}
    </Box>
  )
}
