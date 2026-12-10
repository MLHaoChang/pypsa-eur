// DC 10a slice 2: the pick action of a comparison row and the sheet beside the PSS/E cases. A stale sheet is named,
// an unknown one never reads fresh, and a non-pass or flagged pick shows.
import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import type { ReactNode } from 'react'
import type { ControlSettingsSheet } from '../api/campusElectrical'
import type { IntentRow } from '../api/intentComparison'
import { ControlSettingsBlock, PickCell, PickLine, useChooseRow } from './ControlSettingsSheet'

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
    await userEvent.click(screen.getByRole('button', { name: "Use this row's control settings" }))
    expect(onPick).toHaveBeenCalledWith('B')
  })

  it('shows nothing on a row with no sheet', () => {
    const { container } = render(<PickCell row={row({ sheet_ok: null, sheet_flags: null })} jobId="job-1"
      sheet={undefined} busy={false} onPick={vi.fn()} />)
    expect(container.innerHTML).toBe('')
  })

  it('marks the picked row of this run, and offers the action again on a newer run', () => {
    const { rerender } = render(<PickCell row={row()} jobId="job-1" sheet={sheet()} busy={false} onPick={vi.fn()} />)
    expect(screen.getByText('Control settings picked')).toBeTruthy()
    expect(screen.queryByRole('button')).toBeNull()
    rerender(<PickCell row={row()} jobId="job-2" sheet={sheet()} busy={false} onPick={vi.fn()} />)
    expect(screen.getByRole('button', { name: "Use this row's control settings" })).toBeTruthy()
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
      <PickLine sheet={undefined} error={pick.error} jobId="job-1" /></>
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
    expect((await screen.findByTestId('intent-pick-error')).textContent).toContain('run the comparison again')
  })
})

describe('PickLine', () => {
  it('names the picked intent in the comparison words, and a pick from an earlier run', () => {
    const { rerender } = render(<PickLine sheet={sheet()} error={null} jobId="job-1" />)
    const line = () => screen.getByTestId('intent-pick-line').textContent
    expect(line()).toContain('B. Keep diesel + MV smoothing BESS')
    expect(line()).not.toContain('earlier')
    rerender(<PickLine sheet={sheet()} error={null} jobId="job-2" />)
    expect(line()).toContain('from an earlier comparison')
  })
})

describe('ControlSettingsBlock', () => {
  it('a fresh pick shows its counts and downloads each file', async () => {
    const blob = new Blob(['x'])
    api.controlSettingsFile.mockResolvedValue({ blob, state: 'fresh' })
    render(wrap(<ControlSettingsBlock name="Hub" sheet={sheet()} />))
    expect((screen.getByTestId('sheet-counts')).textContent).toContain('3 set · 2 ok · 0 flagged · 1 not checked · 4 needs EMT')
    expect(screen.queryByTestId('sheet-stale')).toBeNull()
    expect(screen.queryByTestId('sheet-unknown')).toBeNull()
    await userEvent.click(screen.getByRole('button', { name: 'Download control_settings.csv' }))
    expect(api.controlSettingsFile).toHaveBeenCalledWith('Hub', 'control_settings.csv')
    await waitFor(() => expect(dl.downloadBlob).toHaveBeenCalledWith('control_settings.csv', blob))
  })

  it('a stale pick names the sheet as out of date', () => {
    render(wrap(<ControlSettingsBlock name="Hub" sheet={sheet({ state: 'stale' })} />))
    expect((screen.getByTestId('sheet-stale')).textContent).toContain('control_settings.csv and control_settings.json are out of date')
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
    expect(screen.queryByRole('button')).toBeNull()
  })

  it('a refused download shows the server reason', async () => {
    api.controlSettingsFile.mockRejectedValue({ response: { status: 409, data: new Blob([JSON.stringify({ detail: 'pick the row again' })]) } })
    render(wrap(<ControlSettingsBlock name="Hub" sheet={sheet()} />))
    await userEvent.click(screen.getByRole('button', { name: 'Download control_settings.json' }))
    expect((await screen.findByTestId('sheet-download-error')).textContent).toContain('pick the row again')
  })
})
