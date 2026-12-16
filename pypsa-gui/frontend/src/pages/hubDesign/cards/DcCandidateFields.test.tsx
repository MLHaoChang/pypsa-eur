// DC COH 12b: the gas and fuel-cell candidates in the Backup and power card: each row saves through the
// dc-load patch, shows where its cost comes from as visible text, and a refusal opens with the row label.
import type React from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { DcCandidateFields } from './DcSetupFields'

const campus = vi.hoisted(() => ({ setDcLoad: vi.fn(), getDcLoad: vi.fn() }))
vi.mock('../../../api/campusElectrical', async () => {
  const real = await vi.importActual<typeof import('../../../api/campusElectrical')>('../../../api/campusElectrical')
  return { ...real, campusApi: campus }
})
const results = vi.hoisted(() => ({ getEhTemplate: vi.fn() }))
vi.mock('../../../api/simulation', () => ({ resultsApi: results }))
const ui = vi.hoisted(() => ({ currentProject: 'Site A' as string | null, readOnly: false }))
vi.mock('../../../store/uiStore', () => ({ useUIStore: (sel: (s: typeof ui) => unknown) => sel(ui) }))

const SRC = (text: string, illustrative = false) => ({ text, illustrative })
const CANDIDATES = {
  ccgt: { value: false, assumed: true, cost_source: SRC('Defaults pack 2026-12-07 · Combined-cycle gas turbine (CCGT) overnight cost · Danish Energy Agency (2026)') },
  scgt: { value: true, assumed: false, cost_source: SRC('Defaults pack 2026-12-07 · Simple-cycle gas turbine overnight cost · Danish Energy Agency (2026)') },
  fuel_cell: { value: 'sofc', assumed: false, cost_source: SRC('Defaults pack 2026-12-07 · Solid-oxide fuel cell (SOFC, natural gas) stack overnight cost · Danish Energy Agency (2026)', true) },
}

function renderIt(el: React.ReactElement) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(<QueryClientProvider client={client}>{el}</QueryClientProvider>)
}

beforeEach(() => {
  vi.clearAllMocks()
  ui.currentProject = 'Site A'
  ui.readOnly = false
  campus.getDcLoad.mockResolvedValue({ template: 'eh_datacenter', inputs: [], candidates: CANDIDATES })
  campus.setDcLoad.mockResolvedValue({})
  results.getEhTemplate.mockResolvedValue({ dc_load: { spec: {} } })
})
afterEach(cleanup)

describe('DcCandidateFields', () => {
  it('shows each candidate with its cost source as visible text', async () => {
    renderIt(<DcCandidateFields />)
    expect(await screen.findByText('Candidates')).toBeTruthy()
    expect((screen.getByLabelText('Combined-cycle gas turbine (CCGT)') as HTMLInputElement).checked).toBe(false)
    expect((screen.getByLabelText('Open-cycle gas turbine (OCGT)') as HTMLInputElement).checked).toBe(true)
    expect((screen.getByLabelText('Fuel cell') as HTMLSelectElement).value).toBe('sofc')
    expect(screen.getByTestId('dc-candidate-ccgt-source').textContent).toBe(
      'Cost source: Defaults pack 2026-12-07 · Combined-cycle gas turbine (CCGT) overnight cost · Danish Energy Agency (2026) · Assumed')
    expect(screen.getByTestId('dc-candidate-fuel_cell-source').textContent).toMatch(/· Assumed · illustrative$/)
    expect(screen.getByTestId('dc-candidate-fuel_cell-source').textContent).not.toContain(';')
  })

  it('saves each change through the dc-load patch, off as null', async () => {
    renderIt(<DcCandidateFields />)
    await userEvent.click(await screen.findByLabelText('Combined-cycle gas turbine (CCGT)'))
    await waitFor(() => expect(campus.setDcLoad).toHaveBeenCalledWith('Site A', { ccgt_candidate: true }))
    await userEvent.click(screen.getByLabelText('Open-cycle gas turbine (OCGT)'))
    await waitFor(() => expect(campus.setDcLoad).toHaveBeenCalledWith('Site A', { scgt_candidate: null }))
    await userEvent.selectOptions(screen.getByLabelText('Fuel cell'), 'pem')
    await waitFor(() => expect(campus.setDcLoad).toHaveBeenCalledWith('Site A', { fuel_cell_candidate: 'pem' }))
    await userEvent.selectOptions(screen.getByLabelText('Fuel cell'), '')
    await waitFor(() => expect(campus.setDcLoad).toHaveBeenCalledWith('Site A', { fuel_cell_candidate: null }))
  })

  it('disables the controls and says so while a save is in flight', async () => {
    let finish: (v: unknown) => void = () => {}
    campus.setDcLoad.mockReturnValue(new Promise(r => { finish = r }))
    renderIt(<DcCandidateFields />)
    await userEvent.click(await screen.findByLabelText('Combined-cycle gas turbine (CCGT)'))
    expect((await screen.findByTestId('dc-candidate-saving')).textContent).toBe('Saving the change…')
    expect((screen.getByLabelText('Fuel cell') as HTMLSelectElement).disabled).toBe(true)
    finish({})
    await waitFor(() => expect(screen.queryByTestId('dc-candidate-saving')).toBeNull())
  })

  it('opens a refusal with the row label, never the engine key', async () => {
    campus.setDcLoad.mockRejectedValue({ response: { data: { detail: {
      error_kind: 'dc_candidate_pack', field: 'dc_load.ccgt_candidate',
      message: 'Combined-cycle gas turbine (CCGT): this project’s costs come from defaults pack 2026-10-05' } } } })
    renderIt(<DcCandidateFields />)
    await userEvent.click(await screen.findByLabelText('Combined-cycle gas turbine (CCGT)'))
    const alert = await screen.findByTestId('dc-candidate-refusal')
    expect(alert.textContent).toMatch(/^Combined-cycle gas turbine \(CCGT\): /)
    expect(alert.textContent).not.toContain('dc_load')
  })

  it('opens a refusal without a field with the label of the row just changed', async () => {
    campus.setDcLoad.mockRejectedValue({ response: { data: { detail: {
      error_kind: 'dc_load_write_failed', message: 'The change could not be saved. Nothing changed; try again.' } } } })
    renderIt(<DcCandidateFields />)
    await userEvent.selectOptions(await screen.findByLabelText('Fuel cell'), 'pem')
    expect((await screen.findByTestId('dc-candidate-refusal')).textContent).toMatch(/^Fuel cell: The change could not be saved/)
  })

  it('marks a candidate the template left off as assumed, beside its control', async () => {
    renderIt(<DcCandidateFields />)
    expect(await screen.findByTestId('dc-assumed-ccgt')).toBeTruthy()
    expect(screen.queryByTestId('dc-assumed-scgt')).toBeNull()
    expect(screen.queryByTestId('dc-assumed-fuel_cell')).toBeNull()
  })

  it('disables the block with its reason on a project priced from another pack', async () => {
    const reason = 'This project\u2019s costs come from defaults pack 2026-10-05. Candidates are priced from defaults pack 2026-12-07 only. Create a new project to study one.'
    campus.getDcLoad.mockResolvedValue({ template: 'eh_datacenter', inputs: [], candidates: CANDIDATES,
      candidate_pack: { project: '2026-10-05', current: '2026-12-07', usable: false, reason } })
    renderIt(<DcCandidateFields />)
    expect((await screen.findByTestId('dc-candidate-blocked')).textContent).toBe(reason)
    expect((screen.getByLabelText('Combined-cycle gas turbine (CCGT)') as HTMLInputElement).disabled).toBe(true)
    expect((screen.getByLabelText('Fuel cell') as HTMLSelectElement).disabled).toBe(true)
  })

  it('is read-only on a read-only project', async () => {
    ui.readOnly = true
    renderIt(<DcCandidateFields />)
    expect((await screen.findByLabelText('Combined-cycle gas turbine (CCGT)') as HTMLInputElement).disabled).toBe(true)
    expect((screen.getByLabelText('Fuel cell') as HTMLSelectElement).disabled).toBe(true)
  })

  it('says it is loading, then shows the candidates', async () => {
    renderIt(<DcCandidateFields />)
    expect(screen.getByTestId('dc-candidate-loading').textContent).toBe('Loading the candidates…')
    expect(await screen.findByText('Candidates')).toBeTruthy()
  })

  it('shows a load failure with a retry that reads again', async () => {
    campus.getDcLoad.mockRejectedValueOnce(new Error('down'))
    renderIt(<DcCandidateFields />)
    expect((await screen.findByTestId('dc-candidate-load-error')).textContent).toMatch(/could not be loaded/)
    await userEvent.click(screen.getByRole('button', { name: 'Retry' }))
    expect(await screen.findByText('Candidates')).toBeTruthy()
    expect(campus.getDcLoad).toHaveBeenCalledTimes(2)
  })

  it('blocks a project that is not open, with the reason', async () => {
    campus.getDcLoad.mockResolvedValue({ template: 'eh_datacenter', inputs: [], candidates: CANDIDATES,
      candidate_pack: { project: null, current: '2026-12-07', usable: false, reason: 'Open the project to change its candidates.' } })
    renderIt(<DcCandidateFields />)
    expect((await screen.findByTestId('dc-candidate-blocked')).textContent).toBe('Open the project to change its candidates.')
    expect((screen.getByLabelText('Combined-cycle gas turbine (CCGT)') as HTMLInputElement).disabled).toBe(true)
  })

  it('drops a refusal when the project changes', async () => {
    campus.setDcLoad.mockRejectedValue({ response: { data: { detail: { error_kind: 'dc_load_write_failed', message: 'The change could not be saved.' } } } })
    const view = renderIt(<DcCandidateFields />)
    await userEvent.click(await screen.findByLabelText('Combined-cycle gas turbine (CCGT)'))
    expect(await screen.findByTestId('dc-candidate-refusal')).toBeTruthy()
    ui.currentProject = 'Site B'
    view.rerender(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}><DcCandidateFields /></QueryClientProvider>)
    await screen.findByText('Candidates')
    expect(screen.queryByTestId('dc-candidate-refusal')).toBeNull()
  })
})
