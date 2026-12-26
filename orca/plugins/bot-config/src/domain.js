export const EFFORT_UNSET_VALUE = '__orca_effort_none__'
export const INHERIT_MODEL_VALUE = '__orca_model_inherit__'
export const ANTIGRAVITY_AGENT = 'antigravity'
export const DEFAULT_MIN_REMAINING_PERCENT = 5
export const MIN_REMAINING_PERCENT_PRESETS = [5, 10, 15, 20, 30, 50]
export const LOCAL_HOST_ID = 'local'
export const DEFAULT_AGENTS = ['claude', 'codex', 'antigravity']

const AGENT_DISPLAY_NAMES = {
  claude: 'Claude',
  codex: 'Codex',
  antigravity: 'Antigravity',
}

const DEFAULT_LABELS = {
  formatCurrentValue: (value) => `(current: ${value})`,
  defaultModelSuffix: ' (default)',
  effortUnsetLabel: '(none)',
}

const DEFAULT_MIN_REMAINING_PERCENT_LABELS = {
  formatCurrentValue: DEFAULT_LABELS.formatCurrentValue,
  defaultPercentLabel: (percent) => `${percent}% (default)`,
  percentLabel: (percent) => `${percent}%`,
}

export function formatAgentDisplayName(agent) {
  return Object.prototype.hasOwnProperty.call(AGENT_DISPLAY_NAMES, agent)
    ? AGENT_DISPLAY_NAMES[agent]
    : agent
}

export function hostSelectionRank(host) {
  if (host.hasBotFolder && host.apiScriptPath !== null && !host.isLocal) return 0
  if (host.hasBotFolder && host.apiScriptPath !== null && host.isLocal) return 1
  if (host.hasBotFolder) return 2
  if (host.hasFactory && !host.isLocal) return 3
  if (host.hasFactory && host.isLocal) return 4
  return 5
}

export function matchHostAndBotForContext(hosts, context, cachedSnapshots = {}) {
  if (!context) {
    return { kind: 'non-bot' }
  }
  const workspaceId = (context.workspaceId ?? '').trim()
  const displayName = (context.displayName ?? '').trim()
  const displayNameLower = displayName.toLowerCase()

  if (workspaceId) {
    for (const host of hosts) {
      const ref = host.botWorkspaces.find((bw) => bw.workspaceId === workspaceId)
      if (ref) {
        return {
          kind: 'bot',
          hostId: host.hostId,
          dirName: ref.dirName,
          displayName: ref.displayName,
          matchedBy: 'workspaceId',
        }
      }
    }
  }

  if (displayName) {
    for (const host of hosts) {
      const ref = host.botWorkspaces.find(
        (bw) => bw.displayName === displayName || bw.dirName === displayName,
      )
      if (ref) {
        return {
          kind: 'bot',
          hostId: host.hostId,
          dirName: ref.dirName,
          displayName: ref.displayName,
          matchedBy: 'displayName',
        }
      }
    }
    for (const host of hosts) {
      const ref = host.botWorkspaces.find(
        (bw) =>
          bw.displayName.toLowerCase() === displayNameLower ||
          bw.dirName.toLowerCase() === displayNameLower,
      )
      if (ref) {
        return {
          kind: 'bot',
          hostId: host.hostId,
          dirName: ref.dirName,
          displayName: ref.displayName,
          matchedBy: 'displayName',
        }
      }
    }
    for (const host of hosts) {
      const snap = cachedSnapshots[host.hostId]
      if (!snap) continue
      const bot = snap.bots.find((b) => b.dirName === displayName || b.name === displayName)
      if (bot) {
        return {
          kind: 'bot',
          hostId: host.hostId,
          dirName: bot.dirName,
          displayName: bot.name,
          matchedBy: 'snapshot',
        }
      }
    }
    for (const host of hosts) {
      const snap = cachedSnapshots[host.hostId]
      if (!snap) continue
      const bot = snap.bots.find(
        (b) => b.dirName.toLowerCase() === displayNameLower || b.name.toLowerCase() === displayNameLower,
      )
      if (bot) {
        return {
          kind: 'bot',
          hostId: host.hostId,
          dirName: bot.dirName,
          displayName: bot.name,
          matchedBy: 'snapshot',
        }
      }
    }
  }

  return { kind: 'non-bot' }
}

export function findBotInSnapshot(snapshot, hint) {
  const dir = (hint.dirName ?? '').trim()
  const name = (hint.displayName ?? '').trim()
  const dirLower = dir.toLowerCase()
  const nameLower = name.toLowerCase()

  if (dir) {
    const exactDir = snapshot.bots.find((b) => b.dirName === dir)
    if (exactDir) return exactDir
  }
  if (name) {
    const exactName = snapshot.bots.find((b) => b.name === name)
    if (exactName) return exactName
  }
  if (dirLower) {
    const ciDir = snapshot.bots.find(
      (b) => b.dirName.toLowerCase() === dirLower || b.name.toLowerCase() === dirLower,
    )
    if (ciDir) return ciDir
  }
  if (nameLower) {
    const ciName = snapshot.bots.find(
      (b) => b.name.toLowerCase() === nameLower || b.dirName.toLowerCase() === nameLower,
    )
    if (ciName) return ciName
  }
  return undefined
}

export function pickDefaultHostForNonBot(hosts, cachedSnapshots = {}) {
  const candidates = hosts.filter((host) => {
    const cached = cachedSnapshots[host.hostId]
    return !(cached && cached.bots.length === 0)
  })
  if (candidates.length === 0) {
    return null
  }
  const withKnownBots = candidates.filter((host) => {
    const cached = cachedSnapshots[host.hostId]
    return cached !== undefined && cached.bots.length > 0
  })
  const withBotFolder = candidates.filter((host) => host.hasBotFolder)
  const pool =
    withKnownBots.length > 0
      ? withKnownBots
      : withBotFolder.length > 0
        ? withBotFolder
        : candidates

  let selectedHostId = null
  let bestRank = Number.POSITIVE_INFINITY
  for (const host of pool) {
    const rank = hostSelectionRank(host)
    if (rank < bestRank) {
      bestRank = rank
      selectedHostId = host.hostId
    }
  }
  return selectedHostId
}

export function supportsFallbacks(agent) {
  return agent === ANTIGRAVITY_AGENT
}

export function isValidMinRemainingPercent(value) {
  return typeof value === 'number' && Number.isInteger(value) && value >= 0 && value <= 100
}

export function cloneModelSpec(spec) {
  const out = {
    model: spec.model,
    effort: spec.effort,
  }
  if (spec.fallbacks && spec.fallbacks.length > 0) {
    out.fallbacks = [...spec.fallbacks]
  }
  if (spec.minRemainingPercent !== null && spec.minRemainingPercent !== undefined) {
    out.minRemainingPercent = spec.minRemainingPercent
  }
  return out
}

export function cloneAgentMap(source) {
  const out = {}
  for (const key of Object.keys(source ?? {})) {
    out[key] = cloneModelSpec(source[key])
  }
  return out
}

export function normalizeModelSpec(agent, spec) {
  const out = {
    model: spec.model,
    effort: spec.effort ? spec.effort : null,
  }
  if (!supportsFallbacks(agent)) {
    return out
  }
  const seen = new Set()
  const fallbacks = []
  for (const raw of spec.fallbacks ?? []) {
    if (typeof raw !== 'string') {
      continue
    }
    const trimmed = raw.trim()
    if (!trimmed || trimmed === spec.model || seen.has(trimmed)) {
      continue
    }
    seen.add(trimmed)
    fallbacks.push(trimmed)
  }
  if (fallbacks.length === 0) {
    return out
  }
  out.fallbacks = fallbacks
  if (isValidMinRemainingPercent(spec.minRemainingPercent)) {
    out.minRemainingPercent = spec.minRemainingPercent
  }
  return out
}

export function applyPrimaryModelChange(agent, currentSpec, nextBase) {
  return normalizeModelSpec(agent, {
    ...currentSpec,
    model: nextBase.model,
    effort: nextBase.effort,
  })
}

export function nextSpecForModelChange(snapshot, agent, currentSpec, newModel) {
  const entry = snapshot?.catalog?.[agent]
  let nextEffort = null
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

export function addFallbackModel(agent, spec, modelId) {
  const base = normalizeModelSpec(agent, spec)
  if (!supportsFallbacks(agent)) {
    return base
  }
  const trimmed = modelId.trim()
  const current = base.fallbacks ?? []
  if (!trimmed || trimmed === base.model || current.includes(trimmed)) {
    return base
  }
  return normalizeModelSpec(agent, {
    ...base,
    fallbacks: [...current, trimmed],
  })
}

export function replaceFallbackModel(agent, spec, index, modelId) {
  const base = normalizeModelSpec(agent, spec)
  if (!supportsFallbacks(agent)) {
    return base
  }
  const current = base.fallbacks ?? []
  const trimmed = modelId.trim()
  if (
    !Number.isInteger(index) ||
    index < 0 ||
    index >= current.length ||
    !trimmed ||
    trimmed === base.model ||
    current.some((existing, i) => i !== index && existing === trimmed)
  ) {
    return base
  }
  const next = [...current]
  next[index] = trimmed
  return normalizeModelSpec(agent, {
    ...base,
    fallbacks: next,
  })
}

export function removeFallbackModel(agent, spec, index) {
  const base = normalizeModelSpec(agent, spec)
  if (!supportsFallbacks(agent)) {
    return base
  }
  const current = base.fallbacks ?? []
  if (!Number.isInteger(index) || index < 0 || index >= current.length) {
    return base
  }
  return normalizeModelSpec(agent, {
    ...base,
    fallbacks: current.filter((_, i) => i !== index),
  })
}

export function moveFallbackModel(agent, spec, index, delta) {
  const base = normalizeModelSpec(agent, spec)
  if (!supportsFallbacks(agent)) {
    return base
  }
  const current = base.fallbacks ?? []
  const target = index + delta
  if (
    !Number.isInteger(index) ||
    index < 0 ||
    index >= current.length ||
    target < 0 ||
    target >= current.length
  ) {
    return base
  }
  const next = [...current]
  const tmp = next[index]
  next[index] = next[target]
  next[target] = tmp
  return normalizeModelSpec(agent, {
    ...base,
    fallbacks: next,
  })
}

export function setMinRemainingPercent(agent, spec, percent) {
  const base = normalizeModelSpec(agent, spec)
  if (!supportsFallbacks(agent) || !base.fallbacks || base.fallbacks.length === 0) {
    return base
  }
  if (percent === null) {
    return normalizeModelSpec(agent, {
      ...base,
      minRemainingPercent: null,
    })
  }
  if (!isValidMinRemainingPercent(percent)) {
    return base
  }
  return normalizeModelSpec(agent, {
    ...base,
    minRemainingPercent: percent,
  })
}

function areStringArraysEqual(a, b) {
  const listA = a ?? []
  const listB = b ?? []
  if (listA.length !== listB.length) {
    return false
  }
  for (let i = 0; i < listA.length; i++) {
    if (listA[i] !== listB[i]) {
      return false
    }
  }
  return true
}

export function areAgentMapsEqual(a, b) {
  const na = normalizeAgentMap(a)
  const nb = normalizeAgentMap(b)
  const keysA = Object.keys(na)
  const keysB = Object.keys(nb)
  if (keysA.length !== keysB.length) {
    return false
  }
  for (const key of keysA) {
    const sa = na[key]
    const sb = nb[key]
    if (
      !sb ||
      sa.model !== sb.model ||
      sa.effort !== sb.effort ||
      !areStringArraysEqual(sa.fallbacks, sb.fallbacks) ||
      (sa.minRemainingPercent ?? null) !== (sb.minRemainingPercent ?? null)
    ) {
      return false
    }
  }
  return true
}

export function formatModelSpec(model, effort, emptyText) {
  if (!model) {
    return emptyText
  }
  return effort ? `${model} / ${effort}` : model
}

export function formatFallbackSummary(spec, catalogEntry) {
  const fallbacks = spec?.fallbacks
  if (!fallbacks || fallbacks.length === 0) {
    return null
  }
  const labelsById = new Map()
  if (catalogEntry && catalogEntry.ok) {
    for (const model of catalogEntry.models) {
      labelsById.set(model.id, model.label)
    }
  }
  const chain = fallbacks.map((id) => `→ ${labelsById.get(id) ?? id}`).join(' ')
  const percent = isValidMinRemainingPercent(spec.minRemainingPercent)
    ? spec.minRemainingPercent
    : DEFAULT_MIN_REMAINING_PERCENT
  return `${chain} (<${percent}%)`
}

export function formatGlobalSummary(agents, emptyText, catalog) {
  const normalized = normalizeAgentMap(agents)
  const keys = Object.keys(normalized)
  if (keys.length === 0) {
    return emptyText
  }
  return keys
    .map((agent) => {
      const spec = normalized[agent]
      const base = `${agent}: ${formatModelSpec(spec.model, spec.effort, emptyText)}`
      const fallbackSummary = formatFallbackSummary(spec, catalog?.[agent])
      return fallbackSummary ? `${base} ${fallbackSummary}` : base
    })
    .join(' · ')
}

export function buildCatalogModelOptions(entry, currentModel, labels = DEFAULT_LABELS) {
  if (!entry || !entry.ok) {
    if (currentModel) {
      return {
        options: [{ value: currentModel, label: labels.formatCurrentValue(currentModel) }],
        hasUnknownCurrent: true,
        catalogUnavailable: true,
      }
    }
    return {
      options: [],
      hasUnknownCurrent: false,
      catalogUnavailable: true,
    }
  }

  const options = entry.models.map((m) => ({
    value: m.id,
    label: m.isDefault ? `${m.label}${labels.defaultModelSuffix}` : m.label,
  }))
  let hasUnknownCurrent = false
  if (currentModel && !options.some((opt) => opt.value === currentModel)) {
    options.unshift({ value: currentModel, label: labels.formatCurrentValue(currentModel) })
    hasUnknownCurrent = true
  }
  return {
    options,
    hasUnknownCurrent,
    catalogUnavailable: false,
  }
}

export function buildEffortOptions(entry, modelId, currentEffort, labels = DEFAULT_LABELS) {
  if (!entry || !entry.ok || !entry.supportsEffort) {
    if (!currentEffort) {
      return { visible: false, options: [], hasUnknownCurrent: false, defaultEffort: null }
    }
    return {
      visible: true,
      options: [
        { value: EFFORT_UNSET_VALUE, label: labels.effortUnsetLabel },
        { value: currentEffort, label: labels.formatCurrentValue(currentEffort) },
      ],
      hasUnknownCurrent: true,
      defaultEffort: null,
    }
  }

  const model = entry.models.find((m) => m.id === modelId)
  const catalogEfforts = model?.efforts ?? []
  if (catalogEfforts.length === 0 && !currentEffort) {
    return { visible: false, options: [], hasUnknownCurrent: false, defaultEffort: null }
  }

  const options = [{ value: EFFORT_UNSET_VALUE, label: labels.effortUnsetLabel }]
  for (const eff of catalogEfforts) {
    options.push({ value: eff.value, label: eff.label })
  }
  let hasUnknownCurrent = false
  if (currentEffort && !catalogEfforts.some((eff) => eff.value === currentEffort)) {
    options.push({ value: currentEffort, label: labels.formatCurrentValue(currentEffort) })
    hasUnknownCurrent = true
  }
  return {
    visible: true,
    options,
    hasUnknownCurrent,
    defaultEffort: model?.defaultEffort ?? null,
  }
}

export function buildAddFallbackOptions(entry, spec, labels = DEFAULT_LABELS) {
  if (!entry || !entry.ok) {
    return []
  }
  const excluded = new Set()
  if (spec.model) {
    excluded.add(spec.model)
  }
  for (const fb of spec.fallbacks ?? []) {
    const trimmed = fb.trim()
    if (trimmed) {
      excluded.add(trimmed)
    }
  }
  return entry.models
    .filter((m) => !excluded.has(m.id))
    .map((m) => ({
      value: m.id,
      label: m.isDefault ? `${m.label}${labels.defaultModelSuffix}` : m.label,
    }))
}

export function buildFallbackRowOptions(entry, spec, index, labels = DEFAULT_LABELS) {
  const fallbacks = spec.fallbacks ?? []
  const currentValue = index >= 0 && index < fallbacks.length ? fallbacks[index] : null
  const excluded = new Set()
  if (spec.model) {
    excluded.add(spec.model)
  }
  for (let i = 0; i < fallbacks.length; i++) {
    if (i !== index) {
      const trimmed = fallbacks[i].trim()
      if (trimmed) {
        excluded.add(trimmed)
      }
    }
  }
  const base = buildCatalogModelOptions(entry, currentValue, labels)
  return {
    ...base,
    options: base.options.filter((opt) => opt.value === currentValue || !excluded.has(opt.value)),
  }
}

export function buildMinRemainingPercentOptions(
  current,
  labels = DEFAULT_MIN_REMAINING_PERCENT_LABELS,
) {
  const options = MIN_REMAINING_PERCENT_PRESETS.map((percent) => ({
    value: String(percent),
    label:
      percent === DEFAULT_MIN_REMAINING_PERCENT
        ? labels.defaultPercentLabel(percent)
        : labels.percentLabel(percent),
  }))
  const isPreset = (val) => MIN_REMAINING_PERCENT_PRESETS.some((preset) => preset === val)
  if (isValidMinRemainingPercent(current)) {
    const hasUnknownCurrent = !isPreset(current)
    if (hasUnknownCurrent) {
      options.unshift({
        value: String(current),
        label: labels.formatCurrentValue(`${current}%`),
      })
    }
    return {
      options,
      value: String(current),
      hasUnknownCurrent,
    }
  }
  return {
    options,
    value: String(DEFAULT_MIN_REMAINING_PERCENT),
    hasUnknownCurrent: false,
  }
}

export function defaultSpecForAgent(entry, fallbackModel = '') {
  if (!entry || !entry.ok || entry.models.length === 0) {
    return fallbackModel ? { model: fallbackModel, effort: null } : null
  }
  const chosen = entry.models.find((m) => m.isDefault) ?? entry.models[0]
  return {
    model: chosen.id,
    effort: entry.supportsEffort ? chosen.defaultEffort : null,
  }
}

export function normalizeAgentMap(agents) {
  const out = {}
  for (const agent of Object.keys(agents ?? {}).sort()) {
    const spec = agents[agent]
    if (!spec || !spec.model) {
      continue
    }
    out[agent] = normalizeModelSpec(agent, spec)
  }
  return out
}

export function buildGlobalPayload(expectedSha256, agents) {
  return {
    target: { kind: 'global_worker_models' },
    expectedSha256,
    agents: normalizeAgentMap(agents),
  }
}

export function buildBotPayload(botDir, expectedSha256, agents) {
  const normalized = normalizeAgentMap(agents)
  return {
    target: { kind: 'bot_worker_models', botDir },
    expectedSha256,
    agents: normalized,
    deleteWhenEmpty: Object.keys(normalized).length === 0,
  }
}

export function buildAutomationPayload(botDir, automation, expectedSha256, supportsByEvent, draft) {
  const defaultMap = normalizeAgentMap(draft.default)
  const hasDefault = Object.keys(defaultMap).length > 0
  const byEventOut = {}
  if (supportsByEvent && draft.by_event) {
    for (const ev of Object.keys(draft.by_event).sort()) {
      const normalized = normalizeAgentMap(draft.by_event[ev])
      if (Object.keys(normalized).length > 0) {
        byEventOut[ev] = normalized
      }
    }
  }
  const hasByEvent = Object.keys(byEventOut).length > 0
  if (!hasDefault && !hasByEvent) {
    return {
      target: { kind: 'automation_worker_models', botDir, automation },
      expectedSha256,
      workerModels: null,
    }
  }
  const workerModels =
    supportsByEvent && hasByEvent
      ? { default: defaultMap, by_event: byEventOut }
      : { default: defaultMap }
  return {
    target: { kind: 'automation_worker_models', botDir, automation },
    expectedSha256,
    workerModels,
  }
}

export function buildAutomationSettingsPayload(botDir, automation, expectedSha256, patch) {
  return {
    target: { kind: 'automation_settings', botDir, automation },
    expectedSha256,
    patch: { ...patch },
  }
}

export function normalizeLogin(login) {
  const lower = (login || 'ghost').toLowerCase()
  return lower.endsWith('[bot]') ? lower.slice(0, -5) : lower
}

export function isPlainObject(value) {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

function matchesFullPattern(pattern, value) {
  if (!pattern) return true
  const anchored = pattern.startsWith('^') && pattern.endsWith('$') ? pattern : `^(?:${pattern})$`
  return new RegExp(anchored).test(value)
}

export function validateSettingValue(field, value) {
  if (field.type === 'bool') {
    return typeof value === 'boolean' ? null : `${field.key}: must be a boolean`
  }
  if (field.type === 'enum') {
    if (typeof value !== 'string') {
      return `${field.key}: must be a string`
    }
    if ((field.options ?? []).includes(value) || (field.inherits && value === '')) {
      return null
    }
    if (field.extraPattern && matchesFullPattern(field.extraPattern, value)) {
      return null
    }
    return `${field.key}: invalid option`
  }
  if (field.type === 'number') {
    if (typeof value !== 'number' || !Number.isInteger(value)) {
      return `${field.key}: must be an integer`
    }
    if (field.min !== undefined && value < field.min) {
      return `${field.key}: must be >= ${field.min}`
    }
    return null
  }
  if (field.type === 'string') {
    if (typeof value !== 'string') {
      return `${field.key}: must be a string`
    }
    if (field.required && !value.trim()) {
      return `${field.key}: cannot be empty`
    }
    if (value && field.pattern && !matchesFullPattern(field.pattern, value)) {
      return `${field.key}: invalid format`
    }
    return null
  }
  if (field.type === 'string_list') {
    if (!Array.isArray(value) || value.some((item) => typeof item !== 'string' || !item)) {
      return `${field.key}: must be a list of non-empty strings`
    }
    if (field.required && value.length === 0) {
      return `${field.key}: list cannot be empty`
    }
    if (field.itemPattern) {
      for (const item of value) {
        if (!matchesFullPattern(field.itemPattern, item)) {
          return `${field.key}: invalid item "${item}"`
        }
      }
    }
    return null
  }
  if (field.type === 'int_map') {
    if (!isPlainObject(value)) {
      return `${field.key}: must be an object mapping keys to integers`
    }
    for (const [key, itemValue] of Object.entries(value)) {
      if (!key) {
        return `${field.key}: key cannot be empty`
      }
      if (field.keyPattern && !matchesFullPattern(field.keyPattern, key)) {
        return `${field.key}: invalid key "${key}"`
      }
      if (typeof itemValue !== 'number' || !Number.isInteger(itemValue)) {
        return `${field.key}.${key}: must be an integer`
      }
      if (field.min !== undefined && itemValue < field.min) {
        return `${field.key}.${key}: must be >= ${field.min}`
      }
    }
    return null
  }
  return null
}

export function formatUnknownError(err) {
  if (err instanceof Error) {
    return err.message
  }
  if (typeof err === 'string') {
    return err
  }
  try {
    return JSON.stringify(err)
  } catch {
    return String(err)
  }
}
