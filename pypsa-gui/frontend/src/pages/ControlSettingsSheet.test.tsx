// DC 10a slice 2: the pick action of a comparison row and the sheet beside the PSS/E cases. A stale sheet is named,
// an unknown one never reads fresh, and a non-pass or flagged pick shows.
import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import type { ReactNode } from 'react'
import type { ControlSettingsSheet } from '../api/campusElectrical'
import type { IntentRow } from '../api/intentComparison'
import { ControlSettingsBlock, PickCell, PickLine, pickRefusal, useChooseRow } from './ControlSettingsSheet'

const api = vi.hoisted(() => ({ controlSettings: vi.fn(), controlSettingsFile: vi.fn(), choose: vi.fn() }))
const dl = vi.hoisted(() => ({ downloadBlob: vi.fn() }))
vi.mock('../api/campusElectrical', async () => {
  const real = await vi.importActual<typeof import('../api/campusElectrical')>('../api/campusElectrical')
  return { ...real, campusApi: { controlSettings: api.controlSettings, controlSettingsFile: api.controlSettingsFile } }
})
vi.mock('../api/intentComparison', async () => {
  const real = await vi.importActual<typeof import('../api/intentComparison')>('../api/intentComparison')
  return { ...real, intentComparisonApi: { choose: api.choose } }
})
vi.mock('./results/shared', () => dl)
const nav = vi.hoisted(() => ({ openFlowTarget: vi.fn(), openFlowTargetInPlace: vi.fn(), showResultsTab: vi.fn(),
  withReturnFrom: vi.fn((jump: () => void) => jump()) }))
vi.mock('../layout/flowNavigation', () => nav)
const ui = vi.hoisted(() => ({ uiMode: 'expert' as 'expert' | 'guided', requestPanelSection: vi.fn() }))
vi.mock('../store/uiStore', () => ({ useUIStore: { getState: () => ui } }))

afterEach(() => { cleanup(); vi.clearAllMocks() })

function wrap(children: ReactNode, qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })) {
  return <QueryClientProvider client={qc}>{children}</QueryClientProvider>
}

const row = (over: Partial<IntentRow> = {}) => ({ intent: 'B', sheet_ok: true, sheet_flags: [], ...over }) as IntentRow
const sheet = (over: Partial<ControlSettingsSheet> = {}): ControlSettingsSheet => ({
  chosen: true, error: null, state: 'fresh', intent: 'B', outcome: 'pass', sheet_ok: true, sheet_flag_count: 0,
  chosen_at: 1, job_id: 'job-1', status_counts: { set: 3, ok: 2, flagged: 0, 'not checked': 1, 'needs EMT': 4 },
  files: [{ name: 'control_settings.csv', size: 10 }, { name: 'control_settings.json', size: 20 }], ...over,
})

describe('PickCell', () => {
  it('offers the action on a converged row and picks its intent', async () => {
    const onPick = vi.fn()
    render(<PickCell row={row()} jobId="job-1" sheet={sheet({ chosen: false })} busy={false} onPick={onPick} />)
    await userEvent.click(screen.getByRole('button', { name: 'Pick these control settings' }))
    expect(onPick).toHaveBeenCalledWith('B')
  })

  it('shows nothing on a row with no sheet', () => {
    const { container } = render(<PickCell row={row({ sheet_ok: null, sheet_flags: null })} jobId="job-1"
      sheet={undefined} busy={false} onPick={vi.fn()} />)
    expect(container.innerHTML).toBe('')
  })

  it('marks the picked row of this run, and offers the action again on a newer run', () => {
    const { rerender } = render(<PickCell row={row()} jobId="job-1" sheet={sheet()} busy={false} onPick={vi.fn()} />)
    expect(screen.getByText('Picked')).toBeTruthy()
    expect(screen.queryByRole('button')).toBeNull()
    rerender(<PickCell row={row()} jobId="job-2" sheet={sheet()} busy={false} onPick={vi.fn()} />)
    expect(screen.getByRole('button', { name: 'Pick these control settings' })).toBeTruthy()
  })

  it("names a row's flagged settings", () => {
    render(<PickCell row={row({ sheet_ok: false, sheet_flags: ['a', 'b'] })} jobId="job-1" sheet={undefined}
      busy={false} onPick={vi.fn()} />)
    expect((screen.getByTestId('intent-sheet-flags-B')).textContent).toContain('2 settings flagged')
    expect(screen.getByText('a')).toBeTruthy()
  })
})

describe('useChooseRow', () => {
  function Harness() {
    const pick = useChooseRow('Hub')
    return <><button onClick={() => pick.mutate({ jobId: 'job-1', intent: 'B' })}>pick</button>
      {pick.error ? <p data-testid="intent-pick-error">{pickRefusal(pick.error)}</p> : null}</>
  }

  it('posts the run and intent, and refreshes the pick and the PSS/E listing', async () => {
    api.choose.mockResolvedValue({ intent: 'B' })
    const qc = new QueryClient()
    const spy = vi.spyOn(qc, 'invalidateQueries')
    render(wrap(<Harness />, qc))
    await userEvent.click(screen.getByText('pick'))
    await waitFor(() => expect(api.choose).toHaveBeenCalledWith('Hub', 'job-1', 'B'))
    await waitFor(() => expect(spy).toHaveBeenCalledWith({ queryKey: ['campus-psse', 'Hub'] }))
    expect(spy).toHaveBeenCalledWith({ queryKey: ['campus-control-settings', 'Hub'] })
  })

  it('shows the refusal in the server words', async () => {
    api.choose.mockRejectedValue({ response: { status: 409, data: { detail: 'That comparison is no longer held: run the comparison again, then pick a row.' } } })
    render(wrap(<Harness />))
    await userEvent.click(screen.getByText('pick'))
    expect((await screen.findByTestId('intent-pick-error')).textContent).toBe('Intent comparison: out of date. Run the comparison again.')
  })
})

describe('PickLine', () => {
  it('names the picked intent in the comparison words, and a pick from an earlier run', () => {
    const { rerender } = render(<PickLine sheet={sheet()} jobId="job-1" />)
    const line = () => screen.getByTestId('intent-pick-line').textContent
    expect(line()).toContain('Picked: B. Keep the gensets + MV smoothing BESS. Download the sheet with the PSS/E case ›')
    expect(line()).not.toContain('earlier')
    rerender(<PickLine sheet={sheet()} jobId="job-2" />)
    expect(line()).toContain('from an earlier comparison')
  })
})

describe('ControlSettingsBlock', () => {
  it('a fresh pick shows its counts and downloads each file', async () => {
    const blob = new Blob(['x'])
    api.controlSettingsFile.mockResolvedValue({ blob, state: 'fresh' })
    render(wrap(<ControlSettingsBlock name="Hub" sheet={sheet()} />))
    expect((screen.getByTestId('sheet-counts')).textContent).toContain('3 set · 2 pass · 0 flagged · 1 not checked · 4 need an EMT study')
    expect(screen.queryByTestId('sheet-stale')).toBeNull()
    expect(screen.queryByTestId('sheet-unknown')).toBeNull()
    await userEvent.click(screen.getByRole('button', { name: 'Download control_settings.csv' }))
    expect(api.controlSettingsFile).toHaveBeenCalledWith('Hub', 'control_settings.csv')
    await waitFor(() => expect(dl.downloadBlob).toHaveBeenCalledWith('control_settings.csv', blob))
  })

  it('one sub-cycle item reads "1 needs an EMT study"', () => {
    render(wrap(<ControlSettingsBlock name="Hub" sheet={sheet({ status_counts: { set: 1, 'needs EMT': 1 } })} />))
    expect(screen.getByTestId('sheet-counts').textContent).toBe('1 set · 0 pass · 0 flagged · 0 not checked · 1 needs an EMT study')
  })

  it('a stale pick names the sheet as out of date', () => {
    render(wrap(<ControlSettingsBlock name="Hub" sheet={sheet({ state: 'stale' })} />))
    expect((screen.getByTestId('sheet-stale')).textContent).toBe('The control-settings sheet is out of date: the network or grid code changed since the comparison. Run the comparison again › and pick a row.')
  })

  it('a pick whose compared costs left out the transformer says so', () => {
    render(wrap(<ControlSettingsBlock name="Hub" sheet={sheet({ state: 'stale', state_reason: 'transformer_cost' })} />))
    expect((screen.getByTestId('sheet-stale')).textContent).toBe('The control-settings sheet is out of date: an app update corrected how the comparison sizes the transformer and counts its cost. Run the comparison again › and pick a row.')
  })

  it('an older pick whose costs cannot be checked says so, not that the run was not checked', () => {
    render(wrap(<ControlSettingsBlock name="Hub" sheet={sheet({ state: 'unknown', state_reason: 'transformer_cost' })} />))
    expect((screen.getByTestId('sheet-unknown')).textContent).toBe("Can't tell whether the compared costs include the transformer. Run the comparison again › and pick a row.")
  })

  it('an older pick that counted loads at power factor 1 says so, or that it cannot tell', () => {
    render(wrap(<ControlSettingsBlock name="Hub" sheet={sheet({ state: 'stale', state_reason: 'load_power_factor' })} />))
    expect((screen.getByTestId('sheet-stale')).textContent).toBe('The control-settings sheet is out of date: an app update corrected the reactive power of loads and links without a reactive demand, so the converters and the STATCOM can be too small. Run the comparison again › and pick a row.')
    cleanup()
    render(wrap(<ControlSettingsBlock name="Hub" sheet={sheet({ state: 'unknown', state_reason: 'load_power_factor' })} />))
    expect((screen.getByTestId('sheet-unknown')).textContent).toBe("Can't tell whether the comparison counted the reactive power of all loads and links. Run the comparison again › and pick a row.")
  })

  it('an unknown pick says it was not checked, never fresh', () => {
    render(wrap(<ControlSettingsBlock name="Hub" sheet={sheet({ state: 'unknown' })} />))
    expect((screen.getByTestId('sheet-unknown')).textContent).toContain('Not checked against this run')
  })

  it('a non-pass or flagged pick shows', () => {
    render(wrap(<ControlSettingsBlock name="Hub" sheet={sheet({ outcome: 'fail', sheet_ok: false, sheet_flag_count: 2 })} />))
    expect(screen.getByText('Picked row did not pass its checks')).toBeTruthy()
    expect(screen.getByText('2 settings flagged')).toBeTruthy()
  })

  it('no pick and an unreadable pick say so and offer no download', () => {
    const { rerender } = render(wrap(<ControlSettingsBlock name="Hub" sheet={sheet({ chosen: false, files: [] })} />))
    expect(screen.getByTestId('sheet-none')).toBeTruthy()
    rerender(wrap(<ControlSettingsBlock name="Hub" sheet={sheet({ chosen: false, files: [], error: 'pick the row again' })} />))
    expect((screen.getByTestId('sheet-unreadable')).textContent).toContain('pick the row again')
    expect(screen.queryByTestId('sheet-download-control_settings.csv')).toBeNull()
  })

  it('a refused download shows the server reason', async () => {
    api.controlSettingsFile.mockRejectedValue({ response: { status: 409, data: new Blob([JSON.stringify({ detail: 'pick the row again' })]) } })
    render(wrap(<ControlSettingsBlock name="Hub" sheet={sheet()} />))
    await userEvent.click(screen.getByRole('button', { name: 'Download control_settings.json' }))
    expect((await screen.findByTestId('sheet-download-error')).textContent).toContain('pick the row again')
  })
})

describe('links', () => {
  it('the pick line shows the sheet: Expert the grid-code Results tab, Guided the campus results in place', async () => {
    ui.uiMode = 'expert'
    const { rerender } = render(<PickLine sheet={sheet()} jobId="job-1" />)
    await userEvent.click(screen.getByTestId('intent-pick-sheet-link'))
    expect(ui.requestPanelSection).toHaveBeenCalledWith('campusResults', 'control-settings-sheet')
    expect(nav.showResultsTab).toHaveBeenCalledWith('grid_code', { from: 'Intent comparison' })
    ui.uiMode = 'guided'
    rerender(<PickLine sheet={sheet()} jobId="job-1" />)
    await userEvent.click(screen.getByTestId('intent-pick-sheet-link'))
    expect(nav.openFlowTargetInPlace).toHaveBeenCalledWith(expect.objectContaining({ section: 'results', panel: 'campusResults' }))
  })

  it('no pick and an out-of-date sheet lead back to Intent comparison, Back naming the sheet', async () => {
    ui.uiMode = 'expert'
    const { rerender } = render(wrap(<ControlSettingsBlock name="Hub" sheet={sheet({ chosen: false, files: [] })} />))
    expect(screen.getByTestId('sheet-none').textContent).toBe('No control-settings sheet picked yet. Pick a row in Intent comparison ›')
    await userEvent.click(screen.getByTestId('sheet-pick-link'))
    expect(ui.requestPanelSection).toHaveBeenCalledWith('campusStudy', 'intent-comparison')
    expect(nav.withReturnFrom).toHaveBeenCalledWith(expect.any(Function), 'Control-settings sheet')
    expect(nav.openFlowTarget).toHaveBeenCalledWith(expect.objectContaining({ section: 'scenarios', panel: 'campusStudy' }))
    ui.uiMode = 'guided'
    rerender(wrap(<ControlSettingsBlock name="Hub" sheet={sheet({ state: 'stale' })} />))
    await userEvent.click(screen.getByTestId('sheet-rerun-link'))
    expect(nav.openFlowTargetInPlace).toHaveBeenCalledWith(expect.objectContaining({ panel: 'campusStudy' }))
  })
})
