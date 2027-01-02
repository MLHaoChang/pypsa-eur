// @vitest-environment node

import { describe, expect, it } from 'vitest'
// @ts-expect-error The standalone browser script module has no type declarations.
import { formatViewTable, normalizeAddress, summarizeRequests } from '../../scripts/idle-app-count.mjs'

describe('idle application measurements', () => {
  it('groups by method and normalized address and finds each polling interval', () => {
    const project = '/api/projects/example%20project/layout'
    const cadence = '/api/runs/72/status'
    const events = [
      { method: 'GET', url: project, atMs: 6100, bytes: 11, responseKey: '200:layout-v2' },
      { method: 'GET', url: cadence, atMs: 5020, bytes: 20, responseKey: '200:working' },
      { method: 'get', url: project, atMs: 0, bytes: 10, responseKey: '200:layout-v1' },
      { method: 'GET', url: cadence, atMs: 10000, bytes: 21, responseKey: '200:done' },
      { method: 'POST', url: project, atMs: 500, bytes: 7, responseKey: '200:saved' },
      { method: 'GET', url: project, atMs: 3000, bytes: 10, responseKey: '200:layout-v1' },
      { method: 'GET', url: cadence, atMs: 20, bytes: 20, responseKey: '200:working' },
    ]

    expect(summarizeRequests(events)).toEqual([
      { method: 'GET', address: '/api/projects/:id/layout', requests: 3, bytes: 31, unchanged: 1, intervalMs: 3050 },
      { method: 'GET', address: '/api/runs/:id/status', requests: 3, bytes: 61, unchanged: 1, intervalMs: 4990 },
      { method: 'POST', address: '/api/projects/:id/layout', requests: 1, bytes: 7, unchanged: 0, intervalMs: null },
    ])
  })

  it('counts a first response as a baseline and resets after an unreadable response', () => {
    const url = '/api/status'
    expect(summarizeRequests([
      { method: 'GET', url, atMs: 0, responseKey: '200:v1' },
      { method: 'GET', url, atMs: 1000 },
      { method: 'GET', url, atMs: 2000, responseKey: '200:v1' },
      { method: 'GET', url, atMs: 3000, responseKey: '200:v1' },
    ])).toEqual([
      { method: 'GET', address: url, requests: 4, bytes: 0, unchanged: 1, intervalMs: 1000 },
    ])
  })

  it('keeps comparison histories per target without disclosing identifiers or query values', () => {
    const first = 'http://localhost:3000/api/projects/one/snapshots/3?key=example'
    const second = '/api/projects/two/snapshots/7'
    expect(normalizeAddress(first)).toBe('/api/projects/:id/snapshots/:id')
    expect(summarizeRequests([
      { method: 'GET', url: first, atMs: 0, responseKey: '200:same' },
      { method: 'GET', url: second, atMs: 500, responseKey: '200:same' },
      { method: 'GET', url: first, atMs: 1000, responseKey: '200:same' },
      { method: 'GET', url: first.replace('example', 'different'), atMs: 1500, responseKey: '200:same' },
    ])).toEqual([
      { method: 'GET', address: '/api/projects/:id/snapshots/:id', requests: 4, bytes: 0, unchanged: 1, intervalMs: 1000 },
    ])

    expect(normalizeAddress('/api/runs/359d8ebc-3169-42d3-b241-588acf74d244')).toBe('/api/runs/:id')
    expect(normalizeAddress('/api/projects/from_template/eh_site/form')).toBe('/api/projects/from_template/eh_site/form')
  })

  it('renders an empty measured minute as zeros', () => {
    expect(summarizeRequests([])).toEqual([])
    expect(formatViewTable([
      { view: 'Start', requests: 0, unchanged: 0, chartDraws: 0, longTasks: 0 },
    ])).toBe([
      '| View | Requests per minute | Unchanged | Chart draws | Long tasks |',
      '| --- | ---: | ---: | ---: | ---: |',
      '| Start | 0 | 0 | 0 | 0 |',
    ].join('\n'))
  })

  it('distinguishes project names from reserved routes by method and path', () => {
    expect(normalizeAddress('/api/projects/from_template/layout')).toBe('/api/projects/:id/layout')
    expect(normalizeAddress('/api/projects/unclaimed/layout')).toBe('/api/projects/:id/layout')
    expect(normalizeAddress('/api/projects/unclaimed')).toBe('/api/projects/unclaimed')
    expect(normalizeAddress('/api/projects/from_template/sample-template', 'POST'))
      .toBe('/api/projects/from_template/:id')
    expect(summarizeRequests([
      { method: 'GET', url: '/api/projects/from_template/layout', atMs: 0 },
      { method: 'GET', url: '/api/projects/another-project/layout', atMs: 1000 },
    ])).toEqual([
      { method: 'GET', address: '/api/projects/:id/layout', requests: 2, bytes: 0, unchanged: 0, intervalMs: null },
    ])
  })
})
