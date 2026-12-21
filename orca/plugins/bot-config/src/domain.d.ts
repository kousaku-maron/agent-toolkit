import type {
  AgentModelsMap,
  AutomationSettingField,
  AutomationSettingsPatch,
  AutomationSettingValue,
  AutomationWorkerModels,
  BotRecord,
  CatalogEntry,
  EditPayload,
  HostOption,
  ModelSpec,
  Snapshot,
  WorkspaceContextSummary,
} from './protocol.ts'

export const EFFORT_UNSET_VALUE: string
export const INHERIT_MODEL_VALUE: string
export const ANTIGRAVITY_AGENT: string
export const DEFAULT_MIN_REMAINING_PERCENT: 5
export const MIN_REMAINING_PERCENT_PRESETS: readonly [5, 10, 15, 20, 30, 50]
export const LOCAL_HOST_ID: 'local'
export const DEFAULT_AGENTS: readonly string[]

export interface SelectOption {
  value: string
  label: string
}

export interface LabelFormatters {
  formatCurrentValue: (value: string) => string
  defaultModelSuffix: string
  effortUnsetLabel: string
}

export interface MinRemainingPercentLabels {
  formatCurrentValue: (value: string) => string
  defaultPercentLabel: (percent: number) => string
  percentLabel: (percent: number) => string
}

export interface ModelSelectState {
  options: SelectOption[]
  hasUnknownCurrent: boolean
  catalogUnavailable: boolean
}

export interface EffortSelectState {
  visible: boolean
  options: SelectOption[]
  hasUnknownCurrent: boolean
  defaultEffort: string | null
}

export interface MinRemainingPercentSelectState {
  options: SelectOption[]
  value: string
  hasUnknownCurrent: boolean
}

export type ContextMatchResult =
  | {
      kind: 'bot'
      hostId: string
      dirName: string
      displayName: string
      matchedBy: 'workspaceId' | 'displayName' | 'snapshot'
    }
  | {
      kind: 'non-bot'
    }

export function formatAgentDisplayName(agent: string): string
export function hostSelectionRank(host: HostOption): number
export function matchHostAndBotForContext(
  hosts: readonly HostOption[],
  context: WorkspaceContextSummary | null,
  cachedSnapshots?: Readonly<Record<string, Snapshot>>,
): ContextMatchResult
export function findBotInSnapshot(
  snapshot: Snapshot,
  hint: { dirName: string; displayName: string },
): BotRecord | undefined
export function pickDefaultHostForNonBot(
  hosts: readonly HostOption[],
  cachedSnapshots?: Readonly<Record<string, Snapshot>>,
): string | null
export function supportsFallbacks(agent: string): boolean
export function isValidMinRemainingPercent(value: unknown): value is number
export function cloneModelSpec(spec: ModelSpec): ModelSpec
export function cloneAgentMap(source: AgentModelsMap): AgentModelsMap
export function normalizeModelSpec(agent: string, spec: ModelSpec): ModelSpec
export function applyPrimaryModelChange(
  agent: string,
  currentSpec: ModelSpec,
  nextBase: { model: string; effort: string | null },
): ModelSpec
export function nextSpecForModelChange(
  snapshot: Snapshot,
  agent: string,
  currentSpec: ModelSpec,
  newModel: string,
): ModelSpec
export function addFallbackModel(agent: string, spec: ModelSpec, modelId: string): ModelSpec
export function replaceFallbackModel(
  agent: string,
  spec: ModelSpec,
  index: number,
  modelId: string,
): ModelSpec
export function removeFallbackModel(agent: string, spec: ModelSpec, index: number): ModelSpec
export function moveFallbackModel(
  agent: string,
  spec: ModelSpec,
  index: number,
  delta: -1 | 1,
): ModelSpec
export function setMinRemainingPercent(
  agent: string,
  spec: ModelSpec,
  percent: number | null,
): ModelSpec
export function areAgentMapsEqual(a: AgentModelsMap, b: AgentModelsMap): boolean
export function formatModelSpec(
  model: string | null,
  effort: string | null,
  emptyText: string,
): string
export function formatFallbackSummary(
  spec: Pick<ModelSpec, 'fallbacks' | 'minRemainingPercent'>,
  catalogEntry?: CatalogEntry,
): string | null
export function formatGlobalSummary(
  agents: AgentModelsMap,
  emptyText: string,
  catalog?: Readonly<Record<string, CatalogEntry>>,
): string
export function buildCatalogModelOptions(
  entry: CatalogEntry | undefined,
  currentModel: string | null,
  labels?: Pick<LabelFormatters, 'formatCurrentValue' | 'defaultModelSuffix'>,
): ModelSelectState
export function buildEffortOptions(
  entry: CatalogEntry | undefined,
  modelId: string,
  currentEffort: string | null,
  labels?: Pick<LabelFormatters, 'formatCurrentValue' | 'effortUnsetLabel'>,
): EffortSelectState
export function buildAddFallbackOptions(
  entry: CatalogEntry | undefined,
  spec: ModelSpec,
  labels?: Pick<LabelFormatters, 'formatCurrentValue' | 'defaultModelSuffix'>,
): SelectOption[]
export function buildFallbackRowOptions(
  entry: CatalogEntry | undefined,
  spec: ModelSpec,
  index: number,
  labels?: Pick<LabelFormatters, 'formatCurrentValue' | 'defaultModelSuffix'>,
): ModelSelectState
export function buildMinRemainingPercentOptions(
  current: number | null | undefined,
  labels?: MinRemainingPercentLabels,
): MinRemainingPercentSelectState
export function defaultSpecForAgent(entry: CatalogEntry | undefined, fallbackModel?: string): ModelSpec | null
export function normalizeAgentMap(agents: AgentModelsMap): AgentModelsMap
export function buildGlobalPayload(expectedSha256: string | null, agents: AgentModelsMap): EditPayload
export function buildBotPayload(
  botDir: string,
  expectedSha256: string | null,
  agents: AgentModelsMap,
): EditPayload
export function buildAutomationPayload(
  botDir: string,
  automation: string,
  expectedSha256: string | null,
  supportsByEvent: boolean,
  draft: AutomationWorkerModels,
): EditPayload
export function buildAutomationSettingsPayload(
  botDir: string,
  automation: string,
  expectedSha256: string | null,
  patch: AutomationSettingsPatch,
): EditPayload
export function normalizeLogin(login: string): string
export function isPlainObject(value: unknown): value is Record<string, unknown>
export function validateSettingValue(
  field: AutomationSettingField,
  value: AutomationSettingValue,
): string | null
export function formatUnknownError(err: unknown): string
