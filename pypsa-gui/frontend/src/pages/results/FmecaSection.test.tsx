// DC chain 16 (UX 40 conditions 2–8): the FMECA table's headers and key, the
// Guided sentences and the section's states.
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { AxiosError, AxiosHeaders } from 'axios'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import FmecaSection, { FMECA_HEADERS, FMECA_KEY, spofSentences, type FmecaRow } from './FmecaSection'
import { groupLines } from './RamStages'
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

describe('the critical load', () => {
  const NOTE = "The electrical model counts “cooling” as critical, but the reliability figures don't."
  it.each(['guided', 'expert'] as const)('names a differing electrical model in %s', async mode => {
    vi.mocked(resultsApi.getFmeca).mockResolvedValue(payload(ROWS, { critical_load_note: NOTE }) as never)
    renderIt(mode)
    expect((await screen.findByTestId('fmeca-critical-load-note')).textContent).toBe(NOTE)
  })
  it('says nothing when both agree', async () => {
    vi.mocked(resultsApi.getFmeca).mockResolvedValue(payload(ROWS) as never)
    renderIt('guided')
    await screen.findByTestId('fmeca-guided')
    expect(screen.queryByTestId('fmeca-critical-load-note')).toBeNull()
  })
})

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
    expect(await screen.findByText(/^The FMECA needs the diagram. The diagram needs one bus marked as critical, and every other critical load/)).toBeTruthy()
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
    expect((await screen.findByTestId('ram-summary-no-shortfall')).textContent).toBe('The last study has no expected shortfall figure.')
    expect(screen.queryByText(/has not run/)).toBeNull()
  })
  it('says the study has not run only when none has', async () => {
    vi.mocked(resultsApi.getFmeca).mockResolvedValue(payload(ROWS) as never)
    hub(null, { status: 'failed' })
    renderIt('guided')
    expect(await screen.findByText(/has not run/)).toBeTruthy()
    expect(screen.queryByTestId('ram-summary-no-shortfall')).toBeNull()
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

describe('a plan built in stages (E4-55)', () => {
  const one = [row({ name: 'site_transformer', spof: true, lowest_cut_order: 1 })]
  const two = [...one, row({ name: 'grid_import', spof: true, lowest_cut_order: 1 })]
  const stages = [
    { stage: 2027, years: 3, critical_peak_mw: 17.04, downtime_h_per_year: 20.55, rows: one, spofs: ['site_transformer'], rbd_rows: [], not_credited: [], truncated: false },
    { stage: 2030, years: 5, refused: 'The critical bus “it” has no load.' },
    { stage: 2035, years: 10, critical_peak_mw: 51.13, downtime_h_per_year: 38.09, rows: two, spofs: ['site_transformer', 'grid_import'], rbd_rows: [], not_credited: [], truncated: false },
  ]
  const staged = payload(two, { stage: 2035, stages, damage_text: 'Added without discounting.',
    damage_by_stage: [{ mode_id: 'rbd:grid_import', name: 'grid_import', failure_mode: 'forced outage in service', eur_per_year: [null, null, 4.5e6], total_eur: 4.5e7 },
      { mode_id: 'rbd:gas', name: 'gas', failure_mode: 'forced outage in service', eur_per_year: [0.2, null, 30], total_eur: 300 }] })

  it.each(['guided', 'expert'] as const)('%s: the worst stage leads, every stage is listed, a click shows its own', async mode => {
    vi.mocked(resultsApi.getFmeca).mockResolvedValue(staged as never)
    renderIt(mode)
    const list = await screen.findByTestId('ram-stages')
    expect(list.textContent).toContain('The figures below are for 2035, the period with the most downtime.')
    expect(within(list).getAllByRole('row').slice(1).map(r => r.textContent)).toEqual([
      '2027317.020.61', '20305No diagram. The critical bus “it” has no load.', '2035worst1051.138.12'])
    expect(screen.getByTestId('ram-summary-spof').textContent).toBe('2 single points of failure in 2035')
    fireEvent.click(within(list).getByRole('button', { name: '2027' }))
    expect(screen.getByTestId('ram-summary-spof').textContent).toBe('1 single point of failure in 2027')
    expect(screen.queryByText(/Grid import alone can cut supply/)).toBeNull()
    expect(within(list).getByRole('button', { name: '2027' }).getAttribute('aria-pressed')).toBe('true')
  })
  it('expert: the damage of each stage and over the plan, with how it adds up', async () => {
    vi.mocked(resultsApi.getFmeca).mockResolvedValue(staged as never)
    renderIt('expert')
    const box = await screen.findByTestId('damage-by-stage')
    expect(box.textContent).toContain('Not in this period')
    expect(box.textContent).toContain('No diagram')
    expect(box.textContent).toContain('under € 1')
    expect(box.textContent).toContain('Added without discounting.')
  })
  describe('common-cause groups that a stage cuts', () => {
    const cut = { common_cause_not_applied: ['Gas supply'], common_cause_partial: [{ group: 'Hall', not_in_diagram: ['genset_1', 'genset_2'] }] }
    const text = 'Common-cause groups are not counted in full in 2027.'
    const at2027 = { ...staged, common_cause_text: text, stages: [{ ...stages[0], ...cut }, stages[1], stages[2]] }

    it.each(['guided', 'expert'] as const)('%s: the stage shown names them; another stage names the one that cuts', async mode => {
      vi.mocked(resultsApi.getFmeca).mockResolvedValue(at2027 as never)
      renderIt(mode)
      const lines = () => [...screen.getByTestId('ram-groups-cut').children].map(p => p.textContent)
      const list = await screen.findByTestId('ram-stages')
      expect(lines()).toEqual([`${text} Choose a period to see which.`])
      fireEvent.click(within(list).getByRole('button', { name: '2027' }))
      expect(lines()).toEqual([
        'Common-cause group not counted in 2027, because fewer than two members are in the period\'s reliability diagram: “Gas supply”.',
        'In 2027, common-cause group “Hall” is counted without “Genset 1” and “Genset 2”, which are not in the period\'s reliability diagram.',
      ])
    })
    it('the lead stage\'s own groups never read as another stage\'s', async () => {
      // The payload repeats the lead stage's fields at the top, and `atStage` keeps them there.
      vi.mocked(resultsApi.getFmeca).mockResolvedValue({ ...staged, ...cut, common_cause_text: 'In 2035 only.',
        stages: [stages[0], stages[1], { ...stages[2], ...cut }] } as never)
      renderIt('guided')
      const list = await screen.findByTestId('ram-stages')
      expect(screen.getByTestId('ram-groups-cut').textContent).not.toContain('In 2035 only.')
      fireEvent.click(within(list).getByRole('button', { name: '2027' }))
      expect(screen.getByTestId('ram-groups-cut').textContent).toBe('In 2035 only. Choose a period to see which.')
    })
    it('says nothing when no stage reports one', async () => {
      vi.mocked(resultsApi.getFmeca).mockResolvedValue(staged as never)
      renderIt('guided')
      await screen.findByTestId('ram-stages')
      expect(screen.queryByTestId('ram-groups-cut')).toBeNull()
    })
    it('folds after five names and five lines', () => {
      const six = ['a', 'b', 'c', 'd', 'e', 'f']
      const partial = (n: number) => six.concat('g').slice(0, n).map(group => ({ group, not_in_diagram: ['x'] }))
      const at = (extra: object) => groupLines({ stage: 2027, years: 3, ...extra })
      expect(at({ common_cause_not_applied: six })[0]).toMatch(/^Common-cause groups .*: “a”, “b”, “c”, “d”, “e” and 1 more\.$/)
      expect(at({ common_cause_not_applied: six.slice(0, 5) })[0]).toMatch(/: “a”, “b”, “c”, “d” and “e”\.$/)
      expect(at({ common_cause_partial: partial(5) })).toHaveLength(5)
      expect(at({ common_cause_partial: partial(6) })[5]).toBe('1 more group is counted without some members.')
      expect(at({ common_cause_partial: partial(7) })[5]).toBe('2 more groups are counted without some members.')
    })
  })
  it('a plan with one stage has no list of stages', async () => {
    vi.mocked(resultsApi.getFmeca).mockResolvedValue(payload(two) as never)
    renderIt('expert')
    expect((await screen.findByTestId('ram-summary-spof')).textContent).toBe('2 single points of failure')
    expect(screen.queryByTestId('ram-stages')).toBeNull()
    expect(screen.queryByTestId('damage-by-stage')).toBeNull()
  })
})
