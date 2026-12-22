import { test } from 'node:test'
import * as assert from 'node:assert/strict'
import { execFileSync } from 'node:child_process'
import { copyFileSync, existsSync, mkdirSync, mkdtempSync, readdirSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { buildViewSections } from '../../plugins/bot-config/src/panel-state.js'

const AUTOMATIONS_DIR = join(import.meta.dirname, '..')
const API = join(AUTOMATIONS_DIR, '..', 'lib', 'bot_config_api.py')

test('every automation gets its own named card, and every setting on it has a label', (t) => {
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
  const { supported, unsupported } = buildViewSections(snapshot, snapshot.bots[0]).automations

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
