// DC chain 46b: "Power quality at the connection". Guided shows the verdict and the worst limit, Expert adds
// the limit, emission and flicker tables; both read one query, so they agree (UX 52 conditions 1-7).
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { PowerQualityBlock, PowerQualitySection } from './PowerQualityCard'
import {
  PQ_HEADLINE, PQ_NOT_OPEN, PQ_TITLE, PQ_UNAVAILABLE, PQ_VERDICT_WORDS, PQ_WINDOWS_NONE, PQ_WINDOWS_STALE,
  marginPct, pqIndicativeKey, worstLine,
} from '../powerQualityWords'
import { BUSY_REASON } from '../../../components/BusyRead'
import type { PowerQualityCheck } from '../../../api/studyChain'

const api = vi.hoisted(() => ({ get: vi.fn(), record: vi.fn() }))
vi.mock('../../../api/studyChain', async () => {
  const real = await vi.importActual<typeof import('../../../api/studyChain')>('../../../api/studyChain')
  return { ...real, powerQualityApi: api }
})
const nav = vi.hoisted(() => ({
  openDrawerInExpert: vi.fn(), openFaultLevelEditor: vi.fn(), openFlowTargetInPlace: vi.fn(), openPocXr: vi.fn(),
}))
vi.mock('../../../layout/flowNavigation', () => nav)
const ui = vi.hoisted(() => ({ currentProject: 'Site A' as string | null, readOnly: false }))
vi.mock('../../../store/uiStore', () => {
  const useUIStore = (sel: (s: typeof ui) => unknown) => sel(ui)
  useUIStore.getState = () => ui
  return { useUIStore }
})

const row = (id: string, verdict: 'pass' | 'fail' | 'unknown', value: number | null, limit: number, unit = '%') => ({
  id, label: `${id} label`, value, limit, unit, margin: value == null ? null : limit - value, verdict,
  source: `${id} source`, note: '',
})
const gap = (i: number) => ({ key: `pq:g${i}`, label: `Input ${i}`, why: `why ${i}` })

const CHECK: PowerQualityCheck = {
  verdict: 'fail',
  qualifier: 'indicative (demo spectra)',
  indicative: true,
  demo_units: 2,
  recorded: false,
  record_state: 'none',
  fingerprint: 'f',
  worst: { id: 'tdd', label: 'Total demand distortion', value: 4.78, limit: 4, unit: '% of I_L', margin: -0.78 },
  rows: [row('thd', 'pass', 1, 3), row('tdd', 'fail', 4.78, 4, '% of I_L'), row('pst', 'unknown', 0.16, 0.8, 'Pst')],
  emissions: [{ unit: 'ups_rectifiers', label: 'UPS rectifiers', rated_mva: 43.4, harmonic_source: 'active-front-end',
    spectrum_source: 'demo default (active-front-end)', thd_pct: 0.48, source: 'assumed: power factor 0.95' }],
  flicker: { units: [{ unit: 'w1 #1', window: 'window 1', interval: 1, step_mw: 34.3, changes_per_min: 2, pst: 0.16, d_pct: 0.5 }] },
  data_gaps: [gap(1)],
  windows_state: 'current',
  ledger: [],
}

function mount(node: React.ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(<QueryClientProvider client={qc}>{node}</QueryClientProvider>)
}

const refusal = (kind: string, message?: string) => Object.assign(new Error(kind), { response: { data: { detail: { error_kind: kind, message } } } })

beforeEach(() => {
  ui.currentProject = 'Site A'; ui.readOnly = false; api.get.mockReset(); api.record.mockReset()
  Object.values(nav).forEach(f => f.mockReset())
})
afterEach(cleanup)

describe('PowerQualityBlock', () => {
  it('Guided shows a short status chip, the sentence, the worst limit, the indicative chip with its key, no tables', async () => {
    api.get.mockResolvedValue(CHECK)
    mount(<PowerQualityBlock />)
    const chip = await screen.findByTestId('pq-verdict')
    expect(chip.getAttribute('data-verdict')).toBe('fail')
    expect(chip.textContent?.trim()).toBe(PQ_VERDICT_WORDS.fail)
    expect(screen.getByText(PQ_TITLE)).toBeTruthy()
    expect(screen.getByText(PQ_HEADLINE.fail)).toBeTruthy()
    expect(screen.getByTestId('pq-worst').textContent)
      .toBe('Worst limit: Total demand distortion 4.78 % of demand current · limit 4 % of demand current · margin -20 %')
    expect(screen.getByTestId('pq-indicative')).toBeTruthy()
    expect(screen.getByTestId('pq-indicative-key').textContent).toBe(pqIndicativeKey(2))
    expect(screen.getByTestId('pq-key').textContent).toContain('Incomplete: a limit cannot be judged yet')
    expect(screen.getByTestId('pq-gap').textContent).toBe('Missing: Input 1.')
    expect(screen.queryByTestId('pq-limits')).toBeNull()
    expect(api.get).toHaveBeenCalledWith('Site A')
  })

  it('a pass on demo spectra never reads as a bare Pass', async () => {
    api.get.mockResolvedValue({ ...CHECK, verdict: 'pass', worst: { ...CHECK.worst!, value: 3, margin: 1 } })
    mount(<PowerQualityBlock />)
    const line = (await screen.findByTestId('pq-verdict')).parentElement!
    expect(within(line).getByTestId('pq-indicative')).toBeTruthy()
  })

  it('without demo spectra there is no indicative chip or key', async () => {
    api.get.mockResolvedValue({ ...CHECK, indicative: false, demo_units: 0, qualifier: null, emissions: [] })
    mount(<PowerQualityBlock expert />)
    await screen.findByTestId('pq-verdict')
    expect(screen.queryByTestId('pq-indicative')).toBeNull()
    expect(screen.queryByTestId('pq-indicative-key')).toBeNull()
  })

  it('Expert adds the limit table with right-aligned mono figures, margins and sources', async () => {
    api.get.mockResolvedValue(CHECK)
    mount(<PowerQualityBlock expert />)
    const tdd = await screen.findByTestId('pq-row-tdd')
    const cells = tdd.querySelectorAll('td')
    expect(cells[1].textContent).toBe('4.78 % of demand current')
    expect(cells[1].className).toContain('text-right')
    expect(cells[1].className).toContain('font-mono')
    expect(cells[0].className).toContain('text-left')
    expect(cells[3].textContent).toBe('-20')
    expect(cells[5].textContent).toBe('tdd source')
    const pst = screen.getByTestId('pq-row-pst')
    expect(within(pst).getByText('Not judged')).toBeTruthy()
    expect(pst.querySelectorAll('td')[1].textContent).toBe('Pst 0.16')
    const em = screen.getByTestId('pq-emissions').querySelectorAll('tbody td')
    expect(em[2].textContent).toContain('Generic active front end shape')
    expect(em[2].textContent).not.toContain('demo default')
    expect(em[4].textContent).toContain('demo default (active-front-end)')
    expect(within(screen.getByTestId('pq-emissions')).getByTestId('pq-indicative')).toBeTruthy()
    expect(screen.getByTestId('pq-flicker').textContent).toContain('window 1')
    expect(screen.getByTestId('pq-gap').textContent).toBe('Missing: Input 1.')
  })

  it('a header carries the unit when every row shown shares it', async () => {
    api.get.mockResolvedValue({ ...CHECK, rows: [row('thd', 'pass', 1, 3), row('u_h', 'pass', 0.6, 2)] })
    mount(<PowerQualityBlock expert />)
    const head = (await screen.findByTestId('pq-limits')).querySelectorAll('th')
    expect(head[1].textContent).toBe('Value (%)')
    expect(screen.getByTestId('pq-row-thd').querySelectorAll('td')[1].textContent).toBe('1')
  })

  it('Guided and Expert agree on the verdict and the worst limit', async () => {
    api.get.mockResolvedValue(CHECK)
    mount(<><div data-testid="g"><PowerQualityBlock /></div><div data-testid="e"><PowerQualityBlock expert /></div></>)
    const g = within(await screen.findByTestId('g'))
    const e = within(screen.getByTestId('e'))
    expect((await g.findByTestId('pq-verdict')).dataset.verdict).toBe((await e.findByTestId('pq-verdict')).dataset.verdict)
    expect(g.getByTestId('pq-worst').textContent).toBe(e.getByTestId('pq-worst').textContent)
    expect(api.get).toHaveBeenCalledTimes(1)
  })

  it('stale windows read Out of date and point at Load smoothing in plain words', async () => {
    api.get.mockResolvedValue({ ...CHECK, verdict: 'incomplete', worst: null, flicker: null, windows_state: 'stale' })
    mount(<PowerQualityBlock />)
    const w = await screen.findByTestId('pq-windows')
    expect(w.textContent).toContain('Out of date')
    expect(w.textContent).toContain(PQ_WINDOWS_STALE)
    expect(w.textContent).not.toMatch(/stale/i)
    expect(screen.getByText(PQ_HEADLINE.incomplete)).toBeTruthy()
    expect(screen.queryByTestId('pq-worst')).toBeNull()
  })

  it('windows never generated read Not run yet with the action', async () => {
    api.get.mockResolvedValue({ ...CHECK, verdict: 'incomplete', flicker: null, windows_state: 'none' })
    mount(<PowerQualityBlock />)
    const w = await screen.findByTestId('pq-windows')
    expect(w.textContent).toContain('Not run yet')
    expect(w.textContent).toContain(PQ_WINDOWS_NONE)
  })

  it('missing inputs fold after five with "(N more) Show all"', async () => {
    api.get.mockResolvedValue({ ...CHECK, data_gaps: [1, 2, 3, 4, 5, 6, 7].map(gap) })
    mount(<PowerQualityBlock />)
    expect((await screen.findAllByTestId('pq-gap')).length).toBe(5)
    expect(screen.getByTestId('pq-gaps').textContent).toContain('Not yet available')
    expect(screen.getByTestId('pq-gaps-more').textContent).toBe('(2 more) Show all')
    fireEvent.click(screen.getByTestId('pq-gaps-more'))
    expect(screen.getAllByTestId('pq-gap').length).toBe(7)
    expect(screen.queryByTestId('pq-gaps-more')).toBeNull()
  })

  it('a project without a data-centre load shows no card or section', async () => {
    api.get.mockRejectedValue(refusal('pq_not_dc'))
    const { container } = mount(<><PowerQualityBlock /><PowerQualitySection /></>)
    await vi.waitFor(() => expect(container.innerHTML).toBe(''))
  })

  it('says Not checked, with the reason, where the app cannot tell whether there is a data-centre load', async () => {
    api.get.mockRejectedValue(refusal('pq_dc_not_known', "Not checked: the app can't tell."))
    mount(<PowerQualityBlock />)
    expect(await screen.findByText("Not checked: the app can't tell.")).toBeTruthy()
    expect(screen.getByText('Not checked')).toBeTruthy()
  })

  it('a project that is not open reads Not yet available with the precondition', async () => {
    api.get.mockRejectedValue(refusal('project_not_open'))
    mount(<PowerQualityBlock />)
    expect(await screen.findByText(PQ_NOT_OPEN)).toBeTruthy()
    expect(screen.getByText('Not yet available')).toBeTruthy()
  })

  it.each([[409, 'Not available for this run'], [500, 'Read failed']])('a %i reads "%s"', async (status, pill) => {
    api.get.mockRejectedValue(Object.assign(new Error('x'), { response: { status, data: { detail: { error_kind: 'other' } } } }))
    mount(<PowerQualityBlock />)
    expect(await screen.findByText(PQ_UNAVAILABLE)).toBeTruthy()
    expect(screen.getByText(pill)).toBeTruthy()
  })

  it('a busy project is said in the card, over the check read before', async () => {
    api.get.mockResolvedValueOnce(CHECK)
      .mockRejectedValue(Object.assign(new Error('x'), { response: { status: 409, data: { detail: { error_kind: 'network_busy' } } } }))
    const qc = new QueryClient()
    render(<QueryClientProvider client={qc}><PowerQualityBlock /></QueryClientProvider>)
    expect(await screen.findByText(PQ_HEADLINE.fail)).toBeTruthy()
    void qc.invalidateQueries()
    expect(await screen.findByText(BUSY_REASON, undefined, { timeout: 5000 })).toBeTruthy()
    expect(screen.getByRole('button', { name: `Try again: ${PQ_TITLE}` })).toBeTruthy()
    expect(screen.getByText(PQ_HEADLINE.fail)).toBeTruthy()
    expect(screen.queryByText(PQ_UNAVAILABLE)).toBeNull()
  })

  it('any other failure reads could not be read', async () => {
    api.get.mockRejectedValue(refusal('pq_check_refused'))
    mount(<PowerQualityBlock />)
    expect(await screen.findByText(PQ_UNAVAILABLE)).toBeTruthy()
  })
})

describe('words', () => {
  it('a missing input reads its label and one full reason sentence, never the engine text', async () => {
    const { gapLabel, gapReason } = await import('../powerQualityWords')
    const g = { key: 'pq:spectrum:cooling_drives', label: 'Harmonic spectrum of cooling drives',
      why: 'not supplied: the demo default (6-pulse) spectrum is used (harmonics.DEFAULT_SPECTRA, a demo shape)' }
    expect(gapLabel(g)).toBe('Harmonic spectrum of cooling drives')
    expect(gapReason(g)).toBe("A generic demo shape stands in until the supplier's current spectrum is given.")
    expect(gapLabel({ key: 'pq:i_l', label: 'Maximum demand at the point of connection (I_L)', why: 'x' }))
      .toBe('Maximum demand at the connection point')
    expect(gapReason({ key: 'pq:spectrum:x', label: 'Emission input of x', why: 'x' })).toContain('no topology')
    expect(gapReason({ key: 'pq:new_kind', label: 'New', why: 'x' })).toBeNull()
  })
  it('no word in the map carries a "; " chain or an engine key', async () => {
    const words = await import('../powerQualityWords')
    const all = Object.values(words).flatMap(v => (typeof v === 'string' ? [v] : typeof v === 'object' ? Object.values(v as object) : []))
    for (const w of all.filter((x): x is string => typeof x === 'string')) {
      expect(w).not.toContain('; ')
      expect(w).not.toMatch(/I_L|DEFAULT_SPECTRA|demo default/)
    }
  })
  it('marginPct is the signed share of the limit, and a dash without one', () => {
    expect(marginPct({ margin: 2, limit: 3 })).toBe('+67 %')
    expect(marginPct({ margin: -0.78, limit: 4 })).toBe('-20 %')
    expect(marginPct({ margin: null, limit: 4 })).toBe('—')
    expect(marginPct({ margin: 1, limit: 0 })).toBe('—')
  })
  it('worstLine puts the index name before a flicker figure', () => {
    expect(worstLine({ id: 'pst', label: 'Short-term flicker severity', value: 0.9, limit: 0.8, unit: 'Pst', margin: -0.1 }))
      .toBe('Short-term flicker severity Pst 0.9 · limit Pst 0.8 · margin -13 %')
  })
})

describe('46c: the check record and the gap links', () => {
  const FIX = { section: 'loads', panel: null, component: 'Load', entity: 'cooling', field: 'harmonic_spectrum' }
  const SPECTRUM = { key: 'pq:spectrum:cooling_drives', label: 'Harmonic spectrum of cooling drives',
    why: 'not supplied', fix: FIX }

  it.each([['none', 'Not recorded'], ['current', 'Recorded'], ['stale', 'Out of date']] as const)(
    'state %s reads the short word %s with the chip key, never "stale"', async (state, word) => {
      api.get.mockResolvedValue({ ...CHECK, record_state: state, recorded: state === 'current' })
      mount(<PowerQualityBlock />)
      const chip = await screen.findByTestId('pq-record-state')
      expect(chip.textContent?.trim()).toBe(word)
      expect(screen.getByTestId('pq-record-key').textContent).toContain('Out of date: an input changed')
      expect(screen.getByTestId('pq-record').textContent?.toLowerCase()).not.toContain('stale')
    })

  it('Out of date names its cause and the next action; Recorded says nothing more', async () => {
    api.get.mockResolvedValue({ ...CHECK, record_state: 'stale' })
    mount(<PowerQualityBlock />)
    expect((await screen.findByTestId('pq-record-status')).textContent)
      .toBe('The inputs changed after the check was recorded. Record the check again.')
    cleanup()
    api.get.mockResolvedValue({ ...CHECK, record_state: 'current', recorded: true })
    mount(<PowerQualityBlock />)
    expect((await screen.findByTestId('pq-record-status')).textContent).toBe('')
  })

  it('Record check records the project and shows the answer as the card reads it', async () => {
    api.get.mockResolvedValue(CHECK)
    api.record.mockResolvedValue({ ...CHECK, record_state: 'current', recorded: true })
    mount(<PowerQualityBlock />)
    fireEvent.click(await screen.findByTestId('pq-record-action'))
    await waitFor(() => expect(api.record).toHaveBeenCalledWith('Site A'))
    expect(await screen.findByText('Recorded')).toBeTruthy()
  })

  it('a viewer sees the button disabled with the reason beside it', async () => {
    ui.readOnly = true
    api.get.mockResolvedValue(CHECK)
    mount(<PowerQualityBlock />)
    expect((await screen.findByTestId('pq-record-action')).hasAttribute('disabled')).toBe(true)
    expect(screen.getByTestId('pq-record-status').textContent).toContain('cannot be recorded')
  })

  it('a spectrum gap links to its Load field: in place in Guided, in the panel in Expert', async () => {
    api.get.mockResolvedValue({ ...CHECK, data_gaps: [SPECTRUM] })
    mount(<PowerQualityBlock />)
    const link = await screen.findByTestId('pq-gap-link')
    expect(link.textContent).toBe('Missing: Harmonic spectrum of cooling drives ›')
    fireEvent.click(link)
    expect(nav.openFlowTargetInPlace).toHaveBeenCalledWith(FIX)
    cleanup()
    mount(<PowerQualityBlock expert />)
    fireEvent.click(await screen.findByTestId('pq-gap-link'))
    expect(nav.openDrawerInExpert).toHaveBeenCalledWith(FIX)
  })

  it.each([
    ['pq:sk_mva', 'openFaultLevelEditor'], ['pq:vn_kv', 'openFaultLevelEditor'], ['pq:xr', 'openPocXr'],
  ] as const)('the %s gap links to its home in Connection or Project info', async (key, fn) => {
    api.get.mockResolvedValue({ ...CHECK, data_gaps: [{ key, label: 'x', why: 'x' }] })
    mount(<PowerQualityBlock />)
    fireEvent.click(await screen.findByTestId('pq-gap-link'))
    expect(nav[fn]).toHaveBeenCalledTimes(1)
  })

  it('Out of date is muted, never red; Not compared appears in the key only while it shows', async () => {
    api.get.mockResolvedValue({ ...CHECK, record_state: 'stale' })
    mount(<PowerQualityBlock />)
    expect((await screen.findByTestId('pq-record-state')).getAttribute('data-verdict')).toBe('open')
    expect(screen.getByTestId('pq-record-key').textContent).not.toContain('Not compared')
    cleanup()
    api.get.mockResolvedValue({ ...CHECK, record_state: 'unknown' })
    mount(<PowerQualityBlock />)
    expect((await screen.findByTestId('pq-record-key')).textContent).toContain('Not compared')
  })

  it('a gap with no home stays plain text, never a dead link', async () => {
    api.get.mockResolvedValue({ ...CHECK, data_gaps: [gap(1), { ...SPECTRUM, fix: null }] })
    mount(<PowerQualityBlock />)
    await screen.findByTestId('pq-gaps')
    expect(screen.queryByTestId('pq-gap-link')).toBeNull()
  })

  it('an unreadable stored spectrum reads its own reason', async () => {
    const { gapReason } = await import('../powerQualityWords')
    expect(gapReason({ key: 'pq:spectrum:ups_rectifiers', label: 'Emission input of UPS rectifiers',
      why: 'x', unreadable: true })).toContain('cannot be read')
  })
})
