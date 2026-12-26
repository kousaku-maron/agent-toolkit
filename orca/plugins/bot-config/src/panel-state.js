import {
  DEFAULT_AGENTS,
  EFFORT_UNSET_VALUE,
  addFallbackModel,
  applyPrimaryModelChange,
  buildAddFallbackOptions,
  buildAutomationPayload,
  buildAutomationSettingsPayload,
  buildBotPayload,
  buildEffortOptions,
  buildFallbackRowOptions,
  buildGlobalPayload,
  buildMinRemainingPercentOptions,
  cloneAgentMap,
  cloneModelSpec,
  defaultSpecForAgent,
  findBotInSnapshot,
  formatAgentDisplayName,
  formatFallbackSummary,
  isPlainObject,
  matchHostAndBotForContext,
  moveFallbackModel,
  nextSpecForModelChange,
  normalizeLogin,
  normalizeModelSpec,
  pickDefaultHostForNonBot,
  removeFallbackModel,
  replaceFallbackModel,
  setMinRemainingPercent,
  supportsFallbacks,
  validateSettingValue,
} from './domain.js'
import { UI } from './ui-text.js'

function sortAgents(agents) {
  const rank = new Map(DEFAULT_AGENTS.map((name, i) => [name, i]))
  return [...agents].sort((a, b) => {
    const ra = rank.has(a) ? rank.get(a) : Number.POSITIVE_INFINITY
    const rb = rank.has(b) ? rank.get(b) : Number.POSITIVE_INFINITY
    if (ra !== rb) return ra - rb
    return a.localeCompare(b)
  })
}

export function availableAgentsFor(snapshot) {
  const seen = new Set(DEFAULT_AGENTS)
  for (const agent of Object.keys(snapshot?.catalog ?? {})) {
    seen.add(agent)
  }
  for (const agent of Object.keys(snapshot?.globalWorkerModels?.agents ?? {})) {
    seen.add(agent)
  }
  for (const bot of snapshot?.bots ?? []) {
    if (bot.agent) {
      seen.add(bot.agent)
    }
    for (const agent of Object.keys(bot.workerModels?.agents ?? {})) {
      seen.add(agent)
    }
  }
  return sortAgents(seen)
}

export function cloneAutomationModels(source) {
  const byEvent = {}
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

export function apiErrorToPanelError(res) {
  if (res.code === 'conflict') {
    return { kind: 'conflict', message: UI.conflictError }
  }
  if (res.code === 'validation_error') {
    return { kind: 'validation', message: res.error }
  }
  return { kind: 'connection', message: `${res.code}: ${res.error}` }
}

export function contextKey(context) {
  if (!context) {
    return '__null__'
  }
  return `${context.workspaceId ?? ''}\0${context.displayName ?? ''}\0${context.branch ?? ''}`
}

export function hostDisplayLabel(hostId, hosts) {
  const found = hosts.find((h) => h.hostId === hostId)
  if (!found) {
    return hostId
  }
  return found.isLocal ? UI.localHostLabel : found.label
}

export function resolveSelectedBot(snapshot, selectedBotDir) {
  if (!snapshot || !Array.isArray(snapshot.bots) || snapshot.bots.length === 0) {
    return null
  }
  return snapshot.bots.find((b) => b.dirName === selectedBotDir) ?? snapshot.bots[0]
}

export function resolveContextAction(
  hosts,
  context,
  currentHostId,
  snapshotsByHost,
) {
  const match = matchHostAndBotForContext(hosts, context, snapshotsByHost)
  if (match.kind === 'bot') {
    const botHint = { dirName: match.dirName, displayName: match.displayName }
    const cached = snapshotsByHost[match.hostId]
    if (match.hostId === currentHostId && cached) {
      const matchedBot = findBotInSnapshot(cached, botHint)
      if (matchedBot) {
        return {
          kind: 'reuse-bot',
          hostId: match.hostId,
          botDir: matchedBot.dirName,
          isBotContext: true,
        }
      }
      return {
        kind: 'keep-current',
        isBotContext: false,
      }
    }
    return {
      kind: 'fetch-bot',
      hostId: match.hostId,
      botHint,
      isBotContext: true,
    }
  }

  const currentSnapshot = currentHostId ? snapshotsByHost[currentHostId] : undefined
  if (currentSnapshot && currentSnapshot.bots.length > 0) {
    return {
      kind: 'keep-current',
      isBotContext: false,
    }
  }

  const fallbackHostId = pickDefaultHostForNonBot(hosts, snapshotsByHost)
  if (!fallbackHostId) {
    return {
      kind: 'none',
      isBotContext: false,
    }
  }
  return {
    kind: 'fetch-fallback',
    hostId: fallbackHostId,
    nonBotSearch: true,
    isBotContext: false,
  }
}

export function formatRowModelValue(catalogEntry, spec) {
  if (!spec || !spec.model) {
    return { text: UI.noModelSet, fallbackSummary: null, hasUnknownModel: false }
  }
  let modelLabel = spec.model
  let hasUnknownModel = false
  if (catalogEntry && catalogEntry.ok) {
    const found = catalogEntry.models.find((m) => m.id === spec.model)
    if (found) {
      modelLabel = found.label
    } else {
      hasUnknownModel = true
    }
  } else {
    hasUnknownModel = true
  }
  let effortLabel = null
  if (spec.effort) {
    if (catalogEntry && catalogEntry.ok && catalogEntry.supportsEffort) {
      const model = catalogEntry.models.find((m) => m.id === spec.model)
      const eff = model?.efforts?.find((e) => e.value === spec.effort)
      effortLabel = eff ? eff.label : spec.effort
    } else {
      effortLabel = spec.effort
    }
  }
  const text = effortLabel ? `${modelLabel} / ${effortLabel}` : modelLabel
  const fallbackSummary = formatFallbackSummary(spec, catalogEntry)
  return { text, fallbackSummary, hasUnknownModel }
}

function buildAgentRow(key, target, label, agent, spec, catalog) {
  const catalogEntry = catalog?.[agent]
  const value = formatRowModelValue(catalogEntry, spec)
  return {
    key,
    target,
    label,
    agent,
    agentLabel: formatAgentDisplayName(agent),
    spec: cloneModelSpec(spec),
    valueText: value.text,
    fallbackSummary: value.fallbackSummary,
    hasUnknownModel: value.hasUnknownModel,
  }
}

function buildAgentSectionRows(targetKind, botDir, agentsMap, catalog, allAgents) {
  const configured = sortAgents(
    Object.keys(agentsMap ?? {}).filter((agent) => Boolean(agentsMap[agent]?.model)),
  )
  const rows = configured.map((agent) => {
    const agentLabel = formatAgentDisplayName(agent)
    const target =
      targetKind === 'global'
        ? { kind: 'global', agent }
        : { kind: 'bot', botDir, agent }
    return buildAgentRow(
      targetKind === 'global' ? `global:${agent}` : `bot:${botDir}:${agent}`,
      target,
      UI.workerRowLabel(agentLabel),
      agent,
      agentsMap[agent],
      catalog,
    )
  })
  const configuredSet = new Set(configured)
  const addableAgents = allAgents.filter((agent) => !configuredSet.has(agent))
  return { rows, addableAgents }
}

function buildAutomationScopeOptions(automation, allAgents) {
  const wm = automation.workerModels
  const defaultMap = wm?.default ?? {}
  const byEventMap = wm?.by_event ?? {}
  const scopeOptions = []

  const defaultAddable = allAgents.filter((agent) => !defaultMap[agent]?.model)
  if (defaultAddable.length > 0) {
    scopeOptions.push({
      scope: 'default',
      label: UI.modalScopeDefault,
      addableAgents: defaultAddable,
    })
  }

  if (automation.supportsByEvent) {
    for (const ev of automation.supportedEvents ?? []) {
      const evMap = byEventMap[ev] ?? {}
      const evAddable = allAgents.filter((agent) => !evMap[agent]?.model)
      if (evAddable.length > 0) {
        scopeOptions.push({
          scope: ev,
          label: ev,
          addableAgents: evAddable,
        })
      }
    }
  }
  return scopeOptions
}

function buildAutomationRows(bot, automation, catalog) {
  const wm = automation.workerModels
  const rows = []

  const defaultMap = wm?.default ?? {}
  for (const agent of sortAgents(Object.keys(defaultMap).filter((a) => Boolean(defaultMap[a]?.model)))) {
    const agentLabel = formatAgentDisplayName(agent)
    rows.push(
      buildAgentRow(
        `auto:${bot.dirName}:${automation.name}:default:${agent}`,
        {
          kind: 'automation',
          botDir: bot.dirName,
          automationName: automation.name,
          scope: 'default',
          agent,
        },
        `${UI.automationDefaultLabel} · ${agentLabel}`,
        agent,
        defaultMap[agent],
        catalog,
      ),
    )
  }

  if (automation.supportsByEvent) {
    const byEventMap = wm?.by_event ?? {}
    for (const ev of Object.keys(byEventMap).sort()) {
      const evMap = byEventMap[ev] ?? {}
      for (const agent of sortAgents(Object.keys(evMap).filter((a) => Boolean(evMap[a]?.model)))) {
        const agentLabel = formatAgentDisplayName(agent)
        rows.push(
          buildAgentRow(
            `auto:${bot.dirName}:${automation.name}:event:${ev}:${agent}`,
            {
              kind: 'automation',
              botDir: bot.dirName,
              automationName: automation.name,
              scope: ev,
              agent,
            },
            `${ev} · ${agentLabel}`,
            agent,
            evMap[agent],
            catalog,
          ),
        )
      }
    }
  }

  return rows
}

function optionLabel(field, value) {
  const labels = field.optionLabels ?? {}
  const prefix = field.extraPrefix
  if (prefix && value.startsWith(prefix)) {
    return UI.settingTypedOptionLabel(labels[prefix], prefix, value.slice(prefix.length))
  }
  return labels[value] ?? value
}

function matchesFullPattern(pattern, value) {
  if (!pattern) return true
  const anchored = pattern.startsWith('^') && pattern.endsWith('$') ? pattern : `^(?:${pattern})$`
  return new RegExp(anchored).test(value)
}

function parseNumberInput(rawInput, min) {
  const trimmed = rawInput.trim()
  if (!trimmed || !/^-?\d+$/.test(trimmed)) {
    return { error: UI.settingInvalidNumberError }
  }
  const num = Number(trimmed)
  if (!Number.isInteger(num)) {
    return { error: UI.settingInvalidNumberError }
  }
  if (min !== undefined && min !== null && num < min) {
    return { error: UI.settingMinNumberError(min) }
  }
  return { value: num }
}

function inheritedKeyName(field) {
  return field.inherits.split('.').pop()
}

function buildSettingRow(bot, automation, field, rawValue) {
  const isDefault =
    Array.isArray(automation.settingsExplicitKeys) &&
    !automation.settingsExplicitKeys.includes(field.key)
  let value = rawValue !== undefined ? rawValue : field.default
  const label = field.label ?? field.key
  let valueText = ''
  let options = []
  let notAllowed = false
  let mapEntries = []
  const inherited = Boolean(field.inherits) && isDefault

  if (field.type === 'bool') {
    valueText = ''
  } else if (field.type === 'enum') {
    options = [
      ...(field.options ?? []),
      ...(field.extraPrefix ? [field.extraPrefix] : []),
      ...(field.inherits ? [''] : []),
    ].map((opt) => ({
      value: opt,
      label: opt === '' ? UI.settingInheritOption(inheritedKeyName(field)) : optionLabel(field, opt),
      description: field.optionDescriptions?.[opt] ?? null,
    }))
    notAllowed = !inherited && validateSettingValue(field, value) !== null
    valueText = notAllowed ? String(value) : optionLabel(field, value)
    if (inherited) {
      valueText = UI.settingInheritedValue(inheritedKeyName(field), valueText)
    }
  } else if (field.type === 'number') {
    valueText = value === '' || value === null || value === undefined ? UI.settingEmptyValue : String(value)
  } else if (field.type === 'string') {
    valueText = typeof value === 'string' && value ? value : UI.settingEmptyValue
  } else if (field.type === 'string_list') {
    const items = Array.isArray(value) ? value : []
    valueText = items.length > 0 ? items.join(', ') : UI.settingEmptyList
  } else if (field.type === 'int_map') {
    const mapObj = isPlainObject(value) ? { ...value } : {}
    value = mapObj
    mapEntries = Object.entries(mapObj)
      .sort(([a], [b]) => a.localeCompare(b))
      .map(([key, count]) => ({ key, value: count }))
    valueText =
      mapEntries.length > 0
        ? mapEntries.map((entry) => `${entry.key}: ${entry.value}`).join(', ')
        : UI.settingEmptyList
  }

  return {
    key: `setting:${bot.dirName}:${automation.name}:${field.key}`,
    automationName: automation.name,
    botDir: bot.dirName,
    fieldKey: field.key,
    group: field.group,
    type: field.type,
    label,
    hint: field.hint ?? null,
    value,
    valueText,
    isDefault,
    defaultValue: field.default,
    required: Boolean(field.required),
    options,
    notAllowed,
    inherited,
    mapEntries,
    pattern: field.pattern ?? null,
    itemPattern: field.itemPattern ?? null,
    keyPattern: field.keyPattern ?? null,
    extraPrefix: field.extraPrefix ?? null,
    extraNameLabel: field.extraNameLabel ?? null,
    min: field.min ?? null,
  }
}

function buildAutomationSettingRows(bot, automation) {
  if (!automation.supportsSettings || !Array.isArray(automation.settingsSchema)) {
    return []
  }
  const settings = automation.settings ?? {}
  return automation.settingsSchema.map((field) =>
    buildSettingRow(bot, automation, field, settings[field.key]),
  )
}

export function buildViewSections(snapshot, bot) {
  const allAgents = availableAgentsFor(snapshot)
  const catalog = snapshot?.catalog ?? {}

  const serverData = buildAgentSectionRows(
    'global',
    null,
    snapshot?.globalWorkerModels?.agents ?? {},
    catalog,
    allAgents,
  )
  const server = {
    title: UI.serverSectionTitle,
    rows: serverData.rows,
    addableAgents: serverData.addableAgents,
    canAdd: serverData.addableAgents.length > 0,
    error: snapshot?.globalWorkerModels?.error ?? null,
  }

  let botSection = null
  if (bot) {
    const botData = buildAgentSectionRows(
      'bot',
      bot.dirName,
      bot.workerModels?.agents ?? {},
      catalog,
      allAgents,
    )
    botSection = {
      title: UI.botSectionTitle,
      rows: botData.rows,
      addableAgents: botData.addableAgents,
      canAdd: botData.addableAgents.length > 0,
      error: bot.workerModels?.error ?? null,
    }
  }

  let automations = null
  if (bot && Array.isArray(bot.automations) && bot.automations.length > 0) {
    const supported = []
    const unsupported = []
    for (const auto of bot.automations) {
      const supportsSettings = Boolean(auto.supportsSettings)
      const supportsWorkerModels = Boolean(auto.supportsWorkerModels)
      if (supportsSettings || supportsWorkerModels) {
        const scopeOptions = supportsWorkerModels
          ? buildAutomationScopeOptions(auto, allAgents)
          : []
        supported.push({
          name: auto.name,
          fileName: auto.fileName,
          supportsSettings,
          supportsWorkerModels,
          supportsByEvent: Boolean(auto.supportsByEvent),
          settingRows: buildAutomationSettingRows(bot, auto),
          rows: supportsWorkerModels ? buildAutomationRows(bot, auto, catalog) : [],
          scopeOptions,
          canAdd: scopeOptions.length > 0,
          error: auto.error ?? null,
          settingsError: auto.settingsError ?? null,
        })
      } else {
        unsupported.push({
          name: auto.name,
          fileName: auto.fileName,
          label: UI.automationNoConfig,
        })
      }
    }
    automations = {
      title: UI.automationsSectionTitle,
      supported,
      unsupported,
    }
  }

  return { server, bot: botSection, automations }
}

export function buildToggleSettingPayload(snapshot, bot, automationName, fieldKey, nextValue) {
  if (!bot) return null
  const auto = bot.automations.find((a) => a.name === automationName)
  if (!auto || !auto.supportsSettings) return null
  return buildAutomationSettingsPayload(bot.dirName, auto.name, auto.sha256, {
    [fieldKey]: Boolean(nextValue),
  })
}

export function buildRemoveListItemPayload(snapshot, bot, automationName, fieldKey, index) {
  if (!bot) return null
  const auto = bot.automations.find((a) => a.name === automationName)
  if (!auto || !auto.supportsSettings) return null
  const field = (auto.settingsSchema ?? []).find((f) => f.key === fieldKey)
  if (!field || field.type !== 'string_list') return null
  const current = Array.isArray(auto.settings?.[fieldKey]) ? auto.settings[fieldKey] : []
  if (!Number.isInteger(index) || index < 0 || index >= current.length) return null
  const next = current.filter((_, i) => i !== index)
  if (field.required && next.length === 0) {
    return null
  }
  return buildAutomationSettingsPayload(bot.dirName, auto.name, auto.sha256, {
    [fieldKey]: next,
  })
}

export function buildRemoveMapEntryPayload(snapshot, bot, automationName, fieldKey, entryKey) {
  if (!bot) return null
  const auto = bot.automations.find((a) => a.name === automationName)
  if (!auto || !auto.supportsSettings) return null
  const field = (auto.settingsSchema ?? []).find((f) => f.key === fieldKey)
  if (!field || field.type !== 'int_map') return null
  const current = isPlainObject(auto.settings?.[fieldKey]) ? { ...auto.settings[fieldKey] } : {}
  if (!Object.prototype.hasOwnProperty.call(current, entryKey)) return null
  delete current[entryKey]
  return buildAutomationSettingsPayload(bot.dirName, auto.name, auto.sha256, {
    [fieldKey]: current,
  })
}

export function openSettingModal(automationName, row, mode, mapEntry) {
  let title = `${automationName}: ${row.label}`
  let mapKey = ''
  let initialValue = ''
  if (mode === 'add_list_item') {
    initialValue = ''
  } else if (mode === 'add_map_entry') {
    title = `${automationName}: ${UI.settingAddMapEntryTitle(row.label)}`
    mapKey = ''
    initialValue = ''
  } else if (mode === 'edit_map_entry') {
    mapKey = mapEntry?.key ?? ''
    title = `${automationName}: ${row.label} (${mapKey})`
    initialValue =
      mapEntry?.value === null || mapEntry?.value === undefined ? '' : String(mapEntry.value)
  } else if (!row.notAllowed && !row.inherited) {
    initialValue = row.value === null || row.value === undefined ? '' : String(row.value)
  }
  return {
    modalKind: 'setting',
    mode,
    title,
    botDir: row.botDir,
    automationName,
    fieldKey: row.fieldKey,
    fieldType: row.type,
    required: row.required,
    options: row.options ?? [],
    pattern: row.pattern ?? null,
    itemPattern: row.itemPattern ?? null,
    keyPattern: row.keyPattern ?? null,
    extraPrefix: row.extraPrefix ?? null,
    extraNameLabel: row.extraNameLabel ?? null,
    notAllowedValue: row.notAllowed ? row.valueText : null,
    min: row.min ?? null,
    mapKey,
    value: initialValue,
    saving: false,
    error: null,
  }
}

export function isPrefixedValue(modal) {
  return Boolean(modal.extraPrefix) && modal.value.startsWith(modal.extraPrefix)
}

export function isSettingOptionSelected(modal, option) {
  if (option.value === '' && modal.notAllowedValue !== null) return false
  return option.value === modal.extraPrefix ? isPrefixedValue(modal) : option.value === modal.value
}

export function setSettingModalMapKey(modal, mapKey) {
  if (!modal || modal.saving || modal.modalKind !== 'setting') {
    return modal
  }
  return {
    ...modal,
    mapKey: String(mapKey),
    error: null,
  }
}

export function setSettingModalValue(modal, value) {
  if (!modal || modal.saving || modal.modalKind !== 'setting') {
    return modal
  }
  return {
    ...modal,
    value: String(value),
    error: null,
  }
}

export function buildSettingModalSavePayload(modal, snapshot, bot, overrideValue) {
  if (!modal || modal.modalKind !== 'setting' || !bot || bot.dirName !== modal.botDir) {
    return { error: UI.connectionErrorTitle }
  }
  const auto = bot.automations.find((a) => a.name === modal.automationName)
  if (!auto || !auto.supportsSettings) {
    return { error: UI.connectionErrorTitle }
  }
  const field = (auto.settingsSchema ?? []).find((f) => f.key === modal.fieldKey)
  if (!field) {
    return { error: UI.connectionErrorTitle }
  }
  const rawInput = overrideValue !== undefined ? String(overrideValue) : modal.value

  if (modal.mode === 'enum') {
    let value = rawInput
    const prefixed = Boolean(field.extraPrefix) && rawInput.startsWith(field.extraPrefix)
    if (prefixed) {
      const name = rawInput.slice(field.extraPrefix.length).trim()
      if (!name) {
        return { error: UI.settingRequiredError }
      }
      value = field.extraPrefix + name
    }
    const err = validateSettingValue(field, value)
    if (err) {
      return { error: prefixed ? UI.settingPatternError(field.extraPattern) : err }
    }
    return {
      payload: buildAutomationSettingsPayload(bot.dirName, auto.name, auto.sha256, {
        [field.key]: value,
      }),
    }
  }

  if (modal.mode === 'add_list_item') {
    const trimmed = rawInput.trim()
    if (!trimmed) {
      return { error: UI.settingRequiredError }
    }
    const current = Array.isArray(auto.settings?.[field.key]) ? auto.settings[field.key] : []
    if (current.includes(trimmed)) {
      return { error: UI.settingDuplicateError }
    }
    const next = [...current, trimmed]
    const err = validateSettingValue(field, next)
    if (err) {
      return {
        error: field.itemPattern ? UI.settingPatternError(field.itemPattern) : err,
      }
    }
    return {
      payload: buildAutomationSettingsPayload(bot.dirName, auto.name, auto.sha256, {
        [field.key]: next,
      }),
    }
  }

  if (modal.mode === 'add_map_entry') {
    const trimmedKey = (modal.mapKey ?? '').trim()
    if (!trimmedKey) {
      return { error: UI.settingRequiredError }
    }
    if (field.keyPattern && !matchesFullPattern(field.keyPattern, trimmedKey)) {
      return { error: UI.settingPatternError(field.keyPattern) }
    }
    const normalizedKey = normalizeLogin(trimmedKey)
    const current = isPlainObject(auto.settings?.[field.key]) ? { ...auto.settings[field.key] } : {}
    const existingNormalized = new Set(
      Object.keys(current).map((existing) => normalizeLogin(existing)),
    )
    if (existingNormalized.has(normalizedKey)) {
      return { error: UI.settingDuplicateError }
    }
    const parsedNum = parseNumberInput(rawInput, field.min)
    if (parsedNum.error) {
      return { error: parsedNum.error }
    }
    const next = { ...current, [normalizedKey]: parsedNum.value }
    const err = validateSettingValue(field, next)
    if (err) {
      return { error: err }
    }
    return {
      payload: buildAutomationSettingsPayload(bot.dirName, auto.name, auto.sha256, {
        [field.key]: next,
      }),
    }
  }

  if (modal.mode === 'edit_map_entry') {
    const key = modal.mapKey
    if (!key) {
      return { error: UI.settingRequiredError }
    }
    const parsedNum = parseNumberInput(rawInput, field.min)
    if (parsedNum.error) {
      return { error: parsedNum.error }
    }
    const current = isPlainObject(auto.settings?.[field.key]) ? { ...auto.settings[field.key] } : {}
    const next = { ...current, [key]: parsedNum.value }
    const err = validateSettingValue(field, next)
    if (err) {
      return { error: err }
    }
    return {
      payload: buildAutomationSettingsPayload(bot.dirName, auto.name, auto.sha256, {
        [field.key]: next,
      }),
    }
  }

  if (field.type === 'number') {
    const parsedNum = parseNumberInput(rawInput, field.min)
    if (parsedNum.error) {
      return { error: parsedNum.error }
    }
    return {
      payload: buildAutomationSettingsPayload(bot.dirName, auto.name, auto.sha256, {
        [field.key]: parsedNum.value,
      }),
    }
  }

  if (field.type === 'string') {
    const value = rawInput
    if (field.required && !value.trim()) {
      return { error: UI.settingRequiredError }
    }
    const err = validateSettingValue(field, value)
    if (err) {
      return {
        error: field.pattern ? UI.settingPatternError(field.pattern) : err,
      }
    }
    return {
      payload: buildAutomationSettingsPayload(bot.dirName, auto.name, auto.sha256, {
        [field.key]: value,
      }),
    }
  }

  return { error: UI.connectionErrorTitle }
}

export function buildDeleteRowPayload(snapshot, bot, target) {
  if (target.kind === 'global') {
    const next = cloneAgentMap(snapshot.globalWorkerModels.agents)
    delete next[target.agent]
    return buildGlobalPayload(snapshot.globalWorkerModels.sha256, next)
  }

  if (target.kind === 'bot') {
    if (!bot || bot.dirName !== target.botDir) {
      return null
    }
    const next = cloneAgentMap(bot.workerModels.agents)
    delete next[target.agent]
    return buildBotPayload(bot.dirName, bot.workerModels.sha256, next)
  }

  if (target.kind === 'automation') {
    if (!bot || bot.dirName !== target.botDir) {
      return null
    }
    const auto = bot.automations.find((a) => a.name === target.automationName)
    if (!auto) {
      return null
    }
    const draft = cloneAutomationModels(auto.workerModels)
    if (target.scope === 'default') {
      delete draft.default[target.agent]
    } else if (draft.by_event && draft.by_event[target.scope]) {
      delete draft.by_event[target.scope][target.agent]
      if (Object.keys(draft.by_event[target.scope]).length === 0) {
        delete draft.by_event[target.scope]
      }
    }
    return buildAutomationPayload(
      bot.dirName,
      auto.name,
      auto.sha256,
      auto.supportsByEvent,
      draft,
    )
  }

  return null
}

function initialSpecFor(snapshot, agent) {
  const spec = defaultSpecForAgent(snapshot?.catalog?.[agent])
  return spec ? cloneModelSpec(spec) : { model: '', effort: null }
}

export function openEditModal(snapshot, row) {
  const target = row.target
  const title =
    target.kind === 'automation'
      ? `${target.automationName}: ${row.label}`
      : row.label
  return {
    mode: 'edit',
    title,
    targetKind: target.kind,
    botDir: target.kind === 'global' ? null : target.botDir,
    automationName: target.kind === 'automation' ? target.automationName : null,
    scope: target.kind === 'automation' ? target.scope : 'default',
    scopeOptions: [],
    agent: target.agent,
    agentOptions: [],
    spec: cloneModelSpec(row.spec),
    searchQuery: '',
    saving: false,
    error: null,
  }
}

export function openAddServerModal(snapshot, addableAgents) {
  if (!addableAgents || addableAgents.length === 0) {
    return null
  }
  const agent = addableAgents[0]
  return {
    mode: 'add',
    title: UI.modalTitleAddServer,
    targetKind: 'global',
    botDir: null,
    automationName: null,
    scope: 'default',
    scopeOptions: [],
    agent,
    agentOptions: addableAgents.map((a) => ({ value: a, label: formatAgentDisplayName(a) })),
    spec: initialSpecFor(snapshot, agent),
    searchQuery: '',
    saving: false,
    error: null,
  }
}

export function openAddBotModal(snapshot, bot, addableAgents) {
  if (!bot || !addableAgents || addableAgents.length === 0) {
    return null
  }
  const agent =
    bot.agent && addableAgents.includes(bot.agent) ? bot.agent : addableAgents[0]
  return {
    mode: 'add',
    title: UI.modalTitleAddBot,
    targetKind: 'bot',
    botDir: bot.dirName,
    automationName: null,
    scope: 'default',
    scopeOptions: [],
    agent,
    agentOptions: addableAgents.map((a) => ({ value: a, label: formatAgentDisplayName(a) })),
    spec: initialSpecFor(snapshot, agent),
    searchQuery: '',
    saving: false,
    error: null,
  }
}

export function openAddAutomationModal(snapshot, bot, automationName, scopeOptions) {
  if (!bot || !scopeOptions || scopeOptions.length === 0) {
    return null
  }
  const preferredScope = scopeOptions[0]
  const agent =
    bot.agent && preferredScope.addableAgents.includes(bot.agent)
      ? bot.agent
      : preferredScope.addableAgents[0]
  return {
    mode: 'add',
    title: UI.modalTitleAddAutomation(automationName),
    targetKind: 'automation',
    botDir: bot.dirName,
    automationName,
    scope: preferredScope.scope,
    scopeOptions,
    agent,
    agentOptions: preferredScope.addableAgents.map((a) => ({
      value: a,
      label: formatAgentDisplayName(a),
    })),
    spec: initialSpecFor(snapshot, agent),
    searchQuery: '',
    saving: false,
    error: null,
  }
}

export function closeModal(modal) {
  if (!modal) {
    return null
  }
  if (modal.saving) {
    return modal
  }
  return null
}

export function setModalSearch(modal, searchQuery) {
  if (!modal || modal.saving) {
    return modal
  }
  return { ...modal, searchQuery }
}

export function setModalAgent(modal, snapshot, agent) {
  if (!modal || modal.saving || modal.mode !== 'add') {
    return modal
  }
  if (!modal.agentOptions.some((opt) => opt.value === agent) || agent === modal.agent) {
    return modal
  }
  return {
    ...modal,
    agent,
    spec: initialSpecFor(snapshot, agent),
    searchQuery: '',
    error: null,
  }
}

export function setModalScope(modal, snapshot, bot, scope) {
  if (!modal || modal.saving || modal.mode !== 'add' || modal.targetKind !== 'automation') {
    return modal
  }
  const option = modal.scopeOptions.find((opt) => opt.scope === scope)
  if (!option || scope === modal.scope) {
    return modal
  }
  const agent =
    bot?.agent && option.addableAgents.includes(bot.agent)
      ? bot.agent
      : option.addableAgents[0]
  return {
    ...modal,
    scope,
    agent,
    agentOptions: option.addableAgents.map((a) => ({
      value: a,
      label: formatAgentDisplayName(a),
    })),
    spec: initialSpecFor(snapshot, agent),
    searchQuery: '',
    error: null,
  }
}

export function selectModalModel(modal, snapshot, modelId) {
  if (!modal || modal.saving || !modelId) {
    return modal
  }
  return {
    ...modal,
    spec: nextSpecForModelChange(snapshot, modal.agent, modal.spec, modelId),
    error: null,
  }
}

export function setModalEffort(modal, effortValue) {
  if (!modal || modal.saving) {
    return modal
  }
  const nextEffort = effortValue === EFFORT_UNSET_VALUE ? null : effortValue
  return {
    ...modal,
    spec: normalizeModelSpec(modal.agent, { ...modal.spec, effort: nextEffort }),
    error: null,
  }
}

export function addModalFallback(modal, modelId) {
  if (!modal || modal.saving || !modelId) {
    return modal
  }
  return {
    ...modal,
    spec: addFallbackModel(modal.agent, modal.spec, modelId),
    error: null,
  }
}

export function replaceModalFallback(modal, index, modelId) {
  if (!modal || modal.saving || !modelId) {
    return modal
  }
  return {
    ...modal,
    spec: replaceFallbackModel(modal.agent, modal.spec, index, modelId),
    error: null,
  }
}

export function removeModalFallback(modal, index) {
  if (!modal || modal.saving) {
    return modal
  }
  return {
    ...modal,
    spec: removeFallbackModel(modal.agent, modal.spec, index),
    error: null,
  }
}

export function moveModalFallback(modal, index, delta) {
  if (!modal || modal.saving) {
    return modal
  }
  return {
    ...modal,
    spec: moveFallbackModel(modal.agent, modal.spec, index, delta),
    error: null,
  }
}

export function setModalMinRemainingPercent(modal, rawValue) {
  if (!modal || modal.saving) {
    return modal
  }
  const parsed = Number(rawValue)
  if (!Number.isInteger(parsed)) {
    return modal
  }
  return {
    ...modal,
    spec: setMinRemainingPercent(modal.agent, modal.spec, parsed),
    error: null,
  }
}

export function beginModalSave(modal) {
  if (!modal || modal.saving) {
    return modal
  }
  return { ...modal, saving: true, error: null }
}

export function failModalSave(modal, error) {
  if (!modal) {
    return null
  }
  return { ...modal, saving: false, error }
}

export function getModalModelList(modal, snapshot) {
  const entry = snapshot?.catalog?.[modal.agent]
  const currentModel = modal.spec.model || ''
  const query = (modal.searchQuery ?? '').trim().toLowerCase()
  const items = []

  const matchesQuery = (id, label) => {
    if (!query) return true
    return id.toLowerCase().includes(query) || label.toLowerCase().includes(query)
  }

  if (!entry || !entry.ok) {
    if (currentModel) {
      items.push({
        id: currentModel,
        label: currentModel,
        isDefault: false,
        isUnknown: true,
        selected: true,
      })
    }
    return {
      items: items.filter((item) => matchesQuery(item.id, item.label)),
      catalogUnavailable: true,
      catalogError: entry && !entry.ok ? entry.error : UI.noModelSet,
    }
  }

  const inCatalog = entry.models.some((m) => m.id === currentModel)
  if (currentModel && !inCatalog) {
    const unknownItem = {
      id: currentModel,
      label: currentModel,
      isDefault: false,
      isUnknown: true,
      selected: true,
    }
    if (matchesQuery(unknownItem.id, unknownItem.label)) {
      items.push(unknownItem)
    }
  }

  for (const model of entry.models) {
    if (!matchesQuery(model.id, model.label)) {
      continue
    }
    items.push({
      id: model.id,
      label: model.label,
      isDefault: Boolean(model.isDefault),
      isUnknown: false,
      selected: model.id === currentModel,
    })
  }

  return {
    items,
    catalogUnavailable: false,
    catalogError: null,
  }
}

export function getModalEffortState(modal, snapshot) {
  const entry = snapshot?.catalog?.[modal.agent]
  return buildEffortOptions(entry, modal.spec.model, modal.spec.effort, {
    formatCurrentValue: UI.currentValueOption,
    effortUnsetLabel: UI.effortUnset,
  })
}

export function getModalFallbackState(modal, snapshot) {
  if (!supportsFallbacks(modal.agent) || !modal.spec.model) {
    return { visible: false, rows: [], addOptions: [], threshold: null }
  }
  const entry = snapshot?.catalog?.[modal.agent]
  const labels = {
    formatCurrentValue: UI.currentValueOption,
    defaultModelSuffix: UI.defaultModelSuffix,
  }
  const fallbacks = modal.spec.fallbacks ?? []
  const rows = fallbacks.map((modelId, index) => {
    const state = buildFallbackRowOptions(entry, modal.spec, index, labels)
    return {
      index,
      rank: index + 1,
      value: modelId,
      options: state.options,
      hasUnknownCurrent: state.hasUnknownCurrent,
    }
  })
  const addOptions = buildAddFallbackOptions(entry, modal.spec, labels)
  const threshold =
    rows.length > 0
      ? buildMinRemainingPercentOptions(modal.spec.minRemainingPercent, {
          formatCurrentValue: UI.currentValueOption,
          defaultPercentLabel: UI.minRemainingPercentDefaultOption,
          percentLabel: UI.minRemainingPercentOption,
        })
      : null
  return {
    visible: rows.length > 0 || addOptions.length > 0,
    rows,
    addOptions,
    threshold,
  }
}

export function buildModalSavePayload(modal, snapshot, bot) {
  if (!modal || !modal.agent || !modal.spec.model) {
    return null
  }
  const normalized = normalizeModelSpec(modal.agent, modal.spec)

  if (modal.targetKind === 'global') {
    const next = cloneAgentMap(snapshot.globalWorkerModels.agents)
    next[modal.agent] = normalized
    return buildGlobalPayload(snapshot.globalWorkerModels.sha256, next)
  }

  if (modal.targetKind === 'bot') {
    if (!bot || bot.dirName !== modal.botDir) {
      return null
    }
    const next = cloneAgentMap(bot.workerModels.agents)
    next[modal.agent] = normalized
    return buildBotPayload(bot.dirName, bot.workerModels.sha256, next)
  }

  if (modal.targetKind === 'automation') {
    if (!bot || bot.dirName !== modal.botDir) {
      return null
    }
    const auto = bot.automations.find((a) => a.name === modal.automationName)
    if (!auto) {
      return null
    }
    const draft = cloneAutomationModels(auto.workerModels)
    if (modal.scope === 'default') {
      draft.default[modal.agent] = normalized
    } else {
      if (!draft.by_event) {
        draft.by_event = {}
      }
      if (!draft.by_event[modal.scope]) {
        draft.by_event[modal.scope] = {}
      }
      draft.by_event[modal.scope][modal.agent] = normalized
    }
    return buildAutomationPayload(
      bot.dirName,
      auto.name,
      auto.sha256,
      auto.supportsByEvent,
      draft,
    )
  }

  return null
}
