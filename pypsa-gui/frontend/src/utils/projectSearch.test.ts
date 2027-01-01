import { describe, expect, it } from 'vitest'
import type { ProjectInfo } from '../api/types'
import { groupByBase, search } from './projectSearch'

function project(name: string, more: Partial<ProjectInfo> = {}): ProjectInfo {
  return {
    id: name, name, created_at: '2028-01-01T00:00:00Z', has_solver_config: true,
    bus_count: 3, snapshot_count: 96, objective: null, ...more,
  }
}

describe('project search', () => {
  it('requires every word, in any field, and matches case and accents', () => {
    const port = project('Port of X, stage 2030')
    const other = project('Port West')
    const south = project('São Paulo site')
    const cross = project('Port East', { scenario_description: 'Estimate for 2030' })
    expect(search([port, other, south, cross], 'pOrT 2030').map(hit => hit.project)).toEqual([port, cross])
    expect(search([other], 'PORT')[0].project).toBe(other)
    expect(search([south], 'sao')[0].matched).toEqual([{ field: 'name', ranges: [[0, 3]] }])
  })

  it('matches in every offered field and returns exact positions for each occurrence', () => {
    const entry = project('North Wind', {
      scenario_description: 'Before Wind, after wind', scenario_type: 'stress',
      owner_email: 'wind@example.dev',
    })
    const [hit] = search([entry], 'WIND STRESS')
    expect(hit.matched).toEqual([
      { field: 'name', ranges: [[6, 10]] },
      { field: 'description', ranges: [[7, 11], [19, 23]] },
      { field: 'type', ranges: [[0, 6]] },
      { field: 'owner', ranges: [[0, 4]] },
    ])
  })

  it.each([
    ['São and Zürich', 'sao zurich', ['São', 'Zürich']],
    ['Sa\u0303o Paulo', 'sao', ['Sa\u0303o']],
    ['\u{1f680} a\u0301 Zürich', 'zurich', ['Zürich']],
    ['Example \u{10400} ǅung', '\u{10428} ǆUNG', ['\u{10400}', 'ǅung']],
    ['İstanbul and ΟΣ', 'istanbul ος', ['İstanbul', 'ΟΣ']],
  ])('maps matches in %j back to their original UTF-16 slices', (name, query, expected) => {
    const [hit] = search([project(name)], query)
    expect(hit.matched[0].ranges.map(([start, end]) => name.slice(start, end))).toEqual(expected)
  })

  it('ranks name and prefix matches higher than weaker evidence', () => {
    const prefix = project('Port systems')
    const middle = project('Airport Example')
    const description = project('Example study', { scenario_description: 'Port systems' })
    const results = search([description, middle, prefix], 'port')
    expect(results.map(hit => hit.project)).toEqual([prefix, middle, description])
    expect(results[0].score).toBeGreaterThan(results[1].score)
    expect(results[1].score).toBeGreaterThan(results[2].score)
  })

  it('treats punctuation literally, caps the query and gives empty queries zero score', () => {
    const special = project('Model (a*b) \\ project')
    expect(search([special], '(a*b) \\')[0].matched).toEqual([{ field: 'name', ranges: [[6, 11], [12, 13]] }])
    expect(search([special], '(')[0].project).toBe(special)
    const clipped = project('a'.repeat(200))
    expect(search([clipped], `${'a'.repeat(200)} unexpected`).map(hit => hit.project)).toEqual([clipped])
    expect(search([special], '   ')[0]).toEqual({ project: special, score: 0, matched: [], base: null })
  })

  it('applies each filter and retains missing projects unless requested', () => {
    const data = [
      project('Edit finished', { my_access: 'edit', study_finished: true, project_kind: 'planning', scenario_type: 'stress' }),
      project('Edit missing', { my_access: 'edit', study_finished: true, project_kind: 'planning', scenario_type: 'stress', missing: true }),
      project('View finished', { my_access: 'view', study_finished: true, project_kind: 'planning', scenario_type: 'stress' }),
      project('Unfinished project', { my_access: 'edit', project_kind: 'planning', scenario_type: 'stress' }),
      project('Wrong kind', { my_access: 'edit', study_finished: true, project_kind: 'other', scenario_type: 'stress' }),
      project('Wrong type', { my_access: 'edit', study_finished: true, project_kind: 'planning', scenario_type: 'baseline' }),
    ]
    expect(search(data, '')).toHaveLength(6)
    const filter = { access: 'edit', kind: 'planning', type: 'stress', finished: true } as const
    expect(search(data, '', { filter }).map(hit => hit.project.name)).toEqual(['Edit finished', 'Edit missing'])
    expect(search(data, '', { filter: { ...filter, hideMissing: true } }).map(hit => hit.project.name)).toEqual(['Edit finished'])
    expect(search(data, '', { filter: { finished: false } }).map(hit => hit.project.name)).toEqual(['Unfinished project'])
    expect(search(data, '', { filter: { access: 'view' } }).map(hit => hit.project.name)).toEqual(['View finished'])
  })

  it('sorts ties deterministically by name and then id in all modes', () => {
    const a = project('Port A', { id: 'b' })
    const b = project('Port A', { id: 'a' })
    const c = project('Port C', { id: 'c', created_at: '2028-01-02T00:00:00Z' })
    const d = project('Port D', { id: 'd', created_at: 'unknown' })
    const data = [d, c, a, b]
    expect(search(data, 'port').map(hit => hit.project)).toEqual([b, a, c, d])
    expect(search(data, 'port', { sort: 'name' }).map(hit => hit.project)).toEqual([b, a, c, d])
    expect(search(data, 'port', { sort: 'newest' }).map(hit => hit.project)).toEqual([c, b, a, d])
  })

  it('brings the real root for a nested scenario and respects owner-scoped names', () => {
    const alice = 'alice@example.dev'
    const bob = 'bob@example.dev'
    const left = project('Common base', { owner_email: alice, id: 'alice-base' })
    const right = project('Common base', { owner_email: bob, id: 'bob-base' })
    const mid = project('Intermediate', { owner_email: alice, parent_project: 'Common base' })
    const nested = project('Storm forecast', { owner_email: alice, parent_project: 'Intermediate', bundle_owned: true })
    const peer = project('Storm forecast', { id: 'peer', owner_email: bob, parent_project: 'Common base' })
    const all = [right, nested, peer, mid, left]
    const hits = search(all, 'storm')
    expect(hits.map(hit => hit.base)).toEqual(['Common base', 'Common base'])
    const groups = groupByBase(hits, all)
    expect(groups.map(group => [group.base.id, group.hits[0].project.id, group.baseMatched]).sort())
      .toEqual([['alice-base', 'Storm forecast', false], ['bob-base', 'peer', false]])
    const onlyChild = search([nested], 'storm')
    expect(onlyChild[0].base).toBeNull()
    expect(groupByBase(onlyChild, all)[0].base).toBe(left)
    expect(groupByBase(search(all, 'common base'), all).map(group => group.baseMatched)).toEqual([true, true])
  })

  it('keeps same-name legacy rows with different IDs as separate roots', () => {
    const first = project('Common', { id: '1' })
    const second = project('Common', { id: '2' })
    const child = project('Child', { parent_project: 'Common' })
    const all = [first, second, child]
    const hits = search(all, '')
    const groups = groupByBase(hits, all)
    expect(groups.map(group => group.base.id)).toEqual(['Child', '1', '2'])
    expect(groups.every(group => group.baseMatched && group.hits.length === 1)).toBe(true)
  })

  it('uses the same editor default as existing project controls', () => {
    const legacy = project('Legacy')
    const local = project('Local', { my_access: null })
    const viewer = project('Viewer', { my_access: 'view' })
    expect(search([viewer, local, legacy], '', { filter: { access: 'edit' } }).map(hit => hit.project))
      .toEqual([legacy, local])
  })

  it('indexes an owner once when grouping a bulk project list', () => {
    const all = Array.from({ length: 1000 }, (_, index) => {
      const root = project(`Common ${index}`, { owner_email: 'alice@example.dev' })
      return [root, project(`Scenario ${index}`, { owner_email: root.owner_email, parent_project: root.name })]
    }).flat()
    const hits = search(all, '')
    const start = performance.now()
    const groups = groupByBase(hits, all)
    expect(groups).toHaveLength(1000)
    expect(groups.every(group => group.baseMatched && group.hits.length === 2)).toBe(true)
    expect(performance.now() - start).toBeLessThan(300)
  })

  it('does not attach an orphan to a base owned by a different person', () => {
    const unrelated = project('Root', { owner_email: 'bob@example.dev' })
    const orphan = project('Orphan', { owner_email: 'alice@example.dev', parent_project: 'Root' })
    const all = [unrelated, orphan]
    const hits = search(all, 'orphan')
    expect(hits[0].base).toBeNull()
    expect(groupByBase(hits, all)[0]).toEqual({ base: orphan, hits, baseMatched: true })
  })

  it('searches 2,000 projects with three terms within the budget', () => {
    const all = Array.from({ length: 2000 }, (_, i) =>
      project(`Example site ${i}`, { scenario_description: 'Peak load estimate', owner_email: 'owner@example.dev' }),
    )
    const start = performance.now()
    let hits = 0
    for (let i = 0; i < 8; i++) hits = search(all, 'site peak owner').length
    expect(hits).toBe(2000)
    expect((performance.now() - start) / 8).toBeLessThan(300)
  })
})
