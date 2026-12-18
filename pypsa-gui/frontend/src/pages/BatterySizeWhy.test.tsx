// DC chain 19 PR 3: "Battery size and why". Guided rows give value, binding stage and reason per quantity; Expert
// adds every stage's drivers. Not sized is never 0; could-not-check leads, then out of date; a shortfall names
// both values; the availability row carries the subsystem caveat. The fixture is `bess_four_stage.size` output.
import { afterEach, describe, expect, it, vi } from 'vitest'
import { render, screen, cleanup, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import type { BessRequirement, BessTable } from '../api/bessRequirement'
import type { IntentJob } from '../api/intentComparison'
import BatterySizeWhy from './BatterySizeWhy'
import tables from './__fixtures__/bessRequirement.json'

const api = vi.hoisted(() => ({ get: vi.fn() }))
vi.mock('../api/bessRequirement', async () => {
  const real = await vi.importActual<typeof import('../api/bessRequirement')>('../api/bessRequirement')
  return { ...real, bessRequirementApi: api }
})
const ui = vi.hoisted(() => ({ uiMode: 'guided' as 'guided' | 'expert' }))
vi.mock('../store/uiStore', () => ({ useUIStore: (sel: (s: typeof ui) => unknown) => sel(ui) }))

const SIZED = tables.sized as unknown as BessTable
const NO_REL = tables.no_reliability as unknown as BessTable
const PLACEHOLDER = tables.placeholder as unknown as BessTable

const payload = (over: Partial<BessRequirement> = {}): BessRequirement => ({
  job_id: 'j1', status: 'done', error: null, finished_at: null, sidecars_changed: [],
  intents: [{ intent: 'B', outcome: 'pass', bess_requirement: SIZED }], out_of_date: [], could_not_check: [], ...over,
})
const job = (over: Partial<IntentJob> = {}): IntentJob => ({
  job_id: 'j1', status: 'done', progress: { B: 'done' }, rows: [], error: null, ...over,
})
function renderIt(j: IntentJob = job()) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(<QueryClientProvider client={client}><BatterySizeWhy name="Hub A" job={j} /></QueryClientProvider>)
}
const text = (id: string) => screen.getByTestId(id).textContent ?? ''

afterEach(() => { cleanup(); api.get.mockReset(); ui.uiMode = 'guided' })

describe('BatterySizeWhy', () => {
  it('Guided: one row per quantity with the value, binding stage and its driver', async () => {
    api.get.mockResolvedValue(payload())
    renderIt()
    await screen.findByTestId('bess-why-intent-B')
    const q = SIZED.groups.load_side.quantities
    const e = text('bess-why-B-load_side-energy_mwh')
    expect(e).toContain('Usable energy')
    expect(e).toContain(`${q.energy_mwh.value} MWh`)
    expect(e).toContain('stage 2 (energy)')
    const s2 = SIZED.groups.load_side.stages[1]
    expect(e).toContain(s2.drivers.find(d => d.name === s2.binding)!.label)
    expect(text('bess-why-B-load_side-strings')).toContain('stage 4 (availability)')
    // Guided shows no driver table.
    expect(screen.queryByTestId('bess-why-B-load_side-drivers')).toBeNull()
  })

  it('names the shortfall with both values where the requirement is above what the network holds', async () => {
    api.get.mockResolvedValue(payload())
    renderIt()
    const q = SIZED.groups.load_side.quantities.energy_mwh
    expect(q.short).toBe(true)
    expect((await screen.findByTestId('bess-why-B-load_side-energy_mwh-short')).textContent ?? '')
      .toBe(`the network holds ${q.held!.toLocaleString(undefined, { maximumFractionDigits: 2 })} MWh: short by ${
        q.shortfall!.toLocaleString(undefined, { maximumFractionDigits: 2 })} MWh`)
  })

  it('the availability row is the subsystem value with its caveat, never the critical-load availability', async () => {
    api.get.mockResolvedValue(payload())
    renderIt()
    const row = (await screen.findByTestId('bess-why-B-load_side-availability')).textContent ?? ''
    expect(row).toContain('BESS string availability (subsystem)')
    expect(row).not.toContain('Critical-load availability')
    expect(text('bess-why-B-load_side-subsystem')).toBe(SIZED.groups.load_side.availability!.note)
    expect(row).toContain('meets target')
  })

  it('reads not sized with its reason, never 0, and no reliability input says so', async () => {
    api.get.mockResolvedValue(payload({ intents: [{ intent: 'B', outcome: 'pass', bess_requirement: NO_REL }] }))
    renderIt()
    const s = (await screen.findByTestId('bess-why-B-load_side-strings')).textContent ?? ''
    expect(s).toContain('not sized')
    expect(s).toContain('no per-string reliability input')
    expect(s).not.toMatch(/\b0\b/)
    expect(screen.queryByTestId('bess-why-B-load_side-availability')).toBeNull()
    expect(text('bess-why-B-generation_side-note')).toContain('no generation-side battery')
    expect(text('bess-why-B-generation_side-power_mw')).toContain('not sized')
  })

  it('a placeholder reliability marks the availability indicative', async () => {
    api.get.mockResolvedValue(payload({ intents: [{ intent: 'B', outcome: 'pass', bess_requirement: PLACEHOLDER }] }))
    renderIt()
    expect((await screen.findByTestId('bess-why-B-load_side-indicative')).textContent ?? '')
      .toBe('indicative only: the per-string reliability is a placeholder')
  })

  it('leads with could not check, then out of date, each sentence on its own line', async () => {
    api.get.mockResolvedValue(payload({ out_of_date: ['the saved network changed since the comparison ran'],
      could_not_check: ['the island sidecar could not be read', 'the study basis could not be read'] }))
    renderIt()
    await screen.findByTestId('bess-why-intent-B')
    const lines = [...screen.getByTestId('bess-why').querySelectorAll('[data-testid^="bess-why-could-not-check"], [data-testid^="bess-why-out-of-date"]')]
      .map(n => n.textContent)
    expect(lines).toEqual(['Could not check: the island sidecar could not be read',
      'Could not check: the study basis could not be read',
      'Out of date: the saved network changed since the comparison ran'])
  })

  it('a refused, a tableless and an unfinished intent each say why there is no table', async () => {
    api.get.mockResolvedValue(payload({ intents: [
      { intent: 'B', outcome: 'pass', bess_requirement: { refused: 'string_reliability.q: 1 must be below 1' } },
      { intent: 'C', outcome: 'aborted', bess_requirement: null },
    ] }))
    renderIt(job({ status: 'running', progress: { B: 'done', C: 'done', D: 'running', E: 'queued' } }))
    expect((await screen.findByTestId('bess-why-refused-B')).textContent ?? '')
      .toContain('not sized: string_reliability.q: 1 must be below 1')
    expect(text('bess-why-notable-C')).toContain('no table')
    expect(text('bess-why-state-D')).toContain('running')
    expect(text('bess-why-state-E')).toContain('queued')
  })

  it('null: no intent comparison in this server session', async () => {
    api.get.mockResolvedValue(null)
    renderIt()
    expect((await screen.findByTestId('bess-why-none')).textContent ?? '')
      .toContain('No intent comparison in this server session')
  })

  it('Expert: every stage with its drivers, the binding one marked, and the target basis cited', async () => {
    ui.uiMode = 'expert'
    api.get.mockResolvedValue(payload())
    renderIt()
    await screen.findByTestId('bess-why-B-load_side-drivers')
    const g = SIZED.groups.load_side
    for (const st of g.stages) {
      for (const d of st.drivers) {
        const r = text(`bess-why-B-load_side-stage-${st.stage}-${d.name}`)
        expect(r).toContain(d.label)
        expect(r).toContain(d.source)
        expect(r.includes('binds')).toBe(d.name === st.binding)
      }
    }
    const basis = text('bess-why-B-load_side-target-basis')
    expect(basis).toContain('Target from the study basis: Loss of load expectation 0.88 h/yr')
    expect(basis).toContain(`Cited, not redefined: ${SIZED.site_metric.label}`)
    // Guided rows stay in Expert: the two views agree.
    expect(screen.getByTestId('bess-why-B-load_side-power_mw')).toBeTruthy()
  })

  it('refetches when the run moves on', async () => {
    api.get.mockResolvedValue(payload())
    const { rerender } = renderIt(job({ status: 'running', progress: { B: 'running' } }))
    await waitFor(() => expect(api.get).toHaveBeenCalledTimes(1))
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    rerender(<QueryClientProvider client={client}><BatterySizeWhy name="Hub A" job={job()} /></QueryClientProvider>)
    await waitFor(() => expect(api.get).toHaveBeenCalledTimes(2))
  })
})
