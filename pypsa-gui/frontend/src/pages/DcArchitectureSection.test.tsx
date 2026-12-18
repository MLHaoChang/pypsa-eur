// DC 05: the power-architecture section shows only on a data-centre project;
// Compare runs in place and shows every architecture with the summary line,
// the price used and the footnote in both modes; a changed spec marks the
// result out of date; Expert adds the price field, the extra columns and the
// loss-chain expander.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, cleanup, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import type { DcArchitectureCompare } from '../api/campusElectrical'
import fixture from '../test/fixtures/dcArchitectureCompare.json'
import DcArchitectureSection, { COOLING_PLANT_LINE, SERVICE_CHIP } from './DcArchitectureSection'

const campus = vi.hoisted(() => ({ compareDcArchitecture: vi.fn() }))
vi.mock('../api/campusElectrical', async () => {
  const real = await vi.importActual<typeof import('../api/campusElectrical')>('../api/campusElectrical')
  return { ...real, campusApi: campus }
})
const results = vi.hoisted(() => ({ getEhTemplate: vi.fn() }))
vi.mock('../api/simulation', () => ({ resultsApi: results }))
const ui = vi.hoisted(() => ({ uiMode: 'expert' as 'expert' | 'guided' }))
vi.mock('../store/uiStore', () => ({ useUIStore: (sel: (s: typeof ui) => unknown) => sel(ui) }))

const data = fixture as unknown as DcArchitectureCompare
const text = (el: HTMLElement) => (el.textContent ?? '').replace(/ /g, ' ')

function renderIt(client = new QueryClient({ defaultOptions: { queries: { retry: false } } })) {
  return { client, ...render(<QueryClientProvider client={client}><DcArchitectureSection name="DC A" /></QueryClientProvider>) }
}

describe('DcArchitectureSection', () => {
  beforeEach(() => { vi.resetAllMocks(); ui.uiMode = 'expert' })
  afterEach(cleanup)

  it.each([
    [['architecture'], 'ac', true],
    [['pue_at_design'], 'ac', false],
    [undefined, undefined, true],
  ])('marks the own architecture from the server\'s assumed list (te 20 S2): %j', async (assumed, architecture, marked) => {
    results.getEhTemplate.mockResolvedValue({ dc_load: { spec: architecture ? { architecture } : {}, assumed } })
    renderIt()
    await screen.findByTestId('dc-architecture-own')
    expect(screen.queryByTestId('dc-architecture-own-assumed') != null).toBe(marked)
    expect(screen.queryByTestId('dc-architecture-assumed-key') != null).toBe(marked)
    if (marked) expect(screen.getByTestId('dc-architecture-own-assumed').closest('[data-state]')?.getAttribute('data-state')).toBe('assumed')
  })

  it('shows nothing on a project without a dc_load', async () => {
    results.getEhTemplate.mockResolvedValue({ id: 'eh_ipp_hybrid' })
    renderIt()
    await waitFor(() => expect(results.getEhTemplate).toHaveBeenCalled())
    expect(screen.queryByTestId('dc-architecture')).toBeNull()
  })

  it('says under the range note when the cooling plant sets the PUE, and not otherwise (DC 13)', async () => {
    const user = userEvent.setup()
    results.getEhTemplate.mockResolvedValue({ dc_load: { spec: { architecture: 'ac' } } })
    campus.compareDcArchitecture.mockResolvedValue({ ...data, cooling_plant_note: 'cooling plant on: …' })
    renderIt()
    await user.click(await screen.findByTestId('dc-architecture-compare'))
    expect(text(await screen.findByTestId('dc-architecture-cooling-note'))).toBe(COOLING_PLANT_LINE)
    const items = [...screen.getByTestId('dc-architecture-range-note').parentElement!.children]
    expect(items.indexOf(screen.getByTestId('dc-architecture-cooling-note')))
      .toBe(items.indexOf(screen.getByTestId('dc-architecture-range-note')) + 1)
    cleanup()
    campus.compareDcArchitecture.mockResolvedValue({ ...data, cooling_plant_note: null })
    renderIt()
    await user.click(await screen.findByTestId('dc-architecture-compare'))
    await screen.findByTestId('dc-architecture-range-note')
    expect(screen.queryByTestId('dc-architecture-cooling-note')).toBeNull()
  })

  it('compares in place in Expert with the price, chips, expander and footnote', async () => {
    const user = userEvent.setup()
    results.getEhTemplate.mockResolvedValue({ dc_load: { spec: { architecture: 'mv_ups' } } })
    campus.compareDcArchitecture.mockResolvedValue(data)
    renderIt()
    expect(text(await screen.findByTestId('dc-architecture-own'))).toBe('MV UPS (stored for this project)')
    await user.type(screen.getByTestId('dc-architecture-price'), '90')
    await user.click(screen.getByTestId('dc-architecture-compare'))
    expect(campus.compareDcArchitecture).toHaveBeenCalledWith('DC A', 90)
    expect(text(await screen.findByTestId('dc-architecture-summary')))
      .toBe(`${data.summary.cheapest_text} · ${data.summary.most_services_text}`)
    for (const v of data.variants) expect(screen.getByTestId(`dc-architecture-row-${v.architecture}`)).toBeTruthy()
    expect(screen.getByText('Efficiency to rack')).toBeTruthy()
    expect(text(screen.getByText(/^NPV vs this project/))).toBe(`NPV vs this project (€ m, ${data.money_year})`)
    expect(text(screen.getByText(/^Capex \(/))).toBe('Capex (€ m)')
    expect(text(screen.getByTestId('dc-architecture-chip-key'))).toContain('a dashed chip needs storage on the DC bus')
    expect(screen.getAllByTestId('dc-architecture-peak-why').map(text))
      .toEqual(['Peak within import limit: unknown, the network has no import connection to check.'])
    expect(screen.getByText('Peak within import limit')).toBeTruthy()
    expect(screen.getAllByTitle(SERVICE_CHIP.voltage_control.full).length).toBeGreaterThan(0)
    // Walkthrough 03: each service verdict names where its services come from.
    const mv = data.variants.find(v => v.architecture === 'mv_ups')!
    expect(text(screen.getByTestId('dc-architecture-voltage_control-mv_ups'))).toBe(mv.verdicts.voltage_control.project_value)
    expect(text(screen.getByTestId('dc-architecture-footnote'))).toBe('A screening estimate, with no solve. Outage proof is in Backup.')
    expect(text(screen.getByTestId('dc-architecture-source'))).toBe(`Source: defaults pack ${data.pack_version}.`)
    expect(text(screen.getByTestId('dc-architecture-price-used'))).toContain('Assumed')
    expect(screen.getAllByText(data.rms_caveat + '.')).toHaveLength(1)
    await user.click(screen.getByLabelText('Loss chain of Solid-state transformer'))
    expect(text(screen.getByTestId('dc-architecture-chain-sst'))).toContain('beyond the PUE boundary')
    expect(screen.getByTestId('dc-architecture').getAttribute('data-complete')).toBe('true')
  })

  it('Guided shows the same summary and price used, without the Expert columns', async () => {
    ui.uiMode = 'guided'
    const user = userEvent.setup()
    results.getEhTemplate.mockResolvedValue({ dc_load: { spec: {} } })
    campus.compareDcArchitecture.mockResolvedValue(data)
    renderIt()
    expect(text(await screen.findByTestId('dc-architecture-own'))).toBe('AC (LV UPS) (stored for this project) Assumed')
    expect(screen.queryByTestId('dc-architecture-price')).toBeNull()
    await user.click(screen.getByTestId('dc-architecture-compare'))
    expect(campus.compareDcArchitecture).toHaveBeenCalledWith('DC A', null)
    expect(text(await screen.findByTestId('dc-architecture-summary'))).toContain('Most grid services')
    expect(text(screen.getByTestId('dc-architecture-price-used'))).toContain('Assumed')
    expect(screen.queryByText('Efficiency to rack')).toBeNull()
    expect(screen.queryByLabelText('Loss chain of Solid-state transformer')).toBeNull()
  })

  it('Guided asks for a price in place when the project has no tariff energy rate', async () => {
    ui.uiMode = 'guided'
    const user = userEvent.setup()
    results.getEhTemplate.mockResolvedValue({ dc_load: { spec: {} } })
    campus.compareDcArchitecture.mockRejectedValueOnce({ response: { status: 422, data: { detail: {
      error_kind: 'dc_architecture_no_energy_price',
      message: "Energy price: the project's tariff has no energy rate. Enter a price per MWh above.",
    } } } })
    campus.compareDcArchitecture.mockResolvedValueOnce(data)
    renderIt()
    await user.click(await screen.findByTestId('dc-architecture-compare'))
    expect(text(await screen.findByTestId('dc-architecture-error'))).toContain('Enter a price per MWh above.')
    await user.type(screen.getByTestId('dc-architecture-price'), '80')
    await user.click(screen.getByTestId('dc-architecture-compare'))
    expect(campus.compareDcArchitecture).toHaveBeenLastCalledWith('DC A', 80)
    expect(text(await screen.findByTestId('dc-architecture-price-used'))).toMatch(/\(entered above\) Assumed/)
  })

  it('Guided keeps the price field hidden after any other refusal', async () => {
    ui.uiMode = 'guided'
    const user = userEvent.setup()
    results.getEhTemplate.mockResolvedValue({ dc_load: { spec: {} } })
    campus.compareDcArchitecture.mockRejectedValue({ response: { status: 422, data: { detail: {
      error_kind: 'dc_architecture_pack_row', message: 'the defaults pack lacks a row',
    } } } })
    renderIt()
    await user.click(await screen.findByTestId('dc-architecture-compare'))
    await screen.findByTestId('dc-architecture-error')
    expect(screen.queryByTestId('dc-architecture-price')).toBeNull()
  })

  it('names how a tariff price is weighted and which year the energy is', async () => {
    const user = userEvent.setup()
    results.getEhTemplate.mockResolvedValue({ dc_load: { spec: {} } })
    campus.compareDcArchitecture.mockResolvedValue({
      ...data, energy_basis: 'the final period, 2035 (full build-out)',
      price: { ...data.price, source: 'tariff t1: energy items', assumed: false, weighting: undefined },
    })
    renderIt()
    await user.click(await screen.findByTestId('dc-architecture-compare'))
    expect(text(await screen.findByTestId('dc-architecture-price-used'))).toContain("per MWh, weighted by this project's facility energy (project tariff); held")
    expect(text(screen.getByTestId('dc-architecture-energy-basis'))).toBe('Energy per year: the final period, 2035 (full build-out).')
    expect(text(screen.getByTestId('dc-architecture-range-note'))).toContain("this project's own chain stays central because its PUE is stated")
  })

  it('reads out of date when the stored spec changes after a compare', async () => {
    const user = userEvent.setup()
    results.getEhTemplate.mockResolvedValue({ dc_load: { spec: { backup: { mode: 'genset' } } } })
    campus.compareDcArchitecture.mockResolvedValue(data)
    const { client } = renderIt()
    await user.click(await screen.findByTestId('dc-architecture-compare'))
    await screen.findByTestId('dc-architecture-result')
    expect(screen.queryByTestId('dc-architecture-stale')).toBeNull()
    results.getEhTemplate.mockResolvedValue({ dc_load: { spec: { backup: { mode: 'hybrid' } } } })
    await client.refetchQueries()
    expect(text(await screen.findByTestId('dc-architecture-stale'))).toContain('The project changed since this comparison. Compare again.')
    expect(text(screen.getByTestId('dc-architecture-stale'))).not.toContain('Out of date:')
    expect(screen.getByTestId('dc-architecture').getAttribute('data-complete')).toBe('false')
  })

  it('shows a refusal in place', async () => {
    const user = userEvent.setup()
    results.getEhTemplate.mockResolvedValue({ dc_load: { spec: {} } })
    campus.compareDcArchitecture.mockRejectedValue({ response: { data: { detail: {
      error_kind: 'dc_architecture_no_energy_price', message: 'Energy price: enter a price per MWh.' } } } })
    renderIt()
    await user.click(await screen.findByTestId('dc-architecture-compare'))
    expect(await screen.findByTestId('dc-architecture-error')).toBeTruthy()
  })
})
