// DC chain 16 (UX 40 conditions 2–8): the FMECA table's headers and key, the
// Guided sentences and the section's states.
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { AxiosError, AxiosHeaders } from 'axios'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import FmecaSection, { FMECA_HEADERS, FMECA_KEY, spofSentences, type FmecaRow } from './FmecaSection'
import { periodSpofWords } from './FmecaPeriods'
import { useUIStore } from '../../store/uiStore'
import { resultsApi } from '../../api/simulation'

vi.mock('../../api/simulation', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../api/simulation')>()
  return { ...actual, resultsApi: { ...actual.resultsApi, getFmeca: vi.fn(), getFmecaXlsx: vi.fn(), getEhStudy: vi.fn(), getEhReview: vi.fn(), getEhReferenceDesign: vi.fn() } }
})

const row = (over: Partial<FmecaRow>): FmecaRow => ({
  mode_id: `rbd:${over.name}`, name: 'x', role: 'generation', failure_mode: 'forced outage in service',
  effect: 'loss of redundancy in gens (fails it with 1 more failure)', spof: false,
  lowest_cut_order: 2, occurrence_per_year: 1.5, severity_eur: 1000, detection: 2,
  criticality_eur_per_year: 1500, sweep_criticality_eur_per_year: null,
  sweep_criticality_basis: null, recommendation: null, ...over,
})

const ROWS: FmecaRow[] = [
  row({ name: 'site_transformer', role: 'branch', spof: true, lowest_cut_order: 1,
    effect: 'loss of supply to the critical load', criticality_eur_per_year: 1.6e7,
    recommendation: 'add a parallel path (N+1) so this element is no longer a single point of failure' }),
  row({ name: 'genset_1' }),
  row({ name: 'u9', lowest_cut_order: '>3', occurrence_per_year: null, severity_eur: null }),
]

const payload = (rows: FmecaRow[], over = {}) => ({
  rows, spofs: rows.filter(r => r.spof).map(r => r.name), voll_eur_per_mwh: 10000,
  truncated: false, max_cut_order: 3, sweep_reference: 'none', ...over,
})

function renderIt(mode: 'guided' | 'expert') {
  useUIStore.setState({ uiMode: mode, currentProject: 'P' } as never)
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(<QueryClientProvider client={qc}><FmecaSection /></QueryClientProvider>)
}

beforeEach(() => {
  vi.mocked(resultsApi.getFmeca).mockReset()
  vi.mocked(resultsApi.getEhStudy).mockResolvedValue(null as never)
  vi.mocked(resultsApi.getEhReview).mockResolvedValue(null as never)
  vi.mocked(resultsApi.getEhReferenceDesign).mockResolvedValue(null as never)
})
afterEach(cleanup)

describe('Expert FMECA table', () => {
  it('pins the headers in the xlsx order, with units in words', async () => {
    vi.mocked(resultsApi.getFmeca).mockResolvedValue(payload(ROWS) as never)
    renderIt('expert')
    const table = await screen.findByTestId('fmeca-table')
    const heads = within(table).getAllByRole('columnheader').map(h => h.textContent)
    expect(heads).toEqual([...FMECA_HEADERS])
    expect(heads).toContain('Criticality €/yr')
    expect(heads).not.toContain('SPOF')
  })

  it('reads cells in words: Yes/No, plain names, role words and reasons for missing figures', async () => {
    vi.mocked(resultsApi.getFmeca).mockResolvedValue(payload(ROWS) as never)
    renderIt('expert')
    const table = await screen.findByTestId('fmeca-table')
    const first = within(table).getAllByRole('row')[1]
    expect(within(first).getByRole('rowheader').textContent).toBe('site transformer')
    expect(first.textContent).toContain('Connection')
    expect(first.textContent).toContain('Yes')
    expect(first.textContent).toContain('No contingency sweep run')
    expect(table.textContent).not.toContain('branch')
    expect(table.textContent).toContain('More than 3')
    expect(table.textContent).toContain('Not known: no outage data')
  })

  it('shows the key under the table', async () => {
    vi.mocked(resultsApi.getFmeca).mockResolvedValue(payload(ROWS) as never)
    renderIt('expert')
    const key = await screen.findByTestId('fmeca-key')
    for (const k of FMECA_KEY) expect(key.textContent).toContain(k)
    // UX 40 ask 3: each key line is whole sentences, never joined by a semicolon.
    for (const k of FMECA_KEY) expect(k).not.toContain('; ')
  })

  it('says why a figure is not priced without a value of lost load', async () => {
    vi.mocked(resultsApi.getFmeca).mockResolvedValue(payload(
      [row({ name: 'g', criticality_eur_per_year: null, severity_eur: null })],
      { voll_eur_per_mwh: null }) as never)
    renderIt('expert')
    const table = await screen.findByTestId('fmeca-table')
    expect(table.textContent).toContain('Not priced: no value of lost load set')
  })

  it('disables the download with a visible reason while there are no rows', async () => {
    vi.mocked(resultsApi.getFmeca).mockResolvedValue(payload([]) as never)
    renderIt('expert')
    expect((await screen.findByTestId('fmeca-download-reason')).textContent).toContain('No rows to download yet')
    expect((screen.getByRole('button', { name: /Download FMECA \(\.xlsx\)/ }) as HTMLButtonElement).disabled).toBe(true)
  })

  it('downloads the xlsx', async () => {
    vi.mocked(resultsApi.getFmeca).mockResolvedValue(payload(ROWS) as never)
    vi.mocked(resultsApi.getFmecaXlsx).mockResolvedValue(new Blob(['x']))
    const create = vi.fn(() => 'blob:x')
    Object.assign(URL, { createObjectURL: create, revokeObjectURL: vi.fn() })
    renderIt('expert')
    await screen.findByTestId('fmeca-table')
    fireEvent.click(screen.getByRole('button', { name: /Download FMECA \(\.xlsx\)/ }))
    await vi.waitFor(() => expect(create).toHaveBeenCalled())
  })
})

describe('a capped search', () => {
  it('reads not established, and says why in the key (GK A on #2367)', async () => {
    vi.mocked(resultsApi.getFmeca).mockResolvedValue(payload(
      [row({ name: 'u0', lowest_cut_order: 'not established' })], { truncated: true, capped: true }) as never)
    renderIt('expert')
    const table = await screen.findByTestId('fmeca-table')
    expect(table.textContent).toContain('Not established')
    expect(table.textContent).not.toContain('More than not established')
    expect(screen.getByTestId('fmeca-section').textContent).toContain('too many combinations to search in full')
  })
})

describe('recommendation cells', () => {
  it('start a sentence, like the None needed one (UX 40)', async () => {
    vi.mocked(resultsApi.getFmeca).mockResolvedValue(payload(ROWS) as never)
    renderIt('expert')
    const table = await screen.findByTestId('fmeca-table')
    expect(table.textContent).toContain('Add a parallel path (N+1)')
    expect(table.textContent).not.toContain('add a parallel path')
  })
})

describe('states', () => {
  it('reads a refusal as not applicable, in plain words', async () => {
    const err = new AxiosError('x', '422', undefined, undefined,
      { status: 422, data: {}, statusText: '', headers: {}, config: { headers: new AxiosHeaders() } })
    vi.mocked(resultsApi.getFmeca).mockRejectedValue(err)
    renderIt('expert')
    expect(await screen.findByText(/needs one bus marked as the critical load/)).toBeTruthy()
  })

  it('reads a failed fetch as unavailable', async () => {
    vi.mocked(resultsApi.getFmeca).mockRejectedValue(new Error('network'))
    renderIt('expert')
    expect(await screen.findByText('The FMECA could not be read. Try again in a moment.')).toBeTruthy()
  })

  it('shows a skeleton while loading', () => {
    vi.mocked(resultsApi.getFmeca).mockReturnValue(new Promise(() => {}))
    renderIt('expert')
    expect(screen.getByTestId('fmeca-loading')).toBeTruthy()
  })
})

describe('Guided sentences', () => {
  it('writes two sentences per single point of failure, no dash, plain names', () => {
    expect(spofSentences(ROWS)).toEqual([
      'Site transformer alone can cut supply to the critical load. '
        + 'Add a parallel path (N+1) so this element is no longer a single point of failure.',
    ])
    for (const s of spofSentences(ROWS)) expect(s).not.toMatch(/[—–]/)
    for (const s of spofSentences(ROWS)) expect(s.charAt(0)).toBe(s.charAt(0).toUpperCase())
  })

  it('says so when no element can cut supply alone', () => {
    expect(spofSentences([row({ name: 'g' })])).toEqual([
      'No single element can cut supply to the critical load.'])
  })

  it('folds after five', async () => {
    const many = Array.from({ length: 7 }, (_, i) => row({
      name: `unit_${i}`, spof: true, lowest_cut_order: 1, recommendation: 'add an N+1 generating unit' }))
    vi.mocked(resultsApi.getFmeca).mockResolvedValue(payload(many) as never)
    renderIt('guided')
    const box = await screen.findByTestId('fmeca-guided')
    expect(within(box).getAllByRole('listitem')).toHaveLength(5)
    fireEvent.click(within(box).getByRole('button', { name: '(2 more) Show all' }))
    expect(within(box).getAllByRole('listitem')).toHaveLength(7)
    expect(screen.queryByTestId('fmeca-table')).toBeNull()
  })
})

describe('Step 4 RAM view (DC chain 18)', () => {
  const hub = (lole: number | null, over: Record<string, unknown> = {}) => {
    vi.mocked(resultsApi.getEhStudy).mockResolvedValue({ status: 'done', has_results: true, edited_since_study: false, ...over } as never)
    vi.mocked(resultsApi.getEhReview).mockResolvedValue(
      { status: 'ok', stale: false, summary: { mc_lole_h_per_year: lole, target_lole_h: 3 } } as never)
    vi.mocked(resultsApi.getEhReferenceDesign).mockResolvedValue({} as never)
  }
  it('Expert shows everything Guided shows, then the table', async () => {
    vi.mocked(resultsApi.getFmeca).mockResolvedValue(payload(ROWS) as never)
    hub(2.1)
    renderIt('expert')
    const box = await screen.findByTestId('fmeca-guided')
    expect(within(box).getAllByRole('listitem').length).toBeGreaterThan(0)
    expect(screen.getByTestId('ram-summary-spof').textContent).toBe('1 single point of failure')
    expect(screen.getByTestId('fmeca-table')).toBeTruthy()
  })
  it('Guided has the summary but no table, and shows the headline bullet for the same figure', async () => {
    vi.mocked(resultsApi.getFmeca).mockResolvedValue(payload(ROWS) as never)
    hub(2.1)
    renderIt('guided')
    expect((await screen.findByTestId('hub-results-reliability-chart')).textContent).toContain('Expected shortfall 2.1 h/yr, goal 3 h/yr')
    expect(screen.queryByTestId('fmeca-table')).toBeNull()
  })
  it('counts single points in words', async () => {
    vi.mocked(resultsApi.getFmeca).mockResolvedValue(payload([row({ name: 'genset_1' })]) as never)
    hub(null)
    renderIt('guided')
    await screen.findByTestId('fmeca-guided')
    expect(screen.getByTestId('ram-summary-spof').textContent).toBe('No single points of failure')
    expect(screen.queryByTestId('fmeca-fix-link')).toBeNull()
    expect(await screen.findByText(/has not run/)).toBeTruthy()
  })
  it('says the shortfall is out of date when the network changed', async () => {
    vi.mocked(resultsApi.getFmeca).mockResolvedValue(payload(ROWS) as never)
    hub(2.1, { edited_since_study: true })
    renderIt('guided')
    expect(await screen.findByText('Out of date')).toBeTruthy()
  })
  it('labels criticality as one shared label (POLISH-PW-2)', () => {
    expect(FMECA_HEADERS).toContain('Criticality €/yr')
  })
})

describe('a project with investment periods', () => {
  const period = (over = {}) => ({
    period: 2027, availability: 0.994718, lole_hours_per_year: 46.274, spofs: ['site_transformer'],
    truncated: true, capped: false, ...over,
  })
  const staged = (over = {}) => payload(ROWS, {
    period: 2035,
    periods: [
      period(),
      period({ period: 2030, availability: null, lole_hours_per_year: null, spofs: null, truncated: null,
        capped: null, reason: 'no critical load in this period' }),
      period({ period: 2035, availability: 0.962848, lole_hours_per_year: 325.449,
        spofs: ['site_transformer', 'grid_import'] }),
    ],
    ...over,
  })

  it.each(['guided', 'expert'] as const)('names the period shown and lists every one in %s', async (mode) => {
    vi.mocked(resultsApi.getFmeca).mockResolvedValue(staged() as never)
    renderIt(mode)
    expect((await screen.findByTestId('fmeca-period')).textContent)
      .toBe('Investment period 2035 is shown. It has the lowest availability, with the saved common-cause groups counted.')
    expect(screen.getByTestId('ram-summary-spof').textContent).toBe('1 single point of failure in 2035')
    const cells = within(screen.getByTestId('fmeca-periods')).getAllByRole('row')
      .map(r => [...r.children].map(c => c.textContent))
    expect(cells).toEqual([
      ['Period', 'Availability (%)', 'Without supply (h per year)', 'Single points of failure'],
      ['2027', '99.472', '46.3', 'Site transformer'],
      ['2030', '', '', 'No critical load'],
      ['2035', '96.285', '325.4', 'Site transformer, Grid import'],
    ])
  })

  it('never says none for a period whose search was cut short', () => {
    expect(periodSpofWords(period({ spofs: [] }))).toBe('None')
    expect(periodSpofWords(period({ spofs: [], capped: true }))).toBe('Not established')
    expect(spofSentences([row({})], 2035)).toEqual(['No single element can cut supply to the critical load in 2035.'])
  })

  it('names the period in the diagram table', async () => {
    vi.mocked(resultsApi.getFmeca).mockResolvedValue(staged({ rbd_rows: [], not_credited: [] }) as never)
    renderIt('expert')
    fireEvent.click(await screen.findByRole('button', { name: /reliability block diagram/i }))
    expect(screen.getByTestId('rbd-follows').textContent).toMatch(/^The diagram is that of investment period 2035\. Blocks follow/)
  })

  it('gives the refused period, not the one-critical-bus reason', async () => {
    vi.mocked(resultsApi.getFmeca).mockRejectedValue(new AxiosError('x', 'ERR', undefined, undefined, {
      status: 422, statusText: '', headers: {}, config: { headers: new AxiosHeaders() },
      data: { detail: 'in 2030, nothing supplies the source bus campus_bus' },
    }))
    renderIt('expert')
    expect(await screen.findByText(/in every investment period with critical load: in 2030, nothing supplies the source bus Campus bus\./)).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: /reliability block diagram/i }))
    expect(screen.getByText(/^Every investment period with critical load needs a diagram: in 2030, /)).toBeTruthy()
    expect(screen.queryByText(/none or several/)).toBeNull()
  })

  it('shows none of it on a project without periods, and names a group that is not applied', async () => {
    vi.mocked(resultsApi.getFmeca).mockResolvedValue(payload(ROWS, { common_cause_not_applied: ['Gensets'] }) as never)
    renderIt('guided')
    expect((await screen.findByTestId('fmeca-groups-idle')).textContent)
      .toBe('Common-cause groups not applied, with fewer than two members in service: Gensets.')
    expect(screen.queryByTestId('fmeca-period')).toBeNull()
    expect(screen.queryByTestId('fmeca-periods')).toBeNull()
    expect(screen.getByTestId('ram-summary-spof').textContent).toBe('1 single point of failure')
  })
})
