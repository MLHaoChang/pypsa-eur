import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render as rtlRender, screen } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import type { ReactElement } from 'react'
import { useUIStore } from '../../../store/uiStore'
import { SITE_TEMPLATE } from '../testFixtures'
import { AssumptionsBehindResult, SYNTHETIC_TEXT, assumptionRows } from './AssumptionsBehindResult'
import * as hub from '../useHubData'

vi.mock('../../decision/decisionQueries', () => ({
  dq: { library: (p: string) => ({ queryKey: ['lib', p], retry: false,
    queryFn: async () => ({ load_profiles: [
      { profile_id: 'hospital', label: 'Hospital', source: 's', synthetic: true, note: '' },
      { profile_id: 'metered', label: 'Metered', source: 's', synthetic: false, note: '' }] }) }) },
}))
vi.mock('../useHubData', () => ({ useHubTemplate: vi.fn(), useHubStudy: vi.fn() }))

const run = { key: 'mc_draws', label: 'Simulation runs per check', shown: '500', reason: 'default', value: 500,
  source: 'default', section: 'goal', card: '', component: '', entity: '', field: '' }

function render(ui: ReactElement) {
  return rtlRender(<QueryClientProvider client={new QueryClient()}>{ui}</QueryClientProvider>)
}
const shapeRow = (v: string) => ({ item: 'load shape', value: v, source: 'synthetic' })
function mount(template: unknown, study: unknown) {
  vi.mocked(hub.useHubTemplate).mockReturnValue({ template } as never)
  vi.mocked(hub.useHubStudy).mockReturnValue({ study } as never)
  return render(<AssumptionsBehindResult />)
}
afterEach(cleanup)
beforeEach(() => { useUIStore.setState({ currentProject: 'p' } as never) })

describe('AssumptionsBehindResult', () => {
  it('lists ledger and run-assumed inputs with the synthetic line (same rows as the report)', async () => {
    mount({ ...SITE_TEMPLATE, ledger: [...SITE_TEMPLATE.ledger!, shapeRow('hospital')] }, { status: 'done', assumptions: [run] })
    expect((await screen.findByTestId('results-assumptions-synthetic')).textContent).toBe(SYNTHETIC_TEXT)
    const rows = screen.getAllByTestId('results-assumptions-row')
    expect(rows).toHaveLength(2)
    expect(rows[0].textContent).toContain('Power factor and load damping: PF 0.98')
    expect(rows[1].textContent).toContain('Simulation runs per check: 500')
    expect(rows[1].textContent).toContain('Assumed')
  })
  it('names the fuel store the study leaves out, without an Edit button', () => {
    const store = { key: 'fuel_storage_onsite', label: 'Shared fuel store of d1, d2', value: null, shown: 'not counted',
      source: 'not_modelled', reason: 'A failure of the fuel store on site would stop all these units at once.',
      section: '', card: 'reliability', component: '', entity: '', field: '' }
    mount({ ...SITE_TEMPLATE, ledger: [] }, { status: 'done', assumptions: [store] })
    expect(screen.getByTestId('results-assumptions-row').textContent).toContain('Shared fuel store of d1, d2: not counted')
    expect(screen.queryByTestId('results-assumptions-edit')).toBeNull()
  })
  it('puts what the study leaves out first, so the fold does not hide it', () => {
    const ledger = ['a', 'b', 'c', 'd', 'e', 'f'].map(item => ({ item, value: 1, source: 'assumed' }))
    const store = { ...run, key: 'fuel_storage_onsite', label: 'Shared fuel store of “d1”', shown: 'not counted', source: 'not_modelled' }
    const keys = assumptionRows(ledger, [run, store] as never).map(r => r.key)
    expect(keys).toEqual(['run/fuel_storage_onsite', ...ledger.map(r => `ledger/${r.item}`), `run/${run.key}`])
  })
  it('says so when an older study recorded none', () => {
    mount({ ...SITE_TEMPLATE, ledger: [] }, { status: 'done' })
    expect(screen.getByTestId('results-assumptions-none').textContent).toMatch(/did not record the defaults it assumed\./)
  })
  it('names a label-less row plainly', () => {
    mount({ ...SITE_TEMPLATE, ledger: [{ item: 'discount_rate', value: 0.0700000001, source: 'assumed' }] }, { status: 'done', assumptions: [] })
    const row = screen.getByTestId('results-assumptions-row').textContent ?? ''
    expect(row).toContain('Discount rate: 0.07')
    expect(row).not.toContain('discount_rate')
  })
  it('gates the synthetic line on the load profile being synthetic, not on assumed ledger rows', async () => {
    mount({ ...SITE_TEMPLATE, ledger: [{ item: 'discount_rate', value: 0.07, source: 'assumed' }, shapeRow('metered')] },
      { status: 'done', assumptions: [] })
    await screen.findByTestId('results-assumptions-row')
    await new Promise(r => setTimeout(r, 20))
    expect(screen.queryByTestId('results-assumptions-synthetic')).toBeNull()
    cleanup()
    mount({ ...SITE_TEMPLATE, ledger: [{ item: 'x', value: 1, source: 'entered' }, shapeRow('hospital')] }, { status: 'done', assumptions: [] })
    expect(await screen.findByTestId('results-assumptions-synthetic')).toBeTruthy()
  })
  it('falls back to the ledger-source rule when the profile id is not in the library', async () => {
    mount({ ...SITE_TEMPLATE, ledger: [{ item: 'discount_rate', value: 0.07, source: 'assumed' }, shapeRow('unheard_of')] },
      { status: 'done', assumptions: [] })
    expect(await screen.findByTestId('results-assumptions-synthetic')).toBeTruthy()
    cleanup()
    mount({ ...SITE_TEMPLATE, ledger: [{ item: 'x', value: 1, source: 'entered' }, shapeRow('unheard_of')] },
      { status: 'done', assumptions: [] })
    await screen.findByTestId('results-assumptions-none')
    await new Promise(r => setTimeout(r, 20))
    expect(screen.queryByTestId('results-assumptions-synthetic')).toBeNull()
  })
  it('lists the run assumptions of a project without a template marker, with the library-based synthetic line', async () => {
    mount(null, { status: 'done', assumptions: [run] })
    expect(screen.getByTestId('results-assumptions-row').textContent).toContain('Simulation runs per check: 500')
    expect(await screen.findByTestId('results-assumptions-synthetic')).toBeTruthy()
  })
  it('gives a run row that names its field an Edit link, and a ledger row none', () => {
    const goalRow = { ...run, section: 'loads' }
    const unitRow = { ...run, key: 'pue', label: 'PUE', section: 'loads', component: 'Load', entity: 'it_load', field: 'p_set' }
    mount({ ...SITE_TEMPLATE }, { status: 'done', assumptions: [goalRow, unitRow] })
    const rows = screen.getAllByTestId('results-assumptions-row')
    expect(rows[0].querySelector('[data-testid="results-assumptions-edit"]')).toBeNull()
    expect(rows[1].querySelector('[data-testid="results-assumptions-edit"]')?.textContent).toBe('Edit in Expert ›')
    expect(rows[2].querySelector('[data-testid="results-assumptions-edit"]')?.textContent).toBe('Edit ›')
  })
  it('puts what the study leaves out first, without the word "Assumed"', () => {
    const left = { ...run, key: 'supply_reach', label: 'Supply and loads that no open connection joins',
      shown: 'Supply “wind” is not counted in any time step.', reason: 'read from the connections', source: 'derived', section: 'assets' }
    mount({ ...SITE_TEMPLATE }, { status: 'done', assumptions: [run, left] })
    const rows = screen.getAllByTestId('results-assumptions-row')
    expect(rows).toHaveLength(3)
    expect(rows[0].textContent).toContain('Supply “wind” is not counted in any time step.')
    expect(rows[0].textContent).not.toContain('Assumed')
    expect(rows[2].textContent).toContain('Assumed')
  })
  it('folds after five rows', () => {
    const many = Array.from({ length: 7 }, (_, i) => ({ ...run, key: `k${i}`, label: `L${i}` }))
    mount({ ...SITE_TEMPLATE, ledger: [] }, { status: 'done', assumptions: many })
    expect(screen.getAllByTestId('results-assumptions-row')).toHaveLength(5)
    expect(screen.getByTestId('results-assumptions-toggle').textContent).toBe('▸ (2 more) Show all')
    fireEvent.click(screen.getByTestId('results-assumptions-toggle'))
    expect(screen.getAllByTestId('results-assumptions-row')).toHaveLength(7)
  })
  it('renders when the template arrives after a first empty render (hook order)', () => {
    vi.mocked(hub.useHubTemplate).mockReturnValue({ template: null } as never)
    vi.mocked(hub.useHubStudy).mockReturnValue({ study: null } as never)
    const wrap = (ui: ReactElement) => <QueryClientProvider client={qc}>{ui}</QueryClientProvider>
    const qc = new QueryClient()
    const { rerender } = rtlRender(wrap(<AssumptionsBehindResult />))
    vi.mocked(hub.useHubTemplate).mockReturnValue({ template: SITE_TEMPLATE } as never)
    rerender(wrap(<AssumptionsBehindResult />))
    expect(screen.getByTestId('results-assumptions')).toBeTruthy()
  })
  it('reads a percent ledger value with its unit', () => {
    mount({ ...SITE_TEMPLATE, ledger: [{ item: 'discount_rate', value: 7, unit: '%', source: 'assumed' }] }, { status: 'done', assumptions: [] })
    expect(screen.getByTestId('results-assumptions-row').textContent).toContain('Discount rate: 7 %')
  })
  it('renders nothing without a template', () => {
    mount(null, null)
    expect(screen.queryByTestId('results-assumptions')).toBeNull()
  })
  it('skips stated ledger rows', () => {
    expect(assumptionRows([{ item: 'x', value: 1, source: 'entered' }], [])).toEqual([])
  })

  it('writes a euro ledger value in the one money notation, a loss with its minus', () => {
    const shown = (value: number) =>
      assumptionRows([{ item: 'capex', value, unit: 'EUR', source: 'assumed' }], [])[0].shown
    expect(shown(1234.5)).toBe('€\u00a01.23\u00a0k')
    expect(shown(7_890_000)).toBe('€\u00a07.9\u00a0m')
    expect(shown(-4_550_000)).toBe('-€\u00a04.6\u00a0m')
  })
})
