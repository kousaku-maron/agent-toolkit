import { execFile } from 'node:child_process'
import type { OrcaWorkerApi } from 'orca/worker'
import './protocol.ts'
import type {
  ApiErrorResult,
  EditPayload,
  HostOption,
  ListHostsOutput,
  PreviewResult,
  ProjectEntry,
  SaveResult,
  Snapshot,
  WorkspaceOption,
} from './protocol.ts'
import {
  CLI_QUERY_TIMEOUT_MS,
  CLI_TERMINAL_TIMEOUT_MS,
  buildApiCommand,
  createCliEnvTerminalDeps,
  createSerialQueue,
  discoverPairedEnvironmentHosts,
  formatUnknownError,
  getOrcaCliCandidates,
  parseApiResult,
  parseOrcaCliEnvelope,
  resolveHostTargets,
  runFramedCommand,
  type FramedCommandDeps,
} from './core.ts'

const MAX_LINES = 2000
const CLI_MAX_BUFFER_BYTES = 10 * 1024 * 1024

interface WorkerSettings {
  apiScriptPath: string
  botsRoot: string
}

interface ExecResult {
  stdout: string
  stderr: string
  error: (Error & { code?: unknown }) | null
}

function execOrcaCandidate(bin: string, args: string[], timeoutMs: number): Promise<ExecResult> {
  return new Promise((resolve) => {
    execFile(
      bin,
      args,
      { timeout: timeoutMs, maxBuffer: CLI_MAX_BUFFER_BYTES, encoding: 'utf8' },
      (error, stdout, stderr) => {
        resolve({
          stdout: typeof stdout === 'string' ? stdout : String(stdout ?? ''),
          stderr: typeof stderr === 'string' ? stderr : String(stderr ?? ''),
          error: error
            ? Object.assign(error, { code: 'code' in error ? error.code : undefined })
            : null,
        })
      },
    )
  })
}

function tryParseCliFailure(stdout: string): Error | null {
  const trimmed = stdout.trim()
  if (!trimmed) {
    return null
  }
  let parsed: unknown
  try {
    parsed = JSON.parse(trimmed)
  } catch {
    return null
  }
  if (typeof parsed !== 'object' || parsed === null || Array.isArray(parsed)) {
    return null
  }
  if (!('ok' in parsed) || parsed.ok !== false) {
    return null
  }
  try {
    parseOrcaCliEnvelope(parsed)
    return null
  } catch (err) {
    return err instanceof Error ? err : new Error(formatUnknownError(err))
  }
}

async function runOrcaJson(args: string[], options?: { timeoutMs?: number }): Promise<unknown> {
  const timeoutMs = options?.timeoutMs ?? CLI_QUERY_TIMEOUT_MS
  const candidates = getOrcaCliCandidates(process.env)

  for (const bin of candidates) {
    const { stdout, stderr, error } = await execOrcaCandidate(bin, args, timeoutMs)
    if (error) {
      if (error.code === 'ENOENT') {
        continue
      }
      const cliErr = tryParseCliFailure(stdout)
      if (cliErr) {
        throw cliErr
      }
      const detail = stderr.trim() || formatUnknownError(error)
      throw new Error(`orca ${args.join(' ')} failed: ${detail}`)
    }
    let parsed: unknown
    try {
      parsed = JSON.parse(stdout)
    } catch (err) {
      throw new Error(`orca ${args.join(' ')} returned invalid JSON: ${formatUnknownError(err)}`)
    }
    return parseOrcaCliEnvelope(parsed)
  }

  throw Object.assign(new Error('Could not find the orca CLI binary.'), { code: 'ENOENT' })
}

async function readSettings(orca: OrcaWorkerApi): Promise<WorkerSettings> {
  const rawApiScriptPath = await orca.settings.get('apiScriptPath')
  const rawBotsRoot = await orca.settings.get('botsRoot')
  const apiScriptPath = typeof rawApiScriptPath === 'string' ? rawApiScriptPath.trim() : ''
  const botsRoot = typeof rawBotsRoot === 'string' ? rawBotsRoot.trim() : ''
  return { apiScriptPath, botsRoot }
}

async function loadHostTargets(
  orca: OrcaWorkerApi,
  configuredApiScriptPath: string,
): Promise<ListHostsOutput> {
  const [workspaceResult, projectResult, pairedHosts] = await Promise.all([
    orca.host.call('workspace.list'),
    orca.host.call('project.list'),
    discoverPairedEnvironmentHosts({
      runOrcaJson,
      configuredApiScriptPath,
      queryTimeoutMs: CLI_QUERY_TIMEOUT_MS,
      onWarn: (message) => orca.log(message),
    }),
  ])
  const workspaces: WorkspaceOption[] = workspaceResult.workspaces.map((ws) => ({
    id: ws.id,
    name: ws.name,
    project: ws.project ?? null,
    projectId: 'projectId' in ws && typeof ws.projectId === 'string' ? ws.projectId : null,
    path: ws.path,
    branch: ws.branch ?? null,
    hostId: ws.hostId ?? null,
  }))
  const projects: ProjectEntry[] = projectResult.projects.map((p) => ({
    id: p.id,
    name: p.name,
    path: p.path,
    hostId: p.hostId ?? null,
  }))
  return resolveHostTargets({
    workspaces,
    projects,
    pairedHosts,
    configuredApiScriptPath,
  })
}

function createTerminalDeps(orca: OrcaWorkerApi, host: HostOption): FramedCommandDeps {
  switch (host.transport) {
    case 'cli-env':
      return createCliEnvTerminalDeps({
        runOrcaJson,
        environmentId: host.environmentId,
        sleep,
        now: () => Date.now(),
        terminalTimeoutMs: CLI_TERMINAL_TIMEOUT_MS,
      })
    case 'host-api':
      return {
        createTerminal: (params) => orca.host.call('terminal.create', params),
        readTerminal: (params) =>
          orca.host.call('terminal.read', { terminalId: params.terminalId, maxLines: MAX_LINES }),
        closeTerminal: (params) => orca.host.call('terminal.close', params),
        sleep,
        now: () => Date.now(),
      }
    default: {
      const _exhaustive: never = host
      throw new Error(`Unsupported host transport: ${String(_exhaustive)}`)
    }
  }
}

function toHostErrorResult(err: unknown): ApiErrorResult {
  const code =
    typeof err === 'object' && err !== null && 'code' in err && typeof err.code === 'string' && err.code
      ? err.code
      : 'connection_error'
  return {
    ok: false,
    code,
    error: formatUnknownError(err),
  }
}

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms))
}

export default function activate(orca: OrcaWorkerApi): void {
  const queue = createSerialQueue()

  async function resolveTargetHost(requestedHostId?: string): Promise<
    | { ok: true; host: HostOption; settings: WorkerSettings }
    | { ok: false; error: ApiErrorResult }
  > {
    const settings = await readSettings(orca)
    const { hosts, selectedHostId } = await loadHostTargets(orca, settings.apiScriptPath)
    if (requestedHostId !== undefined) {
      const requested = hosts.find((host) => host.hostId === requestedHostId)
      if (!requested) {
        return {
          ok: false,
          error: {
            ok: false,
            code: 'host_not_found',
            error: `No open workspace is available on host "${requestedHostId}".`,
          },
        }
      }
      return { ok: true, host: requested, settings }
    }
    const selected = selectedHostId
      ? hosts.find((host) => host.hostId === selectedHostId)
      : undefined
    if (!selected) {
      return {
        ok: false,
        error: {
          ok: false,
          code: 'host_not_found',
          error: 'No workspace is available to run bot_config_api.py.',
        },
      }
    }
    return { ok: true, host: selected, settings }
  }

  async function executeApi<T extends { ok: true }>(
    subcommand: 'snapshot' | 'preview' | 'save',
    requestedHostId: string | undefined,
    payload: EditPayload | undefined,
    signal: AbortSignal | undefined,
  ): Promise<T | ApiErrorResult> {
    return queue.run(async () => {
      try {
        const target = await resolveTargetHost(requestedHostId)
        if (!target.ok) {
          return target.error
        }
        const command = buildApiCommand({
          apiScriptPath: target.host.apiScriptPath,
          subcommand,
          botsRoot: target.settings.botsRoot || undefined,
          payloadJson: payload !== undefined ? JSON.stringify(payload) : undefined,
        })
        const raw = await runFramedCommand(
          createTerminalDeps(orca, target.host),
          command,
          target.host.runnerWorkspaceId,
          { signal, title: 'Bot Config' },
        )
        return parseApiResult<T>(raw)
      } catch (err) {
        const result = toHostErrorResult(err)
        orca.log(`${subcommand} failed (${result.code}): ${result.error}`)
        return result
      }
    })
  }

  orca.panels.handle('botConfig.listHosts', async (): Promise<ListHostsOutput> => {
    const settings = await readSettings(orca)
    return loadHostTargets(orca, settings.apiScriptPath)
  })

  orca.panels.handle('botConfig.snapshot', async (input, ctx): Promise<Snapshot | ApiErrorResult> => {
    return executeApi<Snapshot>('snapshot', input?.hostId, undefined, ctx.signal)
  })

  orca.panels.handle('botConfig.preview', async (input, ctx): Promise<PreviewResult | ApiErrorResult> => {
    return executeApi<PreviewResult>('preview', input?.hostId, input.payload, ctx.signal)
  })

  orca.panels.handle('botConfig.save', async (input, ctx): Promise<SaveResult | ApiErrorResult> => {
    return executeApi<SaveResult>('save', input?.hostId, input.payload, ctx.signal)
  })
}
