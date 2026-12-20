// DC 26 PR3: Solver settings › Network › Reliability › "Normal and emergency
// events". The title is the catalogue's; an empty list says normal operation
// only; rows add, edit and remove; a number that is not above 0, a missing
// required number or a missing group is refused inline with the field's label
// and never patched, and the refusal blocks Save from the first render.
import { afterEach, describe, expect, it, vi } from 'vitest'
import { render, screen, cleanup, fireEvent, within } from '@testing-library/react'
import type { ContingencyScenario, SolverConfig } from '../../api/types'
import MODEL_NAMES from '../../catalogue/modelNames.generated.json'
import { AT_MAX, ContingencySettings, EVENTS_TITLE, MAX_EVENTS, NEW_EVENT, NO_EVENTS, WORDS, eventProblem, listProblem, newEvent } from './ContingencySettings'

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
    const { patch } = renderIt([])
    fireEvent.click(screen.getByTestId('solver-contingency-add'))
    expect(patch).toHaveBeenLastCalledWith({ contingency_scenarios: [NEW_EVENT] })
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

  it('drops a refusal of an old row when the list is replaced from outside (Reset)', () => {
    const patch = vi.fn()
    const onError = vi.fn()
    const three = [GRID, { ...GRID, name: 'b' }, { ...GRID, name: 'c' }]
    const { rerender } = render(<ContingencySettings draft={{ contingency_scenarios: three } as SolverConfig} patch={patch} onError={onError} />)
    fireEvent.change(screen.getAllByTestId('solver-contingency-frequency_per_year')[2], { target: { value: '-1' } })
    expect(onError).toHaveBeenLastCalledWith(`Event 3, ${WORDS.frequency}: enter a number above 0.`)
    rerender(<ContingencySettings draft={{ contingency_scenarios: [GRID] } as SolverConfig} patch={patch} onError={onError} />)
    expect(onError).toHaveBeenLastCalledWith(null)
    expect(screen.queryByRole('alert')).toBeNull()
  })

  it('moves a refusal with its row when an earlier row is removed', () => {
    const { onError } = renderIt([GRID, { ...GRID, name: 'b' }])
    fireEvent.change(screen.getAllByTestId('solver-contingency-duration_h')[1], { target: { value: '0' } })
    fireEvent.click(screen.getAllByTestId('solver-contingency-remove')[0])
    expect(onError).toHaveBeenLastCalledWith(`Event 1, ${WORDS.duration}: enter a number above 0.`)
  })

  it('shows the first refusal by row number, then field order', () => {
    const rows = Array.from({ length: 11 }, (_, i) => ({ ...GRID, name: `e${i}` }))
    const { onError } = renderIt(rows)
    fireEvent.change(screen.getAllByTestId('solver-contingency-frequency_per_year')[10], { target: { value: '0' } })
    fireEvent.change(screen.getAllByTestId('solver-contingency-duration_h')[1], { target: { value: '0' } })
    fireEvent.change(screen.getAllByTestId('solver-contingency-frequency_per_year')[1], { target: { value: '0' } })
    expect(onError).toHaveBeenLastCalledWith(`Event 2, ${WORDS.frequency}: enter a number above 0.`)
  })

  it('refuses text a number input cannot read, even on a common-cause event', () => {
    const { patch, onError } = renderIt([{ kind: 'common_cause', group: 'g', frequency_per_year: 1, duration_h: 2 }])
    const input = screen.getByTestId('solver-contingency-duration_h')
    Object.defineProperty(input, 'validity', { value: { badInput: true } })
    fireEvent.change(input, { target: { value: '' } })
    expect(patch).not.toHaveBeenCalled()
    expect(onError).toHaveBeenLastCalledWith(`Event 1, ${WORDS.duration}: enter a number above 0.`)
  })

  it('refuses two events with the same name, as the engine names them', () => {
    expect(listProblem([GRID, GRID])).toBe(`Event 2, ${WORDS.name}: another event is also named "grid_loss"; give each event its own name.`)
    expect(listProblem([GRID, { ...GRID, name: 'other' }])).toBeNull()
    expect(listProblem([{ kind: 'common_cause', group: 'g' }, { ...GRID, name: 'g' }])).toContain('also named "g"')
    // Adding never makes a clash: the second default event is named "Event 2" (or the next free number).
    expect(newEvent([GRID])).toEqual({ ...NEW_EVENT, name: 'Event 2' })
    expect(newEvent([GRID, { ...GRID, name: 'Event 3' }])).toEqual({ ...NEW_EVENT, name: 'Event 4' })
    const { patch } = renderIt([GRID])
    fireEvent.click(screen.getByTestId('solver-contingency-add'))
    const [next] = patch.mock.lastCall!
    expect(listProblem(next.contingency_scenarios)).toBeNull()
  })

  it('trims the group name when the field is left', () => {
    const cc: ContingencyScenario = { kind: 'common_cause', group: ' g ' }
    const { patch } = renderIt([cc])
    fireEvent.blur(screen.getByTestId('solver-contingency-group'))
    expect(patch).toHaveBeenLastCalledWith({ contingency_scenarios: [{ kind: 'common_cause', group: 'g' }] })
  })

  it('stops adding at the schema cap and says why', () => {
    const rows = Array.from({ length: MAX_EVENTS }, (_, i) => ({ ...GRID, name: `e${i}` }))
    renderIt(rows)
    expect((screen.getByTestId('solver-contingency-add') as HTMLButtonElement).disabled).toBe(true)
    expect(screen.getByTestId('solver-contingency-at-max').textContent).toBe(AT_MAX)
  })

  it('renders a draft without the field once, with no render loop', () => {
    const patch = vi.fn()
    const onError = vi.fn()
    const { rerender } = render(<ContingencySettings draft={{} as SolverConfig} patch={patch} onError={onError} />)
    rerender(<ContingencySettings draft={{} as SolverConfig} patch={patch} onError={onError} />)
    expect(screen.getByTestId('solver-contingency-none')).toBeTruthy()
    expect(onError.mock.calls).toEqual([[null]])
    expect(patch).not.toHaveBeenCalled()
  })
})
