// Obstacle 5, part (guided-mode spec §2.9): a failed or inconclusive MC
// certification told the user nothing about what to do next, and the "ok"
// completeness chips were brand red (the accent) — read as errors.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { resultsApi } from '../../api/simulation'
import { useUIStore } from '../../store/uiStore'
import {
  CERTIFICATION_NEXT,
  certificationHeadline, EhReferenceDesignPanel, statusTone,
} from './EhReferenceDesignPanel'

vi.mock('../../api/simulation', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../api/simulation')>()
  const none = () => vi.fn().mockResolvedValue(null)
  return {
    ...actual,
    resultsApi: {
      ...actual.resultsApi,
      getEhStudy: none(), getEhReferenceDesign: vi.fn(), getEhRedundancy: none(),
      getEhLevers: none(), getEhDtc: none(), getEhDtcPlanning: none(),
      getEhReadiness: none(), getEhTemplate: none(),
    },
  }
})

const FAIL_NEXT = 'Next: tighten the energy target or add firm capacity — press Ask the assistant for a reviewed recommendation.'
// W3b-R: the draws and the target are the reliability goal's, linked by the line.
const INCONCLUSIVE_NEXT = 'Next: run the study again: it now draws outages until the goal is decided. Not decided is not a failure.'
const NO_TARGET_NEXT = 'Next: set an allowed shortfall in the reliability goal to get a verdict.'
const GOAL_LINK = 'Change in Scenarios & optimisation ›'

function report(payload: Record<string, unknown>) {
  return {
    archetype: 'strong_grid', pack_hash: 'h', assumptions_hash: 'a',
    completeness: { target: 'ok', certification: 'ok' },
    sections: { certification: { status: 'ok', note: null, payload: {
      metric: 'mc_lole', lole_h_per_year: 12, horizon_years: 1, lole_ci: [10, 14],
      ...payload } } },
  } as never
}

beforeEach(() => { useUIStore.setState({ currentProject: 'Demo' }) })
afterEach(() => { cleanup(); vi.clearAllMocks() })

describe('certificationHeadline.next', () => {
  it.each([
    ['fail', 3, FAIL_NEXT],
    ['inconclusive', 3, INCONCLUSIVE_NEXT],
    ['pass', 3, null],
  ])('verdict %s → next', (verdict, target, next) => {
    expect(certificationHeadline(report({ verdict, target_lole_h: target }))!.next).toBe(next)
  })

  it('inconclusive held by an outage too rare for the runs → the study\'s own sentence, not more draws', () => {
    const next = certificationHeadline(report({ verdict: 'inconclusive', target_lole_h: 13,
      rare_outages_held: { text: 'It would take 3,585 runs.', names: ['grid_import'], draws_needed: 3585 } }))!.next
    expect(next).toBe('It would take 3,585 runs.')
  })

  it('an undecided study → its own sentence', () => {
    const cert = certificationHeadline(report({ verdict: 'inconclusive', target_lole_h: 3, undecided: 'Reliability goal not decided: after 256,000 simulated draws, the most there are, it is not clear whether the goal is met.' }))!
    expect(cert.next).toBe('Reliability goal not decided: after 256,000 simulated draws, the most there are, it is not clear whether the goal is met.')
  })

  it('a missed goal\'s range has no upper end, per year', () => {
    expect(certificationHeadline(report({ verdict: 'fail', target_lole_h: 3, lole_h_per_year: 9, horizon_years: 2,
      lole_ci: [12, null] }))!.ci).toEqual([6, null])
  })

  it('inconclusive because of how full the storage starts → that reason, not more draws', () => {
    expect(certificationHeadline(report({ verdict: 'inconclusive', target_lole_h: 13,
      undecided_by_start: 'the goal is open' }))!.next).toBe('Reliability goal not decided: the goal is open.')
    expect(certificationHeadline(report({ verdict: 'inconclusive', target_lole_h: 13,
      undecided_by_start: { a: 1 } }))!.next).toBe(INCONCLUSIVE_NEXT)
  })

  it('a damaged reason of an imported study → the usual next step, never an object on the page', () => {
    for (const held of [{}, { text: { a: 1 } }, 'x', 3]) {
      expect(certificationHeadline(report({ verdict: 'inconclusive', target_lole_h: 13,
        rare_outages_held: held }))!.next).toBe(INCONCLUSIVE_NEXT)
    }
  })

  it('assumed failure data → the study\'s own sentence, whatever the verdict', () => {
    const said = { text: 'Reliability goal reached even in the bad case.', figure: '8 h a year in the bad case', notes: [] }
    expect(certificationHeadline(report({ verdict: 'pass', target_lole_h: 13, assumed_ranges: said }))!.next)
      .toBe('Reliability goal reached even in the bad case. Shortfall: 8 h a year in the bad case.')
    expect(certificationHeadline(report({ verdict: 'fail', target_lole_h: 13,
      assumed_ranges: { text: 'Not reached.', figure: '20 h a year even in the good case', notes: [] } }))!.next)
      .toBe(`Not reached. Shortfall: 20 h a year even in the good case. ${CERTIFICATION_NEXT.fail}`)
    for (const bad of [{}, 'x', { text: 3, figure: 'y', notes: [{ a: 1 }] }]) {
      expect(certificationHeadline(report({ verdict: 'pass', target_lole_h: 13, assumed_ranges: bad }))!.next).toBeNull()
    }
  })

  it('supply without failure data holds the goal back → that sentence is the next step', () => {
    const cert = { verdict: 'inconclusive', target_lole_h: 13 }
    const said = { names: ['Solar 1'], text: 'Reliability goal not decided. No data for Solar 1.' }
    expect(certificationHeadline(report({ ...cert, no_failure_data: { ...said, holds: true } }))!.next).toBe(said.text)
    expect(certificationHeadline(report({ ...cert, no_failure_data: said }))!.next).toBe(INCONCLUSIVE_NEXT)
  })

  it('inconclusive held by a feeder bound → the feeder, not more draws (GK A F6\')', () => {
    const next = certificationHeadline(report({ verdict: 'inconclusive', target_lole_h: 3,
      feeder_bound: { pockets: [{ buses: ['it_bus'], feeders: ['site_transformer'],
        bound_h_per_year: 43.8 }], chained: [] } }))!.next
    expect(next).toMatch(/second feeder/)
    expect(next).not.toMatch(/run the study again/)
  })

  it('a critical load below the IT load → correct it, not more draws (E6-04)', () => {
    const next = certificationHeadline(report({ verdict: 'inconclusive', target_lole_h: 3,
      critical_load_note: 'The critical bus carries less than the IT load.' }))!.next
    expect(next).toBe('The critical bus carries less than the IT load. Next: let the critical bus carry the IT load '
      + 'in the Data centre card, then run the study again.')
  })

  it('feeders that can fail together → what the note says, not a second feeder', () => {
    const next = certificationHeadline(report({ verdict: 'inconclusive', target_lole_h: 3,
      feeder_bound: { pockets: [], chained: ['fa', 'fb'], unbounded: ['fa and fb can fail together'] } }))!.next
    expect(next).toMatch(/as the note says/)
    expect(next).not.toMatch(/second feeder/)
  })

  it('inconclusive held by a branch without a second way → change that connection (E4-13)', () => {
    const next = certificationHeadline(report({ verdict: 'inconclusive', target_lole_h: 3,
      feeder_bound: { pockets: [], chained: [], branches: ['t1'], unbounded: ['Loads depend on “t1”'] } }))!.next
    expect(next).toBe('Next: change the connection that the note names; more draws would not settle this verdict.')
  })

  it('a feeder without outage data → ask for its data first (GK R2)', () => {
    const next = certificationHeadline(report({ verdict: 'inconclusive', target_lole_h: 3,
      feeder_bound: { pockets: [{ buses: ['crit'], feeders: ['crit_feeder'],
        bound_h_per_year: 8760, no_data: ['crit_feeder'] }], chained: [] } }))!.next
    expect(next).toMatch(/^Next: add outage data for the must-stay-on bus's feeder/)
    expect(next).not.toMatch(/run the study again/)
  })

  // template-e2e 21: a goal under the resolution floor names the draws, not
  // a tighter plan (Guided's verdict says the same).
  it('inconclusive below the floor → the minimum draws', () => {
    expect(certificationHeadline(report({ verdict: 'inconclusive', target_lole_h: 3,
      below_floor: true, min_draws: 18 }))!.next).toBe(
      'Next: run the study again: it now draws outages until the goal is decided. With fewer than 18 draws, the smallest shortfall it can show is above your goal, so a tighter plan cannot settle it.')
    expect(certificationHeadline(report({ verdict: 'inconclusive', target_lole_h: 0,
      below_floor: true, min_draws: null }))!.next).toBe(
      'Next: allow some shortfall in the reliability goal. No number of draws can show that a 0 h/yr goal is met.')
    expect(certificationHeadline(report({ verdict: 'inconclusive', target_lole_h: 3,
      below_floor: false }))!.next).toBe(INCONCLUSIVE_NEXT)
    // GK A ask 1: past the 256,000-draw limit no count is named.
    expect(certificationHeadline(report({ verdict: 'inconclusive', target_lole_h: 0.01,
      below_floor: true, min_draws: 256_001 }))!.next).toBe(
      'Next: allow more shortfall in the reliability goal. Even 256,000 draws (the most there are) could not show that this goal is met.')
    expect(certificationHeadline(report({ verdict: 'inconclusive', target_lole_h: 0.01,
      below_floor: true, min_draws: 256_000 }))!.next).toMatch(/fewer than 256000 draws/)
  })

  it('inconclusive below the floor on 3 h steps → names one full time step (E4-03)', () => {
    expect(certificationHeadline(report({ verdict: 'inconclusive', target_lole_h: 3, below_floor: true,
      min_draws: 18, clock: { step_hours: [3], stores_weight_hours: [3], notes: [] } }))!.next).toBe(
      'Next: run the study again: it now draws outages until the goal is decided. With fewer than 18 draws, one full time step without supply is already above your goal, so a tighter plan cannot settle it.')
  })

  it('no target (verdict null) → set a target', () => {
    expect(certificationHeadline(report({ verdict: null, target_lole_h: null }))!.next)
      .toBe(NO_TARGET_NEXT)
  })

  it("metric 'none' → set a target", () => {
    expect(certificationHeadline(report({ metric: 'none', verdict: null }))!.next)
      .toBe(NO_TARGET_NEXT)
  })
})

describe('rendered next step', () => {
  async function renderWith(payload: Record<string, unknown>) {
    vi.mocked(resultsApi.getEhReferenceDesign).mockResolvedValue(report(payload))
    const user = userEvent.setup()
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    render(<QueryClientProvider client={client}><EhReferenceDesignPanel /></QueryClientProvider>)
    await user.click(screen.getByTestId('eh-reference-design-toggle'))
    await screen.findByTestId('eh-report')
  }

  it('renders under a failed verdict', async () => {
    await renderWith({ verdict: 'fail', target_lole_h: 3 })
    expect(screen.getByTestId('eh-certification-verdict').dataset.verdict).toBe('fail')
    expect(screen.getByTestId('eh-certification-next').textContent).toBe(FAIL_NEXT)
  })

  it('renders for inconclusive and for no target, not for pass', async () => {
    await renderWith({ verdict: 'inconclusive', target_lole_h: 3 })
    expect(screen.getByTestId('eh-certification-next').textContent).toBe(INCONCLUSIVE_NEXT + GOAL_LINK)
    expect(screen.getByTestId('eh-certification-next-goal').textContent).toBe(GOAL_LINK)
    cleanup()
    await renderWith({ verdict: null, target_lole_h: null })
    expect(screen.getByTestId('eh-certification-next').textContent).toBe(NO_TARGET_NEXT + GOAL_LINK)
    cleanup()
    await renderWith({ verdict: 'pass', target_lole_h: 30 })
    expect(screen.queryByTestId('eh-certification-next')).toBeNull()
  })
})

describe('statusTone', () => {
  it("'ok' uses the success tone, not the accent, and differs from not_established", () => {
    expect(statusTone('ok')).not.toContain('accent')
    expect(statusTone('ok')).toBe('text-success')
    expect(statusTone('ok')).not.toBe(statusTone('not_established'))
    expect(statusTone('not_established')).toBe('text-warn')
    expect(statusTone('skipped')).toBe('text-muted')
  })
})

describe('Expert says the verdict in the words Guided uses (asset-walk 2026-11-17)', () => {
  async function renderWith(payload: Record<string, unknown>) {
    vi.mocked(resultsApi.getEhReferenceDesign).mockResolvedValue(report(payload))
    const user = userEvent.setup()
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    render(<QueryClientProvider client={client}><EhReferenceDesignPanel /></QueryClientProvider>)
    await user.click(screen.getByTestId('eh-reference-design-toggle'))
    await screen.findByTestId('eh-report')
  }

  it.each([['pass', 'Reliability goal reached'], ['fail', 'Reliability goal not reached'], ['inconclusive', 'Reliability goal not decided']])(
    '%s → "%s", as Guided headline says it', async (verdict, words) => {
      await renderWith({ verdict, target_lole_h: 3 })
      expect(screen.getByTestId('eh-certification-verdict').textContent!.startsWith(`${words} (`)).toBe(true)
    })

  it('names the must-stay-on feeder note in plain names', async () => {
    await renderWith({ verdict: 'fail', target_lole_h: 3, mc_lole_h: 87.6,
      critical_feeder_note: 'Must-stay-on feeders: added in closed form for hospital_feeder: …' })
    expect(screen.getByTestId('eh-certification-feeders').textContent)
      .toBe('Must-stay-on feeders: added in closed form for Hospital feeder: …')
  })

  it('shows the note on a long repair', async () => {
    const note = 'The longest repair (1,000 h) is longer than the 168 h modelled at a time. It is cut off at the end.'
    await renderWith({ verdict: 'pass', target_lole_h: 3, mc_lole_h: 1, repair_note: note })
    const line = screen.getByTestId('eh-certification-repair')
    expect(line.textContent).toBe(note)
  })

  it('says what the worst chance of a failed start would mean, also on a pass', async () => {
    const text = 'With generators that fail to start as often as the worst ones measured, 1.2 h/yr are expected.'
    await renderWith({ verdict: 'pass', target_lole_h: 3, mc_lole_h: 1, worst_starts: { lole_h_per_year: 1.2, text } })
    expect(screen.getByTestId('eh-certification-starts').textContent).toBe(text)
  })

  it('says how often each generator starts', async () => {
    const text = 'Starts a year in this simulation: “diesel” 320.'
    await renderWith({ verdict: 'pass', target_lole_h: 3, mc_lole_h: 1, starts_made: { per_year: { diesel: 320 }, text } })
    expect(screen.getByTestId('eh-certification-starts-made').textContent).toBe(text)
  })

  it('shows neither line where what a file holds is no text', async () => {
    const no = { text: { a: 1 } } as never
    await renderWith({ verdict: 'pass', target_lole_h: 3, mc_lole_h: 1, worst_starts: no, starts_made: no })
    expect(screen.queryByTestId('eh-certification-starts')).toBeNull()
    expect(screen.queryByTestId('eh-certification-starts-made')).toBeNull()
  })

  it('shows no line without that note', async () => {
    await renderWith({ verdict: 'pass', target_lole_h: 3, mc_lole_h: 1 })
    expect(screen.queryByTestId('eh-certification-repair')).toBeNull()
  })
})
