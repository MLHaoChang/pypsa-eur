// DC 13 S2b: the cooling plant's one editing home (section 5) and its results. Pins UX 43 point 7:
// the Guided and Expert field sets, the section-4 PUE disabled with its reason, the results before a
// solve and out of date, and no water tiles on a dry plant.
import type React from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { DcCoolingPlantBlock, DcCoolingPlantResults } from './DcCoolingPlant'
import { DcLoadCard } from './DcLoadCard'
import { COOLING_FIELD, COOLING_TYPE_FIELD, changes, coolingRefusal, parseField, shown } from '../coolingPlantForm'
import { ownerWord } from '../../../catalogue/fieldWords'

const campus = vi.hoisted(() => ({ setDcLoad: vi.fn(), getDcCoolingPlant: vi.fn(), getDcLoad: vi.fn() }))
vi.mock('../../../api/campusElectrical', async () => {
  const real = await vi.importActual<typeof import('../../../api/campusElectrical')>('../../../api/campusElectrical')
  return { ...real, campusApi: campus }
})
const results = vi.hoisted(() => ({ getEhTemplate: vi.fn() }))
vi.mock('../../../api/simulation', () => ({ resultsApi: results }))
const ui = vi.hoisted(() => ({ currentProject: 'Site A' as string | null, readOnly: false, uiMode: 'guided',
  panelSectionRequest: null, clearPanelSectionRequest: () => {}, requestDispatchSolve: () => {} }))
vi.mock('../../../store/uiStore', () => ({ useUIStore: (sel: (s: typeof ui) => unknown) => sel(ui) }))
const nav = vi.hoisted(() => ({ openCoolingPlant: vi.fn(), openCoolingPlantInExpert: vi.fn() }))
vi.mock('../../../layout/flowNavigation', () => nav)
vi.mock('../../../hooks/useProjectRun', () => ({ useProjectRun: () => null }))
const flow = vi.hoisted(() => ({ stale: [] as string[] }))
vi.mock('../../../hooks/useStaleRunKinds', async () => {
  const real = await vi.importActual<typeof import('../../../hooks/useStaleRunKinds')>('../../../hooks/useStaleRunKinds')
  return { ...real, useStaleRunKinds: () => flow.stale }
})
vi.mock('../../../hooks/useOnlyRulesChanged', () => ({ useOnlyRulesChanged: () => false }))
// recharts measures nothing in jsdom; the chart's frame and axis label are what the tests read.
vi.mock('recharts', async () => {
  const real = await vi.importActual<typeof import('recharts')>('recharts')
  return { ...real, ResponsiveContainer: ({ children }: { children: React.ReactElement }) => <div style={{ width: 400, height: 140 }}>{children}</div> }
})

const BASE = { pue_at_design: 1.3, critical_share: 0.75, architecture: 'ac', backup: { mode: 'genset' } }
const period = (over: Record<string, unknown> = {}) => ({
  pue: 1.234, water_m3: 12345.6, water_cost_eur: 24691, wue_l_per_kwh: 1.876, chiller_mw_th: 22,
  assumed: [], type: 'evaporative', water_modelled: true, ...over,
})
const view = (over: Record<string, unknown> = {}, p = period()) => ({
  plant: { pue_hourly: [1.2, null, 1.3], snapshots: ['2030-01-01T00:00', '2030-01-01T01:00', '2030-01-01T02:00'],
    periods: { '2030': p }, notes: [] },
  basis: 'solved', run_state: 'fresh', cooling_plant_note: 'n', ...over,
})

function renderIt(el: React.ReactElement) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(<QueryClientProvider client={client}>{el}</QueryClientProvider>)
}
const withCooling = (cooling: unknown) => {
  results.getEhTemplate.mockResolvedValue({ dc_load: { spec: { ...BASE, cooling } } })
  campus.getDcLoad.mockResolvedValue(dcLoadInputs(!!cooling))
}
/** GET .../dc-load as the Data centre card reads it: with the plant on, PUE is derived from the plant. */
const dcLoadInputs = (plant: boolean) => ({ template: 'eh_dc_hub', inputs: [
  { key: 'phases', label: 'IT load per phase', value: [{ cod: '2030-01-01', it_mw: 36 }], unit: 'MW', source: 'user' },
  { key: 'utilisation', label: 'Workload', value: 'ai_training', unit: null, source: 'user' },
  { key: 'workload_mix', label: 'Workload mix', value: null, unit: null, source: 'user' },
  { key: 'critical_share', label: 'Critical share', value: 0.75, display_value: 75, unit: 'fraction', source: 'user' },
  plant ? { key: 'pue_at_design', label: 'PUE at design', value: null, unit: 'ratio', source: 'cooling plant (derived)', stated_value_unused: 1.3 }
    : { key: 'pue_at_design', label: 'PUE at design', value: 1.3, unit: 'ratio', source: 'user' },
  { key: 'ambient_annual_mean_c', label: 'Ambient mean', value: 10, unit: '°C', source: 'user' },
  { key: 'ambient_seasonal_amplitude_k', label: 'Ambient seasonal swing', value: 8, unit: 'K', source: 'user' },
  { key: 'ambient_diurnal_amplitude_k', label: 'Ambient daily swing', value: 5, unit: 'K', source: 'user' },
] })
const typeSeg = () => within(screen.getByTitle('Cooling'))
const storageSeg = () => within(screen.getByTitle('Chilled-water storage'))

beforeEach(() => {
  vi.clearAllMocks()
  ui.currentProject = 'Site A'
  ui.readOnly = false
  flow.stale = []
  ui.uiMode = 'guided'
  withCooling(undefined)
  campus.setDcLoad.mockResolvedValue({ spec: BASE, series_changed: true })
  campus.getDcCoolingPlant.mockResolvedValue(view())
})
afterEach(() => cleanup())

describe('Guided cooling plant', () => {
  it('is off by default with no fields, and Dry coolers stores the type', async () => {
    renderIt(<DcCoolingPlantBlock />)
    expect((await screen.findByTestId('dc-cooling-plant-fields')).dataset.mode).toBe('off')
    expect(typeSeg().getByRole('button', { name: 'Evaporative (uses water)' })).toBeTruthy()
    expect(screen.queryByTitle('Chilled-water storage')).toBeNull()
    expect(screen.queryByTestId('cooling-results')).toBeNull()
    expect(campus.getDcCoolingPlant).not.toHaveBeenCalled()
    await userEvent.click(typeSeg().getByRole('button', { name: 'Dry coolers' }))
    await waitFor(() => expect(campus.setDcLoad).toHaveBeenCalledWith('Site A', { cooling: { type: 'dry' } }))
  })

  it('turns the plant off with null', async () => {
    withCooling({ type: 'dry' })
    renderIt(<DcCoolingPlantBlock />)
    await screen.findByTitle('Cooling')
    await userEvent.click(typeSeg().getByRole('button', { name: 'Off' }))
    await waitFor(() => expect(campus.setDcLoad).toHaveBeenCalledWith('Site A', { cooling: null }))
  })

  it('shows storage off / on and only its size when on; Guided has no other field', async () => {
    withCooling({ type: 'evaporative', storage_mwh_th: 40, cop_design: 6 })
    renderIt(<DcCoolingPlantBlock />)
    expect(await screen.findByLabelText('Storage size')).toBeTruthy()
    const shownFields = Object.values(COOLING_FIELD).filter(f => screen.queryByLabelText(f.label))
    expect(shownFields.map(f => f.label)).toEqual(['Storage size'])
    await userEvent.click(storageSeg().getByRole('button', { name: 'Off' }))
    // The block is replaced whole: every other stated field is kept.
    await waitFor(() => expect(campus.setDcLoad).toHaveBeenCalledWith('Site A',
      { cooling: { type: 'evaporative', cop_design: 6 } }))
  })

  it('links to its Expert section', async () => {
    withCooling({ type: 'dry' })
    renderIt(<DcCoolingPlantBlock />)
    await userEvent.click(await screen.findByTestId('cooling-open-expert'))
    expect(nav.openCoolingPlantInExpert).toHaveBeenCalled()
  })
})

describe('Expert cooling plant', () => {
  it('shows every field on an evaporative plant with storage, defaults marked assumed', async () => {
    withCooling({ type: 'evaporative', storage_mwh_th: 40 })
    renderIt(<DcCoolingPlantBlock expert />)
    await screen.findByLabelText('Storage size')
    for (const { label } of Object.values(COOLING_FIELD)) expect(screen.getByLabelText(label)).toBeTruthy()
    const chiller = screen.getByLabelText('Chiller capacity') as HTMLInputElement
    expect(chiller.value).toBe('')
    expect(chiller.placeholder).toBe('Auto-sized')
    expect(screen.getByTestId('cooling-assumed-cop_design')).toBeTruthy()
    expect(screen.queryByTestId('cooling-assumed-storage_mwh_th')).toBeNull()
    expect(screen.queryByTestId('cooling-assumed-type')).toBeNull()
    expect(screen.getByTestId('cooling-assumed-key')).toBeTruthy()
  })

  it('leaves the water fields and storage loss off a dry plant without storage', async () => {
    withCooling({ type: 'dry' })
    renderIt(<DcCoolingPlantBlock expert />)
    await screen.findByLabelText('Chiller efficiency (COP)')
    for (const label of ['Water price', 'Water per MWh of heat rejected', 'Storage loss', 'Storage size']) {
      expect(screen.queryByLabelText(label)).toBeNull()
    }
  })

  it('saves the whole block with the change, and names the field in an error', async () => {
    withCooling({ type: 'dry', cop_min: 2.5 })
    renderIt(<DcCoolingPlantBlock expert />)
    const cop = await screen.findByLabelText('Chiller efficiency (COP)')
    await userEvent.clear(cop)
    await userEvent.type(cop, '0')
    expect(screen.getByTestId('cooling-invalid').textContent).toBe('Chiller efficiency (COP): enter a value above 0.')
    expect(screen.getByRole('button', { name: 'Save' }).hasAttribute('disabled')).toBe(true)
    await userEvent.clear(cop)
    await userEvent.type(cop, '5.5')
    await userEvent.click(screen.getByRole('button', { name: 'Save' }))
    await waitFor(() => expect(campus.setDcLoad).toHaveBeenCalledWith('Site A',
      { cooling: { type: 'dry', cop_min: 2.5, cop_design: 5.5 } }))
  })

  it('shows a refusal with the field label', async () => {
    withCooling({ type: 'dry' })
    campus.setDcLoad.mockRejectedValue({ response: { status: 422, data: { detail: {
      error_kind: 'dc_load_invalid', field: 'dc_load.cooling.cop_min', message: 'dc_load.cooling.cop_min: must be above 0' } } } })
    renderIt(<DcCoolingPlantBlock expert />)
    await screen.findByTitle('Cooling')
    await userEvent.click(typeSeg().getByRole('button', { name: 'Evaporative (uses water)' }))
    expect((await screen.findByTestId('cooling-refusal')).textContent).toMatch(/^Lowest COP: /)
  })
})

describe('cooling plant results', () => {
  it('before a solve: one line, no tiles', async () => {
    withCooling({ type: 'evaporative' })
    campus.getDcCoolingPlant.mockResolvedValue(view({ basis: 'unsolved', run_state: null }))
    renderIt(<DcCoolingPlantResults />)
    expect((await screen.findByTestId('cooling-results-before-solve')).textContent)
      .toBe('Run the optimisation to see PUE and water use.')
    expect(screen.queryByTestId('cooling-tile-pue')).toBeNull()
  })

  it('before a solve in Expert: names the run the Out of date button starts there', async () => {
    withCooling({ type: 'evaporative' })
    ui.uiMode = 'expert'
    campus.getDcCoolingPlant.mockResolvedValue(view({ basis: 'unsolved', run_state: null }))
    renderIt(<DcCoolingPlantResults />)
    expect((await screen.findByTestId('cooling-results-before-solve')).textContent)
      .toBe('Run the solve to see PUE and water use.')
    ui.uiMode = 'guided'
  })

  it('after an edit that withheld the figures: the out-of-date sentence, never the not-run line', async () => {
    withCooling({ type: 'evaporative' })
    flow.stale = ['Optimisation']
    campus.getDcCoolingPlant.mockResolvedValue(view({ basis: 'unsolved', run_state: null }))
    renderIt(<DcCoolingPlantResults />)
    expect((await screen.findByTestId('results-out-of-date')).textContent)
      .toContain('Out of date: the inputs changed after the last run. Run again to see the figures.')
    expect(screen.queryByTestId('cooling-results-before-solve')).toBeNull()
    expect(screen.queryByTestId('cooling-tile-pue')).toBeNull()
  })

  it('out of date: the band above the last solve figures', async () => {
    withCooling({ type: 'evaporative' })
    campus.getDcCoolingPlant.mockResolvedValue(view({ run_state: 'out_of_date' }))
    renderIt(<DcCoolingPlantResults />)
    expect((await screen.findByTestId('cooling-results')).dataset.runState).toBe('out_of_date')
    expect(screen.getByText('From the last solve')).toBeTruthy()
    expect(screen.getByTestId('results-out-of-date-band')).toBeTruthy()
    expect(screen.getByTestId('cooling-tile-pue').textContent).toBe('1.23')
  })

  it('not compared: one line above the figures, no out-of-date band; a fresh run has neither', async () => {
    withCooling({ type: 'evaporative' })
    campus.getDcCoolingPlant.mockResolvedValue(view({ run_state: 'not_compared' }))
    const { unmount } = renderIt(<DcCoolingPlantResults />)
    expect((await screen.findByTestId('cooling-results-not-checked')).textContent)
      .toBe('Optimisation results came with the project and were not checked against its inputs. Run to check them.')
    expect(screen.queryByTestId('results-out-of-date-band')).toBeNull()
    expect(screen.getByTestId('cooling-tile-pue').textContent).toBe('1.23')
    unmount()
    campus.getDcCoolingPlant.mockResolvedValue(view())
    renderIt(<DcCoolingPlantResults />)
    await screen.findByTestId('cooling-results')
    expect(screen.queryByTestId('cooling-results-not-checked')).toBeNull()
  })

  it('an evaporative plant shows WUE (2 dp) and water (whole, thousands)', async () => {
    withCooling({ type: 'evaporative' })
    renderIt(<DcCoolingPlantResults />)
    expect((await screen.findByTestId('cooling-tile-wue')).textContent).toBe('1.88')
    expect(screen.getByTestId('cooling-tile-water').textContent).toBe('12,346')
    expect(screen.queryByTestId('results-out-of-date-band')).toBeNull()
    expect(screen.getByTestId('cooling-pue-chart')).toBeTruthy()
    // No water cost until 13b prices it.
    expect(screen.queryByText(/24,691|€/)).toBeNull()
  })

  it('a dry plant shows no water tiles', async () => {
    withCooling({ type: 'dry' })
    campus.getDcCoolingPlant.mockResolvedValue(view({}, period({ type: 'dry', water_modelled: false, water_m3: 0, wue_l_per_kwh: 0 })))
    renderIt(<DcCoolingPlantResults />)
    await screen.findByTestId('cooling-tile-pue')
    expect(screen.queryByTestId('cooling-tile-wue')).toBeNull()
    expect(screen.queryByTestId('cooling-tile-water')).toBeNull()
  })

  it('shows nothing with the plant off', async () => {
    renderIt(<DcCoolingPlantResults />)
    await waitFor(() => expect(results.getEhTemplate).toHaveBeenCalled())
    expect(screen.queryByTestId('cooling-results')).toBeNull()
    expect(campus.getDcCoolingPlant).not.toHaveBeenCalled()
  })
})

describe('section 4 PUE with the plant on', () => {
  it('is disabled, shows the plant PUE and says where it is set', async () => {
    withCooling({ type: 'dry' })
    renderIt(<DcLoadCard />)
    const pue = await screen.findByLabelText('PUE at design') as HTMLInputElement
    expect(pue.disabled).toBe(true)
    await waitFor(() => expect(pue.value).toBe('1.23'))
    const link = screen.getByTestId('dc-pue-set-by-plant')
    expect(link.textContent).toBe('Set by the cooling plant in Assets & sizing ›')
    await userEvent.click(link)
    expect(nav.openCoolingPlant).toHaveBeenCalledWith('Data centre')
  })

  it('marks an unsolved figure as an estimate', async () => {
    withCooling({ type: 'dry', storage_mwh_th: 10 })
    campus.getDcCoolingPlant.mockResolvedValue(view({ basis: 'unsolved (storage not dispatched)', run_state: null }))
    renderIt(<DcLoadCard />)
    expect((await screen.findByTestId('dc-pue-estimate')).textContent)
      .toBe('Estimate before the solve: storage not yet dispatched')
  })

  it('marks the plant PUE out of date when the solve is', async () => {
    withCooling({ type: 'dry' })
    campus.getDcCoolingPlant.mockResolvedValue(view({ run_state: 'out_of_date' }))
    renderIt(<DcLoadCard />)
    expect((await screen.findByTestId('dc-pue-out-of-date')).textContent).toBe('Out of date')
    expect(screen.queryByTestId('dc-pue-estimate')).toBeNull()
  })

  it('says the plant PUE was not checked when no solve recorded its inputs', async () => {
    withCooling({ type: 'dry' })
    campus.getDcCoolingPlant.mockResolvedValue(view({ run_state: 'not_compared' }))
    renderIt(<DcLoadCard />)
    expect((await screen.findByTestId('dc-pue-not-checked')).textContent).toBe('Not checked against the inputs')
    expect(screen.queryByTestId('dc-pue-out-of-date')).toBeNull()
  })

  it('stays editable with the plant off', async () => {
    renderIt(<DcLoadCard />)
    const pue = await screen.findByLabelText('PUE at design') as HTMLInputElement
    expect(pue.disabled).toBe(false)
    expect(screen.queryByTestId('dc-pue-set-by-plant')).toBeNull()
  })
})

describe('coolingPlantForm', () => {
  it('reads storage loss in % and refuses out-of-range values by label', () => {
    expect(shown({}, 'storage_loss_per_h')).toBe('0.5')
    expect(parseField('storage_loss_per_h', '1')).toEqual({ value: 0.01 })
    expect(parseField('storage_loss_per_h', '100')).toEqual({ error: 'Storage loss: enter 0 or more, below 100 %.' })
    expect(parseField('chiller_mw_th', '')).toEqual({ value: null })
    expect(parseField('cop_design', '')).toEqual({ error: 'Chiller efficiency (COP): enter a number.' })
    expect(parseField('water_price_eur_per_m3', '-1')).toEqual({ error: 'Water price: enter 0 or more.' })
  })

  it('takes every label from the catalogue scope dc_cooling', () => {
    for (const [f, { label }] of Object.entries(COOLING_FIELD)) expect(ownerWord(f, 'dc_cooling')).toBe(label)
    expect(ownerWord('type', 'dc_cooling')).toBe(COOLING_TYPE_FIELD)
  })

  it('stores a loss in % without float noise, and a default typed back is no change', () => {
    expect(parseField('storage_loss_per_h', '0.7')).toEqual({ value: 0.007 })
    expect(changes({}, 'cop_design', 5)).toBe(false)
    expect(changes({}, 'cop_design', 5.5)).toBe(true)
    expect(changes({ cop_design: 6 }, 'cop_design', 5)).toBe(true)
    expect(changes({ cop_design: 6 }, 'cop_design', 6)).toBe(false)
  })

  it('names the plant field in a refusal', () => {
    expect(coolingRefusal('dc_load.phases[0].cooling.storage_mwh_th', 'dc_load.phases[0].cooling.storage_mwh_th: too big'))
      .toBe('Storage size: too big')
    expect(coolingRefusal('dc_load.cooling', 'bad')).toBe('Cooling plant: bad')
  })
})
