import { test } from 'node:test'
import * as assert from 'node:assert/strict'
import { execFileSync } from 'node:child_process'
import { copyFileSync, existsSync, mkdirSync, mkdtempSync, readdirSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { buildViewSections } from '../../plugins/bot-config/src/panel-state.js'

const AUTOMATIONS_DIR = join(import.meta.dirname, '..')
const API = join(AUTOMATIONS_DIR, '..', 'lib', 'bot_config_api.py')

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
  assert.deepEqual(unlabeled, [], 'add each label to orca/plugins/bot-config/src/ui-text.js')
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

test('choices of every other setting have no description', (t) => {
  const described = automationCards(t).supported.flatMap((auto) =>
    auto.settingRows
      .filter((row) => auto.name !== 'crazy-diamond' || row.group !== 'actions')
      .flatMap((row) => row.options.filter((opt) => opt.description).map((opt) => `${auto.name}: ${row.fieldKey}=${opt.value}`)),
  )
  assert.deepEqual(described, [])
})
