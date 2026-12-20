import { defineCheck } from 'orca/testing'
import type { ListHostsOutput, Snapshot } from './protocol.ts'

const sampleHosts: ListHostsOutput = {
  hosts: [
    {
      hostId: 'local',
      label: 'local',
      isLocal: true,
      transport: 'host-api',
      runnerWorkspaceId: 'ws-1',
      apiScriptPath: '/workspace/agent-toolkit/orca/lib/bot_config_api.py',
      hasBotFolder: true,
      hasAgentToolkit: true,
    },
  ],
  selectedHostId: 'local',
}

const sampleSnapshot: Snapshot = {
  ok: true,
  botsRoot: '/workspace/bots',
  globalWorkerModels: {
    exists: true,
    path: '/workspace/bots/_orca/worker-models.yaml',
    sha256: 'a'.repeat(64),
    raw: 'claude:\n  model: claude-opus-4\n  effort: high\n',
    agents: {
      claude: { model: 'claude-opus-4', effort: 'high' },
      antigravity: { model: 'gemini-helium-high', effort: null },
    },
    error: null,
  },
  bots: [
    {
      dirName: 'alpha',
      name: 'Alpha',
      agent: 'claude',
      workerModels: {
        exists: false,
        path: '/workspace/bots/alpha/config/worker-models.yaml',
        sha256: null,
        raw: '',
        agents: {},
        error: null,
      },
      automations: [
        {
          name: 'crazy-diamond',
          fileName: 'crazy-diamond.yaml',
          path: '/workspace/bots/alpha/config/automations/crazy-diamond.yaml',
          sha256: 'b'.repeat(64),
          supportsWorkerModels: true,
          supportsByEvent: true,
          supportedEvents: ['conflict', 'ci_failed', 'comment'],
          workerModels: { default: {}, by_event: {} },
          error: null,
        },
        {
          name: 'harvest',
          fileName: 'harvest.yaml',
          path: '/workspace/bots/alpha/config/automations/harvest.yaml',
          sha256: 'c'.repeat(64),
          supportsWorkerModels: false,
          supportsByEvent: false,
          supportedEvents: [],
          workerModels: null,
          error: null,
        },
      ],
      effective: {
        default: {
          agent: 'claude',
          model: 'claude-opus-4',
          effort: 'high',
          source: 'global',
          worker_start_args: ['--agent', 'claude', '--model', 'claude-opus-4', '--effort', 'high'],
        },
        automations: {},
      },
    },
  ],
  catalog: {
    claude: {
      ok: true,
      supportsEffort: true,
      models: [
        {
          id: 'claude-opus-4',
          label: 'Claude Opus 4',
          isDefault: true,
          efforts: [
            { value: 'medium', label: 'Medium' },
            { value: 'high', label: 'High' },
          ],
          defaultEffort: 'high',
        },
      ],
    },
    antigravity: {
      ok: true,
      supportsEffort: false,
      models: [
        {
          id: 'gemini-helium-high',
          label: 'Gemini Helium (High)',
          isDefault: true,
          efforts: [],
          defaultEffort: null,
        },
      ],
    },
  },
}

export default defineCheck({
  empty: {
    requests: {
      'botConfig.listHosts': () => sampleHosts,
      'botConfig.snapshot': () => ({
        ok: true,
        botsRoot: '/workspace/bots',
        globalWorkerModels: {
          exists: false,
          path: '/workspace/bots/_orca/worker-models.yaml',
          sha256: null,
          raw: '',
          agents: {},
          error: null,
        },
        bots: [],
        catalog: {},
      }),
    },
  },
  loaded: {
    requests: {
      'botConfig.listHosts': () => sampleHosts,
      'botConfig.snapshot': () => sampleSnapshot,
    },
  },
  conflict: {
    requests: {
      'botConfig.listHosts': () => sampleHosts,
      'botConfig.snapshot': () => ({
        ok: false,
        code: 'conflict',
        error: 'file changed on disk since snapshot was loaded',
      }),
    },
  },
})
