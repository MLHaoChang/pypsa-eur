// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, cleanup, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import type { PsseBundles } from '../api/campusElectrical'
import { CampusPsseSection } from './CampusElectricalPanel'

const store = vi.hoisted(() => ({ currentProject: 'Hub A' as string | null, uiMode: 'expert' as 'guided' | 'expert' }))
vi.mock('../store/uiStore', () => ({
  useUIStore: Object.assign((sel: (s: { currentProject: string | null; uiMode: string }) => unknown) => sel({ currentProject: store.currentProject, uiMode: store.uiMode }), { subscribe: () => () => {} }),
}))
const api = vi.hoisted(() => ({ psse: vi.fn(), psseZip: vi.fn(), judgment: vi.fn(async () => ({ has_judgment: false })), uploadEmtResults: vi.fn(), judgeEmtPack: vi.fn() }))
vi.mock('../api/campusElectrical', async () => {
  const real = await vi.importActual<typeof import('../api/campusElectrical')>('../api/campusElectrical')
  return { ...real, campusApi: api }
})

const listing = (over: Partial<PsseBundles> = {}): PsseBundles => ({
  has_run: true, stale: false, run_at: '2026-11-24T08:00:00+00:00', skipped: null, error: null,
  control_settings: { chosen: false, error: null, state: 'unknown', intent: null, outcome: null, sheet_ok: null,
    sheet_flag_count: null, chosen_at: null, job_id: null, status_counts: {}, files: [] },
  bundles: [{ name: 'case_p2030_h12', period: 2030, hour: 12, size: 4096,
    files: [{ name: 'case.raw', size: 2048 }, { name: 'case.dyr', size: 2048 }] }],
  ...over,
})

function renderSection() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(<QueryClientProvider client={client}><CampusPsseSection name="Hub A" /></QueryClientProvider>)
}

beforeEach(() => { vi.clearAllMocks(); store.uiMode = 'expert' })
afterEach(() => cleanup())

describe('the PSS/E case section of the grid-code results', () => {
  it('offers Download PSS/E case per bundle and saves the zip', async () => {
    api.psse.mockResolvedValue(listing())
    api.psseZip.mockResolvedValue({ blob: new Blob(['PK']), stale: false })
    URL.createObjectURL = vi.fn(() => 'blob:x')
    URL.revokeObjectURL = vi.fn()
    const saved: string[] = []
    const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) { saved.push(this.download) })
    renderSection()
    await userEvent.click(await screen.findByRole('button', { name: /^Download PSS\/E case/ }))
    await waitFor(() => expect(api.psseZip).toHaveBeenCalledWith('Hub A', 'case_p2030_h12'))
    expect(saved).toEqual(['case_p2030_h12_psse.zip'])
    click.mockRestore()
    expect(screen.queryByTestId('psse-stale')).toBeNull()
    expect(screen.getByText(/Period 2030, hour 12/)).toBeTruthy()
    expect(screen.getByText(/From the run of 2026-11-24 08:00 UTC/)).toBeTruthy()
  })

  it('says a bundle from a run older than the last edit is stale', async () => {
    api.psse.mockResolvedValue(listing({ stale: true }))
    renderSection()
    expect((await screen.findByTestId('psse-stale')).textContent).toMatch(/out of date/)
  })

  it('has no button and names what to run when there is no run', async () => {
    api.psse.mockResolvedValue(listing({ has_run: false, bundles: [], run_at: null }))
    renderSection()
    expect((await screen.findByTestId('psse-none')).textContent).toMatch(/Run the study in the Grid study panel/)
    expect(screen.queryByRole('button', { name: /^Download PSS\/E case/ })).toBeNull()
  })

  it('shows why a run wrote none, in place of the button', async () => {
    api.psse.mockResolvedValue(listing({ bundles: [], skipped: 'no island critical hours in this run' }))
    renderSection()
    expect((await screen.findByTestId('psse-skipped')).textContent).toMatch(/no island critical hours/)
    expect(screen.queryByRole('button', { name: /^Download PSS\/E case/ })).toBeNull()
  })

  it('shows a write error in place of the button', async () => {
    api.psse.mockResolvedValue(listing({ bundles: [], error: 'disk full' }))
    renderSection()
    const text = (await screen.findByTestId('psse-write-error')).textContent
    expect(text).toMatch(/could not write the PSS\/E cases/)
    expect(text).not.toMatch(/disk full/)               // the raw error stays out of the screen
    expect(screen.queryByRole('button', { name: /^Download PSS\/E case/ })).toBeNull()
  })

  it('says when the download fails', async () => {
    api.psse.mockResolvedValue(listing())
    api.psseZip.mockRejectedValue(new Error('network down'))
    renderSection()
    await userEvent.click(await screen.findByRole('button', { name: /^Download PSS\/E case/ }))
    const text = (await screen.findByTestId('psse-download-error')).textContent
    expect(text).toBe('The PSS/E case could not be downloaded. Try again.')
    expect(text).not.toMatch(/network down/)               // the raw request text stays off the screen
  })

  it('says in plain words when the list cannot be loaded', async () => {
    api.psse.mockRejectedValue(new Error('Request failed with status code 500'))
    renderSection()
    const text = (await screen.findByTestId('psse-error')).textContent
    expect(text).toBe('The PSS/E cases could not be loaded. Reload the page to try again.')
    expect(text).not.toMatch(/status code/)
  })
})

// DC 48: the per-unit model assignment of each case.
const ROWS = [
  { unit_id: 'GRID', kind: 'grid', records: 'GENCLS', status: 'modelled', note: 'infinite bus' },
  { unit_id: 'GT1', kind: 'gas', records: 'GENROU GGOV1 ESST4B IEEEST', status: 'placeholder', note: 'typical or assumed values: GGOV1 3' },
  { unit_id: 'BESS1', kind: 'battery', records: '', status: 'pending', note: 'REGFM_A1: record pending' },
  { unit_id: 'SC1', kind: 'compensator', records: '', status: 'missing', note: 'no dynamic record' },
  { unit_id: 'X1', kind: 'gas', records: '', status: 'someday', note: '' },
]
const withRows = (assignment: unknown) => listing({ bundles: [{ name: 'case_p2030_h12', period: 2030, hour: 12, size: 1,
  files: [{ name: 'case.raw', size: 1 }], assignment: assignment as never }] })

describe('the model assignment of a PSS/E case (DC 48)', () => {
  it('Expert lists every unit with its records and status, an unknown status as written', async () => {
    api.psse.mockResolvedValue(withRows(ROWS))
    renderSection()
    const table = await screen.findByTestId('model-assignment-expert')
    expect(table.querySelector('summary')!.textContent).toMatch(/5 units · 1 modelled, 1 placeholder, 1 pending, 1 no model, 1 someday/)
    expect(screen.getByTestId('model-assignment-row-GT1').textContent).toMatch(/GENROU GGOV1 ESST4B IEEEST.*placeholder/)
    expect(screen.getByTestId('model-assignment-row-BESS1').textContent).toMatch(/—.*pending.*REGFM_A1/)
    expect(screen.getByTestId('model-assignment-row-X1').textContent).toMatch(/someday/)
    expect(screen.queryByTestId('model-assignment-guided')).toBeNull()
    // the grid's own equivalent is not a campus unit: nothing campus-side is fully sourced
    expect(screen.getByTestId('model-assignment-honest').textContent).toMatch(/No campus unit has a model with every value sourced/)
  })

  it('Guided groups the units by status in plain words', async () => {
    store.uiMode = 'guided'
    api.psse.mockResolvedValue(withRows(ROWS))
    renderSection()
    await screen.findByTestId('model-assignment-guided')
    expect(screen.getByTestId('model-assignment-group-modelled').textContent).toBe('Modelled, every value sourced: the grid connection')
    expect(screen.getByTestId('model-assignment-group-placeholder').textContent).toMatch(/^Typical or assumed values.*: GT1$/)
    expect(screen.getByTestId('model-assignment-group-pending').textContent).toBe('Model named, record not written yet: BESS1')
    expect(screen.getByTestId('model-assignment-group-missing').textContent).toBe('No dynamic model: SC1')
    expect(screen.getByTestId('model-assignment-group-someday').textContent).toBe('someday: X1')
    expect(screen.queryByTestId('model-assignment-expert')).toBeNull()
    expect(screen.getByTestId('model-assignment-honest')).toBeTruthy()
  })

  it('drops the no-sourced-unit line once a campus unit is modelled', async () => {
    api.psse.mockResolvedValue(withRows([...ROWS, { unit_id: 'GT2', kind: 'gas', records: 'GENROU', status: 'modelled', note: '' }]))
    renderSection()
    await screen.findByTestId('model-assignment-expert')
    expect(screen.queryByTestId('model-assignment-honest')).toBeNull()
  })

  it('says a case from an older run has no list, and shows nothing when the field is absent', async () => {
    api.psse.mockResolvedValue(withRows(null))
    renderSection()
    expect((await screen.findByTestId('model-assignment-none')).textContent).toMatch(/older run/)
    cleanup()
    api.psse.mockResolvedValue(listing())
    renderSection()
    await screen.findByTestId('psse-bundle-case_p2030_h12')
    expect(screen.queryByTestId('model-assignment-none')).toBeNull()
    expect(screen.queryByTestId('model-assignment-expert')).toBeNull()
  })
})
