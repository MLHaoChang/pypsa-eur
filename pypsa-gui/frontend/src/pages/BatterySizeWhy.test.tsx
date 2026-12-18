// DC chain 19 PR 3: "Battery size and why". Guided rows give value, binding stage and reason per quantity; Expert
// adds every stage's drivers. Not sized is never 0; could-not-check leads, then out of date; a shortfall names
// both values; the availability row carries the subsystem caveat. The fixture is `bess_four_stage.size` output.
import { afterEach, describe, expect, it, vi } from 'vitest'
import { render, screen, cleanup, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import type { BessRequirement, BessTable } from '../api/bessRequirement'
import type { IntentJob } from '../api/intentComparison'
import BatterySizeWhy, { driverLabel, driverSource, num, refusalWords, sentence } from './BatterySizeWhy'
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
function renderIt(j: IntentJob = job(), sentSource: string | null = null) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(<QueryClientProvider client={client}><BatterySizeWhy name="Hub A" job={j} sentSource={sentSource} /></QueryClientProvider>)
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
    expect(e).toContain(`${q.energy_mwh.value!.toFixed(1)} MWh`)
    expect(e).toContain('Energy')
    expect(e).not.toMatch(/stage \d/)
    const s2 = SIZED.groups.load_side.stages[1]
    expect(e).toContain(driverLabel(s2.drivers.find(d => d.name === s2.binding)!))
    expect(text('bess-why-B-load_side-strings')).toContain('Availability')
    // Guided shows no driver table.
    expect(screen.queryByTestId('bess-why-B-load_side-drivers')).toBeNull()
  })

  it('names the shortfall with both values where the requirement is above what the network holds', async () => {
    api.get.mockResolvedValue(payload())
    renderIt()
    const q = SIZED.groups.load_side.quantities.energy_mwh
    expect(q.short).toBe(true)
    expect((await screen.findByTestId('bess-why-B-load_side-energy_mwh-short')).textContent)
      .toBe(`needs ${q.value!.toFixed(1)} MWh · network holds ${q.held!.toFixed(1)} MWh · short ${q.shortfall!.toFixed(1)} MWh`)
  })

  it('the availability row is the subsystem value with its caveat, never the critical-load availability', async () => {
    api.get.mockResolvedValue(payload())
    renderIt()
    const row = (await screen.findByTestId('bess-why-B-load_side-availability')).textContent ?? ''
    expect(row).toContain('BESS string availability (subsystem)')
    expect(row).not.toContain('Critical-load availability')
    expect(text('bess-why-B-load_side-subsystem')).toBe(`S${SIZED.groups.load_side.availability!.note.slice(1)}.`)
    expect(row).toContain('meets target')
  })

  it('reads not sized with its reason, never 0, and no reliability input says so', async () => {
    api.get.mockResolvedValue(payload({ intents: [{ intent: 'B', outcome: 'pass', bess_requirement: NO_REL }] }))
    renderIt()
    const s = (await screen.findByTestId('bess-why-B-load_side-strings')).textContent ?? ''
    expect(text('bess-why-B-load_side-strings-not-sized')).toBe('not sized: no per-string reliability input.')
    expect(s).not.toMatch(/\b0\b/)
    expect(screen.queryByTestId('bess-why-B-load_side-availability')).toBeNull()
    expect(text('bess-why-B-generation_side-note')).toContain('No generation-side battery')
    expect(text('bess-why-B-generation_side-power_mw')).toContain('not sized')
  })

  it('a placeholder reliability marks the availability indicative', async () => {
    api.get.mockResolvedValue(payload({ intents: [{ intent: 'B', outcome: 'pass', bess_requirement: PLACEHOLDER }] }))
    renderIt()
    expect((await screen.findByTestId('bess-why-B-load_side-indicative')).textContent ?? '')
      .toBe('Indicative only: the per-string reliability is a placeholder.')
    expect(text('bess-why-B-load_side-source')).toBe('Reliability source: placeholder.')
  })

  it('leads with could not check, then out of date, each sentence on its own line', async () => {
    api.get.mockResolvedValue(payload({ out_of_date: ['the saved network changed since the comparison ran'],
      could_not_check: ['the island sidecar could not be read', 'the study basis could not be read'] }))
    renderIt()
    await screen.findByTestId('bess-why-intent-B')
    const lines = [...screen.getByTestId('bess-why').querySelectorAll('[data-testid^="bess-why-could-not-check"], [data-testid^="bess-why-out-of-date"]')]
      .map(n => n.textContent)
    expect(lines).toEqual(['Could not check: the island settings could not be read.',
      'Could not check: the study basis could not be read.',
      'Out of date: the saved network changed since the comparison ran. Run again to see the figures.'])
  })

  it('a refused, a tableless and an unfinished intent each say why there is no table', async () => {
    api.get.mockResolvedValue(payload({ intents: [
      { intent: 'B', outcome: 'pass', bess_requirement: { refused: 'string_reliability.q: 1 must be below 1' } },
      { intent: 'C', outcome: 'aborted', bess_requirement: null },
    ] }))
    renderIt(job({ status: 'running', progress: { B: 'done', C: 'done', D: 'running', E: 'queued' } }))
    expect((await screen.findByTestId('bess-why-refused-B')).textContent ?? '')
      .toContain('Not sized. Per-string unavailability (fraction of time): 1 must be below 1.')
    expect(text('bess-why-refused-B')).not.toContain('string_reliability')
    expect(text('bess-why-notable-C')).toContain('. Stopped. No battery size: the loop stopped before a result.')
    expect(text('bess-why-notable-C')).not.toContain('aborted')
    expect(text('bess-why-state-D')).toMatch(/\. Running\.$/)
    expect(text('bess-why-state-E')).toMatch(/\. Queued\.$/)
    for (const id of ['bess-why-refused-B', 'bess-why-notable-C', 'bess-why-state-D']) expect(text(id).split(':').length).toBeLessThanOrEqual(2)
  })

  it('null: no intent comparison in this server session', async () => {
    api.get.mockResolvedValue(null)
    renderIt()
    expect((await screen.findByTestId('bess-why-none')).textContent ?? '')
      .toBe('No intent comparison has run since the app last started. Run one to size the battery.')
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
        expect(r).toContain(driverLabel(d))
        expect(r).toContain(driverSource(d))
        expect(r).not.toMatch(/\(issue \d+\)|\(stage \d\)/)
        expect(r.includes('binds')).toBe(d.name === st.binding)
      }
    }
    const basis = text('bess-why-B-load_side-target-basis')
    expect(basis).toMatch(/^Downtime: [\d.]+ minutes per year\. Target from the study basis: loss of load expectation 0\.876 h\/yr\.$/)
    for (const st of g.stages) for (const d of st.drivers) {
      const src = text(`bess-why-B-load_side-stage-${st.stage}-${d.name}`)
      expect(src).not.toMatch(/\(AS-\d+\)|\(DC chain \d+\)|stage \d/)
    }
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

  it('words: one sentence each, internal references dropped, refusals open with the field label', () => {
    expect(sentence('no availability target (issue 17)')).toBe('no availability target.')
    expect(sentence('envelope floor (AS-03), raised by a run (DC chain 07)')).toBe('envelope floor, raised by a run.')
    expect(sentence('done.')).toBe('done.')
    expect(refusalWords('string_reliability.mttr_hours: must be above 0')).toBe('Repair time per string (h): must be above 0.')
    expect(refusalWords("string_reliability.source: 'x' is not one of a, b")).toBe("Reliability source: 'x' is not one of a, b.")
  })

  it('a payload of another run is not shown as this run\'s', async () => {
    api.get.mockResolvedValue(payload({ job_id: 'old' }))
    renderIt()
    expect((await screen.findByTestId('bess-why-other-run')).textContent).toBe('The battery size of this run is not read yet.')
    expect(screen.queryByTestId('bess-why-intent-B')).toBeNull()
  })

  it('keeps the reliability source visible when the availability stage had it but could not size', async () => {
    const table = structuredClone(SIZED) as BessTable
    const g = table.groups.load_side
    g.availability = null
    g.quantities.strings = { ...g.quantities.strings, status: 'not_sized', value: null, binding_stage: null,
      reason: 'the target is not met within 54 strings at q = 0.5' }
    api.get.mockResolvedValue(payload({ intents: [{ intent: 'B', outcome: 'pass', bess_requirement: table }] }))
    renderIt(job(), 'placeholder')
    const row = (await screen.findByTestId('bess-why-B-load_side-strings')).textContent
    expect(row).toBe('Backup stringsnot sized: the target is not met within 54 strings at a per-string unavailability of 0.5.'
      + ' Reliability source: placeholder.')
  })

  it('a small sized value never reads as 0', () => {
    expect(num(0.04, 'MWh')).toBe('0.040 MWh')
    expect(num(0, 'MW')).toBe('0.0 MW')
    expect(num(12.345, 'MW')).toBe('12.3 MW')
    expect(num(1, 'strings')).toBe('1 string')
  })

  it('a read error says so in plain words', async () => {
    api.get.mockRejectedValue(new Error('boom'))
    renderIt()
    expect((await screen.findByTestId('bess-why-error')).textContent).toBe('The battery size could not be read. Try again in a moment.')
  })
})
