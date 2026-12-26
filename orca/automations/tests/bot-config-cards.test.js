import { test } from 'node:test'
import * as assert from 'node:assert/strict'
import { execFileSync } from 'node:child_process'
import { copyFileSync, cpSync, existsSync, mkdirSync, mkdtempSync, readFileSync, readdirSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { buildSettingModalSavePayload, buildViewSections, openSettingModal } from '../../plugins/bot-config/src/panel-state.js'

const AUTOMATIONS_DIR = join(import.meta.dirname, '..')
const LIB_DIR = join(AUTOMATIONS_DIR, '..', 'lib')
const API = join(LIB_DIR, 'bot_config_api.py')

function automationCards(t) {
  const botsRoot = mkdtempSync(join(tmpdir(), 'bot-config-'))
  t.after(() => rmSync(botsRoot, { recursive: true, force: true }))
  const configDir = join(botsRoot, 'alpha', 'config', 'automations')
  mkdirSync(configDir, { recursive: true })
  writeFileSync(join(botsRoot, 'alpha', 'bot.json'), JSON.stringify({ agent: 'claude' }))
  const names = readdirSync(AUTOMATIONS_DIR)
    .filter((name) => existsSync(join(AUTOMATIONS_DIR, name, 'config.example.yaml')))
    .sort()
  for (const name of names) {
    copyFileSync(join(AUTOMATIONS_DIR, name, 'config.example.yaml'), join(configDir, `${name}.yaml`))
  }

  const snapshot = JSON.parse(
    execFileSync('python3', [API, 'snapshot', '--bots-root', botsRoot, '--skip-catalog'], { encoding: 'utf8' }),
  )
  return { names, ...buildViewSections(snapshot, snapshot.bots[0]).automations }
}

test('every automation gets its own named card, and every setting on it has a label', (t) => {
  const { names, supported, unsupported } = automationCards(t)

  assert.deepEqual(unsupported, [])
  assert.deepEqual(supported.map((auto) => auto.name), names)
  const unlabeled = supported.flatMap((auto) =>
    auto.settingRows.flatMap((row) => [
      ...(row.label === row.fieldKey ? [`${auto.name}: ${row.fieldKey}`] : []),
      ...row.options.filter((opt) => opt.label === opt.value).map((opt) => `${auto.name}: ${row.fieldKey}=${opt.value}`),
    ]),
  )
  assert.deepEqual(unlabeled, [], 'give each a label in the settings.py of the automation')
})

test('each kind of change in crazy-diamond offers its own standard job and the three shared choices, each with a description', (t) => {
  const card = automationCards(t).supported.find((auto) => auto.name === 'crazy-diamond')
  const FIX = '修正 (fix)'
  const TRIAGE_FIX = '仕分けて修正 (triage_fix)'
  const expected = {
    'actions.conflict': [FIX, 'ベースブランチを取り込んで、コンフリクトを解消する'],
    'actions.ci_failed': [FIX, '失敗したログを読んで、原因を直す'],
    'actions.comment': [TRIAGE_FIX, '指摘を仕分けて、直すか返信する'],
    'actions.verifier': [TRIAGE_FIX, '指摘ごとに、直す・見送る・オーナーに聞くを決めて対応する'],
  }

  const rows = card.settingRows.filter((row) => row.group === 'actions')
  assert.deepEqual(rows.map((row) => row.fieldKey), Object.keys(expected))
  for (const row of rows) {
    const [label, description] = expected[row.fieldKey]
    assert.deepEqual(
      row.options.map((opt) => [opt.label, opt.description]),
      [
        [label, description],
        ['通知 (notify)', 'worker は動かさず、Needs you で知らせる'],
        ['無視 (ignore)', '記録だけして、何もしない'],
        ['スキル実行 (skill:<name>)', '指定したプロジェクトのスキルで対応する'],
      ],
      row.fieldKey,
    )
    assert.equal(row.valueText, label)
  }
})

test('a refusal the reviewer allowed offers post, draft, and the wont_fix value, each with a description', (t) => {
  const card = automationCards(t).supported.find((auto) => auto.name === 'crazy-diamond')
  const rows = card.settingRows.filter((row) => row.group === 'replies')
  assert.deepEqual(rows.map((row) => row.fieldKey), ['replies.human.wont_fix_allowed', 'replies.machine.wont_fix_allowed'])
  for (const row of rows) {
    assert.deepEqual(row.options.map((opt) => opt.label), ['投稿 (post)', '下書き (draft)', 'wont_fix と同じ (書かない)'])
    assert.ok(row.options.every((opt) => opt.description))
    assert.deepEqual([row.isDefault, row.valueText], [true, 'wont_fix と同じ: 下書き (draft)'])
  }
})

test('choices of every other setting have no description', (t) => {
  const described = automationCards(t).supported.flatMap((auto) =>
    auto.settingRows
      .filter((row) => auto.name !== 'crazy-diamond' || !['actions', 'replies'].includes(row.group))
      .flatMap((row) => row.options.filter((opt) => opt.description).map((opt) => `${auto.name}: ${row.fieldKey}=${opt.value}`)),
  )
  assert.deepEqual(described, [])
})

test('a new automation shows and saves its settings with its folder alone', (t) => {
  const root = mkdtempSync(join(tmpdir(), 'new-automation-'))
  t.after(() => rmSync(root, { recursive: true, force: true }))
  cpSync(LIB_DIR, join(root, 'orca', 'lib'), { recursive: true })
  const configDir = join(root, 'bots', 'alpha', 'config', 'automations')
  mkdirSync(configDir, { recursive: true })
  writeFileSync(join(root, 'bots', 'alpha', 'bot.json'), JSON.stringify({ agent: 'claude' }))
  // Both have a scripts/state.py, as real automations do, and each must read its own.
  for (const [name, pace] of [['new-bot', 'slow'], ['other-bot', 'fast']]) {
    const folder = join(root, 'orca', 'automations', name)
    mkdirSync(join(folder, 'scripts'), { recursive: true })
    writeFileSync(
      join(folder, 'scripts', 'state.py'),
      `
PACES = ("fast", "slow")
DEFAULT_PACE = "${pace}"

class ConfigError(Exception):
    pass

def parse_config(data, home):
    if data.get("pace", DEFAULT_PACE) not in PACES:
        raise ConfigError("pace: fast or slow")
`,
    )
    writeFileSync(
      join(folder, 'settings.py'),
      `
from automation_settings import AutomationSettingsSpec, SettingFieldSpec, reader
import state

SETTINGS = AutomationSettingsSpec(
    fields=(
        SettingFieldSpec(key="pace", label="Pace of ${name}", hint="How often it looks", group="general", field_type="enum",
                         default=state.DEFAULT_PACE, options=state.PACES,
                         option_labels={"fast": "Every minute", "slow": "Every hour"}),
    ),
    read_config=reader(state.parse_config, state.ConfigError),
)
`,
    )
    writeFileSync(join(configDir, `${name}.yaml`), '# mine\nother: 1\n')
  }
  const api = (command, payload) =>
    JSON.parse(
      execFileSync(
        'python3',
        [join(root, 'orca', 'lib', 'bot_config_api.py'), command, '--bots-root', join(root, 'bots'), '--skip-catalog'],
        { encoding: 'utf8', input: JSON.stringify(payload ?? {}) },
      ),
    )

  const snapshot = api('snapshot')
  const { supported } = buildViewSections(snapshot, snapshot.bots[0]).automations
  assert.deepEqual(
    supported.map((auto) => [auto.name, auto.settingsError, auto.settingRows.map((row) => [row.label, row.hint, row.valueText])]),
    [
      ['new-bot', null, [['Pace of new-bot', 'How often it looks', 'Every hour']]],
      ['other-bot', null, [['Pace of other-bot', 'How often it looks', 'Every minute']]],
    ],
  )

  const modal = openSettingModal('new-bot', supported[0].settingRows[0], 'enum')
  const { payload } = buildSettingModalSavePayload(modal, snapshot, snapshot.bots[0], 'fast')
  assert.equal(api('save', payload).ok, true)
  assert.equal(readFileSync(join(configDir, 'new-bot.yaml'), 'utf8'), '# mine\nother: 1\n\npace: "fast"\n')
})
