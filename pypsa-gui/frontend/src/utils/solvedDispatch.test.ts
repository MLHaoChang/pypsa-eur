import { expect, it } from 'vitest'
import { hasSolvedDispatch } from './solvedDispatch'

it.each([
  ['a run of its own', { condition: 'optimal', solve_time: 1 }, true],
  ['a finished Guided study', { condition: null, solve_time: null, dispatch: 'fresh', objective: 3_473_806 }, true],
  ['fresh dispatch without an objective', { condition: null, solve_time: null, dispatch: 'fresh', objective: null }, false],
  ['a study edited since', { condition: null, solve_time: null, dispatch: 'stale', objective: 1 }, false],
  ['no status yet', undefined, false],
] as const)('%s', (_, status, shown) => expect(hasSolvedDispatch(status as never)).toBe(shown))
