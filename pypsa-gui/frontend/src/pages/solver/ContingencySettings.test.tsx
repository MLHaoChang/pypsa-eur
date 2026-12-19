// DC 26 PR3: Solver settings › Network › Reliability › "Normal and emergency
// events". The title is the catalogue's; an empty list says normal operation
// only; rows add, edit and remove; a number that is not above 0, a missing
// required number or a missing group is refused inline with the field's label
// and never patched, and the refusal blocks Save from the first render.
import { afterEach, describe, expect, it, vi } from 'vitest'
import { render, screen, cleanup, fireEvent, within } from '@testing-library/react'
import type { ContingencyScenario, SolverConfig } from '../../api/types'
import MODEL_NAMES from '../../catalogue/modelNames.generated.json'
import { ContingencySettings, EVENTS_TITLE, NEW_EVENT, NO_EVENTS, WORDS, eventProblem } from './ContingencySettings'

const GRID: ContingencyScenario = { kind: 'grid_loss', frequency_per_year: 1, duration_h: 8 }

function renderIt(events?: ContingencyScenario[]) {
  const patch = vi.fn()
  const onError = vi.fn()
  render(<ContingencySettings draft={{ contingency_scenarios: events } as SolverConfig} patch={patch} onError={onError} />)
  return { patch, onError }
}

afterEach(() => { cleanup(); vi.clearAllMocks() })

describe('Normal and emergency events settings', () => {
  it('names the setting with the catalogue plain name', () => {
    expect(EVENTS_TITLE).toBe((MODEL_NAMES as Record<string, Record<string, string>>).reliability.contingency_scenarios)
    renderIt()
    expect(within(screen.getByTestId('solver-contingency')).getByText(EVENTS_TITLE)).toBeTruthy()
  })

  it('says normal operation only when there is no event, and reports no refusal', () => {
    const { onError } = renderIt([])
    expect(screen.getByTestId('solver-contingency-none').textContent).toBe(NO_EVENTS)
    expect(onError).toHaveBeenLastCalledWith(null)
  })

  it('adds an event', () => {
    const { patch } = renderIt([GRID])
    fireEvent.click(screen.getByTestId('solver-contingency-add'))
    expect(patch).toHaveBeenLastCalledWith({ contingency_scenarios: [GRID, NEW_EVENT] })
  })

  it('removes an event', () => {
    const second = { ...GRID, kind: 'unit_trip' as const }
    const { patch } = renderIt([GRID, second])
    fireEvent.click(screen.getAllByTestId('solver-contingency-remove')[0])
    expect(patch).toHaveBeenLastCalledWith({ contingency_scenarios: [second] })
  })

  it('patches a number above 0', () => {
    const { patch } = renderIt([GRID])
    fireEvent.change(screen.getByTestId('solver-contingency-duration_h'), { target: { value: '2.5' } })
    expect(patch).toHaveBeenLastCalledWith({ contingency_scenarios: [{ ...GRID, duration_h: 2.5 }] })
  })

  it.each(['0', '-1', 'abc'])('refuses %s inline with the label, never patched, and blocks Save', bad => {
    const { patch, onError } = renderIt([GRID])
    fireEvent.change(screen.getByTestId('solver-contingency-frequency_per_year'), { target: { value: bad } })
    expect(patch).not.toHaveBeenCalled()
    const msg = `Event 1, ${WORDS.frequency}: enter a number above 0.`
    expect(screen.getByRole('alert').textContent).toBe(msg)
    expect(onError).toHaveBeenLastCalledWith(msg)
  })

  it('refuses a required number left blank, never patched', () => {
    const { patch, onError } = renderIt([GRID])
    fireEvent.change(screen.getByTestId('solver-contingency-duration_h'), { target: { value: '' } })
    expect(patch).not.toHaveBeenCalled()
    expect(onError).toHaveBeenLastCalledWith(`Event 1, ${WORDS.duration}: enter a number above 0.`)
    expect(eventProblem({ kind: 'grid_loss', frequency_per_year: 1 }, 0)).toBe(`Event 1, ${WORDS.duration}: enter a number above 0.`)
  })

  it('blocks Save from the first render when a saved event is wrong', () => {
    const { onError } = renderIt([{ kind: 'unit_trip', frequency_per_year: 1 }])
    expect(onError).toHaveBeenLastCalledWith(`Event 1, ${WORDS.duration}: enter a number above 0.`)
    expect(screen.getByRole('alert')).toBeTruthy()
  })

  it('shows the group only for a common-cause event, which may take its numbers from the group', () => {
    renderIt([GRID, { kind: 'common_cause', group: 'cooling' }])
    expect(screen.getAllByTestId('solver-contingency-group')).toHaveLength(1)
    expect(screen.queryByRole('alert')).toBeNull()
    expect(eventProblem({ kind: 'common_cause', group: 'cooling' }, 1)).toBeNull()
    expect(eventProblem({ kind: 'common_cause' }, 1)).toBe(`Event 2, ${WORDS.group}: enter the common-cause group's name.`)
    expect(eventProblem({ kind: 'common_cause', group: 'g', duration_h: 0 }, 0)).toBe(`Event 1, ${WORDS.duration}: enter a number above 0.`)
  })

  it('lets a common-cause event take a number from its group by leaving it blank', () => {
    const cc: ContingencyScenario = { kind: 'common_cause', group: 'cooling', frequency_per_year: 1, duration_h: 2 }
    const { patch } = renderIt([cc])
    fireEvent.change(screen.getByTestId('solver-contingency-duration_h'), { target: { value: '' } })
    expect(patch).toHaveBeenLastCalledWith({ contingency_scenarios: [{ kind: 'common_cause', group: 'cooling', frequency_per_year: 1 }] })
  })

  it('drops the group when the kind changes away from common cause', () => {
    const { patch } = renderIt([{ kind: 'common_cause', group: 'cooling', frequency_per_year: 1, duration_h: 2 }])
    fireEvent.change(screen.getByTestId('solver-contingency-kind'), { target: { value: 'unit_trip' } })
    expect(patch).toHaveBeenLastCalledWith({ contingency_scenarios: [{ kind: 'unit_trip', frequency_per_year: 1, duration_h: 2 }] })
  })

  it('keeps an asset list set outside the form and says so', () => {
    const own: ContingencyScenario = { ...GRID, outaged: [['Link', 'import']] }
    const { patch } = renderIt([own])
    expect(screen.getByTestId('solver-contingency-own-list').textContent).toContain('1 asset out')
    fireEvent.change(screen.getByTestId('solver-contingency-name'), { target: { value: 'Grid' } })
    expect(patch).toHaveBeenLastCalledWith({ contingency_scenarios: [{ ...own, name: 'Grid' }] })
  })
})
