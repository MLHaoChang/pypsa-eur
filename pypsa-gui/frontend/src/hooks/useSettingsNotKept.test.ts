import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { expect, it } from 'vitest'
import { SETTINGS_NOT_KEPT_TEXT } from './useSettingsNotKept'

it('says the same sentence as the server', () => {
  const py = readFileSync(resolve(__dirname, '../../../backend/services/results/headline_kpis.py'), 'utf8')
  const text = /^SETTINGS_NOT_KEPT = \(\n([^)]*)\)/m.exec(py)![1]
  expect([...text.matchAll(/"([^"]*)"/g)].map(m => m[1]).join('')).toBe(SETTINGS_NOT_KEPT_TEXT)
})
