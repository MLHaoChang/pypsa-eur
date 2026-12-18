// DC chain 31 PR B (GK B (83) condition 5): a bundle future hangs only under
// its base's "Three futures" node, never as an ordinary child scenario, and
// it is still in the tree exactly once (reachable from the node).
import { expect, it } from 'vitest'
import { buildScenarioForest, type ScenarioNode } from './ScenariosPanel'
import type { ProjectInfo } from '../api/types'

const p = (name: string, extra: Partial<ProjectInfo> = {}): ProjectInfo => ({
  name, created_at: '2026-01-01T00:00:00', has_solver_config: true, bus_count: 1, snapshot_count: 1, ...extra,
} as ProjectInfo)

const all = (n: ScenarioNode): string[] =>
  [n.project.name, ...n.children.flatMap(all), ...n.futures.flatMap(all)]

it('puts bundle futures under the base node and study forks among the children', () => {
  const forest = buildScenarioForest([
    p('site'),
    p('site-future-2', { parent_project: 'site', bundle_owned: true }),
    p('site-future-1', { parent_project: 'site', bundle_owned: true }),
    p('site-opt', { parent_project: 'site', study_owned: true }),
    p('site-mine', { parent_project: 'site' }),
  ])
  expect(forest.map(r => r.project.name)).toEqual(['site'])
  const [site] = forest
  expect(site.children.map(c => c.project.name)).toEqual(['site-mine', 'site-opt'])
  expect(site.futures.map(c => c.project.name)).toEqual(['site-future-1', 'site-future-2'])
  expect(site.futures.map(c => c.depth)).toEqual([1, 1])
  expect(all(site).sort()).toEqual(['site', 'site-future-1', 'site-future-2', 'site-mine', 'site-opt'])
})

it('keeps a bundle future whose base is gone as a root, not lost', () => {
  const forest = buildScenarioForest([p('site-future-1', { parent_project: 'gone', bundle_owned: true })])
  expect(forest.map(r => r.project.name)).toEqual(['site-future-1'])
})
