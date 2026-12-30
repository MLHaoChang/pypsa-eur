// `buildScenarioForest` reconstructs the scenario tree client-side from the
// flat project list's `parent_project` pointers, and carries hand-written
// defences for self-parents, dangling pointers and mutual cycles — none of
// which had a test. It is shared by ScenariosPanel and WorkspacePanel, so a
// regression here empties or duplicates rows in two places at once.
//
// The load-bearing property, asserted on every shape below: EVERY project in
// the input appears EXACTLY ONCE in the output. A project that vanishes from
// the tree is unreachable in the UI; one that appears twice gets two delete
// buttons pointing at the same directory.
import { describe, expect, it } from 'vitest'
import {
  buildScenarioForest,
  scopeToProjectTree, collectSubtree, describeDescendants, isDescendantsRefusal, formatSignedCount,
  formatSignedPct, scenarioDelta, solvableSubtree, type ScenarioNode,
} from './ScenariosPanel'
import type { ProjectInfo } from '../api/types'

const p = (name: string, parent: string | null = null): ProjectInfo => ({
  name,
  created_at: '2026-01-01T00:00:00',
  has_solver_config: true,
  bus_count: 3,
  snapshot_count: 24,
  objective: null,
  parent_project: parent,
})

/** Every node in the forest, depth-first — the order the panel renders. */
function flatten(nodes: ScenarioNode[]): ScenarioNode[] {
  return nodes.flatMap(n => [n, ...flatten(n.children)])
}

const names = (nodes: ScenarioNode[]) => flatten(nodes).map(n => n.project.name)

/** The invariant. Sorted, so it is about membership rather than layout. */
function expectCoversExactlyOnce(forest: ScenarioNode[], input: ProjectInfo[]) {
  expect([...names(forest)].sort()).toEqual([...input.map(x => x.name)].sort())
}

describe('buildScenarioForest', () => {
  it('returns nothing for no projects', () => {
    expect(buildScenarioForest([])).toEqual([])
  })

  it('treats parentless projects as roots, alphabetised', () => {
    const input = [p('zulu'), p('alpha'), p('mike')]
    const forest = buildScenarioForest(input)
    expect(forest.map(n => n.project.name)).toEqual(['alpha', 'mike', 'zulu'])
    expect(forest.every(n => n.depth === 0)).toBe(true)
    expectCoversExactlyOnce(forest, input)
  })

  it('nests children under their parent and stamps depth', () => {
    const input = [p('base'), p('mid', 'base'), p('leaf', 'mid')]
    const forest = buildScenarioForest(input)
    expect(forest).toHaveLength(1)
    expect(names(forest)).toEqual(['base', 'mid', 'leaf'])
    expect(flatten(forest).map(n => n.depth)).toEqual([0, 1, 2])
    expectCoversExactlyOnce(forest, input)
  })

  it('alphabetises siblings at every level, not just the roots', () => {
    const input = [
      p('base'), p('b_scen', 'base'), p('a_scen', 'base'),
      p('z_leaf', 'a_scen'), p('y_leaf', 'a_scen'),
    ]
    const forest = buildScenarioForest(input)
    expect(names(forest)).toEqual(['base', 'a_scen', 'y_leaf', 'z_leaf', 'b_scen'])
  })

  it('promotes a self-parent to a root, and not into its own children', () => {
    // A === A.parent. Two mechanisms cover this — the explicit self-parent
    // check, and the cycle pass behind it — so removing either one alone
    // leaves the behaviour intact. The assertion is therefore on the outcome
    // (one row, no self-child), which is what breaks if BOTH ever go.
    const input = [p('loner', 'loner')]
    const forest = buildScenarioForest(input)
    expect(forest.map(n => n.project.name)).toEqual(['loner'])
    expect(forest[0].children).toEqual([])
    expectCoversExactlyOnce(forest, input)
  })

  it('surfaces a project whose parent is no longer on disk', () => {
    // The parent was deleted in Finder, so the pointer names a project the
    // list no longer carries. The orphan must still be reachable.
    const input = [p('orphan', 'deleted_base'), p('normal')]
    const forest = buildScenarioForest(input)
    expect(forest.map(n => n.project.name)).toEqual(['normal', 'orphan'])
    expect(forest.find(n => n.project.name === 'orphan')!.depth).toBe(0)
    expectCoversExactlyOnce(forest, input)
  })

  it('renders both members of a mutual cycle exactly once', () => {
    // A.parent = B and B.parent = A: neither is a root, so the first pass
    // produces an EMPTY root list and every node is unreachable.
    const input = [p('A', 'B'), p('B', 'A')]
    const forest = buildScenarioForest(input)
    expectCoversExactlyOnce(forest, input)
    expect(forest).toHaveLength(1)
  })

  it('renders a three-way cycle exactly once', () => {
    const input = [p('A', 'C'), p('B', 'A'), p('C', 'B')]
    const forest = buildScenarioForest(input)
    expectCoversExactlyOnce(forest, input)
  })

  it('keeps a clean subtree hanging off a cycle reachable', () => {
    // `hanger` is not in the cycle but its only route to a root runs through
    // one. Detaching the cycle carelessly strands it.
    const input = [p('A', 'B'), p('B', 'A'), p('hanger', 'B'), p('clean')]
    const forest = buildScenarioForest(input)
    expectCoversExactlyOnce(forest, input)
  })

  it('keeps two independent cycles from swallowing each other', () => {
    const input = [p('A', 'B'), p('B', 'A'), p('X', 'Y'), p('Y', 'X')]
    const forest = buildScenarioForest(input)
    expectCoversExactlyOnce(forest, input)
    expect(forest).toHaveLength(2)
  })

  it('does not mutate the projects it was handed', () => {
    // Both panels build a forest from the SAME React Query cache entry; a
    // builder that wrote back onto the rows would corrupt the other's view.
    const input = [p('base'), p('child', 'base')]
    const snapshot = JSON.parse(JSON.stringify(input))
    buildScenarioForest(input)
    expect(input).toEqual(snapshot)
  })
})

describe('scenarioDelta', () => {
  const solved = (name: string, over: Partial<ProjectInfo> = {}): ProjectInfo =>
    ({ ...p(name), objective: 1_000_000, bus_count: 5, snapshot_count: 24, ...over })

  it('is null for a root — there is nothing to compare against', () => {
    expect(scenarioDelta(solved('root'), null)).toBeNull()
    expect(scenarioDelta(solved('root'), undefined)).toBeNull()
  })

  it('is null where the details of either cannot be read', () => {
    const worn = { bus_count: 0, details_unreadable: true }
    expect(scenarioDelta(solved('child', worn), solved('base'))).toBeNull()
    expect(scenarioDelta(solved('child'), solved('base', worn))).toBeNull()
  })

  it('reports a cheaper child as a negative difference', () => {
    const d = scenarioDelta(solved('child', { objective: 900_000 }), solved('base'))!
    expect(d.objective).toBe(-100_000)
    expect(d.objectivePct).toBeCloseTo(-0.1)
    expect(d.incomparable).toBe(false)
  })

  it('reports a more expensive child as positive', () => {
    const d = scenarioDelta(solved('child', { objective: 1_250_000 }), solved('base'))!
    expect(d.objectivePct).toBeCloseTo(0.25)
  })

  it('gives no objective difference when either side is unsolved', () => {
    expect(scenarioDelta(solved('child', { objective: null }), solved('base'))!.objective)
      .toBeNull()
    expect(scenarioDelta(solved('child'), solved('base', { objective: null }))!.objective)
      .toBeNull()
  })

  it('treats a non-finite objective as unsolved rather than propagating NaN', () => {
    const d = scenarioDelta(solved('child', { objective: NaN }), solved('base'))!
    expect(d.objective).toBeNull()
    expect(d.objectivePct).toBeNull()
  })

  it('does not divide by a zero baseline', () => {
    // A network with nothing to pay for solves to 0. Infinity% helps nobody.
    const d = scenarioDelta(solved('child', { objective: 5 }), solved('base', { objective: 0 }))!
    expect(d.objective).toBe(5)
    expect(d.objectivePct).toBeNull()
  })

  it('uses the magnitude of the base, so a negative baseline keeps its sign', () => {
    // Objectives are normally positive costs, but a network dominated by
    // revenue can solve negative. -50 -> -100 is a 100% INCREASE in magnitude
    // and a decrease in value; the sign must follow the value.
    const d = scenarioDelta(
      solved('child', { objective: -100 }), solved('base', { objective: -50 }),
    )!
    expect(d.objective).toBe(-50)
    expect(d.objectivePct).toBeCloseTo(-1)
  })

  it('reports structural differences independently of the objective', () => {
    const d = scenarioDelta(
      solved('child', { bus_count: 8, snapshot_count: 24 }), solved('base'),
    )!
    expect(d.buses).toBe(3)
    expect(d.snapshots).toBe(0)
  })

  it('flags a different horizon as incomparable', () => {
    // Two objectives summed over different amounts of modelled time. The
    // difference is an artefact of the horizon, not a result.
    const d = scenarioDelta(solved('child', { snapshot_count: 8760 }), solved('base'))!
    expect(d.incomparable).toBe(true)
    expect(d.objective).not.toBeNull()   // still shown, but marked
  })
})

describe('formatSignedCount / formatSignedPct', () => {
  it('returns null for no change so the caller can skip the chip', () => {
    expect(formatSignedCount(0)).toBeNull()
  })

  it('always carries an explicit sign', () => {
    expect(formatSignedCount(3)).toBe('+3')
    expect(formatSignedCount(-2)).toBe('−2')
    expect(formatSignedPct(0.0214)).toBe('+2.14%')
    expect(formatSignedPct(-0.0214)).toBe('−2.14%')
  })

  it('uses a true minus sign, not a hyphen, so columns align', () => {
    expect(formatSignedCount(-2)).toContain('−')
    expect(formatSignedPct(-0.5)).toContain('−')
  })

  it('renders anything that rounds to zero as an unsigned approximation', () => {
    // A signed zero claims a change and no change at once, and floating-point
    // noise between two near-identical re-solves reaches it easily — it then
    // rendered as "−0.00%" in green, tooltip "lower by €0".
    expect(formatSignedPct(0)).toBe('≈0%')
    expect(formatSignedPct(-1e-9)).toBe('≈0%')
    expect(formatSignedPct(0.00004)).toBe('≈0%')
    // Just past the rounding threshold it becomes a real signed figure.
    expect(formatSignedPct(0.00006)).toBe('+0.01%')
  })
})

describe('collectSubtree / solvableSubtree', () => {
  const tree = () => buildScenarioForest([
    p('base'), p('mid', 'base'), p('leaf', 'mid'), p('other', 'base'), p('elsewhere'),
  ])[0]

  it('collects the node and every descendant, and nothing outside it', () => {
    expect(collectSubtree(tree()).map(x => x.name))
      .toEqual(['base', 'mid', 'leaf', 'other'])
  })

  it('is just the node itself for a leaf', () => {
    const leaf = buildScenarioForest([p('lonely')])[0]
    expect(collectSubtree(leaf).map(x => x.name)).toEqual(['lonely'])
  })

  it('skips projects already queued or running', () => {
    const names = solvableSubtree(tree(), new Set(['mid'])).map(x => x.name)
    expect(names).toEqual(['base', 'leaf', 'other'])
  })

  it('matches an active job by id as well as by name', () => {
    // `SolveJob.project_id` is the RESOLVED NAME in every mode — the router
    // resolves the project before enqueuing — so the id arm never fires
    // today. It is kept as belt-and-braces against that contract changing,
    // and costs one Set lookup. (An earlier version of this comment claimed
    // the queue reports a UUID under auth; it does not.)
    const forest = buildScenarioForest([
      { ...p('base'), id: 'uuid-base' },
      { ...p('kid', 'base'), id: 'uuid-kid' },
    ])[0]
    expect(solvableSubtree(forest, new Set(['uuid-kid'])).map(x => x.name))
      .toEqual(['base'])
  })

  it('skips projects whose files are gone', () => {
    const forest = buildScenarioForest([
      p('base'), { ...p('ghost', 'base'), missing: true },
    ])[0]
    expect(solvableSubtree(forest, new Set()).map(x => x.name)).toEqual(['base'])
  })

  it('can come back empty when everything is already queued', () => {
    expect(solvableSubtree(tree(), new Set(['base', 'mid', 'leaf', 'other']))).toEqual([])
  })
})

describe('isDescendantsRefusal', () => {
  it('is the "has child scenarios" 409 only', () => {
    expect(isDescendantsRefusal({ error_kind: 'descendants_exist', message: 'x', descendants: ['a'] })).toBe(true)
    expect(isDescendantsRefusal({ descendants: [] })).toBe(true)
  })

  it('is not the delete route\'s other 409s (template-e2e 60)', () => {
    for (const detail of [
      "Cannot delete 'base' while the Guided study is running. Wait for it to finish, or abort it.",
      { error_kind: 'solver_in_flight', message: 'Abort the job(s) in the Solve Queue panel, then delete.' },
      { error_kind: 'study_in_flight', study: 'frontier', message: 'x' },
      {},
      null,
      undefined,
    ]) {
      expect(isDescendantsRefusal(detail)).toBe(false)
    }
  })
})

describe('describeDescendants', () => {
  it('names the children from the structured 409 detail', () => {
    const msg = describeDescendants(
      { error_kind: 'descendants_exist', message: 'Pass ?cascade=true …', descendants: ['a', 'b'] },
      'base',
    )
    expect(msg).toBe("“base” has 2 child scenarios (a, b). Delete it and all of them?")
  })

  it('uses the singular for one child', () => {
    expect(describeDescendants({ descendants: ['solo'] }, 'base'))
      .toBe("“base” has 1 child scenario (solo). Delete it and all of them?")
  })

  it('caps a long list rather than filling the toast', () => {
    const kids = ['a', 'b', 'c', 'd', 'e', 'f', 'g']
    expect(describeDescendants({ descendants: kids }, 'base'))
      .toBe("“base” has 7 child scenarios (a, b, c, d, e, +2 more). Delete it and all of them?")
  })

  it('never renders the raw detail object', () => {
    // The bug this replaced: `${detail}` on the backend's dict produced the
    // literal string "[object Object]" inside the confirm prompt.
    for (const detail of [
      { error_kind: 'descendants_exist', message: 'x', descendants: ['a'] },
      { descendants: [] },
      'a plain string detail',
      null,
      undefined,
    ]) {
      expect(describeDescendants(detail, 'base')).not.toContain('[object Object]')
    }
  })

  it('still asks when the detail has no readable descendants', () => {
    // A 409 we could not parse is still a 409 — dropping the prompt would
    // leave the user with a delete button that silently does nothing.
    expect(describeDescendants('unexpected shape', 'base'))
      .toBe("“base” still has child scenarios. Delete it and all of them?")
  })

  it('never leaks the API instruction from the backend message', () => {
    const msg = describeDescendants(
      { message: "Cannot delete 'base' — … Pass ?cascade=true to delete recursively.", descendants: ['a'] },
      'base',
    )
    expect(msg).not.toContain('cascade=true')
  })
})

describe('scopeToProjectTree', () => {
  const all = [
    p('DC1'), p('DC1-kid', 'DC1'), p('DC1-grandkid', 'DC1-kid'),
    p('MG1'), p('MG1-kid', 'MG1'),
  ]
  const n = (l: ProjectInfo[]) => l.map(x => x.name).sort()

  it('keeps the root and every descendant when the root is open', () => {
    expect(n(scopeToProjectTree(all, 'DC1'))).toEqual(['DC1', 'DC1-grandkid', 'DC1-kid'])
  })
  it('keeps the whole tree when a child is open', () => {
    expect(n(scopeToProjectTree(all, 'DC1-kid'))).toEqual(['DC1', 'DC1-grandkid', 'DC1-kid'])
  })
  it('drops other templates children', () => {
    expect(n(scopeToProjectTree(all, 'MG1'))).toEqual(['MG1', 'MG1-kid'])
  })
  it('returns the whole list with no open project or an unknown one', () => {
    expect(scopeToProjectTree(all, null)).toBe(all)
    expect(scopeToProjectTree(all, 'gone')).toBe(all)
  })
  it('survives a parent cycle', () => {
    const cyc = [p('A', 'B'), p('B', 'A')]
    expect(n(scopeToProjectTree(cyc, 'A'))).toEqual(['A', 'B'])
  })
})
