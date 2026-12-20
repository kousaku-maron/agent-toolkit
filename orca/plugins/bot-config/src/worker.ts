import type { OrcaWorkerApi } from 'orca/worker'
import './protocol.ts'
import type {
  ApiErrorResult,
  EditPayload,
  ListWorkspacesOutput,
  PreviewResult,
  SaveResult,
  Snapshot,
  WorkspaceOption,
} from './protocol.ts'
import {
  buildApiCommand,
  createSerialQueue,
  formatUnknownError,
  parseApiResult,
  runFramedCommand,
  selectWorkspaces,
} from './core.ts'

const DEFAULT_WORKSPACE_NAME = 'agent-toolkit'
const MAX_LINES = 2000

interface WorkerSettings {
  workspaceName: string
  botsRoot: string
}

async function readSettings(orca: OrcaWorkerApi): Promise<WorkerSettings> {
  const rawWorkspace = await orca.settings.get('workspaceName')
  const rawBotsRoot = await orca.settings.get('botsRoot')
  const workspaceName =
    typeof rawWorkspace === 'string' && rawWorkspace.trim()
      ? rawWorkspace.trim()
      : DEFAULT_WORKSPACE_NAME
  const botsRoot = typeof rawBotsRoot === 'string' ? rawBotsRoot.trim() : ''
  return { workspaceName, botsRoot }
}

async function listWorkspaceOptions(orca: OrcaWorkerApi): Promise<WorkspaceOption[]> {
  const result = await orca.host.call('workspace.list')
  return result.workspaces.map((ws) => ({
    id: ws.id,
    name: ws.name,
    project: ws.project ?? null,
    path: ws.path,
    branch: ws.branch ?? null,
    hostId: ws.hostId ?? null,
  }))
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

  async function resolveTargetWorkspace(requestedId?: string): Promise<
    | { ok: true; workspace: WorkspaceOption; settings: WorkerSettings }
    | { ok: false; error: ApiErrorResult }
  > {
    const settings = await readSettings(orca)
    const workspaces = await listWorkspaceOptions(orca)
    const { selected } = selectWorkspaces(workspaces, settings.workspaceName, requestedId)
    if (!selected) {
      return {
        ok: false,
        error: {
          ok: false,
          code: 'workspace_not_found',
          error: `No workspace matches "${settings.workspaceName}". Select a workspace to run bot_config_api.py.`,
        },
      }
    }
    return { ok: true, workspace: selected, settings }
  }

  async function executeApi<T extends { ok: true }>(
    subcommand: 'snapshot' | 'preview' | 'save',
    requestedWorkspaceId: string | undefined,
    payload: EditPayload | undefined,
    signal: AbortSignal | undefined,
  ): Promise<T | ApiErrorResult> {
    return queue.run(async () => {
      try {
        const target = await resolveTargetWorkspace(requestedWorkspaceId)
        if (!target.ok) {
          return target.error
        }
        const command = buildApiCommand({
          workspacePath: target.workspace.path,
          subcommand,
          botsRoot: target.settings.botsRoot || undefined,
          payloadJson: payload !== undefined ? JSON.stringify(payload) : undefined,
        })
        const raw = await runFramedCommand(
          {
            createTerminal: (params) => orca.host.call('terminal.create', params),
            readTerminal: (params) =>
              orca.host.call('terminal.read', { terminalId: params.terminalId, maxLines: MAX_LINES }),
            closeTerminal: (params) => orca.host.call('terminal.close', params),
            sleep,
            now: () => Date.now(),
          },
          command,
          target.workspace.id,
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

  orca.panels.handle('botConfig.listWorkspaces', async (): Promise<ListWorkspacesOutput> => {
    const settings = await readSettings(orca)
    const workspaces = await listWorkspaceOptions(orca)
    const { selected } = selectWorkspaces(workspaces, settings.workspaceName)
    return {
      workspaces,
      selectedWorkspaceId: selected?.id ?? null,
      configuredWorkspaceName: settings.workspaceName,
    }
  })

  orca.panels.handle('botConfig.snapshot', async (input, ctx): Promise<Snapshot | ApiErrorResult> => {
    return executeApi<Snapshot>('snapshot', input?.workspaceId, undefined, ctx.signal)
  })

  orca.panels.handle('botConfig.preview', async (input, ctx): Promise<PreviewResult | ApiErrorResult> => {
    return executeApi<PreviewResult>('preview', input?.workspaceId, input.payload, ctx.signal)
  })

  orca.panels.handle('botConfig.save', async (input, ctx): Promise<SaveResult | ApiErrorResult> => {
    return executeApi<SaveResult>('save', input?.workspaceId, input.payload, ctx.signal)
  })
}
