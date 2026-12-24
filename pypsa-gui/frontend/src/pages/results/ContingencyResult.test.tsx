// DC 26 PR4: Results › Summary's "Normal and emergency events" card. It lays out
// GET /results/contingency_dispatch and computes nothing. The readable payload is the
// backend reader's real output (src/test/fixtures/contingencyDispatch.json, pinned by
// backend/tests/test_contingency_dispatch_ui_fixture.py); each state below changes only
// what it names.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, cleanup, fireEvent } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { AxiosError, AxiosHeaders } from 'axios'
import type { ContingencyReadable } from '../../api/contingencyDispatch'
import { useUIStore } from '../../store/uiStore'
import fixture from '../../test/fixtures/contingencyDispatch.json'
import ContingencyResult, { NOT_RECORDED, READ_ERROR, percent, showing } from './ContingencyResult'
import { OUT_OF_DATE_TEXT } from '../../components/ResultsOutOfDate'

const api = vi.hoisted(() => ({ get: vi.fn() }))
const sim = vi.hoisted(() => ({ getStatus: vi.fn() }))
const fin = vi.hoisted(() => ({ getFinance: vi.fn() }))
vi.mock('../../api/contingencyDispatch', async () => {
  const real = await vi.importActual<typeof import('../../api/contingencyDispatch')>('../../api/contingencyDispatch')
  return { ...real, contingencyDispatchApi: api }
})
vi.mock('../../api/finance', async () => {
  const real = await vi.importActual<typeof import('../../api/finance')>('../../api/finance')
  return { ...real, financeApi: { ...real.financeApi, getFinance: fin.getFinance } }
})
const stale = vi.hoisted(() => ({ value: false }))
vi.mock('../../hooks/useResultsOutOfDate', () => ({ useResultsOutOfDate: () => stale.value }))
const nav = vi.hoisted(() => ({ openScucSettings: vi.fn() }))
vi.mock('../../layout/flowNavigation', async () => {
  const real = await vi.importActual<typeof import('../../layout/flowNavigation')>('../../layout/flowNavigation')
  return { ...real, openScucSettings: nav.openScucSettings }
})
vi.mock('../../api/simulation', async () => {
  const real = await vi.importActual<typeof import('../../api/simulation')>('../../api/simulation')
  return { ...real, simulationApi: { ...real.simulationApi, getStatus: sim.getStatus } }
})

const real = fixture as unknown as ContingencyReadable
const clone = (): ContingencyReadable => JSON.parse(JSON.stringify(real))
function payload(edit: (p: ContingencyReadable) => void = () => {}): ContingencyReadable {
  const p = clone()
  edit(p)
  return p
}

const text = (el: HTMLElement) => (el.textContent ?? '').replace(/\s+/g, ' ').trim()

function renderIt() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(<QueryClientProvider client={client}><ContingencyResult /></QueryClientProvider>)
}

function httpError(status: number) {
  const headers = new AxiosHeaders()
  return new AxiosError('x', 'ERR', { headers } as never, null, {
    status, statusText: '', headers: {}, config: { headers } as never, data: {},
  })
}

beforeEach(() => {
  stale.value = false
  useUIStore.setState({ currentProject: 'p', uiMode: 'expert' })
  sim.getStatus.mockResolvedValue({ running: false, status: 'ok', condition: 'optimal', objective: 1, solve_time: 1 })
  fin.getFinance.mockResolvedValue({ finance: { currency: 'EUR' } })
})
afterEach(() => { cleanup(); vi.clearAllMocks() })

describe('Normal and emergency events card', () => {
  it('lays out the reader\'s real output: the split, the event and the plain disclosures', async () => {
    api.get.mockResolvedValue(payload())
    renderIt()
    const card = await screen.findByTestId('summary-contingency')
    expect(text(card)).toContain('Normal and emergency events')
    expect(text(screen.getByTestId('contingency-normal'))).toBe('€ 5.3 m')
    expect(text(screen.getByTestId('contingency-emergency'))).toBe('€ 16 k')
    expect(text(screen.getByTestId('contingency-total'))).toBe('€ 5.3 m')
    const row = screen.getByTestId('contingency-event-0')
    const cells = [...row.querySelectorAll('td')].map(c => text(c))
    expect(cells).toEqual(['Grid loss', 'Import (grid link)', '1', '8', '0.0913 %', '16 k', '0', 'Yes'])
    expect(text(row)).toContain('Import (grid link)')
    expect(text(row)).toContain('0.0913 %')
    expect(text(row)).toMatch(/Yes$/)
    expect(text(screen.getByTestId('contingency-shortfall'))).toBe(
      'Expected shortfall: 0 MWh/yr · Critical energy served: 100 % · Value of lost load: € 10,000 per MWh')
    expect(text(screen.getByTestId('contingency-disclosure-network'))).toBe(
      'Network flows are not modelled during an event; the site is treated as one node.')
    expect(text(screen.getByTestId('contingency-disclosure-time_base'))).toBe('Energy figures are per year (8,760 modelled hours).')
    // The engine's words never reach the page.
    expect(text(card)).not.toMatch(/voll|time_base|copper plate|stage 2|StorageUnit|Generator|not_modelled/i)
    for (const h of ['Frequency (per year)', 'Duration (h)', 'Share of the year (%)', 'Cost (€)',
      'Expected shortfall (MWh/yr)', 'Covered']) expect(screen.getByText(h)).toBeTruthy()
    expect(screen.getByTestId('contingency-open-settings')).toBeTruthy()
  })

  it('shows the served total, never normal + emergency', async () => {
    api.get.mockResolvedValue(payload(p => { p.normal_cost = 100; p.emergency_cost = 200; p.total = 999 }))
    renderIt()
    expect(text(await screen.findByTestId('contingency-total'))).toBe('€ 999')
  })

  it('prices in the project currency, and EUR appears nowhere for a USD project', async () => {
    fin.getFinance.mockResolvedValue({ finance: { currency: 'USD' } })
    api.get.mockResolvedValue(payload())
    renderIt()
    const card = await screen.findByTestId('summary-contingency')
    await vi.waitFor(() => expect(text(screen.getByTestId('contingency-emergency'))).toBe('$ 16 k'))
    expect(screen.getByText('Cost ($)')).toBeTruthy()
    expect(text(card)).toContain('$ 10,000 per MWh')
    expect(text(card)).not.toMatch(/€|EUR/)
  })

  it('reads every null figure as Not recorded, never 0, and a null coverage never as No', async () => {
    api.get.mockResolvedValue(payload(p => {
      p.normal_cost = null; p.emergency_cost = null; p.total = null
      p.expected_shortfall_mwh_per_yr = null; p.availability = null; p.voll = null
      p.critical_loads = []; p.critical_loads_total = 0
      const e = p.events[0]
      e.frequency_per_year = null; e.duration_h = null; e.weight = null; e.cost = null
      e.expected_shortfall_mwh_per_yr = null; e.covered = null
      p.disclosures.coverage = null; p.scope.coverage = null
    }))
    renderIt()
    await screen.findByTestId('summary-contingency')
    for (const id of ['contingency-normal', 'contingency-emergency', 'contingency-total']) {
      expect(text(screen.getByTestId(id))).toBe(NOT_RECORDED)
    }
    expect(text(screen.getByTestId('contingency-shortfall'))).toBe(
      'Expected shortfall: Not recorded · Critical energy served: Not recorded · Value of lost load: Not recorded')
    expect(text(screen.getByTestId('contingency-critical-loads'))).toBe('Critical loads: Not recorded')
    const cells = [...screen.getByTestId('contingency-event-0').querySelectorAll('td')].slice(2).map(c => text(c))
    expect(cells).toEqual(Array(6).fill(NOT_RECORDED))
    expect(text(screen.getByTestId('contingency-event-0'))).not.toMatch(/\bNo\b|\b0\b/)
    expect(text(screen.getByTestId('contingency-disclosure-coverage'))).toBe('How an event counts as covered: Not recorded')
  })

  it('names a shortfall event as Shortfall from the served flag only', async () => {
    api.get.mockResolvedValue(payload(p => { p.events[0].covered = false; p.events[0].expected_shortfall_mwh_per_yr = 0 }))
    renderIt()
    const row = await screen.findByTestId('contingency-event-0')
    expect(text(row)).toMatch(/Shortfall$/)
    expect(row.getAttribute('data-covered')).toBe('false')
  })

  it('says how much of a cut list it shows, with the route\'s counts', async () => {
    api.get.mockResolvedValue(payload(p => {
      p.critical_loads_total = 501
      p.events[0].outaged_total = 3
      p.not_modelled[1] = { ...p.not_modelled[1], names: ['hv_transformer', 'chiller_feed'], total: 7 }
      p.truncated = true
    }))
    renderIt()
    await screen.findByTestId('summary-contingency')
    expect(text(screen.getByTestId('contingency-critical-loads'))).toContain('Showing the first 1 of 501 critical loads.')
    expect(text(screen.getByTestId('contingency-event-0'))).toContain('Showing the first 1 of 3 assets.')
    expect(text(screen.getByTestId('contingency-not-modelled-Link'))).toBe(
      'Connections other than active grid imports not modelled during events and given no credit: HV transformer, Chiller feed. '
      + 'Showing the first 2 of 7 names.')
    expect(screen.queryByTestId('contingency-not-modelled-Store')).toBeNull()
    expect(showing(5, 5, 'x')).toBeNull()
  })

  it('folds the common-cause groups in Expert, with words and the symbol in brackets', async () => {
    api.get.mockResolvedValue(payload(p => {
      p.common_cause = [{ group: 'Cooling plant', beta: 0.1, members: { chiller_a: [0.5, 12], chiller_b: [] }, members_total: 2 }]
      p.common_cause_total = 1
    }))
    renderIt()
    fireEvent.click(await screen.findByTestId('contingency-sources-fold'))
    const box = screen.getByTestId('contingency-sources')
    expect(text(box)).toContain('Cooling plant · Common-cause share (β): 0.1')
    expect(text(box)).toContain('Chiller a0.512')
    expect(text(box)).toContain('Chiller bNot recordedNot recorded')
  })

  it('has no settings link and no common-cause fold in Guided', async () => {
    useUIStore.setState({ uiMode: 'guided' })
    api.get.mockResolvedValue(payload(p => {
      p.common_cause = [{ group: 'g', beta: 0.1, members: {}, members_total: 0 }]; p.common_cause_total = 1
    }))
    renderIt()
    await screen.findByTestId('summary-contingency')
    expect(screen.queryByTestId('contingency-open-settings')).toBeNull()
    expect(screen.queryByTestId('contingency-sources-fold')).toBeNull()
  })

  it('opens the reliability settings from Expert', async () => {
    api.get.mockResolvedValue(payload())
    renderIt()
    fireEvent.click(await screen.findByTestId('contingency-open-settings'))
    expect(nav.openScucSettings).toHaveBeenCalledOnce()
  })

  it('shows the route\'s words for an unreadable record, never figures', async () => {
    api.get.mockResolvedValue({ title: 'Normal and emergency events', on: true, readable: false,
      message: "This run's event record cannot be read. Run again to rebuild it." })
    renderIt()
    expect(text(await screen.findByTestId('contingency-unreadable'))).toBe(
      "This run's event record cannot be read. Run again to rebuild it.")
    expect(screen.queryByTestId('contingency-costs')).toBeNull()
  })

  it('hides the figures behind the shared words when the results are out of date', async () => {
    stale.value = true
    api.get.mockResolvedValue(payload())
    renderIt()
    expect(text(await screen.findByTestId('contingency-out-of-date'))).toBe(OUT_OF_DATE_TEXT)
    expect(screen.getByTestId('summary-contingency').getAttribute('data-state')).toBe('stale')
    expect(screen.queryByTestId('contingency-costs')).toBeNull()
  })

  it('says a failed read in plain words', async () => {
    api.get.mockRejectedValue(httpError(500))
    renderIt()
    expect(text(await screen.findByTestId('contingency-error'))).toBe(READ_ERROR)
  })

  it.each([
    ['off', () => api.get.mockResolvedValue({ title: 't', on: false, message: 'm' })],
    ['nothing solved (204)', () => api.get.mockResolvedValue(null)],
    ['a solve or write in flight (409)', () => api.get.mockRejectedValue(httpError(409))],
  ])('renders nothing when %s', async (_n, arrange) => {
    arrange()
    renderIt()
    await vi.waitFor(() => expect(api.get).toHaveBeenCalled())
    await new Promise(r => setTimeout(r, 20))
    expect(screen.queryByTestId('summary-contingency')).toBeNull()
  })

  it('renders nothing while a solve runs', async () => {
    sim.getStatus.mockResolvedValue({ running: true })
    api.get.mockResolvedValue(payload())
    renderIt()
    await vi.waitFor(() => { expect(sim.getStatus).toHaveBeenCalled(); expect(api.get).toHaveBeenCalled() })
    await new Promise(r => setTimeout(r, 20))
    expect(screen.queryByTestId('summary-contingency')).toBeNull()
  })

  it('shows the stored words when the route has no sentence for them, never Not recorded', async () => {
    api.get.mockResolvedValue(payload(p => { p.disclosures.network = null; p.scope.network = 'a newer engine text' }))
    renderIt()
    expect(text(await screen.findByTestId('contingency-disclosure-network'))).toBe('a newer engine text')
  })

  it('says that a unit trip takes out a whole plant, only where there is one', async () => {
    api.get.mockResolvedValue(payload())
    renderIt()
    await screen.findByTestId('contingency-scope')
    expect(screen.queryByTestId('contingency-whole-plant')).toBeNull()
    cleanup()
    api.get.mockResolvedValue(payload(p => { p.events[0].kind = 'unit_trip' }))
    renderIt()
    expect(text(await screen.findByTestId('contingency-whole-plant'))).toContain('also one made of several units')
  })

  it('prints small served figures in significant digits, never as 0', async () => {
    api.get.mockResolvedValue(payload(p => {
      p.events[0].frequency_per_year = 0.04; p.events[0].expected_shortfall_mwh_per_yr = 0.03
    }))
    renderIt()
    const cells = [...(await screen.findByTestId('contingency-event-0')).querySelectorAll('td')].map(c => text(c))
    expect(cells[2]).toBe('0.04')
    expect(cells[6]).toBe('0.03')
  })

  it('names the shortfall unit after the served time base', async () => {
    api.get.mockResolvedValue(payload(p => { p.time_base_h = 168; p.expected_shortfall_mwh_per_yr = 4.6 }))
    renderIt()
    expect(text(await screen.findByTestId('contingency-shortfall'))).toContain('Expected shortfall: 4.6 MWh over 168 h')
    expect(screen.getByText('Expected shortfall (MWh over 168 h)')).toBeTruthy()
  })

  it('names the outaged assets first and each kind once, in brackets', async () => {
    api.get.mockResolvedValue(payload(p => {
      p.events[0].outaged = [
        ...[1, 2, 3].map(i => ({ kind: 'Unit', name: `GT ${i}` })),
        { kind: 'Grid link', name: 'grid_import' }, { kind: 'Battery', name: 'BESS A' },
      ]
      p.events[0].outaged_total = 5
    }))
    renderIt()
    const cell = (await screen.findByTestId('contingency-event-0')).querySelectorAll('td')[1]
    expect(text(cell as HTMLElement)).toBe('GT 1, GT 2, GT 3 (units); Grid import (grid link); BESS A (battery)')
  })

  it('writes a served fraction as a percent', () => {
    expect(percent(0.9995)).toBe('99.95 %')
    expect(percent(1)).toBe('100 %')
    expect(percent(null)).toBe(NOT_RECORDED)
  })
})
