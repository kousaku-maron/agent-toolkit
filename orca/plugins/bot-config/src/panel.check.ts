import { defineCheck } from 'orca/testing'
import type { ListHostsOutput, Snapshot } from './protocol.ts'

const sampleHosts: ListHostsOutput = {
  hosts: [
    {
      hostId: 'env:env-1',
      label: 'Paired Host',
      isLocal: false,
      transport: 'cli-env',
      environmentId: 'env-1',
      runnerWorkspaceId: 'ws-tk',
      apiScriptPath: '/workspace/agent-toolkit/orca/lib/bot_config_api.py',
      hasBotFolder: true,
      hasAgentToolkit: true,
      botWorkspaces: [
        {
          workspaceId: 'ws-bot-alpha',
          displayName: 'bot-alpha',
          dirName: 'bot-alpha',
        },
        {
          workspaceId: 'ws-bot-beta',
          displayName: 'bot-beta',
          dirName: 'bot-beta',
        },
      ],
    },
  ],
  selectedHostId: 'env:env-1',
}

const sampleSnapshot: Snapshot = {
  ok: true,
  botsRoot: '/workspace/bots',
  globalWorkerModels: {
    exists: true,
    path: '/workspace/bots/_orca/worker-models.yaml',
    sha256: 'a'.repeat(64),
    raw: 'antigravity:\n  model: gemini-helium-high\n  fallbacks:\n    - gemini-helium-low\n    - claude-sonnet-4\n  min_remaining_percent: 10\nclaude:\n  model: claude-opus-4\n  effort: high\n',
    agents: {
      antigravity: {
        model: 'gemini-helium-high',
        effort: null,
        fallbacks: ['gemini-helium-low', 'claude-sonnet-4'],
        minRemainingPercent: 10,
      },
      claude: { model: 'claude-opus-4', effort: 'high' },
    },
    error: null,
  },
  bots: [
    {
      dirName: 'bot-alpha',
      name: 'bot-alpha',
      agent: 'claude',
      workerModels: {
        exists: false,
        path: '/workspace/bots/bot-alpha/config/worker-models.yaml',
        sha256: null,
        raw: '',
        agents: {},
        error: null,
      },
      automations: [
        {
          name: 'crazy-diamond',
          fileName: 'crazy-diamond.yaml',
          path: '/workspace/bots/bot-alpha/config/automations/crazy-diamond.yaml',
          sha256: 'b'.repeat(64),
          supportsWorkerModels: true,
          supportsByEvent: true,
          supportedEvents: ['conflict', 'ci_failed', 'comment'],
          workerModels: {
            default: {},
            by_event: {
              conflict: { claude: { model: 'claude-opus-4', effort: 'high' } },
            },
          },
          error: null,
        },
        {
          name: 'harvest',
          fileName: 'harvest.yaml',
          path: '/workspace/bots/bot-alpha/config/automations/harvest.yaml',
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
        automations: {
          'crazy-diamond': {
            default: {
              agent: 'claude',
              model: 'claude-opus-4',
              effort: 'high',
              source: 'global',
              worker_start_args: ['--agent', 'claude', '--model', 'claude-opus-4', '--effort', 'high'],
            },
          },
        },
      },
    },
    {
      dirName: 'bot-beta',
      name: 'bot-beta',
      agent: 'antigravity',
      workerModels: {
        exists: true,
        path: '/workspace/bots/bot-beta/config/worker-models.yaml',
        sha256: 'd'.repeat(64),
        raw: 'antigravity:\n  model: gemini-helium-low\n  fallbacks:\n    - claude-sonnet-4\n  min_remaining_percent: 15\n',
        agents: {
          antigravity: {
            model: 'gemini-helium-low',
            effort: null,
            fallbacks: ['claude-sonnet-4'],
            minRemainingPercent: 15,
          },
        },
        error: null,
      },
      automations: [],
      effective: {
        default: {
          agent: 'antigravity',
          model: 'gemini-helium-low',
          effort: null,
          source: 'bot',
          worker_start_args: ['--agent', 'antigravity', '--model', 'gemini-helium-low'],
          fallbacks: ['claude-sonnet-4'],
          minRemainingPercent: 15,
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
        {
          id: 'gemini-helium-low',
          label: 'Gemini Helium (Low)',
          isDefault: false,
          efforts: [],
          defaultEffort: null,
        },
        {
          id: 'claude-sonnet-4',
          label: 'Claude Sonnet 4',
          isDefault: false,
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
  botSelected: {
    requests: {
      'botConfig.listHosts': () => sampleHosts,
      'botConfig.snapshot': () => sampleSnapshot,
    },
    events: [
      {
        event: 'workspace.changed',
        payload: {
          context: {
            workspaceId: 'ws-bot-beta',
            displayName: 'bot-beta',
            branch: 'main',
            terminals: [],
          },
        },
      },
    ],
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
