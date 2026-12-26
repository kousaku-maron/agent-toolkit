export interface ModelSpec {
  model: string
  effort: string | null
  fallbacks?: string[]
  minRemainingPercent?: number | null
}

export type AgentModelsMap = Record<string, ModelSpec>

export interface WorkerModelsFileState {
  exists: boolean
  path: string
  sha256: string | null
  raw: string
  agents: AgentModelsMap
  error: string | null
}

export type EffectiveSource = 'override' | 'bot' | 'global' | 'default'

export interface EffectiveSuccess {
  agent: string
  model: string | null
  effort: string | null
  source: EffectiveSource
  worker_start_args: string[]
  fallbacks?: string[]
  minRemainingPercent?: number | null
}

export interface EffectiveFailure {
  agent?: string
  error: string
}

export type EffectiveResolution = EffectiveSuccess | EffectiveFailure

export interface AutomationWorkerModels {
  default: AgentModelsMap
  by_event?: Record<string, AgentModelsMap>
}

export type SettingFieldType = 'bool' | 'enum' | 'number' | 'string' | 'string_list' | 'int_map'

export type AutomationSettingValue = boolean | number | string | string[] | Record<string, number>

export interface AutomationSettingField {
  key: string
  label: string
  hint?: string
  group: string
  type: SettingFieldType
  default: AutomationSettingValue
  required: boolean
  options?: string[]
  optionLabels?: Record<string, string>
  optionDescriptions?: Record<string, string>
  extraPattern?: string
  extraPrefix?: string
  extraNameLabel?: string
  pattern?: string
  itemPattern?: string
  keyPattern?: string
  min?: number
  /** Of an enum: left out of the YAML, it takes the value of this key. Saving '' takes it out. */
  inherits?: string
}

export type AutomationSettingsPatch = Record<string, AutomationSettingValue>

export interface AutomationEntry {
  name: string
  fileName: string
  path: string
  sha256: string | null
  supportsWorkerModels: boolean
  supportsByEvent: boolean
  supportedEvents: string[]
  workerModels: AutomationWorkerModels | null
  supportsSettings?: boolean
  settings?: Record<string, AutomationSettingValue> | null
  settingsExplicitKeys?: string[] | null
  settingsSchema?: AutomationSettingField[] | null
  settingsError?: string | null
  error: string | null
}

export interface AutomationEffective {
  default: EffectiveResolution
  by_event?: Record<string, EffectiveResolution>
}

export interface BotRecord {
  dirName: string
  name: string
  agent: string | null
  agentError?: string
  workerModels: WorkerModelsFileState
  automations: AutomationEntry[]
  effective: {
    default: EffectiveResolution
    automations: Record<string, AutomationEffective>
  }
}

export interface CatalogEffort {
  value: string
  label: string
}

export interface CatalogModel {
  id: string
  label: string
  isDefault: boolean
  efforts: CatalogEffort[]
  defaultEffort: string | null
}

export type CatalogEntry =
  | {
      ok: true
      supportsEffort: boolean
      models: CatalogModel[]
    }
  | {
      ok: false
      error: string
    }

export interface Snapshot {
  ok: true
  botsRoot: string
  globalWorkerModels: WorkerModelsFileState
  bots: BotRecord[]
  catalog: Record<string, CatalogEntry>
}

export type EditTarget =
  | { kind: 'global_worker_models' }
  | { kind: 'bot_worker_models'; botDir: string }
  | { kind: 'automation_worker_models'; botDir: string; automation: string }
  | { kind: 'automation_settings'; botDir: string; automation: string }

export type EditPayload =
  | {
      target: { kind: 'global_worker_models' }
      expectedSha256: string | null
      agents: AgentModelsMap
    }
  | {
      target: { kind: 'bot_worker_models'; botDir: string }
      expectedSha256: string | null
      agents: AgentModelsMap
      deleteWhenEmpty?: boolean
    }
  | {
      target: { kind: 'automation_worker_models'; botDir: string; automation: string }
      expectedSha256: string | null
      workerModels: AutomationWorkerModels | null
    }
  | {
      target: { kind: 'automation_settings'; botDir: string; automation: string }
      expectedSha256: string | null
      patch: AutomationSettingsPatch
    }

export type EditAction = 'write' | 'delete' | 'noop'

export interface PreviewResult {
  ok: true
  action: EditAction
  path: string
  target: EditTarget
  previousSha256: string | null
  nextSha256: string | null
  changed: boolean
  diff: string
  content: string | null
}

export interface SaveResult {
  ok: true
  action: EditAction
  path: string
  target: EditTarget
  previousSha256: string | null
  sha256: string | null
  changed: boolean
  deleted: boolean
  diff: string
  snapshot: Snapshot
}

export interface ApiErrorResult {
  ok: false
  code: string
  error: string
  expectedSha256?: string | null
  currentSha256?: string | null
  path?: string
}

export interface ProjectEntry {
  id: string
  name: string
  path: string
  hostId: string | null
}

export interface WorkspaceOption {
  id: string
  name: string
  project: string | null
  projectId?: string | null
  path: string
  branch: string | null
  hostId: string | null
}

export interface PairedEnvironment {
  id: string
  name: string
}

export interface CliRepoEntry {
  id: string
  path: string
  displayName: string
  hiddenAt?: number | null
}

export interface CliWorktreeEntry {
  worktreeId: string
  repoId?: string | null
  path: string
  repo: string | null
  displayName: string
  botHome?: boolean
}

export interface BotWorkspaceRef {
  workspaceId: string
  displayName: string
  dirName: string
}

export interface WorkspaceContextSummary {
  workspaceId?: string
  displayName: string
  branch: string
}

interface HostOptionBase {
  hostId: string
  label: string
  isLocal: boolean
  runnerWorkspaceId: string
  apiScriptPath: string | null
  hasBotFolder: boolean
  hasFactory: boolean
  botWorkspaces: BotWorkspaceRef[]
}

export type HostOption =
  | (HostOptionBase & {
      transport: 'host-api'
    })
  | (HostOptionBase & {
      transport: 'cli-env'
      environmentId: string
    })

export type PairedHostOption = Extract<HostOption, { transport: 'cli-env' }>

export interface ListHostsOutput {
  hosts: HostOption[]
  selectedHostId: string | null
}

export interface BotConfigRequest {
  hostId?: string
}

export interface EditRequest {
  hostId?: string
  payload: EditPayload
}

declare module 'orca' {
  interface PluginRequests {
    'botConfig.listHosts': {
      input: undefined
      output: ListHostsOutput
    }
    'botConfig.snapshot': {
      input: BotConfigRequest
      output: Snapshot | ApiErrorResult
    }
    'botConfig.preview': {
      input: EditRequest
      output: PreviewResult | ApiErrorResult
    }
    'botConfig.save': {
      input: EditRequest
      output: SaveResult | ApiErrorResult
    }
  }
}
