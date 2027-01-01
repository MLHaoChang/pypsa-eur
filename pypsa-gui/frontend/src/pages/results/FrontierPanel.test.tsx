import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { resultsApi } from '../../api/simulation'
import { EDITED_TEXT } from '../hubDesign/cards/ResultsCard'
import {
  FrontierPanel, curveIsFlat, kneeMessage, noPointReason,
  type FrontierPayload, type FrontierRow,
} from './FrontierPanel'

vi.mock('../../api/simulation', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../api/simulation')>()
  return {
    ...actual,
    resultsApi: {
      ...actual.resultsApi,
      getFrontier: vi.fn(), startFrontier: vi.fn(), abortFrontier: vi.fn(),
    },
  }
})

// A fixed-size chart, so recharts draws in jsdom (its ResponsiveContainer
// measures 0 × 0 there and renders nothing).
vi.mock('recharts', async (importOriginal) => {
  const actual = await importOriginal<typeof import('recharts')>()
  const { cloneElement } = await import('react')
  return {
    ...actual,
    ResponsiveContainer: ({ children }: { children: React.ReactElement<{ width?: number; height?: number }> }) =>
      cloneElement(children, { width: 600, height: 240 }),
  }
})

const row = (target: number, ens: number, cost: number): FrontierRow => ({
  target_permyriad: target, status: 'ok',
  point: {
    cap_mwh: ens, achieved_ens_mwh: ens, achieved_shed_hours: 24,
    total_system_cost_eur: cost, engine: 'lp_proxy',
    fidelity: 'deterministic_scenario',
  },
})

describe('noPointReason', () => {
  const why = (status: string) => noPointReason({ status } as FrontierRow)
  it('says that no plan exists only for an infeasible solve (E8-10)', () => {
    expect(why('infeasible')).toBe('no plan with the supply you allow meets this target')
    expect(why('operational_window_failed: window 2: infeasible')).toMatch(/^no plan with the supply/)
    expect(why('infeasible_or_unbounded'))
      .toBe('not solved: the solver found no plan, and did not prove that none exists')
    expect(why('time_limit')).toBe('no result: the solve hit the time limit')
    expect(why('terminated_by_limit (gap 0.31)')).toBe(
      'no result: the solve stopped at a solver limit, and the cheapest plan may cost up to 31 % less than the one it had found',
    )
    expect(why('terminated_by_limit (gap 1)')).toBe('no result: the solve stopped at a solver limit')
    expect(why('no_report')).toBe('a plan was found, but its report is missing')
  })
})

describe('kneeMessage', () => {
  // Steps: 30->20 MWh costs 100 (10 EUR/MWh avoided); 20->10 costs 900 (90).
  const rows = [row(300, 30, 1000), row(150, 20, 1100), row(80, 10, 2000)]

  it('names the target where tightening stops paying for itself', () => {
    const m = kneeMessage(1, rows, 50)
    expect(m).toMatch(/Economic knee at 150‱/)
    expect(m).toMatch(/90/)          // EUR/MWh avoided on that step
  })

  it("weighs the step on the cost's own basis where the point carries it", () => {
    const onBasis = (r: FrontierRow, mwh: number): FrontierRow => ({ ...r, point: { ...r.point!, ens_on_cost_basis_mwh: mwh } })
    // 20->10 MWh over the years is 9->4 on the cost's weights: 900 / 5 = 180 EUR/MWh avoided.
    expect(kneeMessage(1, [rows[0], onBasis(rows[1], 9), onBasis(rows[2], 4)], 50)).toMatch(/180/)
  })

  it('distinguishes "already past the optimum" from a knee in the middle', () => {
    // knee at index 0 means even the LOOSEST target swept is uneconomic —
    // reading that as "tighten to here" would be exactly backwards.
    const m = kneeMessage(0, rows, 5)
    expect(m).toMatch(/already past the economic optimum/i)
    expect(m).toMatch(/sweep looser targets/i)
    expect(m).not.toMatch(/Economic knee at/)
  })

  // ★ IEEE 39-bus review, F3. Measured live: with a 15 % reserve margin in
  // force, three swept targets came back with identical cost and ENS 0 —
  // and the panel said "every step still buys more avoided-shed value than
  // it costs", which is false of a curve where no step bought anything.
  it('says a flat curve is flat, and names the standard already doing the work', () => {
    const flat = [row(300, 0, 5000), row(150, 0, 5000), row(80, 0, 5000)]
    expect(curveIsFlat(flat)).toBe(true)
    const m = kneeMessage(null, flat, 10000, 0.15)
    expect(m).toMatch(/curve is flat/i)
    expect(m).toMatch(/15\.0 % reserve margin/)
    expect(m).not.toMatch(/still buys more/i)
    expect(m).not.toMatch(/Sweep tighter targets to find one/i)
    // …and with no margin set it still refuses the wrong sentence.
    const m2 = kneeMessage(null, flat, 10000, null)
    expect(m2).toMatch(/curve is flat/i)
    expect(m2).not.toMatch(/reserve margin/i)
    // A curve that DOES move keeps the original message.
    expect(curveIsFlat(rows)).toBe(false)
  })

  it('says the knee is outside the range rather than inventing one', () => {
    const m = kneeMessage(null, rows, 5000)
    expect(m).toMatch(/No economic knee inside the swept range/i)
    expect(m).toMatch(/sweep tighter/i)
  })

  it('does not rule a knee out while a target has no result (E8-10)', () => {
    const none = (status: string): FrontierRow => ({ target_permyriad: 10, status, point: null })
    const flat = [row(300, 30, 1000), row(100, 30, 1000)]
    for (const status of ['time_limit', 'terminated_by_limit (gap 0.31)', 'infeasible_or_unbounded']) {
      for (const drawn of [rows, flat]) {
        expect(kneeMessage(null, [...drawn, none(status)], 5000)).toBe(
          'No economic knee among the targets with a result. The targets without a result may hide one.')
      }
    }
    // A target no plan meets is an answer, so the sentence stays.
    expect(kneeMessage(null, [...rows, none('infeasible')], 5000)).toMatch(/inside the swept range/)
    // A knee that was found stays the message.
    expect(kneeMessage(1, [...rows, none('time_limit')], 50)).toMatch(/Economic knee at 150‱/)
  })

  it('stays silent when there is not enough of a curve to read', () => {
    expect(kneeMessage(null, [row(300, 30, 1000)], 50)).toBeNull()
    expect(kneeMessage(null, [], 50)).toBeNull()
  })

  it('ignores unreachable points when counting usable ones', () => {
    const withFailure: FrontierRow[] = [
      row(300, 30, 1000),
      { target_permyriad: 1, status: 'infeasible', point: null },
    ]
    // only one usable point -> nothing to say
    expect(kneeMessage(null, withFailure, 50)).toBeNull()
  })
})


describe('a target without figures', () => {
  it('says that no plan meets it only when its solve ended as infeasible', async () => {
    vi.mocked(resultsApi.getFrontier).mockResolvedValue({
      ...DONE,
      points: [
        ...DONE.points,
        { target_permyriad: 4, status: 'infeasible', point: null },
        { target_permyriad: 3, status: 'cost_not_established', point: null, reason: 'a fee has no year' },
        { target_permyriad: 2, status: 'no_report', point: null },
        { target_permyriad: 1, status: 'time_limit', point: null },
      ],
    } as never)
    await openPanel()
    expect(await screen.findByText('no plan with the supply you allow meets this target')).toBeTruthy()
    expect(screen.getByText('a plan was found, but not its full cost: a fee has no year')).toBeTruthy()
    expect(screen.getByText('a plan was found, but its report is missing')).toBeTruthy()
    expect(screen.getByText('no result: the solve hit the time limit')).toBeTruthy()
    expect(screen.getByText(/meets 1 of these targets/)).toBeTruthy()
    cleanup()
    vi.clearAllMocks()
  })
})

// ── Phase 12e: the abort, and what a stopped sweep says on screen ──────────
//
// Shipped-code review, finding 14: the abort button and the states it produces
// had no frontend test. This file tested only `kneeMessage` — a pure helper —
// so nothing here rendered the panel at all.

const DONE: FrontierPayload = {
  status: 'done',
  points: [row(300, 30, 1000), row(150, 20, 1100), row(80, 10, 2000)],
  error: null, warning: null, knee: 1, voll_eur_per_mwh: 50,
  base_restored: true, base_restore_status: 'ok',
}

function renderPanel() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={client}><FrontierPanel /></QueryClientProvider>)
}

/** Ships collapsed, like McPanel; open it before asserting. */
async function openPanel() {
  const user = userEvent.setup()
  renderPanel()
  await user.click(screen.getByRole('button', { name: /cost vs availability/i }))
  return user
}

describe('FrontierPanel — targets without a result (E8-10)', () => {
  afterEach(() => { cleanup(); vi.clearAllMocks() })

  const shown = async (...statuses: string[]) => {
    vi.spyOn(resultsApi, 'getFrontier').mockResolvedValue({
      ...DONE, knee: null,
      points: [row(300, 30, 1000),
        ...statuses.map((status, i) => ({ target_permyriad: i + 1, status, point: null }))],
    })
    await openPanel()
    return (await screen.findByText(/^\d targets? ha(s|ve) no result\./)).textContent
  }
  const LIMIT = ' Raise or remove the limit in the solver settings and run the cost curve again.'

  it('names one stopped target and what to do', async () => {
    expect(await shown('time_limit')).toBe(
      '1 target has no result. That says nothing about whether a plan can meet it.' + LIMIT)
  })

  it('counts stopped and unproven targets, excluding known answers and incomplete reports', async () => {
    expect(await shown('time_limit', 'infeasible_or_unbounded', 'no_report', 'cost_not_established', 'infeasible')).toBe(
      '2 targets have no result. That says nothing about whether a plan can meet them.' + LIMIT)
  })

  it('does not name a limit that was not the cause', async () => {
    expect(await shown('infeasible_or_unbounded')).toBe(
      '1 target has no result. That says nothing about whether a plan can meet it.')
  })
})

describe('FrontierPanel — aborting a sweep', () => {
  afterEach(() => { cleanup(); vi.clearAllMocks() })

  it('says why a target that solved has no cost, never that no plan meets it', async () => {
    vi.mocked(resultsApi.getFrontier).mockResolvedValue({ ...DONE, points: [...DONE.points,
      { target_permyriad: 5, status: 'cost_not_established', cost_reason: 'solved one period at a time', binding: 'cap',
        point: { cap_mwh: 9, achieved_ens_mwh: 7.25, achieved_shed_hours: 3.5, total_system_cost_eur: null } }] } as never)
    await openPanel()
    const row = (await screen.findByText('not established')).closest('tr')!
    // What the target reached stays; only its cost is missing.
    expect([...row.querySelectorAll('td')].map(c => c.textContent)).toEqual(['5', '7.25', '3.5', 'not established', 'cap'])
    expect(screen.getByTestId('frontier-cost-reason').textContent)
      .toBe('Cost not established: solved one period at a time.')
    expect(screen.queryByText(/no plan meets this target/)).toBeNull()
  })

  // ★ Bite: drop the `running &&` guard, or wire `onClick` to the run mutation.
  it('offers Abort only while the sweep is running, and calls the abort route', async () => {
    vi.mocked(resultsApi.getFrontier).mockResolvedValue(DONE as never)
    renderPanel()
    await userEvent.setup().click(screen.getByRole('button', { name: /cost vs availability/i }))
    await waitFor(() => expect(resultsApi.getFrontier).toHaveBeenCalled())
    expect(screen.queryByTestId('frontier-abort')).toBeNull()
    cleanup()

    vi.mocked(resultsApi.getFrontier).mockResolvedValue(
      { ...DONE, status: 'running', points: [] } as never)
    vi.mocked(resultsApi.abortFrontier).mockResolvedValue(undefined as never)
    const user = await openPanel()
    await user.click(await screen.findByTestId('frontier-abort'))
    await waitFor(() => expect(resultsApi.abortFrontier).toHaveBeenCalledTimes(1))
  })

  // ★ Bite: render nothing for `status: "aborted"`. A stopped sweep then reads
  // as the whole frontier, and its knee — the knee of the targets that HAPPENED
  // to be swept — reads as the economic optimum of the full curve.
  it('says a stopped sweep is stopped, and says it only then', async () => {
    vi.mocked(resultsApi.getFrontier).mockResolvedValue(DONE as never)
    renderPanel()
    await userEvent.setup().click(screen.getByRole('button', { name: /cost vs availability/i }))
    await waitFor(() => expect(resultsApi.getFrontier).toHaveBeenCalled())
    expect(screen.queryByTestId('frontier-aborted')).toBeNull()
    cleanup()

    vi.mocked(resultsApi.getFrontier).mockResolvedValue(
      { ...DONE, status: 'aborted' } as never)
    await openPanel()
    const note = (await screen.findByTestId('frontier-aborted')).textContent ?? ''
    expect(note).toMatch(/stopped/i)
    expect(note).toMatch(/not the whole frontier/i)
  })

  // template-e2e 59 (GK A (53) @15a43dfb ask 1): the sweep runs on a private
  // copy and never touches the user's network, so no record — not even one
  // written before the copy, with `base_restored: false` — may say the network
  // "is on the last swept target".
  it('never says the network was left on a swept target', async () => {
    vi.mocked(resultsApi.getFrontier).mockResolvedValue(
      { ...DONE, base_restored: false,
        base_restore_status: 'time_limit' } as never)
    await openPanel()
    expect(await screen.findByRole('button', { name: 'CSV' })).toBeTruthy()
    expect(document.body.textContent).not.toMatch(/last swept target/i)
  })
})

describe('FrontierPanel — the applied goal (UX S4b)', () => {
  afterEach(() => { cleanup(); vi.clearAllMocks() })

  it('marks the goal the last solve applied on the unserved-energy axis', async () => {
    vi.mocked(resultsApi.getFrontier).mockResolvedValue(DONE as never)
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    const { container } = render(
      <QueryClientProvider client={client}><FrontierPanel goalMwh={20} /></QueryClientProvider>)
    await userEvent.setup().click(screen.getByRole('button', { name: /cost vs availability/i }))
    await waitFor(() => expect(container.querySelector('.recharts-reference-line')).not.toBeNull())
    expect(Array.from(container.querySelectorAll('.recharts-reference-line text')).map(t => t.textContent))
      .toEqual(['goal 20.0 MWh'])
  })

  it('draws no goal when the last solve applied none', async () => {
    vi.mocked(resultsApi.getFrontier).mockResolvedValue(DONE as never)
    const { container } = renderPanel()
    await userEvent.setup().click(screen.getByRole('button', { name: /cost vs availability/i }))
    await waitFor(() => expect(container.querySelector('.recharts-line')).not.toBeNull())
    expect(container.querySelector('.recharts-reference-line')).toBeNull()
  })
})

describe('FrontierPanel — edited since the study (LC-41)', () => {
  afterEach(() => { cleanup() })

  it.each([
    [true, true],
    [false, false],
    [null, false],
    [undefined, false],
  ])('edited_since_study %s -> banner shown: %s', async (flag, shown) => {
    vi.mocked(resultsApi.getFrontier).mockResolvedValue({ ...DONE, edited_since_study: flag } as never)
    renderPanel()
    await screen.findByTestId('frontier-panel')
    await waitFor(() => expect(vi.mocked(resultsApi.getFrontier)).toHaveBeenCalled())
    if (shown) {
      expect((await screen.findByTestId('frontier-edited')).textContent).toBe(EDITED_TEXT)
    } else {
      expect(screen.queryByTestId('frontier-edited')).toBeNull()
    }
  })

  it('shows the reason the server gives instead of the edited line (E4-26)', async () => {
    const note = 'Links and stores built in stages are now counted from their own build year. Run the study again.'
    vi.mocked(resultsApi.getFrontier).mockResolvedValue({ ...DONE, edited_since_study: true, out_of_date_note: note } as never)
    renderPanel()
    expect((await screen.findByTestId('frontier-edited')).textContent).toBe(`Out of date: ${note}`)
  })
})
