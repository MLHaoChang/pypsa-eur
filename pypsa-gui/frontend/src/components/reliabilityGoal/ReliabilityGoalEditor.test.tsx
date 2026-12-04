// The one reliability goal editor (W3b-R): controlled, the same values in
// Guided and Expert, only the typed field reported.
import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render as rtlRender, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import type { ReactElement } from 'react'
import { goal } from '../../test/fixtures/reliabilityGoal'
import { cfePercentText, ENS_HINT, ReliabilityGoalEditor, SHORTFALL_LABEL } from './ReliabilityGoalEditor'
import { GOAL_DEFAULT_KEY, goalPatchFromEdits } from '../../hooks/useReliabilityGoal'
import { GOAL_KEY_SITE_TYPE } from '../../pages/hubDesign/cards/goalCardWords'

afterEach(() => cleanup())

// Guided's labels are glossary terms, which read the glossary query.
const render = (ui: ReactElement) => rtlRender(
  <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>{ui}</QueryClientProvider>)

const G = goal({ target_lole_h: [3, 'stored'], ens_cap_permyriad: [0.5, 'template'] })
const input = (id: string) => screen.getByTestId(id) as HTMLInputElement

describe('ReliabilityGoalEditor', () => {
  it.each([['guided', 'hub-goal'], ['expert', 'solver-goal']] as const)(
    '%s shows the same goal values', (mode, g) => {
      render(<ReliabilityGoalEditor mode={mode} goal={G} edits={{}} onChange={vi.fn()} />)
      expect(input(`${g}-lole`).value).toBe('3')
      expect(input(`${g}-ens`).value).toBe('0.5')
      expect(input(`${g}-draws`).value).toBe('')
      expect(input(`${g}-draws`).placeholder).toBe('500')
      // the template's value says where it came from; a stored one does not
      expect(screen.getByTestId(`${g}-ens-template`).textContent).toBe('From the project template')
      expect(screen.queryByTestId(`${g}-lole-template`)).toBeNull()
    })

  it.each([['guided', 'hub-goal'], ['expert', 'solver-goal']] as const)(
    '%s shows the same assumed goal: the server\'s value in the field, its chip and key (template-e2e 06)', (mode, g) => {
      const base = goal()
      const assumed = { ...base, target_lole_h: { ...base.target_lole_h, assumed: 2.5 } }
      render(<ReliabilityGoalEditor mode={mode} goal={assumed} edits={{}} onChange={vi.fn()} />)
      expect(input(`${g}-lole`).value).toBe('2.5')
      expect(screen.getByTestId(`${g}-lole-assumed`).dataset.state).toBe('assumed')
      expect(screen.getByTestId(`${g}-lole-assumed-source`).textContent).toBe('Site type: 2.5 h/yr')
      expect(screen.getByTestId(`${g}-lole-key`).textContent).toBe(GOAL_KEY_SITE_TYPE)
    })

  it('the allowed shortfall has one label in Guided and Expert (template-e2e 20)', () => {
    expect(SHORTFALL_LABEL).toBe('Allowed shortfall (hours per year)')
    for (const [mode, g] of [['guided', 'hub-goal'], ['expert', 'solver-goal']] as const) {
      render(<ReliabilityGoalEditor mode={mode} goal={G} edits={{}} onChange={vi.fn()} fields={['target_lole_h']} />)
      const label = input(`${g}-lole`).closest('label')!
      expect(label.textContent).toContain(SHORTFALL_LABEL)
      expect(label.textContent).not.toContain('h/yr)')
      cleanup()
    }
  })

  it.each([['guided', 'hub-goal'], ['expert', 'solver-goal']] as const)(
    '%s marks a default value assumed with its key, never "(default)"; typing removes it (template-e2e 20)', (mode, g) => {
      const { rerender } = render(<ReliabilityGoalEditor mode={mode} goal={G} edits={{}} onChange={vi.fn()} />)
      const chip = screen.getByTestId(`${g}-draws-assumed`)
      expect(chip.textContent).toBe(`Assumed ${GOAL_DEFAULT_KEY}`)
      expect(document.body.textContent).not.toContain('(default)')
      rerender(<QueryClientProvider client={new QueryClient()}>
        <ReliabilityGoalEditor mode={mode} goal={G} edits={{ mc_draws: '800' }} onChange={vi.fn()} />
      </QueryClientProvider>)
      expect(screen.queryByTestId(`${g}-draws-assumed`)).toBeNull()
    })

  it('reports only the field typed into', () => {
    const onChange = vi.fn()
    render(<ReliabilityGoalEditor mode="expert" goal={G} edits={{}} onChange={onChange} />)
    fireEvent.change(input('solver-goal-draws'), { target: { value: '800' } })
    expect(onChange).toHaveBeenCalledWith({ mc_draws: '800' })
  })

  it('shows an edit over the stored value, and names an invalid one', () => {
    render(<ReliabilityGoalEditor mode="expert" goal={G} edits={{ target_lole_h: '-1' }}
      onChange={vi.fn()} />)
    expect(input('solver-goal-lole').value).toBe('-1')
    expect(screen.getByTestId('solver-goal-error').textContent).toMatch(/Allowed shortfall must be 0 or more/)
  })

  it('Expert keeps the ENS target\'s unit and hint', () => {
    render(<ReliabilityGoalEditor mode="expert" goal={G} edits={{}} onChange={vi.fn()} />)
    const label = screen.getByText('ENS target (‱ of demand)')
    expect(label.getAttribute('title')).toBe(ENS_HINT)
    expect(ENS_HINT).toMatch(/0 = off/)
    expect(ENS_HINT).toMatch(/Requires a VOLL > 0/)
    expect(label.closest('label')!.querySelector('input')).toBe(input('solver-goal-ens'))
  })

  it('Guided and Expert show the same thing on the same empty goal (condition f)', () => {
    const empty = goal()
    render(<>
      <ReliabilityGoalEditor mode="guided" goal={empty} edits={{}} onChange={vi.fn()} />
      <ReliabilityGoalEditor mode="expert" goal={empty} edits={{}} onChange={vi.fn()} />
    </>)
    for (const f of ['lole', 'ens', 'draws']) {
      const g = input(`hub-goal-${f}`)
      const e = input(`solver-goal-${f}`)
      expect([g.value, g.placeholder]).toEqual([e.value, e.placeholder])
    }
    expect(input('hub-goal-lole').placeholder).toBe('not set')
    expect(input('hub-goal-ens').placeholder).toBe('off')
    expect(input('hub-goal-draws').placeholder).toBe('500')
  })

  it('shows only the asked fields', () => {
    render(<ReliabilityGoalEditor mode="guided" goal={goal()} edits={{}} onChange={vi.fn()}
      fields={['target_lole_h']} />)
    expect(screen.queryByTestId('hub-goal-ens')).toBeNull()
    expect(screen.queryByTestId('hub-goal-draws')).toBeNull()
  })

  it('Expert has one help icon per label (the catalogue hover), never a second hint icon', async () => {
    const { guidesApi } = await import('../GuidedTour')
    vi.spyOn(guidesApi, 'getGuide').mockResolvedValue({
      version: 1, tours: {},
      fields: { target_lole_h: 'a', ens_cap_permyriad: 'b', mc_draws: 'c' },
    } as never)
    render(<ReliabilityGoalEditor mode="expert" goal={G} edits={{}} onChange={vi.fn()} />)
    for (const f of ['lole', 'ens', 'draws']) {
      const label = input(`solver-goal-${f}`).closest('label')!
      await waitFor(() => expect(label.querySelectorAll('[tabindex="0"]').length).toBe(1))
      expect(label.querySelectorAll('.cursor-help').length).toBe(1)
      expect(label.textContent).not.toMatch(/ⓘ/)
    }
  })

  it('Expert shows the catalogue\'s hover help on the goal fields, as the EH panel did', async () => {
    const { guidesApi } = await import('../GuidedTour')
    vi.spyOn(guidesApi, 'getGuide').mockResolvedValue({
      version: 1, tours: {},
      fields: { target_lole_h: 'LOLE target — allowed loss-of-load hours per year.' },
    } as never)
    const user = userEvent.setup()
    render(<ReliabilityGoalEditor mode="expert" goal={G} edits={{}} onChange={vi.fn()} />)
    const label = input('solver-goal-lole').closest('label')!
    const trigger = await waitFor(() => {
      const t = label.querySelector('[tabindex="0"]')
      if (!t) throw new Error('help icon not rendered yet')
      return t
    })
    await user.hover(trigger)
    expect(await screen.findByText(/allowed loss-of-load hours per year/)).toBeTruthy()
  })
})

describe('the carbon-free energy target (DC study chain 24)', () => {
  it.each([['guided', 'hub-goal'], ['expert', 'solver-goal']] as const)(
    '%s shows the stored fraction in %, and only when given', (mode, g) => {
      const { unmount } = render(<ReliabilityGoalEditor mode={mode} goal={G} edits={{}} onChange={vi.fn()} />)
      expect(screen.queryByTestId(`${g}-cfe`)).toBeNull()
      unmount()
      render(<ReliabilityGoalEditor mode={mode} goal={G} edits={{}} onChange={vi.fn()} cfeShare={0.725} />)
      expect(input(`${g}-cfe`).value).toBe('72.5')
    })

  it('a typed target is reported as an edit, and its error stays under its own field', () => {
    const onChange = vi.fn()
    render(<ReliabilityGoalEditor mode="expert" goal={G} edits={{ min_cfe_share: '-1' }}
      onChange={onChange} cfeShare={null} />)
    expect(screen.getByTestId('solver-goal-cfe-error')).toBeTruthy()
    expect(screen.queryByTestId('solver-goal-error')).toBeNull()
    fireEvent.change(input('solver-goal-cfe'), { target: { value: '60' } })
    expect(onChange).toHaveBeenCalledWith({ min_cfe_share: '60' })
  })

  it('the patch stores a fraction; blank and 0 are no target; out of range is refused', () => {
    expect(goalPatchFromEdits({ min_cfe_share: '60' }).patch).toEqual({ min_cfe_share: 0.6 })
    expect(goalPatchFromEdits({ min_cfe_share: '100' }).patch).toEqual({ min_cfe_share: 1 })
    expect(goalPatchFromEdits({ min_cfe_share: '' }).patch).toEqual({ min_cfe_share: null })
    expect(goalPatchFromEdits({ min_cfe_share: '0' }).patch).toEqual({ min_cfe_share: null })
    for (const bad of ['-1', '100.5', 'x']) expect(goalPatchFromEdits({ min_cfe_share: bad }).error).not.toBeNull()
    expect(cfePercentText(null)).toBe('')
    expect(cfePercentText(0.07)).toBe('7')
  })
})
