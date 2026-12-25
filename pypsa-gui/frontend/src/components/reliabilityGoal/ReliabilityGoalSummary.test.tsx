// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, render, screen } from '@testing-library/react'
import { goal } from '../../test/fixtures/reliabilityGoal'
import type { ReliabilityGoal } from '../../api/flow'
import { useUIStore } from '../../store/uiStore'
import { GOAL_DEFAULT_KEY } from '../../hooks/useReliabilityGoal'

const state: { goal: ReliabilityGoal | null } = { goal: null }
vi.mock('../../hooks/useReliabilityGoal', async (orig) => ({
  ...(await orig<typeof import('../../hooks/useReliabilityGoal')>()),
  useReliabilityGoal: () => ({
    goal: state.goal, target: state.goal?.target_lole_h.value ?? null, isPending: false, isError: false,
  }),
}))

const { ReliabilityGoalSummary } = await import('./ReliabilityGoalSummary')

const withAssumed = (a: unknown, over = goal()): ReliabilityGoal =>
  ({ ...over, target_lole_h: { ...over.target_lole_h, assumed: a as number } })

afterEach(cleanup)

describe('ReliabilityGoalSummary: an assumed goal (walkthrough asset-investment 01)', () => {
  it('reads the site type\'s goal, marked with the shared AssumedChip', () => {
    state.goal = withAssumed(3)
    render(<ReliabilityGoalSummary items={['target']} testId="g" />)
    expect(screen.getByTestId('g-values').textContent).toBe('allowed shortfall 3 h/yr')
    expect(screen.getByTestId('g-assumed').dataset.state).toBe('assumed')
    expect(screen.getByTestId('g-assumed-source').textContent).toBe('site type default')
  })

  it('names the site type by its short word, with no second colon', () => {
    state.goal = goal({ site_archetype: ['off_grid', 'stored'] })
    render(<ReliabilityGoalSummary items={['site']} testId="g" />)
    const t = screen.getByTestId('g-values').textContent ?? ''
    expect(t).toContain('grid connection: none, an island')
    expect(t.match(/:/g)).toHaveLength(1)
  })

  it('has no chip for a set goal, nor for a non-number assumed value (GK B 65 C9)', () => {
    state.goal = withAssumed(3, goal({ target_lole_h: [1.5, 'stored'] }))
    render(<ReliabilityGoalSummary items={['target']} testId="g" />)
    expect(screen.getByTestId('g-values').textContent).toBe('allowed shortfall 1.5 h/yr')
    expect(screen.queryByTestId('g-assumed')).toBeNull()
    cleanup()
    state.goal = withAssumed('3')
    render(<ReliabilityGoalSummary items={['target']} testId="g" />)
    expect(screen.getByTestId('g-values').textContent).toBe('allowed shortfall not set')
    expect(screen.queryByTestId('g-assumed')).toBeNull()
  })
})

describe('ReliabilityGoalSummary: the verdict\'s own goal and draws', () => {
  it('shows the applied goal as assumed when nothing else names one', () => {
    state.goal = goal({ target_lole_h: [null, 'default'] })
    render(<ReliabilityGoalSummary items={['target']} testId="g" appliedTarget={3} />)
    expect(screen.getByTestId('g-values').textContent).toBe('allowed shortfall 3 h/yr')
    expect(screen.getByTestId('g-assumed').dataset.state).toBe('assumed')
  })

  it('names the last run\'s draws beside the goal\'s first look', () => {
    state.goal = goal()
    render(<ReliabilityGoalSummary items={['draws']} testId="g" ranDraws={2000} />)
    expect(screen.getByTestId('g-values').textContent).toBe('2,000 draws in the last run · first look at 500 draws Assumed')
  })
})

describe('ReliabilityGoalSummary: defaults read as assumed (template-e2e 20)', () => {
  it.each(['guided', 'expert'] as const)('%s: a default site type and draws carry the chip and its key, never "(default)"', (mode) => {
    useUIStore.setState({ uiMode: mode })
    state.goal = goal()
    render(<ReliabilityGoalSummary items={['site', 'draws']} testId="g" />)
    const t = screen.getByTestId('g').textContent ?? ''
    expect(t).not.toContain('(default)')
    expect(screen.getByTestId('g-values').textContent).toBe('grid connection: strong Assumed · first look at 500 draws Assumed')
    expect(screen.getByTestId('g-default-0').dataset.state).toBe('assumed')
    expect(screen.getByTestId('g-default-1').dataset.state).toBe('assumed')
    expect(screen.getByTestId('g-key').textContent).toBe(`Assumed ${GOAL_DEFAULT_KEY}`)
  })

  it('a stored value has no chip and no key line', () => {
    state.goal = goal({ site_archetype: ['off_grid', 'stored'], mc_draws: [800, 'stored'] })
    render(<ReliabilityGoalSummary items={['site', 'draws']} testId="g" />)
    expect(screen.queryByTestId('g-default-0')).toBeNull()
    expect(screen.queryByTestId('g-key')).toBeNull()
  })
})
