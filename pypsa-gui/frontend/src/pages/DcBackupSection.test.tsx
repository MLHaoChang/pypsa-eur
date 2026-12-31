// DC 03: the backup section shows only on a data-centre project; a mode click
// stores it and a refusal is shown under the control with the mode unchanged;
// the assessment shows both legs' verdicts, the sizing and the cost delta.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, cleanup, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import type { DcBackupAssessment } from '../api/campusElectrical'
import DcBackupSection, { BACKUP_MODE_FIELD, MODE_LABEL } from './DcBackupSection'

const campus = vi.hoisted(() => ({ setDcBackup: vi.fn(), assessDcBackup: vi.fn() }))
vi.mock('../api/campusElectrical', async () => {
  const real = await vi.importActual<typeof import('../api/campusElectrical')>('../api/campusElectrical')
  return { ...real, campusApi: campus }
})
const results = vi.hoisted(() => ({ getEhTemplate: vi.fn() }))
vi.mock('../api/simulation', () => ({ resultsApi: results }))
const reserves = vi.hoisted(() => ({ get: vi.fn() }))
vi.mock('../api/reserves', async () => {
  const real = await vi.importActual<typeof import('../api/reserves')>('../api/reserves')
  return { ...real, reservesApi: reserves }
})
const nav = vi.hoisted(() => ({ showResultsTab: vi.fn(), openBackupInputs: vi.fn() }))
vi.mock('../layout/flowNavigation', () => nav)
const ui = vi.hoisted(() => ({ uiMode: 'expert' as 'expert' | 'guided' }))
vi.mock('../store/uiStore', () => ({ useUIStore: (sel: (s: typeof ui) => unknown) => sel(ui) }))

const meta = (mode?: string) => ({ id: 'eh_datacenter', dc_load: { spec: mode ? { backup: { mode } } : {} } })
const proof = (verdict: 'pass' | 'fail' | 'not_shown', reason: string | null = null) => ({
  verdict, reason, strings_in_service: 7, window_unserved_mwh: verdict === 'fail' ? 3.2 : 0, on_grid_unserved_mwh: 0,
})
const assessment = (over: Partial<DcBackupAssessment> = {}): DcBackupAssessment => ({
  mode: 'bess', verdict: 'pass',
  window: { first: '2030-01-14 18:00:00', hours: 4, snapshots: 4, energy_mwh: 110.4 },
  sizing: { strings_n: 7, strings: 7, string_mw: 5, redundancy: 'N+1', e_mwh: 145.8, e_usable_mwh_per_string: 16, shortfall_mw: 27.6,
    critical_peak_mw: 27.6, firm_genset_mw: 0 },
  proofs: { genset: proof('pass'), bess: proof('pass') },
  cost: { years: 20, discount_rate: 0.07, currency: 'EUR', money_year: 2025, delta: -1_250_000,
    npv_genset: 9e6, npv_chosen: 7.75e6,
    lines: [{ leg: 'bess', line: 'power_capex_and_repurchase', unit: 'EUR', npv: 3e6 }],
    inputs: [{ key: 'run_hours_per_year', value: 50, unit: 'h/year', assumed: true },
      { key: 'heat_rate', value: 2.8, unit: 'MWh_th/MWh_e', assumed: true },
      { key: 'retention', value: 0.912345678, unit: 'per unit', assumed: true }] },
  notes: [], built: { mode: 'genset', notes: [] },
  basis: { network_saved_at: '2026-11-06T01:00:00+00:00', network_sha256: 'abc', not_reproduced: ['x'] }, ...over,
})

const text = (el: HTMLElement) => (el.textContent ?? '').replace(/\u00a0/g, ' ')

function renderIt() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(<QueryClientProvider client={client}><DcBackupSection name="DC A" /></QueryClientProvider>)
  return client
}

describe('DcBackupSection', () => {
  beforeEach(() => { vi.resetAllMocks(); ui.uiMode = 'expert'; reserves.get.mockResolvedValue(null) })
  afterEach(cleanup)

  it('shows nothing on a project without a dc_load', async () => {
    results.getEhTemplate.mockResolvedValue({ id: 'eh_ipp_hybrid' })
    renderIt()
    await waitFor(() => expect(results.getEhTemplate).toHaveBeenCalled())
    expect(screen.queryByTestId('dc-backup')).toBeNull()
  })

  it('shows the stored mode read-only with a link to its one editor (COH 16)', async () => {
    const user = userEvent.setup()
    results.getEhTemplate.mockResolvedValue(meta('bess'))
    renderIt()
    expect(text(await screen.findByTestId('dc-backup-mode-readonly'))).toContain(`${BACKUP_MODE_FIELD}: ${MODE_LABEL.bess}`)
    expect(screen.getByTestId('dc-backup-mode').getAttribute('data-mode')).toBe('bess')
    expect(screen.queryByRole('button', { name: MODE_LABEL.hybrid })).toBeNull()
    await user.click(screen.getByTestId('dc-backup-mode-open'))
    expect(nav.openBackupInputs).toHaveBeenCalledWith('Grid study')
  })
  it('shows both verdicts, the sizing and a saving', async () => {
    const user = userEvent.setup()
    results.getEhTemplate.mockResolvedValue(meta('bess'))
    campus.assessDcBackup.mockResolvedValue(assessment({ proofs: {
      genset: proof('pass'), bess: proof('not_shown', 'the unserved energy could not be read') } }))
    renderIt()
    await user.click(await screen.findByTestId('dc-backup-assess'))
    await screen.findByTestId('dc-backup-result')
    expect((screen.getByTestId('dc-backup-proof-genset')).textContent).toContain('Pass')
    expect((screen.getByTestId('dc-backup-proof-bess')).textContent).toContain('could not be read')
    expect(text(screen.getByTestId('dc-backup-proof-bess'))).toContain(': the unserved')
    expect(text(screen.getByTestId('dc-backup-sizing'))).toContain('7 strings of 5 MW (one spare string)')
    expect(text(screen.getByTestId('dc-backup-cost'))).toContain('Cost over 20 years vs gensets: saves € 1.3 m')
    expect(text(screen.getByTestId('dc-backup-cost'))).not.toMatch(/[+−-]€/)
    const assumedLine = text(screen.getByTestId('dc-backup-assumed'))
    expect(assumedLine).toContain('Genset run hours: 50 h a year assumed')
    expect(assumedLine).toContain('Heat rate: 2.8 MWh fuel per MWh assumed')
    expect(assumedLine).toContain('Capacity kept at end of horizon: 91.2 % assumed')
    expect(assumedLine).not.toMatch(/_/)
    expect(screen.getByTestId('dc-backup-lines').textContent).toContain('Power capex and repurchase')
    expect(text(screen.getByTestId('dc-backup-sizing'))).toContain('112 MWh usable')
    expect(text(screen.getByTestId('dc-backup-basis'))).toContain('2026-11-06 01:00 UTC')
  })

  it('names the gensets each row was tested without, and what is assumed about them', async () => {
    const user = userEvent.setup()
    results.getEhTemplate.mockResolvedValue(meta('hybrid'))
    const note = 'genset_new has no unit size, so it counts as one genset.'
    campus.assessDcBackup.mockResolvedValue(assessment({ mode: 'hybrid', proofs: {
      genset: { ...proof('pass'), genset_fleet_mw: 60, genset_in_service_mw: 30,
        gensets_out: [{ name: 'genset_1', mw: 10, units: 1 }, { name: 'genset_new', mw: 20, units: 2 }], gensets_out_notes: [note] },
      hybrid: { ...proof('pass'), genset_fleet_mw: 40, genset_in_service_mw: 40, gensets_out: [], gensets_out_notes: [note] } } }))
    renderIt()
    await user.click(await screen.findByTestId('dc-backup-assess'))
    const words = text(await screen.findByTestId('dc-backup-gensets-out'))
    expect(words).toContain('Gensets: tested without genset_1 (10 MW), genset_new (2 units, 20 MW), 30 MW of gensets left.')
    expect(words.split(note)).toHaveLength(2) // once, though both rows say it
    expect(words).toContain('Hybrid: tested with every genset, 40 MW of gensets left.')
  })

  it('names five gensets at most, and says it once when both rows left out the same', async () => {
    const user = userEvent.setup()
    results.getEhTemplate.mockResolvedValue(meta('hybrid'))
    const out = Array.from({ length: 10 }, (_, i) => ({ name: `genset_${i + 1}`, mw: 10, units: 1 }))
    const row = { ...proof('pass'), genset_fleet_mw: 200, genset_in_service_mw: 100, gensets_out: out, gensets_out_notes: [] }
    campus.assessDcBackup.mockResolvedValue(assessment({ mode: 'hybrid', proofs: { genset: row, hybrid: { ...row, verdict: 'fail' } } }))
    renderIt()
    await user.click(await screen.findByTestId('dc-backup-assess'))
    expect(text(await screen.findByTestId('dc-backup-gensets-out'))).toBe('Both tested without genset_1 (10 MW), genset_2 (10 MW), '
      + 'genset_3 (10 MW), genset_4 (10 MW), genset_5 (10 MW) and 5 more, 100 MW of gensets left.')
  })

  it('says nothing about spare gensets on a row that has none or was not shown', async () => {
    const user = userEvent.setup()
    results.getEhTemplate.mockResolvedValue(meta('bess'))
    campus.assessDcBackup.mockResolvedValue(assessment({ proofs: {
      genset: { ...proof('not_shown', 'no size'), genset_fleet_mw: 40, genset_in_service_mw: 30, gensets_out: [{ name: 'genset_1', mw: 10, units: 1 }] },
      bess: { ...proof('pass'), genset_fleet_mw: 0, genset_in_service_mw: 0, gensets_out: [], gensets_out_notes: [] } } }))
    renderIt()
    await user.click(await screen.findByTestId('dc-backup-assess'))
    expect(text(await screen.findByTestId('dc-backup-gensets-out'))).toBe('')
  })

  it('shows the hybrid shortfall window beside the critical one, and the kept gensets line', async () => {
    const user = userEvent.setup()
    results.getEhTemplate.mockResolvedValue(meta('hybrid'))
    const crit = { first: '2030-01-14 18:00', hours: 4, snapshots: 4, energy_mwh: 204.4 }
    const short = { first: '2030-01-15 02:00', hours: 4, snapshots: 4, energy_mwh: 12.5 }
    const base = assessment()
    campus.assessDcBackup.mockResolvedValue(assessment({
      mode: 'hybrid', window: short, windows: { critical: crit, shortfall: short },
      proofs: { genset: proof('pass'), hybrid: proof('pass') },
      cost: { ...base.cost, lines: [{ leg: 'hybrid_genset', line: 'fom', unit: 'EUR', npv: 1e5 }] } }))
    renderIt()
    await user.click(await screen.findByTestId('dc-backup-assess'))
    const res = await screen.findByTestId('dc-backup-result')
    expect(text(res)).toContain('outage window from 2030-01-14 18:00, 204 MWh critical energy')
    expect(text(screen.getByTestId('dc-backup-shortfall-window')))
      .toContain('window from 2030-01-15 02:00, 12.5 MWh above the firm gensets')
    expect(screen.getByTestId('dc-backup-lines').textContent).toContain('Gensets kept')
  })

  it.each(['bess', 'hybrid'] as const)('assesses a project created with %s and says how (DC walkthrough 01)', async built => {
    const user = userEvent.setup()
    results.getEhTemplate.mockResolvedValue({ ...meta(built), dc_load: { spec: { backup: { mode: built } }, network_backup_mode: built } })
    campus.assessDcBackup.mockResolvedValue(assessment({ mode: built, built: { mode: built,
      notes: ['The project\'s 7 built strings are not assessed as built.'] } }))
    renderIt()
    await user.click(await screen.findByTestId('dc-backup-assess'))
    const line = text(await screen.findByTestId('dc-backup-built'))
    expect(line).toContain(`created with ${BACKUP_MODE_FIELD} set to ${MODE_LABEL[built]}, so it is assessed as if created with ${MODE_LABEL.genset}.`)
    expect(line).toContain('not assessed as built')
    expect(screen.queryByTestId('dc-backup-not-assessable')).toBeNull()
  })

  it('names the window a verdict is for and what the other periods gave', async () => {
    results.getEhTemplate.mockResolvedValue(meta('genset'))
    const w = { first: '2030-01-01 00:00:00', period: 2030, hours: 4, snapshots: 4, energy_mwh: 40 }
    campus.assessDcBackup.mockResolvedValue(assessment({ proofs: {
      genset: { ...proof('fail'), window: w, other_windows: [
        { period: 2040, window_first: '2030-01-01 00:00:00', verdict: 'pass', window_unserved_mwh: 0 },
        { period: 2050, window_first: '2030-01-01 00:00:00', verdict: 'pass', window_unserved_mwh: 0, no_critical_load: true },
      ] },
      bess: proof('pass'),
    } }))
    const user = userEvent.setup()
    renderIt()
    await user.click(await screen.findByTestId('dc-backup-assess'))
    expect(text(await screen.findByTestId('dc-backup-windows-genset'))).toBe(
      'Gensets: the verdict is for the window from 1 Jan 00:00 (period 2030). Also tried: 1 Jan 00:00 (period 2040) passes; no critical load in 2050.')
    expect(screen.queryByTestId('dc-backup-windows-bess')).toBeNull()
  })

  it('says nothing about the build on a genset-built project', async () => {
    const user = userEvent.setup()
    results.getEhTemplate.mockResolvedValue(meta('bess'))
    campus.assessDcBackup.mockResolvedValue(assessment({ built: { mode: 'genset', notes: [] } }))
    renderIt()
    await user.click(await screen.findByTestId('dc-backup-assess'))
    await screen.findByTestId('dc-backup-result')
    expect(screen.queryByTestId('dc-backup-built')).toBeNull()
  })

  it.each(['guided', 'expert'] as const)('names the unreadable input, never a raw key (%s)', async mode => {
    const user = userEvent.setup()
    ui.uiMode = mode
    results.getEhTemplate.mockResolvedValue(meta('hybrid'))
    const a = assessment({ mode: 'hybrid' })
    const inputs = (key: string) => [{ key, value: null, unit: '', assumed: false }] as unknown as typeof a.cost.inputs
    campus.assessDcBackup.mockResolvedValueOnce({ ...a, cost: { ...a.cost, delta: null, inputs: inputs('fuel_price') } })
    renderIt()
    await user.click(await screen.findByTestId('dc-backup-assess'))
    expect((await screen.findByTestId('dc-backup-cost')).textContent)
      .toBe('The cost against the gensets cannot be priced. Missing: Fuel price.')
    campus.assessDcBackup.mockResolvedValueOnce({ ...a, cost: { ...a.cost, delta: null, inputs: inputs('some_new_key') } })
    await user.click(screen.getByTestId('dc-backup-assess'))
    await waitFor(() => expect(screen.getByTestId('dc-backup-cost').textContent)
      .toBe('The cost against the gensets cannot be priced: an input is missing.'))
  })

  it('says when the delta cannot be priced, and Guided drops the lines', async () => {
    const user = userEvent.setup()
    ui.uiMode = 'guided'
    results.getEhTemplate.mockResolvedValue(meta('hybrid'))
    const a = assessment({ mode: 'hybrid' })
    campus.assessDcBackup.mockResolvedValue({ ...a, proofs: { genset: proof('pass'), hybrid: proof('fail') },
      cost: { ...a.cost, delta: null } })
    renderIt()
    await user.click(await screen.findByTestId('dc-backup-assess'))
    expect((await screen.findByTestId('dc-backup-cost')).textContent).toBe(
      'The cost against the gensets cannot be priced: an input is missing.')
    expect((screen.getByTestId('dc-backup-proof-hybrid')).textContent).toContain('Fail')
    expect(screen.queryByTestId('dc-backup-lines')).toBeNull()
    expect(screen.getByTestId('dc-backup-assumed')).toBeTruthy()
  })

  it('says costs more, and marks the result out of date once the stored mode changes', async () => {
    const user = userEvent.setup()
    results.getEhTemplate.mockResolvedValueOnce(meta('bess')).mockResolvedValue(meta('hybrid'))
    const a = assessment()
    campus.assessDcBackup.mockResolvedValue({ ...a, cost: { ...a.cost, delta: 400_000 } })
    const client = renderIt()
    await user.click(await screen.findByTestId('dc-backup-assess'))
    expect(text(await screen.findByTestId('dc-backup-cost'))).toContain('costs € 400 k more')
    expect(screen.queryByTestId('dc-backup-stale')).toBeNull()
    // The card in Assets & sizing changes the stored mode; the template meta is read again.
    await client.invalidateQueries()
    expect(text(await screen.findByTestId('dc-backup-stale'))).toContain('Out of date')
    expect(text(screen.getByTestId('dc-backup-stale'))).toContain('This assessment is for Batteries. Assess again for Hybrid.')
    expect(screen.getByTestId('dc-backup-result').getAttribute('data-stale')).toBe('true')
  })

  it('shows no reserve line without reserve products (204)', async () => {
    results.getEhTemplate.mockResolvedValue(meta('bess'))
    renderIt()
    await screen.findByTestId('dc-backup')
    await waitFor(() => expect(reserves.get).toHaveBeenCalled())
    expect(screen.queryByTestId('dc-backup-reserves')).toBeNull()
  })

  it('shows the reserve line and opens the Results storage tab through the shared opener', async () => {
    const user = userEvent.setup()
    results.getEhTemplate.mockResolvedValue(meta('bess'))
    const line = (amount: number | null) => ({ period: null, contract_id: 'reserve:fcr', payer: 'tso', payee: 'site',
      value_stream: 'reserve_capacity', quantity_mwh: null, amount, flags: [] })
    reserves.get.mockResolvedValue({ products: [{ id: 'fcr' }, { id: 'afrr_up' }], snapshots: [], storages: [],
      lines: [line(1500), line(null)], flags: [], headroom_h_per_string: 1.5, currency: 'EUR', money_year: 2030, not_modelled: '' })
    renderIt()
    const el = await screen.findByTestId('dc-backup-reserves')
    expect(text(el)).toBe('Reserve products: 2 · revenue 1.5 k (EUR, 2030 money) · headroom 1.5 h per string · Storage view ›')
    await user.click(screen.getByTestId('dc-backup-reserves-open'))
    expect(nav.showResultsTab).toHaveBeenCalledWith('storage', { section: 'reserves', from: 'Grid study' })
  })

  it('tags the revenue DEMO when a product prices on a demo series', async () => {
    results.getEhTemplate.mockResolvedValue(meta('bess'))
    reserves.get.mockResolvedValue({ products: [{ id: 'fcr', price_source: 'user' }, { id: 'afrr_up', price_source: 'demo' }],
      snapshots: [], storages: [], flags: [], headroom_h_per_string: 1, currency: 'EUR', money_year: 2030, not_modelled: '',
      lines: [{ period: null, contract_id: 'reserve:fcr', payer: 'tso', payee: 'site', value_stream: 'reserve_capacity',
        quantity_mwh: null, amount: 8230, flags: [] }] })
    renderIt()
    expect(text(await screen.findByTestId('dc-backup-reserves'))).toContain('8.23 k (EUR, 2030 money) demo ·')
  })

  it('says "not solved" when no line has an amount, never 0', async () => {
    results.getEhTemplate.mockResolvedValue(meta('bess'))
    reserves.get.mockResolvedValue({ products: [{ id: 'fcr' }], snapshots: [], storages: [],
      lines: [{ period: null, contract_id: 'reserve:fcr', payer: 'tso', payee: 'site', value_stream: 'reserve_capacity',
        quantity_mwh: null, amount: null, flags: ['reserve_not_solved'] }],
      flags: ['reserve_not_solved'], headroom_h_per_string: null, currency: null, money_year: null, not_modelled: '' })
    renderIt()
    expect(text(await screen.findByTestId('dc-backup-reserves')))
      .toBe('Reserve products: 1 · revenue not solved · headroom not set · Storage view ›')
  })
})
