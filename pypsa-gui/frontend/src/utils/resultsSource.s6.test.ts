// Assistant-assurance 06, A5.2 S6a (GK B S6): the ACK reader echoes exactly the keys each
// displayed-data tab binds. The keys come from one shared table, displayedBindingKeys.json,
// which the backend suite (tests/test_aa06_displayed_s6a.py) pins to harness/displayed_adapters.
import { afterEach, describe, expect, it } from 'vitest'
import TABLE from './displayedBindingKeys.json'
import { displayedResultsSource } from './resultsSource'

const NUMERIC = new Set(['window_from', 'window_to', 'period', 'week', 'limit', 'threshold'])

function value(key: string): unknown {
  if (key === 'version') return 1
  if (key === 'scope') return 'current'
  if (key.endsWith('_sha256')) return 'a'.repeat(64)
  if (key.endsWith('_state')) return 'unreadable'
  if (NUMERIC.has(key)) return 3
  return `v-${key}`
}

function mark(tab: string, binding: object) {
  const el = document.createElement('div')
  el.dataset.resultTab = tab
  el.dataset.resultBinding = JSON.stringify(binding)
  document.body.appendChild(el)
}

afterEach(() => { document.body.innerHTML = '' })

describe('displayedResultsSource echoes every key the shared table names', () => {
  it.each(Object.entries(TABLE.tabs))('%s', (tab, keys) => {
    const binding = Object.fromEntries(keys.map(k => [k, value(k)]))
    mark(tab, binding)
    expect(displayedResultsSource(tab)).toEqual(binding)
  })

  it('covers the S6a tabs', () => {
    expect(Object.keys(TABLE.tabs)).toEqual(expect.arrayContaining(['summary', 'lostload', 'fmea']))
  })

  it('drops a key no tab binds', () => {
    const binding = Object.fromEntries(TABLE.tabs.fmea.map(k => [k, value(k)]))
    mark('fmea', { ...binding, injected_sha256: 'b'.repeat(64) })
    expect(displayedResultsSource('fmea')).toEqual(binding)
  })
})
