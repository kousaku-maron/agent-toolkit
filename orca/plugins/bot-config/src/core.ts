import type {
  AgentModelsMap,
  ApiErrorResult,
  AutomationWorkerModels,
  BotRecord,
  BotWorkspaceRef,
  CatalogEntry,
  CliRepoEntry,
  CliWorktreeEntry,
  EditPayload,
  HostOption,
  ListHostsOutput,
  ModelSpec,
  PairedEnvironment,
  PairedHostOption,
  ProjectEntry,
  Snapshot,
  WorkspaceContextSummary,
  WorkspaceOption,
} from './protocol.ts'

export const FRAME_BEGIN = '<<<ORCA_BOT_CONFIG_BEGIN>>>'
export const FRAME_END = '<<<ORCA_BOT_CONFIG_END>>>'
export const POLL_INTERVAL_MS = 150
export const COMMAND_TIMEOUT_MS = 75_000
export const CLI_QUERY_TIMEOUT_MS = 15_000
export const CLI_TERMINAL_TIMEOUT_MS = 20_000
export const API_SCRIPT_REL = 'orca/lib/bot_config_api.py'
export const EFFORT_UNSET_VALUE = '__orca_effort_none__'
export const INHERIT_MODEL_VALUE = '__orca_model_inherit__'
export const ANTIGRAVITY_AGENT = 'antigravity'
export const DEFAULT_MIN_REMAINING_PERCENT = 5
export const MIN_REMAINING_PERCENT_PRESETS = [5, 10, 15, 20, 30, 50] as const
export const LOCAL_HOST_ID = 'local'
export const ENV_HOST_PREFIX = 'env:'
export const AGENT_TOOLKIT_NAME = 'agent-toolkit'
export const DEFAULT_ORCA_CLI_PATHS = [
  '/opt/homebrew/bin/orca',
  '/usr/local/bin/orca',
  '/Applications/Orca.app/Contents/Resources/bin/orca',
] as const

export type OrcaJsonRunner = (args: string[], options?: { timeoutMs?: number }) => Promise<unknown>

const FALLBACK_RESOLVER_PY =
  'import base64,json,os,runpy,sys; ' +
  'link=os.path.join(os.environ.get("HOME") or os.path.expanduser("~"),".config","pstack-out-of-tree"); ' +
  'real=os.path.realpath(link) if os.path.exists(link) else ""; ' +
  'drv,rest=os.path.splitdrive(real); ' +
  'parts=[p for p in rest.split(os.sep) if p]; ' +
  'root=drv+(os.sep if rest.startswith(os.sep) else ""); ' +
  'found=next((os.path.join(root,*parts[:i],"orca","lib","bot_config_api.py") for i in range(len(parts),-1,-1) if real and os.path.isfile(os.path.join(root,*parts[:i],"orca","lib","bot_config_api.py"))),None); ' +
  'sys.argv=[found]+sys.argv[1:] if found else sys.argv; ' +
  'runpy.run_path(found,run_name="__main__") if found else (' +
  'print("<<<ORCA_BOT_CONFIG_"+"BEGIN>>>"),' +
  'print(base64.b64encode(json.dumps({"ok":False,"code":"api_script_not_found","error":"Could not resolve orca/lib/bot_config_api.py from "+link+". Set apiScriptPath in plugin settings."}).encode("utf-8")).decode("ascii")),' +
  'print("<<<ORCA_BOT_CONFIG_"+"END>>>"),' +
  'sys.exit(1))'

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

export function parseCliTerminalRead(result: unknown): { lines: string[]; truncated: boolean } {
  if (!isPlainObject(result) || !isPlainObject(result.terminal)) {
    throw new Error('Orca CLI terminal read result is missing terminal object.')
  }
  const { tail, truncated } = result.terminal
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
  return { lines, truncated: truncated ?? false }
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

function hostSelectionRank(host: HostOption): number {
  if (host.hasBotFolder && host.apiScriptPath !== null && !host.isLocal) return 0
  if (host.hasBotFolder && host.apiScriptPath !== null && host.isLocal) return 1
  if (host.hasBotFolder) return 2
  if (host.hasAgentToolkit && !host.isLocal) return 3
  if (host.hasAgentToolkit && host.isLocal) return 4
  return 5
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

export function matchHostAndBotForContext(
  hosts: readonly HostOption[],
  context: WorkspaceContextSummary | null,
  cachedSnapshots: Readonly<Record<string, Snapshot>> = {},
): ContextMatchResult {
  if (!context) {
    return { kind: 'non-bot' }
  }
  const workspaceId = context.workspaceId?.trim() ?? ''
  const displayName = context.displayName.trim()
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

export function findBotInSnapshot(
  snapshot: Snapshot,
  hint: { dirName: string; displayName: string },
): BotRecord | undefined {
  const dir = hint.dirName.trim()
  const name = hint.displayName.trim()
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

export function pickDefaultHostForNonBot(
  hosts: readonly HostOption[],
  cachedSnapshots: Readonly<Record<string, Snapshot>> = {},
): string | null {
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

  let selectedHostId: string | null = null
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

export function supportsFallbacks(agent: string): boolean {
  return agent === ANTIGRAVITY_AGENT
}

function isValidMinRemainingPercent(value: unknown): value is number {
  return typeof value === 'number' && Number.isInteger(value) && value >= 0 && value <= 100
}

export function cloneModelSpec(spec: ModelSpec): ModelSpec {
  const out: ModelSpec = {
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

export function normalizeModelSpec(agent: string, spec: ModelSpec): ModelSpec {
  const out: ModelSpec = {
    model: spec.model,
    effort: spec.effort ? spec.effort : null,
  }
  if (!supportsFallbacks(agent)) {
    return out
  }
  const seen = new Set<string>()
  const fallbacks: string[] = []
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

export function applyPrimaryModelChange(
  agent: string,
  currentSpec: ModelSpec,
  nextBase: { model: string; effort: string | null },
): ModelSpec {
  return normalizeModelSpec(agent, {
    ...currentSpec,
    model: nextBase.model,
    effort: nextBase.effort,
  })
}

export function addFallbackModel(agent: string, spec: ModelSpec, modelId: string): ModelSpec {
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

export function replaceFallbackModel(
  agent: string,
  spec: ModelSpec,
  index: number,
  modelId: string,
): ModelSpec {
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

export function removeFallbackModel(agent: string, spec: ModelSpec, index: number): ModelSpec {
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

export function moveFallbackModel(
  agent: string,
  spec: ModelSpec,
  index: number,
  delta: -1 | 1,
): ModelSpec {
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

export function setMinRemainingPercent(
  agent: string,
  spec: ModelSpec,
  percent: number | null,
): ModelSpec {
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

function areStringArraysEqual(a: readonly string[] | undefined, b: readonly string[] | undefined): boolean {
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

export function areAgentMapsEqual(a: AgentModelsMap, b: AgentModelsMap): boolean {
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

export function isBotOverrideDirty(
  bot: BotRecord,
  draftEnabled: boolean,
  draftAgents: AgentModelsMap,
): boolean {
  const savedAgents = bot.workerModels.agents
  const savedEnabled = bot.workerModels.exists && Object.keys(savedAgents).length > 0
  if (draftEnabled !== savedEnabled) {
    return true
  }
  if (!draftEnabled) {
    return false
  }
  return !areAgentMapsEqual(savedAgents, draftAgents)
}

export function isAutomationDraftDirty(
  saved: AutomationWorkerModels | null,
  draft: AutomationWorkerModels,
  supportsByEvent: boolean,
): boolean {
  const savedDefault = saved?.default ?? {}
  if (!areAgentMapsEqual(savedDefault, draft.default)) {
    return true
  }
  if (!supportsByEvent) {
    return false
  }
  const savedEvents = saved?.by_event ?? {}
  const draftEvents = draft.by_event ?? {}
  const activeSavedKeys = Object.keys(savedEvents).filter(
    (ev) => Object.keys(normalizeAgentMap(savedEvents[ev])).length > 0,
  )
  const activeDraftKeys = Object.keys(draftEvents).filter(
    (ev) => Object.keys(normalizeAgentMap(draftEvents[ev])).length > 0,
  )
  if (activeSavedKeys.length !== activeDraftKeys.length) {
    return true
  }
  for (const ev of activeSavedKeys) {
    if (!(ev in draftEvents) || !areAgentMapsEqual(savedEvents[ev], draftEvents[ev])) {
      return true
    }
  }
  return false
}

export function formatModelSpec(
  model: string | null,
  effort: string | null,
  emptyText: string,
): string {
  if (!model) {
    return emptyText
  }
  return effort ? `${model} / ${effort}` : model
}

export function formatFallbackSummary(
  spec: Pick<ModelSpec, 'fallbacks' | 'minRemainingPercent'>,
  catalogEntry?: CatalogEntry,
): string | null {
  const fallbacks = spec.fallbacks
  if (!fallbacks || fallbacks.length === 0) {
    return null
  }
  const labelsById = new Map<string, string>()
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

export function formatGlobalSummary(
  agents: AgentModelsMap,
  emptyText: string,
  catalog?: Readonly<Record<string, CatalogEntry>>,
): string {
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

export interface MinRemainingPercentLabels {
  formatCurrentValue: (value: string) => string
  defaultPercentLabel: (percent: number) => string
  percentLabel: (percent: number) => string
}

export interface MinRemainingPercentSelectState {
  options: SelectOption[]
  value: string
  hasUnknownCurrent: boolean
}

const DEFAULT_MIN_REMAINING_PERCENT_LABELS: MinRemainingPercentLabels = {
  formatCurrentValue: DEFAULT_LABELS.formatCurrentValue,
  defaultPercentLabel: (percent) => `${percent}% (default)`,
  percentLabel: (percent) => `${percent}%`,
}

export function buildAddFallbackOptions(
  entry: CatalogEntry | undefined,
  spec: ModelSpec,
  labels: Pick<LabelFormatters, 'formatCurrentValue' | 'defaultModelSuffix'> = DEFAULT_LABELS,
): SelectOption[] {
  if (!entry || !entry.ok) {
    return []
  }
  const excluded = new Set<string>()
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

export function buildFallbackRowOptions(
  entry: CatalogEntry | undefined,
  spec: ModelSpec,
  index: number,
  labels: Pick<LabelFormatters, 'formatCurrentValue' | 'defaultModelSuffix'> = DEFAULT_LABELS,
): ModelSelectState {
  const fallbacks = spec.fallbacks ?? []
  const currentValue = index >= 0 && index < fallbacks.length ? fallbacks[index] : null
  const excluded = new Set<string>()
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
  current: number | null | undefined,
  labels: MinRemainingPercentLabels = DEFAULT_MIN_REMAINING_PERCENT_LABELS,
): MinRemainingPercentSelectState {
  const options: SelectOption[] = MIN_REMAINING_PERCENT_PRESETS.map((percent) => ({
    value: String(percent),
    label:
      percent === DEFAULT_MIN_REMAINING_PERCENT
        ? labels.defaultPercentLabel(percent)
        : labels.percentLabel(percent),
  }))
  const isPreset = (val: number): boolean =>
    MIN_REMAINING_PERCENT_PRESETS.some((preset) => preset === val)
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
    out[agent] = normalizeModelSpec(agent, spec)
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
    readTerminal: async ({ terminalId, maxLines }) => {
      const result = await params.runOrcaJson(
        [
          'terminal',
          'read',
          '--environment',
          params.environmentId,
          '--terminal',
          terminalId,
          '--limit',
          String(maxLines),
          '--json',
        ],
        timeoutOptions,
      )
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
