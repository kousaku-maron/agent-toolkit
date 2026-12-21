import { gunzipSync } from 'node:zlib'
import type {
  ApiErrorResult,
  BotWorkspaceRef,
  CliRepoEntry,
  CliWorktreeEntry,
  HostOption,
  ListHostsOutput,
  PairedEnvironment,
  PairedHostOption,
  ProjectEntry,
  WorkspaceOption,
} from './protocol.ts'
import {
  LOCAL_HOST_ID,
  formatUnknownError,
  hostSelectionRank,
} from './domain.js'

export {
  ANTIGRAVITY_AGENT,
  DEFAULT_AGENTS,
  DEFAULT_MIN_REMAINING_PERCENT,
  EFFORT_UNSET_VALUE,
  INHERIT_MODEL_VALUE,
  LOCAL_HOST_ID,
  MIN_REMAINING_PERCENT_PRESETS,
  addFallbackModel,
  applyPrimaryModelChange,
  areAgentMapsEqual,
  buildAddFallbackOptions,
  buildAutomationPayload,
  buildBotPayload,
  buildCatalogModelOptions,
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
  formatGlobalSummary,
  formatModelSpec,
  formatUnknownError,
  hostSelectionRank,
  matchHostAndBotForContext,
  moveFallbackModel,
  nextSpecForModelChange,
  normalizeAgentMap,
  normalizeModelSpec,
  pickDefaultHostForNonBot,
  removeFallbackModel,
  replaceFallbackModel,
  setMinRemainingPercent,
  supportsFallbacks,
} from './domain.js'

export type {
  ContextMatchResult,
  EffortSelectState,
  LabelFormatters,
  MinRemainingPercentLabels,
  MinRemainingPercentSelectState,
  ModelSelectState,
  SelectOption,
} from './domain.js'

export const FRAME_BEGIN = '<<<ORCA_BOT_CONFIG_BEGIN>>>'
export const FRAME_END = '<<<ORCA_BOT_CONFIG_END>>>'
export const POLL_INTERVAL_MS = 150
export const COMMAND_TIMEOUT_MS = 75_000
export const CLI_QUERY_TIMEOUT_MS = 15_000
export const CLI_TERMINAL_TIMEOUT_MS = 20_000
export const API_SCRIPT_REL = 'orca/lib/bot_config_api.py'
export const ENV_HOST_PREFIX = 'env:'
export const AGENT_TOOLKIT_NAME = 'agent-toolkit'
export const DEFAULT_ORCA_CLI_PATHS = [
  '/opt/homebrew/bin/orca',
  '/usr/local/bin/orca',
  '/Applications/Orca.app/Contents/Resources/bin/orca',
] as const

export type OrcaJsonRunner = (args: string[], options?: { timeoutMs?: number }) => Promise<unknown>

const FALLBACK_RESOLVER_PY =
  'import base64,gzip,json,os,runpy,sys; ' +
  'link=os.path.join(os.environ.get("HOME") or os.path.expanduser("~"),".config","pstack-out-of-tree"); ' +
  'real=os.path.realpath(link) if os.path.exists(link) else ""; ' +
  'drv,rest=os.path.splitdrive(real); ' +
  'parts=[p for p in rest.split(os.sep) if p]; ' +
  'root=drv+(os.sep if rest.startswith(os.sep) else ""); ' +
  'found=next((os.path.join(root,*parts[:i],"orca","lib","bot_config_api.py") for i in range(len(parts),-1,-1) if real and os.path.isfile(os.path.join(root,*parts[:i],"orca","lib","bot_config_api.py"))),None); ' +
  'sys.argv=[found]+sys.argv[1:] if found else sys.argv; ' +
  'runpy.run_path(found,run_name="__main__") if found else (' +
  'print("<<<ORCA_BOT_CONFIG_"+"BEGIN>>>"),' +
  'print(base64.encodebytes(gzip.compress(json.dumps({"ok":False,"code":"api_script_not_found","error":"Could not resolve orca/lib/bot_config_api.py from "+link+". Set apiScriptPath in plugin settings."},ensure_ascii=False,separators=(",",":")).encode("utf-8"),compresslevel=6,mtime=0)).decode("ascii"),end=""),' +
  'print("<<<ORCA_BOT_CONFIG_"+"END>>>"),' +
  'sys.exit(1))'

const ANSI_OSC_RE = /\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)/g
const ANSI_CSI_RE = /\x1b\[[0-?]*[ -/]*[@-~]/g
const ANSI_SINGLE_RE = /\x1b[@-Z\\-_]/g
const CONTROL_OR_SPACE_RE = /[\x00-\x20\x7f]+/g
const BASE64_RE = /^[A-Za-z0-9+/]*={0,2}$/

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

export function extractFramedPayload(rawOutput: string): FramedParseResult {
  const cleaned = stripAnsi(rawOutput)
  const beginIdx = cleaned.indexOf(FRAME_BEGIN)
  if (beginIdx === -1) {
    if (cleaned.indexOf(FRAME_END) !== -1) {
      return {
        status: 'error',
        message: 'bot_config_api.py output was truncated (BEGIN marker missing before END marker).',
      }
    }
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
    const compressed = Buffer.from(compact, 'base64')
    const decompressed = gunzipSync(compressed)
    jsonText = new TextDecoder('utf-8', { fatal: true }).decode(decompressed)
  } catch (err) {
    return {
      status: 'error',
      message: `Failed to decode framed gzip/base64 payload: ${formatUnknownError(err)}`,
    }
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

export function normalizeHostId(hostId: string | null | undefined): string {
  const trimmed = hostId?.trim() ?? ''
  return trimmed || LOCAL_HOST_ID
}

export function formatEnvHostId(envId: string): string {
  return `${ENV_HOST_PREFIX}${envId}`
}

export function getOrcaCliCandidates(env: { ORCA_CLI_COMMAND?: string; HOME?: string }): string[] {
  const raw: string[] = []
  const override = env.ORCA_CLI_COMMAND?.trim() ?? ''
  if (override) {
    raw.push(override)
  }
  raw.push('orca', DEFAULT_ORCA_CLI_PATHS[0], DEFAULT_ORCA_CLI_PATHS[1])
  const trimmedHome = env.HOME?.trim() ?? ''
  if (trimmedHome) {
    const base = trimmedHome.replace(/\/+$/, '')
    raw.push(`${base}/.local/bin/orca`)
  }
  raw.push(DEFAULT_ORCA_CLI_PATHS[2])

  const seen = new Set<string>()
  const out: string[] = []
  for (const candidate of raw) {
    if (!seen.has(candidate)) {
      seen.add(candidate)
      out.push(candidate)
    }
  }
  return out
}

function isPlainObject(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

function createCodedError(message: string, code: string): Error & { code: string } {
  return Object.assign(new Error(message), { code })
}

export function parseOrcaCliEnvelope(raw: unknown): unknown {
  if (!isPlainObject(raw)) {
    throw new Error('Orca CLI output is not a JSON object.')
  }
  if (raw.ok === true) {
    return raw.result
  }
  if (raw.ok === false) {
    const errObj = isPlainObject(raw.error) ? raw.error : null
    const code =
      errObj && typeof errObj.code === 'string' && errObj.code.trim() !== ''
        ? errObj.code
        : 'cli_error'
    const message =
      errObj && typeof errObj.message === 'string' && errObj.message.trim() !== ''
        ? errObj.message
        : 'Orca CLI command failed.'
    throw createCodedError(message, code)
  }
  throw new Error('Orca CLI output is missing boolean ok field.')
}

export function parsePairedEnvironments(result: unknown): PairedEnvironment[] {
  if (!isPlainObject(result) || !Array.isArray(result.environments)) {
    throw new Error('Orca CLI environment list result is missing environments array.')
  }
  const environments: PairedEnvironment[] = []
  for (const entry of result.environments) {
    if (!isPlainObject(entry) || typeof entry.id !== 'string') {
      continue
    }
    const id = entry.id.trim()
    if (!id) {
      continue
    }
    const name =
      typeof entry.name === 'string' && entry.name.trim() !== '' ? entry.name.trim() : id
    environments.push({ id, name })
  }
  return environments
}

export function parseCliRepos(result: unknown): CliRepoEntry[] {
  if (!isPlainObject(result) || !Array.isArray(result.repos)) {
    throw new Error('Orca CLI repo list result is missing repos array.')
  }
  const repos: CliRepoEntry[] = []
  for (const entry of result.repos) {
    if (
      !isPlainObject(entry) ||
      typeof entry.id !== 'string' ||
      entry.id.trim() === '' ||
      typeof entry.path !== 'string' ||
      typeof entry.displayName !== 'string'
    ) {
      continue
    }
    const repo: CliRepoEntry = {
      id: entry.id,
      path: entry.path,
      displayName: entry.displayName,
    }
    if (typeof entry.hiddenAt === 'number' || entry.hiddenAt === null) {
      repo.hiddenAt = entry.hiddenAt
    }
    repos.push(repo)
  }
  return repos
}

export function parseCliWorktrees(result: unknown): CliWorktreeEntry[] {
  if (!isPlainObject(result) || !Array.isArray(result.worktrees)) {
    throw new Error('Orca CLI worktree ps result is missing worktrees array.')
  }
  const worktrees: CliWorktreeEntry[] = []
  for (const entry of result.worktrees) {
    if (
      !isPlainObject(entry) ||
      typeof entry.worktreeId !== 'string' ||
      entry.worktreeId.trim() === '' ||
      typeof entry.path !== 'string' ||
      typeof entry.displayName !== 'string'
    ) {
      continue
    }
    const worktree: CliWorktreeEntry = {
      worktreeId: entry.worktreeId,
      path: entry.path,
      repo: typeof entry.repo === 'string' ? entry.repo : null,
      displayName: entry.displayName,
    }
    if (typeof entry.repoId === 'string' || entry.repoId === null) {
      worktree.repoId = entry.repoId
    }
    if (typeof entry.botHome === 'boolean') {
      worktree.botHome = entry.botHome
    }
    worktrees.push(worktree)
  }
  return worktrees
}

export function parseCliTerminalHandle(result: unknown): string {
  if (!isPlainObject(result) || !isPlainObject(result.terminal)) {
    throw new Error('Orca CLI terminal create result is missing terminal object.')
  }
  const handle = result.terminal.handle
  if (typeof handle !== 'string' || handle.trim() === '') {
    throw new Error('Orca CLI terminal create result is missing terminal handle.')
  }
  return handle
}

export interface TerminalReadPage {
  lines: string[]
  truncated: boolean
  limited?: boolean
  oldestCursor?: number | null
  nextCursor?: number | null
  latestCursor?: number | null
}

function parseOptionalCursor(value: unknown, fieldName: string): number | null | undefined {
  if (value === undefined) {
    return undefined
  }
  if (value === null) {
    return null
  }
  if (typeof value !== 'number' || !Number.isFinite(value)) {
    throw new Error(`Orca CLI terminal read result has invalid terminal.${fieldName}.`)
  }
  return value
}

export function parseCliTerminalRead(result: unknown): TerminalReadPage {
  if (!isPlainObject(result) || !isPlainObject(result.terminal)) {
    throw new Error('Orca CLI terminal read result is missing terminal object.')
  }
  const { tail, truncated, limited, oldestCursor, nextCursor, latestCursor } = result.terminal
  if (!Array.isArray(tail)) {
    throw new Error('Orca CLI terminal read result is missing terminal.tail array.')
  }
  const lines: string[] = []
  for (const line of tail) {
    if (typeof line !== 'string') {
      throw new Error('Orca CLI terminal read result contains a non-string line in terminal.tail.')
    }
    lines.push(line)
  }
  if (truncated !== undefined && typeof truncated !== 'boolean') {
    throw new Error('Orca CLI terminal read result has non-boolean terminal.truncated.')
  }
  if (limited !== undefined && typeof limited !== 'boolean') {
    throw new Error('Orca CLI terminal read result has non-boolean terminal.limited.')
  }
  const page: TerminalReadPage = { lines, truncated: truncated ?? false }
  if (limited !== undefined) {
    page.limited = limited
  }
  const parsedOldest = parseOptionalCursor(oldestCursor, 'oldestCursor')
  if (parsedOldest !== undefined) {
    page.oldestCursor = parsedOldest
  }
  const parsedNext = parseOptionalCursor(nextCursor, 'nextCursor')
  if (parsedNext !== undefined) {
    page.nextCursor = parsedNext
  }
  const parsedLatest = parseOptionalCursor(latestCursor, 'latestCursor')
  if (parsedLatest !== undefined) {
    page.latestCursor = parsedLatest
  }
  return page
}

export function isBotFolderPath(path: string): boolean {
  return path.includes('/.orca/bots/') || path.includes('\\.orca\\bots\\')
}

export function pathBasename(rawPath: string): string {
  const trimmed = rawPath.trim().replace(/[\\/]+$/, '')
  if (!trimmed) {
    return ''
  }
  const idx = Math.max(trimmed.lastIndexOf('/'), trimmed.lastIndexOf('\\'))
  return idx >= 0 ? trimmed.slice(idx + 1) : trimmed
}

export function buildApiScriptPath(basePath: string): string {
  const trimmed = basePath.trim().replace(/\/+$/, '')
  if (!trimmed) {
    return API_SCRIPT_REL
  }
  return `${trimmed}/${API_SCRIPT_REL}`
}

export interface BuildApiCommandArgs {
  apiScriptPath: string | null
  subcommand: 'snapshot' | 'preview' | 'save'
  botsRoot?: string
  payloadJson?: string
}

export function buildApiCommand(args: BuildApiCommandArgs): string {
  const trimmedScript = args.apiScriptPath?.trim() ?? ''
  const parts = trimmedScript
    ? ['python3', shellQuotePath(trimmedScript), args.subcommand, '--framed']
    : ['python3', '-c', shellQuote(FALLBACK_RESOLVER_PY), args.subcommand, '--framed']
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

export interface ResolvePairedEnvironmentHostInput {
  env: PairedEnvironment
  repos: readonly CliRepoEntry[]
  worktrees: readonly CliWorktreeEntry[]
  configuredApiScriptPath?: string
}

export function resolvePairedEnvironmentHost(
  input: ResolvePairedEnvironmentHostInput,
): PairedHostOption | null {
  const { env, repos, worktrees } = input
  if (worktrees.length === 0) {
    return null
  }
  const agentToolkitRepos = repos.filter(
    (repo) => repo.displayName === AGENT_TOOLKIT_NAME && repo.path.trim() !== '',
  )
  const preferredRepo =
    agentToolkitRepos.find((repo) => repo.hiddenAt == null) ?? agentToolkitRepos[0]
  const agentToolkitRepoIds = new Set(agentToolkitRepos.map((repo) => repo.id))

  const isAgentToolkitWs = (ws: CliWorktreeEntry): boolean =>
    ws.repo === AGENT_TOOLKIT_NAME ||
    ws.displayName === AGENT_TOOLKIT_NAME ||
    (ws.repoId != null && agentToolkitRepoIds.has(ws.repoId))
  const isBotWs = (ws: CliWorktreeEntry): boolean =>
    ws.botHome === true || isBotFolderPath(ws.path)

  const agentToolkitWs = worktrees.find(isAgentToolkitWs)
  const botWorktrees = worktrees.filter(isBotWs)
  const botFolderWs = botWorktrees[0]
  const runnerWorkspace = agentToolkitWs ?? botFolderWs ?? worktrees[0]
  const botWorkspaces: BotWorkspaceRef[] = botWorktrees.map((ws) => ({
    workspaceId: ws.worktreeId,
    displayName: ws.displayName,
    dirName: pathBasename(ws.path),
  }))

  const configuredPath = input.configuredApiScriptPath?.trim() ?? ''
  const wsWithPath = worktrees.find((ws) => isAgentToolkitWs(ws) && ws.path.trim() !== '')

  let apiScriptPath: string | null = null
  if (configuredPath) {
    apiScriptPath = configuredPath
  } else if (preferredRepo) {
    apiScriptPath = buildApiScriptPath(preferredRepo.path)
  } else if (wsWithPath) {
    apiScriptPath = buildApiScriptPath(wsWithPath.path)
  }

  return {
    hostId: formatEnvHostId(env.id),
    label: env.name.trim() || env.id,
    isLocal: false,
    transport: 'cli-env',
    environmentId: env.id,
    runnerWorkspaceId: runnerWorkspace.worktreeId,
    apiScriptPath,
    hasBotFolder: botWorkspaces.length > 0,
    hasAgentToolkit: agentToolkitRepos.length > 0 || agentToolkitWs !== undefined,
    botWorkspaces,
  }
}

export interface DiscoverPairedEnvironmentHostsInput {
  runOrcaJson: OrcaJsonRunner
  configuredApiScriptPath?: string
  queryTimeoutMs?: number
  onWarn?: (message: string) => void
}

export async function discoverPairedEnvironmentHosts(
  input: DiscoverPairedEnvironmentHostsInput,
): Promise<PairedHostOption[]> {
  const timeoutOptions = { timeoutMs: input.queryTimeoutMs ?? CLI_QUERY_TIMEOUT_MS }
  let environments: PairedEnvironment[]
  try {
    const envResult = await input.runOrcaJson(['environment', 'list', '--json'], timeoutOptions)
    environments = parsePairedEnvironments(envResult)
  } catch (err) {
    input.onWarn?.(`Failed to list paired Orca environments: ${formatUnknownError(err)}`)
    return []
  }

  const results = await Promise.all(
    environments.map(async (env): Promise<PairedHostOption | null> => {
      try {
        const [repoResult, worktreeResult] = await Promise.all([
          input.runOrcaJson(['repo', 'list', '--environment', env.id, '--json'], timeoutOptions),
          input.runOrcaJson(
            ['worktree', 'ps', '--environment', env.id, '--limit', '50', '--json'],
            timeoutOptions,
          ),
        ])
        const repos = parseCliRepos(repoResult)
        const worktrees = parseCliWorktrees(worktreeResult)
        return resolvePairedEnvironmentHost({
          env,
          repos,
          worktrees,
          configuredApiScriptPath: input.configuredApiScriptPath,
        })
      } catch (err) {
        input.onWarn?.(
          `Failed to inspect paired Orca environment "${env.name}" (${env.id}): ${formatUnknownError(err)}`,
        )
        return null
      }
    }),
  )

  return results.filter((host): host is PairedHostOption => host !== null)
}

export interface ResolveHostTargetsInput {
  workspaces: readonly WorkspaceOption[]
  projects: readonly ProjectEntry[]
  pairedHosts?: readonly PairedHostOption[]
  configuredApiScriptPath?: string
}

export function resolveHostTargets(input: ResolveHostTargetsInput): ListHostsOutput {
  const workspacesByHost = new Map<string, WorkspaceOption[]>()
  for (const ws of input.workspaces) {
    const hostId = normalizeHostId(ws.hostId)
    const list = workspacesByHost.get(hostId)
    if (list) {
      list.push(ws)
    } else {
      workspacesByHost.set(hostId, [ws])
    }
  }

  const projectsByHost = new Map<string, ProjectEntry[]>()
  for (const project of input.projects) {
    const hostId = normalizeHostId(project.hostId)
    const list = projectsByHost.get(hostId)
    if (list) {
      list.push(project)
    } else {
      projectsByHost.set(hostId, [project])
    }
  }

  const configuredPath = input.configuredApiScriptPath?.trim() ?? ''
  const hosts: HostOption[] = []
  const seenHostIds = new Set<string>()

  for (const [hostId, hostWorkspaces] of workspacesByHost) {
    const hostProjects = projectsByHost.get(hostId) ?? []
    const agentToolkitProjects = hostProjects.filter((p) => p.name === AGENT_TOOLKIT_NAME)
    const agentToolkitProjectIds = new Set(agentToolkitProjects.map((p) => p.id))
    const isAgentToolkitWs = (ws: WorkspaceOption): boolean =>
      ws.project === AGENT_TOOLKIT_NAME ||
      ws.name === AGENT_TOOLKIT_NAME ||
      (ws.projectId != null && agentToolkitProjectIds.has(ws.projectId))

    const agentToolkitWs = hostWorkspaces.find(isAgentToolkitWs)
    const botFolderWorkspaces = hostWorkspaces.filter((ws) => isBotFolderPath(ws.path))
    const botFolderWs = botFolderWorkspaces[0]
    const runnerWorkspace = agentToolkitWs ?? botFolderWs ?? hostWorkspaces[0]
    const botWorkspaces: BotWorkspaceRef[] = botFolderWorkspaces.map((ws) => ({
      workspaceId: ws.id,
      displayName: ws.name,
      dirName: pathBasename(ws.path),
    }))

    const projectWithPath = agentToolkitProjects.find((p) => p.path.trim() !== '')
    const wsWithPath = hostWorkspaces.find((ws) => isAgentToolkitWs(ws) && ws.path.trim() !== '')

    let apiScriptPath: string | null = null
    if (configuredPath) {
      apiScriptPath = configuredPath
    } else if (projectWithPath) {
      apiScriptPath = buildApiScriptPath(projectWithPath.path)
    } else if (wsWithPath) {
      apiScriptPath = buildApiScriptPath(wsWithPath.path)
    }

    seenHostIds.add(hostId)
    hosts.push({
      hostId,
      label: hostId,
      isLocal: hostId === LOCAL_HOST_ID,
      transport: 'host-api',
      runnerWorkspaceId: runnerWorkspace.id,
      apiScriptPath,
      hasBotFolder: botWorkspaces.length > 0,
      hasAgentToolkit: agentToolkitProjects.length > 0 || agentToolkitWs !== undefined,
      botWorkspaces,
    })
  }

  for (const paired of input.pairedHosts ?? []) {
    if (seenHostIds.has(paired.hostId)) {
      continue
    }
    seenHostIds.add(paired.hostId)
    hosts.push(paired)
  }

  let selectedHostId: string | null = null
  let bestRank = Number.POSITIVE_INFINITY
  for (const host of hosts) {
    const rank = hostSelectionRank(host)
    if (rank < bestRank) {
      bestRank = rank
      selectedHostId = host.hostId
    }
  }

  return { hosts, selectedHostId }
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
  readTerminal: (params: { terminalId: string; maxLines: number; cursor?: number }) => Promise<TerminalReadPage>
  closeTerminal: (params: { terminalId: string }) => Promise<unknown>
  sleep: (ms: number) => Promise<void>
  now: () => number
}

export interface CreateCliEnvTerminalDepsParams {
  runOrcaJson: OrcaJsonRunner
  environmentId: string
  sleep: (ms: number) => Promise<void>
  now: () => number
  terminalTimeoutMs?: number
}

export function createCliEnvTerminalDeps(params: CreateCliEnvTerminalDepsParams): FramedCommandDeps {
  const timeoutOptions = { timeoutMs: params.terminalTimeoutMs ?? CLI_TERMINAL_TIMEOUT_MS }
  return {
    createTerminal: async ({ workspaceId, title, command }) => {
      const result = await params.runOrcaJson(
        [
          'terminal',
          'create',
          '--environment',
          params.environmentId,
          '--worktree',
          workspaceId,
          '--title',
          title,
          '--command',
          command,
          '--json',
        ],
        timeoutOptions,
      )
      return { terminalId: parseCliTerminalHandle(result) }
    },
    readTerminal: async ({ terminalId, maxLines, cursor }) => {
      const args = [
        'terminal',
        'read',
        '--environment',
        params.environmentId,
        '--terminal',
        terminalId,
      ]
      if (cursor !== undefined) {
        args.push('--cursor', String(cursor))
      }
      args.push('--limit', String(maxLines), '--json')
      const result = await params.runOrcaJson(args, timeoutOptions)
      return parseCliTerminalRead(result)
    },
    closeTerminal: async ({ terminalId }) => {
      return params.runOrcaJson(
        [
          'terminal',
          'close',
          '--environment',
          params.environmentId,
          '--terminal',
          terminalId,
          '--tab',
          '--json',
        ],
        timeoutOptions,
      )
    },
    sleep: params.sleep,
    now: params.now,
  }
}

export interface FramedCommandOptions {
  pollIntervalMs?: number
  timeoutMs?: number
  signal?: AbortSignal
  title?: string
}

function formatTimeoutError(timeoutMs: number, output: string): Error {
  const tail = stripAnsi(output).trim().slice(-600)
  return new Error(
    tail
      ? `Timed out waiting for bot_config_api.py response (${timeoutMs}ms). Output tail:\n${tail}`
      : `Timed out waiting for bot_config_api.py response (${timeoutMs}ms).`,
  )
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
  let cursor: number | null = null
  let bufferedLines: string[] = []
  let restartedFromOldest = false
  const deadline = deps.now() + timeoutMs

  try {
    while (true) {
      if (signal?.aborted) {
        throw new Error('Request was cancelled while waiting for bot_config_api.py.')
      }
      const prevCursor = cursor
      const page = await deps.readTerminal({
        terminalId,
        maxLines: 2000,
        ...(prevCursor !== null ? { cursor: prevCursor } : {}),
      })

      if (
        prevCursor === null &&
        !restartedFromOldest &&
        page.limited === true &&
        typeof page.oldestCursor === 'number'
      ) {
        const quick = extractFramedPayload(page.lines.join('\n'))
        if (quick.status === 'ok') {
          return quick.data
        }
        restartedFromOldest = true
        cursor = page.oldestCursor
        bufferedLines = []
        if (deps.now() >= deadline) {
          throw formatTimeoutError(timeoutMs, page.lines.join('\n'))
        }
        continue
      }

      bufferedLines = prevCursor === null ? page.lines : bufferedLines.concat(page.lines)
      if (typeof page.nextCursor === 'number') {
        cursor = page.nextCursor
      }

      lastOutput = bufferedLines.join('\n')
      const parsed = extractFramedPayload(lastOutput)
      if (parsed.status === 'ok') {
        return parsed.data
      }

      const morePagesAvailable =
        page.limited === true &&
        typeof page.nextCursor === 'number' &&
        page.nextCursor !== prevCursor &&
        (typeof page.latestCursor !== 'number' || page.nextCursor !== page.latestCursor) &&
        page.lines.length > 0

      if (!morePagesAvailable && parsed.status === 'error') {
        throw new Error(parsed.message)
      }
      if (deps.now() >= deadline) {
        throw formatTimeoutError(timeoutMs, lastOutput)
      }
      if (morePagesAvailable) {
        continue
      }
      await deps.sleep(pollIntervalMs)
    }
  } finally {
    await deps.closeTerminal({ terminalId }).catch(() => undefined)
  }
}
