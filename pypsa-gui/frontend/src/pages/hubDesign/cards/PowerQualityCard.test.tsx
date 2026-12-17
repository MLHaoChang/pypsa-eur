// DC chain 46b: "Power quality at the connection". Guided shows the verdict and the worst limit, Expert adds
// the limit, emission and flicker tables; both read one query, so they agree.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, render, screen, within } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { PowerQualityBlock, PowerQualitySection, PQ_HEADLINE, PQ_TITLE, PQ_WINDOWS_WORDS, marginPct } from './PowerQualityCard'
import type { PowerQualityCheck } from '../../../api/studyChain'

const api = vi.hoisted(() => ({ get: vi.fn() }))
vi.mock('../../../api/studyChain', async () => {
  const real = await vi.importActual<typeof import('../../../api/studyChain')>('../../../api/studyChain')
  return { ...real, powerQualityApi: api }
})
const ui = vi.hoisted(() => ({ currentProject: 'Site A' as string | null }))
vi.mock('../../../store/uiStore', () => {
  const useUIStore = (sel: (s: typeof ui) => unknown) => sel(ui)
  useUIStore.getState = () => ui
  return { useUIStore }
})

const row = (id: string, verdict: 'pass' | 'fail' | 'unknown', value: number | null, limit: number) => ({
  id, label: `${id} label`, value, limit, unit: '%', margin: value == null ? null : limit - value, verdict,
  source: `${id} source`, note: '',
})

const CHECK: PowerQualityCheck = {
  verdict: 'fail',
  qualifier: 'indicative (demo spectra)',
  worst: { id: 'tdd', label: 'Total demand distortion', value: 4.78, limit: 4, unit: '% of I_L', margin: -0.78 },
  rows: [row('thd', 'pass', 1, 3), row('tdd', 'fail', 4.78, 4), row('pst', 'unknown', 0.16, 0.8)],
  emissions: [{ unit: 'ups_rectifiers', label: 'UPS rectifiers', rated_mva: 43.4, harmonic_source: 'active-front-end',
    spectrum_source: 'demo default (active-front-end)', thd_pct: 0.48, source: 'assumed: power factor 0.95' }],
  flicker: { units: [{ unit: 'w1 #1', window: 'window 1', interval: 1, step_mw: 34.3, changes_per_min: 2, pst: 0.16, d_pct: 0.5 }] },
  data_gaps: [{ key: 'pq:spectrum:ups_rectifiers', label: 'Harmonic spectrum of ups_rectifiers', why: 'not supplied' }],
  windows_state: 'current',
  ledger: [],
}

function mount(node: React.ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(<QueryClientProvider client={qc}>{node}</QueryClientProvider>)
}

const refusal = (kind: string) => Object.assign(new Error(kind), { response: { data: { detail: { error_kind: kind } } } })

beforeEach(() => { ui.currentProject = 'Site A'; api.get.mockReset() })
afterEach(cleanup)

describe('PowerQualityBlock', () => {
  it('Guided shows the verdict, the worst limit with its margin, the demo qualifier and the gaps, no tables', async () => {
    api.get.mockResolvedValue(CHECK)
    mount(<PowerQualityBlock />)
    expect((await screen.findByTestId('pq-verdict')).getAttribute('data-verdict')).toBe('fail')
    expect(screen.getByText(PQ_TITLE)).toBeTruthy()
    expect(screen.getByText(PQ_HEADLINE.fail)).toBeTruthy()
    expect(screen.getByTestId('pq-worst').textContent).toContain('Total demand distortion, 4.78 against 4 % of I_L (margin -20 %)')
    expect(screen.getByTestId('pq-qualifier').textContent).toContain('indicative (demo spectra)')
    expect(screen.getByTestId('pq-gaps').textContent).toContain('1 data gap')
    expect(screen.queryByTestId('pq-limits')).toBeNull()
    expect(api.get).toHaveBeenCalledWith('Site A')
  })

  it('Expert adds the limit table with margins and sources, the emissions and the flicker intervals', async () => {
    api.get.mockResolvedValue(CHECK)
    mount(<PowerQualityBlock expert />)
    const tdd = await screen.findByTestId('pq-row-tdd')
    expect(tdd.textContent).toContain('-20 %')
    expect(tdd.textContent).toContain('tdd source')
    expect(within(tdd).getByTestId('gr-verdict').getAttribute('data-verdict')).toBe('fail')
    expect(within(screen.getByTestId('pq-row-pst')).getByTestId('gr-verdict').getAttribute('data-verdict')).toBe('unknown')
    expect(screen.getByTestId('pq-emissions').textContent).toContain('demo default (active-front-end)')
    expect(screen.getByTestId('pq-flicker').textContent).toContain('window 1')
    expect(screen.getByTestId('pq-gaps').hasAttribute('open')).toBe(true)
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

  it('an incomplete check never reads as a pass and says why flicker is not judged', async () => {
    api.get.mockResolvedValue({ ...CHECK, verdict: 'incomplete', worst: null, flicker: null, windows_state: 'stale', qualifier: null })
    mount(<PowerQualityBlock />)
    expect((await screen.findByTestId('pq-verdict')).getAttribute('data-verdict')).toBe('incomplete')
    expect(screen.getByText(PQ_HEADLINE.incomplete)).toBeTruthy()
    expect(screen.getByTestId('pq-windows').textContent).toContain(PQ_WINDOWS_WORDS.stale)
    expect(screen.queryByTestId('pq-worst')).toBeNull()
    expect(screen.queryByTestId('pq-qualifier')).toBeNull()
  })

  it('a project without a data-centre load shows no card or section', async () => {
    api.get.mockRejectedValue(refusal('pq_not_dc'))
    const { container } = mount(<><PowerQualityBlock /><PowerQualitySection /></>)
    await vi.waitFor(() => expect(container.innerHTML).toBe(''))
    expect(api.get).toHaveBeenCalled()
  })

  it('a project that is not open says so', async () => {
    api.get.mockRejectedValue(refusal('project_not_open'))
    mount(<PowerQualityBlock />)
    expect(await screen.findByText(/Open the project to check its power quality/)).toBeTruthy()
  })
})

describe('marginPct', () => {
  it('is the signed share of the limit, and a dash without one', () => {
    expect(marginPct({ margin: 2, limit: 3 })).toBe('+67 %')
    expect(marginPct({ margin: -0.78, limit: 4 })).toBe('-20 %')
    expect(marginPct({ margin: null, limit: 4 })).toBe('—')
    expect(marginPct({ margin: 1, limit: 0 })).toBe('—')
  })
})
