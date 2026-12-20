import type {
  AgentModelsMap,
  ApiErrorResult,
  AutomationWorkerModels,
  CatalogEntry,
  EditPayload,
  ModelSpec,
  WorkspaceOption,
} from './protocol.ts'

export const FRAME_BEGIN = '<<<ORCA_BOT_CONFIG_BEGIN>>>'
export const FRAME_END = '<<<ORCA_BOT_CONFIG_END>>>'
export const POLL_INTERVAL_MS = 150
export const COMMAND_TIMEOUT_MS = 75_000
export const API_SCRIPT_REL = 'orca/lib/bot_config_api.py'
export const EFFORT_UNSET_VALUE = '__orca_effort_none__'

const ANSI_OSC_RE = /\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)/g
const ANSI_CSI_RE = /\x1b\[[0-?]*[ -/]*[@-~]/g
const ANSI_SINGLE_RE = /\x1b[@-Z\\-_]/g
const CONTROL_OR_SPACE_RE = /[\x00-\x20\x7f]+/g
const BASE64_RE = /^[A-Za-z0-9+/]*={0,2}$/

export interface SelectOption {
  value: string
  label: string
}

export type FramedParseResult =
  | { status: 'pending' }
  | { status: 'ok'; data: unknown }
  | { status: 'error'; message: string }

export function stripAnsi(text: string): string {
  return text
    .replace(ANSI_OSC_RE, '')
    .replace(ANSI_CSI_RE, '')
    .replace(ANSI_SINGLE_RE, '')
    .replace(/\r/g, '')
}

export function encodeUtf8Base64(text: string): string {
  const bytes = new TextEncoder().encode(text)
  let binary = ''
  for (let i = 0; i < bytes.length; i++) {
    binary += String.fromCharCode(bytes[i])
  }
  return btoa(binary)
}

export function decodeUtf8Base64(base64: string): string {
  const binary = atob(base64)
  const bytes = new Uint8Array(binary.length)
  for (let i = 0; i < binary.length; i++) {
    bytes[i] = binary.charCodeAt(i)
  }
  return new TextDecoder('utf-8', { fatal: true }).decode(bytes)
}

export function extractFramedPayload(rawOutput: string): FramedParseResult {
  const cleaned = stripAnsi(rawOutput)
  const beginIdx = cleaned.indexOf(FRAME_BEGIN)
  if (beginIdx === -1) {
    return { status: 'pending' }
  }
  const contentStart = beginIdx + FRAME_BEGIN.length
  const endIdx = cleaned.indexOf(FRAME_END, contentStart)
  if (endIdx === -1) {
    return { status: 'pending' }
  }
  const compact = cleaned.slice(contentStart, endIdx).replace(CONTROL_OR_SPACE_RE, '')
  if (!compact || compact.length % 4 !== 0 || !BASE64_RE.test(compact)) {
    return { status: 'error', message: 'Invalid base64 payload between frame markers.' }
  }
  let jsonText: string
  try {
    jsonText = decodeUtf8Base64(compact)
  } catch (err) {
    return { status: 'error', message: `Failed to decode framed base64 payload: ${formatUnknownError(err)}` }
  }
  try {
    return { status: 'ok', data: JSON.parse(jsonText) as unknown }
  } catch (err) {
    return { status: 'error', message: `Failed to parse framed JSON payload: ${formatUnknownError(err)}` }
  }
}

export function shellQuote(value: string): string {
  return `'${value.replace(/'/g, "'\\''")}'`
}

export function shellQuotePath(value: string): string {
  if (value === '~') {
    return '"$HOME"'
  }
  if (value.startsWith('~/')) {
    return `"$HOME"/${shellQuote(value.slice(2))}`
  }
  return shellQuote(value)
}

export function buildApiScriptPath(workspacePath: string): string {
  const trimmed = workspacePath.trim().replace(/\/+$/, '')
  if (!trimmed) {
    return API_SCRIPT_REL
  }
  return `${trimmed}/${API_SCRIPT_REL}`
}

export interface BuildApiCommandArgs {
  workspacePath: string
  subcommand: 'snapshot' | 'preview' | 'save'
  botsRoot?: string
  payloadJson?: string
}

export function buildApiCommand(args: BuildApiCommandArgs): string {
  const scriptPath = buildApiScriptPath(args.workspacePath)
  const parts = ['python3', shellQuotePath(scriptPath), args.subcommand, '--framed']
  const trimmedRoot = args.botsRoot?.trim() ?? ''
  if (trimmedRoot) {
    parts.push('--bots-root', shellQuotePath(trimmedRoot))
  }
  if (args.payloadJson !== undefined) {
    parts.push('--payload-b64', shellQuote(encodeUtf8Base64(args.payloadJson)))
  }
  return parts.join(' ')
}

export interface SerialQueue {
  run<T>(task: () => Promise<T>): Promise<T>
}

export function createSerialQueue(): SerialQueue {
  let tail: Promise<void> = Promise.resolve()
  return {
    run<T>(task: () => Promise<T>): Promise<T> {
      const next = tail.then(task, task)
      tail = next.then(
        () => undefined,
        () => undefined,
      )
      return next
    },
  }
}

export interface WorkspaceSelection {
  matches: WorkspaceOption[]
  selected: WorkspaceOption | null
}

export function selectWorkspaces(
  workspaces: readonly WorkspaceOption[],
  configuredName: string,
  requestedId?: string,
): WorkspaceSelection {
  const trimmed = configuredName.trim()
  const matches = trimmed
    ? workspaces.filter((ws) => ws.project === trimmed || ws.name === trimmed)
    : []
  if (requestedId) {
    const requested = workspaces.find((ws) => ws.id === requestedId)
    if (requested) {
      return { matches, selected: requested }
    }
  }
  return {
    matches,
    selected: matches.length > 0 ? matches[0] : null,
  }
}

export interface ModelSelectState {
  options: SelectOption[]
  hasUnknownCurrent: boolean
  catalogUnavailable: boolean
}

export interface LabelFormatters {
  formatCurrentValue: (value: string) => string
  defaultModelSuffix: string
  effortUnsetLabel: string
}

const DEFAULT_LABELS: LabelFormatters = {
  formatCurrentValue: (value) => `(current: ${value})`,
  defaultModelSuffix: ' (default)',
  effortUnsetLabel: '(none)',
}

export function buildCatalogModelOptions(
  entry: CatalogEntry | undefined,
  currentModel: string | null,
  labels: Pick<LabelFormatters, 'formatCurrentValue' | 'defaultModelSuffix'> = DEFAULT_LABELS,
): ModelSelectState {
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

  const options: SelectOption[] = entry.models.map((m) => ({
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

export interface EffortSelectState {
  visible: boolean
  options: SelectOption[]
  hasUnknownCurrent: boolean
  defaultEffort: string | null
}

export function buildEffortOptions(
  entry: CatalogEntry | undefined,
  modelId: string,
  currentEffort: string | null,
  labels: Pick<LabelFormatters, 'formatCurrentValue' | 'effortUnsetLabel'> = DEFAULT_LABELS,
): EffortSelectState {
  if (!entry || !entry.ok) {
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

  if (!entry.supportsEffort) {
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

  const options: SelectOption[] = [{ value: EFFORT_UNSET_VALUE, label: labels.effortUnsetLabel }]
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

export function defaultSpecForAgent(entry: CatalogEntry | undefined, fallbackModel = ''): ModelSpec | null {
  if (!entry || !entry.ok || entry.models.length === 0) {
    return fallbackModel ? { model: fallbackModel, effort: null } : null
  }
  const chosen = entry.models.find((m) => m.isDefault) ?? entry.models[0]
  return {
    model: chosen.id,
    effort: entry.supportsEffort ? chosen.defaultEffort : null,
  }
}

export function normalizeAgentMap(agents: AgentModelsMap): AgentModelsMap {
  const out: AgentModelsMap = {}
  for (const agent of Object.keys(agents).sort()) {
    const spec = agents[agent]
    if (!spec || !spec.model) {
      continue
    }
    out[agent] = {
      model: spec.model,
      effort: spec.effort ? spec.effort : null,
    }
  }
  return out
}

export function buildGlobalPayload(expectedSha256: string | null, agents: AgentModelsMap): EditPayload {
  return {
    target: { kind: 'global_worker_models' },
    expectedSha256,
    agents: normalizeAgentMap(agents),
  }
}

export function buildBotOverridePayload(
  botDir: string,
  expectedSha256: string | null,
  overrideEnabled: boolean,
  agents: AgentModelsMap,
): EditPayload {
  if (!overrideEnabled) {
    return {
      target: { kind: 'bot_worker_models', botDir },
      expectedSha256,
      agents: {},
      deleteWhenEmpty: true,
    }
  }
  return {
    target: { kind: 'bot_worker_models', botDir },
    expectedSha256,
    agents: normalizeAgentMap(agents),
    deleteWhenEmpty: false,
  }
}

export function buildAutomationPayload(
  botDir: string,
  automation: string,
  expectedSha256: string | null,
  supportsByEvent: boolean,
  draft: AutomationWorkerModels,
): EditPayload {
  const defaultMap = normalizeAgentMap(draft.default)
  const hasDefault = Object.keys(defaultMap).length > 0
  const byEventOut: Record<string, AgentModelsMap> = {}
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
  const workerModels: AutomationWorkerModels = supportsByEvent && hasByEvent
    ? { default: defaultMap, by_event: byEventOut }
    : { default: defaultMap }
  return {
    target: { kind: 'automation_worker_models', botDir, automation },
    expectedSha256,
    workerModels,
  }
}

export function formatUnknownError(err: unknown): string {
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

export function parseApiResult<T extends { ok: true }>(raw: unknown): T | ApiErrorResult {
  if (typeof raw !== 'object' || raw === null || Array.isArray(raw)) {
    return { ok: false, code: 'invalid_response', error: 'Response payload is not a JSON object.' }
  }
  const record = raw as Record<string, unknown>
  if (record.ok === true) {
    return raw as T
  }
  if (record.ok === false) {
    const code = typeof record.code === 'string' && record.code ? record.code : 'api_error'
    const error = typeof record.error === 'string' && record.error ? record.error : 'Unknown API error.'
    const out: ApiErrorResult = { ok: false, code, error }
    if (typeof record.expectedSha256 === 'string' || record.expectedSha256 === null) {
      out.expectedSha256 = record.expectedSha256
    }
    if (typeof record.currentSha256 === 'string' || record.currentSha256 === null) {
      out.currentSha256 = record.currentSha256
    }
    if (typeof record.path === 'string') {
      out.path = record.path
    }
    return out
  }
  return { ok: false, code: 'invalid_response', error: 'Response payload is missing boolean ok field.' }
}

export interface FramedCommandDeps {
  createTerminal: (params: { workspaceId: string; title: string; command: string }) => Promise<{ terminalId: string }>
  readTerminal: (params: { terminalId: string; maxLines: number }) => Promise<{ lines: string[]; truncated: boolean }>
  closeTerminal: (params: { terminalId: string }) => Promise<unknown>
  sleep: (ms: number) => Promise<void>
  now: () => number
}

export interface FramedCommandOptions {
  pollIntervalMs?: number
  timeoutMs?: number
  signal?: AbortSignal
  title?: string
}

export async function runFramedCommand(
  deps: FramedCommandDeps,
  command: string,
  workspaceId: string,
  options: FramedCommandOptions = {},
): Promise<unknown> {
  const pollIntervalMs = options.pollIntervalMs ?? POLL_INTERVAL_MS
  const timeoutMs = options.timeoutMs ?? COMMAND_TIMEOUT_MS
  const title = options.title ?? 'Bot Config'
  const signal = options.signal

  if (signal?.aborted) {
    throw new Error('Request was cancelled before opening a terminal.')
  }

  const { terminalId } = await deps.createTerminal({ workspaceId, title, command })
  let lastOutput = ''
  const deadline = deps.now() + timeoutMs

  try {
    while (true) {
      if (signal?.aborted) {
        throw new Error('Request was cancelled while waiting for bot_config_api.py.')
      }
      const { lines, truncated } = await deps.readTerminal({ terminalId, maxLines: 2000 })
      lastOutput = lines.join('\n')
      const parsed = extractFramedPayload(lastOutput)
      if (parsed.status === 'ok') {
        return parsed.data
      }
      if (parsed.status === 'error') {
        throw new Error(parsed.message)
      }
      if (truncated) {
        const cleaned = stripAnsi(lastOutput)
        if (cleaned.indexOf(FRAME_BEGIN) === -1 && cleaned.indexOf(FRAME_END) !== -1) {
          throw new Error('bot_config_api.py output was truncated before the start marker; terminal buffer exceeded maxLines.')
        }
      }
      if (deps.now() >= deadline) {
        const tail = stripAnsi(lastOutput).trim().slice(-600)
        throw new Error(
          tail
            ? `Timed out waiting for bot_config_api.py response (${timeoutMs}ms). Output tail:\n${tail}`
            : `Timed out waiting for bot_config_api.py response (${timeoutMs}ms).`,
        )
      }
      await deps.sleep(pollIntervalMs)
    }
  } finally {
    await deps.closeTerminal({ terminalId }).catch(() => undefined)
  }
}
