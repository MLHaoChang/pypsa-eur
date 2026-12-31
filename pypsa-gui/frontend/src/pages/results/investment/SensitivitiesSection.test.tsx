// Business case 20: the investment case's Sensitivities section. The words in
// both modes (UX 38 #1: no "solve" or "dispatch" in Guided), money and IRR
// formats (#2), partial and failed rows with their reasons as visible text and
// "N of 10 steps finished" (#4), the disabled reason (#6) and the not-modelled
// line on screen (#7).
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { icSensitivitiesApi, type SensitivitiesPayload } from '../../../api/icSensitivities'
import { useUIStore } from '../../../store/uiStore'
import SensitivitiesSection, {
  BLOCKED_TEXT, IRR_FORMAT, NOT_MODELLED, WORDS, irrStepNotes, precisionNote, npvFormat, stepStateText, tornadoRows,
} from './SensitivitiesSection'

vi.mock('../../../api/icSensitivities', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../../api/icSensitivities')>()
  return { ...actual, icSensitivitiesApi: { get: vi.fn(), start: vi.fn(), abort: vi.fn() } }
})
const api = vi.mocked(icSensitivitiesApi)

const DRIVERS: SensitivitiesPayload['drivers'] = [
  { key: 'ppa_price', label: 'PPA price', step: 0.1, mode: 'relative', unit: '%' },
  { key: 'capex', label: 'Capex', step: 0.15, mode: 'relative', unit: '%' },
  { key: 'opex', label: 'Opex', step: 0.15, mode: 'relative', unit: '%' },
  { key: 'discount_rate', label: 'Discount rate', step: 0.01, mode: 'points', unit: 'pp' },
  { key: 'degradation', label: 'Degradation', step: 0.0025, mode: 'points', unit: 'pp/yr' },
]

function payload(steps: SensitivitiesPayload['steps'], extra: Partial<SensitivitiesPayload> = {}): SensitivitiesPayload {
  return {
    run_id: 'r', status: 'running', drivers: DRIVERS, steps,
    base: { npv: 7_900_000, irr: 0.0712, currency: 'EUR', owner: 'ipp' },
    out_of_date: false, stale_reason: null, ...extra,
  }
}

// Three finished, one failed with its reason, one stopped, the rest queued or running.
const PARTIAL = payload({
  'ppa_price:low': { status: 'done', npv: 6_700_000, irr: 0.062 },
  'ppa_price:high': { status: 'done', npv: 9_100_000, irr: 0.081 },
  'capex:low': { status: 'done', npv: 9_000_000, irr: 0.085 },
  'capex:high': { status: 'failed', reason: 'the optimisation found no answer (infeasible)' },
  'opex:low': { status: 'stopped' },
  'opex:high': { status: 'running' },
  'discount_rate:low': { status: 'queued' }, 'discount_rate:high': { status: 'queued' },
  'degradation:low': { status: 'queued' }, 'degradation:high': { status: 'queued' },
})

function show(data: SensitivitiesPayload | null, mode: 'guided' | 'expert' = 'guided', blocked: Parameters<typeof SensitivitiesSection>[0]['blocked'] = null) {
  api.get.mockResolvedValue(data)
  useUIStore.setState({ uiMode: mode, currentProject: 'P' })
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(<QueryClientProvider client={qc}><SensitivitiesSection blocked={blocked} /></QueryClientProvider>)
}

beforeEach(() => vi.clearAllMocks())
afterEach(cleanup)

describe('the words', () => {
  it('Guided never says solve or dispatch; Expert may', () => {
    for (const w of Object.values(WORDS.guided)) expect(w).not.toMatch(/solve|dispatch/i)
    // Said once, with no "; " join (UX 39 #3): the intro says how a step runs.
    expect(WORDS.guided.note).toBe('Each step changes one driver. The others stay at the base.')
    expect(WORDS.expert.note).toBe(WORDS.guided.note)
    expect(NOT_MODELLED).toBe('Not modelled: price paths, weather years and probabilities.')
    for (const w of [...Object.values(WORDS.guided), ...Object.values(WORDS.expert), NOT_MODELLED]) expect(w).not.toContain('; ')
  })

  it.each(['guided', 'expert'] as const)('the %s view shows its own intro and note', async mode => {
    show(PARTIAL, mode)
    await screen.findByTestId('ic-sens-steps')
    expect((await screen.findByTestId('ic-sens-intro')).textContent).toContain(WORDS[mode].intro)
    expect(screen.getByTestId('ic-sensitivities').textContent).toContain(WORDS[mode].note)
    if (mode === 'guided') expect(screen.getByTestId('ic-sensitivities').textContent ?? '').not.toMatch(/solve|dispatch/i)
  })
})

describe('a partial run', () => {
  it('shows each stopped or failed step with its reason as text, and counts the finished ones', async () => {
    show(PARTIAL)
    const failed = await screen.findByTestId('ic-sens-step-capex-high')
    expect((failed).getAttribute('data-status')).toBe('failed')
    expect((failed).textContent).toMatch(/Failed: the optimisation found no answer$/)
    expect((screen.getByTestId('ic-sens-step-opex-low')).textContent).toContain('Stopped before it ran')
    expect((screen.getByTestId('ic-sens-step-opex-high')).textContent).toContain('Running')
    expect((screen.getByTestId('ic-sens-step-degradation-low')).textContent).toContain('Waiting in queue')
    expect((screen.getByTestId('ic-sens-step-ppa_price-low')).textContent).toContain('Finished')
    expect((screen.getByTestId('ic-sens-caption')).textContent).toContain('3 of 10 steps finished.')
    // The state is its own column: no dash before it (UX 39 #2).
    expect(screen.getByTestId('ic-sens-steps').textContent).not.toContain('—')
    expect((screen.getByTestId('ic-sens-steps')).getAttribute('aria-busy')).toBe('true')
    // Only a driver with both ends finished is drawn.
    expect(within(screen.getByTestId('ic-sens-tornado')).getAllByTestId('tornado-bar')
      .map(b => b.getAttribute('data-key'))).toEqual(['ppa_price'])
    expect(screen.getByTestId('ic-sens-stop')).toBeTruthy()
  })

  it('reads every state in plain words', () => {
    expect(stepStateText({ status: 'stale' })).toBe('Out of date')
    expect(stepStateText({ status: 'failed' })).toBe('Failed: the step stopped')
    // Guided ends before the solver's term in brackets; Expert keeps it (UX 39 #1).
    const infeasible = { status: 'failed', reason: 'the optimisation found no answer (infeasible)' } as const
    expect(stepStateText(infeasible, 'guided')).toBe('Failed: the optimisation found no answer')
    expect(stepStateText(infeasible, 'expert')).toBe('Failed: the optimisation found no answer (infeasible)')
    expect(stepStateText(undefined)).toBe('Not run yet')
  })

  it('counts all ten when the run is done', async () => {
    const steps = Object.fromEntries(DRIVERS.flatMap(d => ['low', 'high'].map(s => [
      `${d.key}:${s}`, { status: 'done' as const, npv: 7e6 + (s === 'low' ? -1 : 1) * 1e5, irr: 0.07 }])))
    show(payload(steps, { status: 'done' }))
    expect((await screen.findByTestId('ic-sens-caption')).textContent).toContain('All 10 steps finished.')
    expect((screen.getByTestId('ic-sens-steps')).getAttribute('aria-busy')).toBe('false')
  })
})

describe('the figures', () => {
  it('writes NPV as money with the minus first, and IRR in % with changes in pp', () => {
    const f = npvFormat('EUR')
    expect(f.value(-1_200_000)).toMatch(/^-€\s?1\.2\s?m$/)
    expect(f.value(7_900_000)).toMatch(/^€\s?7\.9\s?m$/)
    expect(f.axis).toBe('NPV (€)')
    // The change is the step minus the base: above the base reads "+", below "-" (GK B #2288).
    expect(f.delta(8e6, 7e6)).toMatch(/^\+/)
    expect(f.delta(6e6, 7e6)).toMatch(/^-/)
    expect(IRR_FORMAT.value(0.0712)).toBe('7.12\u00a0%')
    expect(IRR_FORMAT.value(-0.005)).toBe('-0.50\u00a0%')
    expect(IRR_FORMAT.delta(0.081, 0.0712)).toBe('+0.98\u00a0pp')
    expect(IRR_FORMAT.delta(0.062, 0.0712)).toBe('-0.92\u00a0pp')
    expect(IRR_FORMAT.axis).toBe('IRR (%)')
  })

  it('names the base case and the steps whose IRR hangs on its early income, on the IRR view only', async () => {
    show(payload({ ...PARTIAL.steps, 'ppa_price:high': { status: 'done', npv: 9_100_000, irr: 0.081, irr_note: 'Why.', irr_note_figures: '4.3 % instead of 8.1 %' } },
      { base: { npv: 1, irr: 0.07, irr_note: 'Base why.', currency: 'EUR', owner: 'ipp' } }))
    await screen.findByTestId('ic-sens-measure-irr')
    expect(screen.queryByTestId('ic-sens-irr-note')).toBeNull()
    fireEvent.click(screen.getByTestId('ic-sens-measure-irr'))
    expect(screen.getAllByTestId('ic-sens-irr-note').map(n => n.textContent)).toEqual(['Base case: Base why.', expect.stringMatching(/^The same holds for: PPA price \+10.*: 4\.3 % instead of 8\.1 %\.$/)])
  })

  it('says how far the gaps reach, and which steps they leave open', () => {
    const base = { npv: 1_000_000, irr: 0.07, currency: 'EUR', precision: 26_992 }
    const step = (npv: number, precision: number | null) => ({ status: 'done' as const, npv, irr: 0.07, precision })
    const steps = { 'ppa_price:low': step(1_040_000, 20_000), 'ppa_price:high': step(1_060_000, 20_000), 'capex:low': step(5_000_000, null) }
    const said = precisionNote(payload(steps, { base }), 'EUR')!
    expect(said).toMatch(/about €\s?47\s?k\. These steps move the NPV by less, so they decide nothing: PPA price −10\s%\. How far these steps can be trusted is not known: .*−/)
    expect(said).not.toContain('PPA price +')
    expect(precisionNote(payload({ 'ppa_price:high': step(2_000_000, 0) }, { base }), 'EUR')).not.toContain('decide nothing')
    expect(precisionNote(payload(steps, { base: { ...base, precision: null } }), 'EUR')).toBeNull()
  })

  it('says the first note in full where only steps have one', () => {
    const step = (figures: string) => ({ status: 'done' as const, npv: 1, irr: 0.08, irr_note: `Why ${figures}.`, irr_note_figures: figures })
    const rec = payload({ ...PARTIAL.steps, 'ppa_price:low': step('A'), 'ppa_price:high': step('B') })
    const [first, others, ...more] = irrStepNotes(rec)
    expect(first).toMatch(/^PPA price .*: Why A\.$/)
    expect(others).toMatch(/^The same holds for: PPA price \+10.*: B\.$/)
    expect(more).toEqual([])
    expect(irrStepNotes(PARTIAL)).toEqual([])
  })

  it('the IRR toggle draws IRR bars from the same steps', async () => {
    show(PARTIAL)
    fireEvent.click(await screen.findByTestId('ic-sens-measure-irr'))
    expect((screen.getByTestId('ic-sens-measure-irr')).getAttribute('aria-pressed')).toBe('true')
    expect(screen.getByText('IRR by driver')).toBeTruthy()
    expect(screen.getByText('IRR (%)')).toBeTruthy()
    const rows = tornadoRows(PARTIAL, 'irr')
    expect(rows.map(r => [r.key, r.npv_low, r.npv_high])).toEqual([['ppa_price', 0.062, 0.081]])
  })
})

describe('the states', () => {
  it('says why the run is disabled, as text beside it', async () => {
    show(null, 'guided', 'not_run')
    expect(((await screen.findByTestId('ic-sens-run')) as HTMLButtonElement).disabled).toBe(true)
    expect((screen.getByTestId('ic-sens-blocked')).textContent).toContain(BLOCKED_TEXT.not_run)
  })

  it('shows what is not modelled on screen, before and after a run', async () => {
    show(null)
    expect((await screen.findByTestId('ic-sens-not-modelled')).textContent).toContain(NOT_MODELLED)
    cleanup()
    show(PARTIAL)
    expect((await screen.findByTestId('ic-sens-not-modelled')).textContent).toContain(NOT_MODELLED)
  })

  it('an out-of-date run says so and draws nothing', async () => {
    show(payload(PARTIAL.steps, { status: 'done', out_of_date: true }))
    expect((await screen.findByTestId('ic-sens-out-of-date')).textContent).toContain(BLOCKED_TEXT.out_of_date)
    expect(screen.queryByTestId('ic-sens-tornado')).toBeNull()
  })
})
