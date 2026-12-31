// Guided/Expert parity for the front (DC review 01, UX 28): the Guided
// section-10 tile and the Expert panel read the same records and show the same
// rows, key and notices; "Use this design" applies, revision-checked, in both;
// the Guided link to Expert goes through withReturnFrom.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import type { ReactNode } from 'react'
import { frontApi, type FrontRecord } from '../../../api/front'
import { networkApi } from '../../../api/network'
import { getReliabilityGoal } from '../../../api/flow'
import { useUIStore } from '../../../store/uiStore'
import { FrontPanel } from '../FrontPanel'
import { FrontTile } from '../../hubDesign/cards/FrontTile'
import { FlowReturnButton } from '../../../layout/FlowReturnButton'
import { OUT_OF_DATE_TEXT } from './frontModel'
import { degenerateRecord, DEGENERATE_TEXT, record } from './testFixtures'

vi.mock('../../../api/front', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../../api/front')>()
  return { ...actual, frontApi: { get: vi.fn(), getEh: vi.fn(), start: vi.fn(), abort: vi.fn(), apply: vi.fn() } }
})
vi.mock('../../../api/flow', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../../api/flow')>()),
  getReliabilityGoal: vi.fn().mockResolvedValue({
    target_lole_h: { value: 3, source: 'user' }, ens_cap_permyriad: { value: null, source: 'default' },
    mc_draws: { value: 500, source: 'user' }, site_archetype: { value: 'strong_grid', source: 'user' },
  }),
}))
// The tile's run (DC COH 11) is FrontTile.test's: here a goal study with nothing to run yet.
vi.mock('../../hubDesign/useGoalStudy', () => ({
  useGoalStudy: () => ({
    study: null, running: false, template: null, templateUnknown: false, readiness: null, vollMissing: false,
    built: { body: null, error: null }, problem: null, steps: { value: null },
    run: { mutate: vi.fn(), isPending: false }, abort: { mutate: vi.fn() }, aborting: false,
  }),
}))
vi.mock('../../hubDesign/useHubData', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../hubDesign/useHubData')>()),
  useHubReadiness: () => ({ readiness: null, isError: false, refetch: vi.fn() }),
}))
vi.mock('../../../api/network', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../../api/network')>()
  return { ...actual, networkApi: { ...actual.networkApi, undoInfo: vi.fn() } }
})

function wrap(children: ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return <QueryClientProvider client={qc}>{children}</QueryClientProvider>
}

async function renderExpert() {
  const r = render(wrap(<FrontPanel />))
  fireEvent.click(screen.getByRole('button', { name: /Cost, reliability and CO₂ front/ }))
  await screen.findByTestId('front-view-table')
  return r
}
async function renderGuided() {
  const r = render(wrap(<FrontTile />))
  await screen.findByTestId('hub-front-view-table')
  return r
}

/** Each row's data, without Expert's Use column (the Guided tile is read-only). */
const rowsText = (testId: string) =>
  within(screen.getByTestId(`${testId}-table`)).getAllByRole('row').map(r => {
    const c = r.cloneNode(true) as HTMLElement
    c.querySelectorAll('button, th:has(.sr-only)').forEach(b => b.remove())
    return c.textContent
  })

function serve(front: FrontRecord | null, eh: FrontRecord | null = null) {
  vi.mocked(frontApi.get).mockResolvedValue(front)
  vi.mocked(frontApi.getEh).mockResolvedValue(eh)
}

beforeEach(() => {
  useUIStore.setState({ currentProject: 'Demo', uiMode: 'guided', activeSlidePanel: 'hubDesign', flowReturn: null })
  vi.mocked(networkApi.undoInfo).mockResolvedValue({ depth: 0, unsaved: false, network_revision: 7 })
  serve(record())
})
afterEach(() => { cleanup(); vi.clearAllMocks() })

describe('front parity', () => {
  it('Expert: the lever is read against the goal, set in one place (DC COH 03)', async () => {
    useUIStore.setState({ uiMode: 'expert', activeSlidePanel: 'results' })
    await renderExpert()
    await waitFor(() => expect(screen.getByTestId('front-goal').textContent)
      .toBe('Judged against the goal: allowed shortfall 3 h/yr · Change it ›'))
    fireEvent.click(screen.getByTestId('front-goal-change'))
    expect(useUIStore.getState().solverBlockRequest).toBe('goal')
    expect(useUIStore.getState().flowReturn?.label).toBe('Cost, reliability and CO₂ front')
  })
  it('an unset goal reads the site type\'s, with the same Assumed chip as the goal summary (UX 46)', async () => {
    vi.mocked(getReliabilityGoal).mockResolvedValueOnce({
      target_lole_h: { value: null, source: 'default', assumed: 3 }, ens_cap_permyriad: { value: null, source: 'default' },
      mc_draws: { value: 500, source: 'user' }, site_archetype: { value: 'strong_grid', source: 'user' },
    } as never)
    await renderGuided()
    await waitFor(() => expect(screen.getByTestId('hub-front-goal-assumed')).toBeTruthy())
    expect(screen.getByTestId('hub-front-goal-value').textContent).toBe('3 h/yr')
    expect(screen.getByTestId('hub-front-goal').textContent).not.toMatch(/assumed for the site type/)
  })
  it('Guided: the tile names the same goal and the same way to it (DC COH 03)', async () => {
    await renderGuided()
    await waitFor(() => expect(screen.getByTestId('hub-front-goal-value').textContent).toBe('3 h/yr'))
    fireEvent.click(screen.getByTestId('hub-front-goal-change'))
    expect(useUIStore.getState().solverBlockRequest).toBe('goal')
    expect(useUIStore.getState().flowReturn?.label).toBe('Cost, reliability and CO₂ front')
  })
  it('Guided and Expert show the same rows, key and notices', async () => {
    serve(degenerateRecord())
    await renderExpert()
    const expert = {
      rows: rowsText('front-view'),
      key: screen.getByTestId('front-view-key').textContent,
      notices: screen.getAllByTestId('front-view-notice').map(n => n.textContent),
    }
    cleanup()
    await renderGuided()
    expect(rowsText('hub-front-view')).toEqual(expert.rows)
    expect(screen.getByTestId('hub-front-view-key').textContent).toBe(expert.key)
    expect(screen.getAllByTestId('hub-front-view-notice').map(n => n.textContent)).toEqual(expert.notices)
    expect(expert.notices).toEqual([DEGENERATE_TEXT])
  })

  it.each([['expert', renderExpert, 'front-view'], ['guided', renderGuided, 'hub-front-view']] as const)(
    '%s: a key for every encoding, units in the headers, LOLE/EUE/CI expanded', async (_m, renderIt, id) => {
      await renderIt()
      const key = screen.getByTestId(`${id}-key`).textContent ?? ''
      expect(key).toContain('CO₂ (t/yr):')
      expect(screen.getByTestId(`${id}-key-co2`).textContent).toMatch(/1,500.*2,000/)
      expect(key).toContain('filled = on the front')
      expect(key).toContain('hollow = dominated: another point is no worse on cost, reliability and CO₂, and better on one')
      expect(key).toContain('whiskers = 95 % confidence interval (CI) of the EUE, MWh/yr')
      const view = screen.getByTestId(id).textContent ?? ''
      expect(view).toContain('expected unserved energy (EUE)')
      expect(view).toContain('loss-of-load expectation (LOLE)')
      const heads = within(screen.getByTestId(`${id}-table`)).getAllByRole('columnheader').map(h => h.textContent)
      expect(heads).toEqual(expect.arrayContaining([
        'Reserve margin (%)', 'CO₂ limit (t/yr)', 'Cost (million €/yr)', 'EUE (MWh/yr) · CI',
        'LOLE (h/yr) · CI', 'CO₂ (t/yr)',
      ]))
      expect(screen.getByTestId(`${id}-built-0`).textContent)
        .toBe('Capex 0.70 · opex 0.30 million €/yr · built: Gas turbine · 10 MW, BESS · 4 MW, H2 tank · 20 MWh')
      expect(view.toLowerCase()).not.toContain('stale')
    })

  it.each([['expert', renderExpert, 'front-view'], ['guided', renderGuided, 'hub-front-view']] as const)(
    '%s: the cost header carries the scale, no cost cell carries a suffix', async (_m, renderIt, id) => {
      await renderIt()
      const table = screen.getByTestId(`${id}-table`)
      const heads = within(table).getAllByRole('columnheader').map(h => h.textContent ?? '')
      const col = heads.indexOf('Cost (million €/yr)')
      expect(col).toBeGreaterThan(-1)
      const cells = within(table).getAllByRole('row').slice(1)
        .map(r => r.querySelectorAll('td'))
        .filter(tds => tds.length === heads.length)
        .map(tds => tds[col].textContent ?? '')
      expect(cells).toEqual(['1.00', '1.05', '1.20', '1.25'])
      for (const c of cells) expect(c).toMatch(/^[\d.,]+$/)
      for (const r of [0, 1, 2, 3]) {
        expect(screen.getByTestId(`${id}-built-${r}`).textContent).toMatch(/^Capex [\d.]+ · opex [\d.]+ million €\/yr · /)
      }
    })

  it('both say why a design has no cost', async () => {
    const rec = degenerateRecord()
    Object.assign(rec.result!.points![0].point!, { total_eur_per_yr: null, cost_reason: 'no record' })
    serve(rec)
    await renderExpert()
    expect(screen.getByTestId('front-view-cost-reasons').textContent).toBe('Cost not established: no record.')
    expect(screen.getByTestId('front-view-built-0').textContent).toMatch(/^Built: /)
    cleanup()
    await renderGuided()
    expect(screen.getByTestId('hub-front-view-cost-reasons').textContent).toBe('Cost not established: no record.')
  })

  it.each([['expert', renderExpert, 'front-view'], ['guided', renderGuided, 'hub-front-view']] as const)(
    '%s: names the battery wear inside the opex, only on a point that has it', async (_m, renderIt, id) => {
      const rec = record()
      rec.result!.points[0].point!.battery_wear_eur_per_yr = 100_000
      serve(rec)
      await renderIt()
      expect(screen.getByTestId(`${id}-built-0`).textContent)
        .toMatch(/opex 0\.30 million €\/yr \(0\.10 of it battery wear, not a payment\) · built/)
      expect(screen.getByTestId(`${id}-built-1`).textContent).not.toContain('wear')
    })

  it('Expert: one "Use this design" per solved point, applied with the revision last seen', async () => {
    vi.mocked(frontApi.apply).mockResolvedValue({ applied: 2, fixed: 3, network_revision: 8 })
    await renderExpert()
    const table = screen.getByTestId('front-view-table')
    expect(within(table).getAllByRole('button', { name: 'Use this design' })).toHaveLength(4)
    fireEvent.click(screen.getByTestId('front-view-use-2'))
    await waitFor(() => expect(frontApi.apply).toHaveBeenCalledWith(2, 7))
  })

  it('Guided is read-only: no Use column, the same rows, the way to Expert', async () => {
    await renderGuided()
    expect(screen.queryByRole('button', { name: 'Use this design' })).toBeNull()
    expect(screen.getByTestId('hub-front-detail').textContent).toBe('Show the engineering detail ›')
  })

  it('names five of the assets a design leaves out, then how many more', async () => {
    serve(record({ applied: { index: 2, network_revision: 8, left_out: ['a', 'b', 'c', 'd', 'e', 'f', 'g'] }, edited_since_study: true }))
    await renderExpert()
    expect(screen.getByTestId('front-view-out-of-date').textContent)
      .toContain('inactive in the network: “a”, “b”, “c”, “d”, “e” and 2 more. Undo brings them back.')
  })

  it.each([['expert', renderExpert, 'front-view'], ['guided', renderGuided, 'hub-front-view']] as const)(
    '%s: after Apply, the ruling text, the chosen point and a re-solve offer', async (_m, renderIt, id) => {
      serve(record({ applied: { index: 2, network_revision: 8, left_out: ['wind', 'battery'] }, edited_since_study: true }))
      await renderIt()
      const notice = screen.getByTestId(`${id}-out-of-date`)
      expect(notice.textContent).toContain(OUT_OF_DATE_TEXT)
      expect(notice.textContent).toContain('Not built in this design, so set to inactive in the network: “wind”, “battery”. Undo brings them back.')
      expect(within(notice).getByRole('button', { name: 'Run the solve' })).toBeTruthy()
      expect(screen.getByTestId(`${id}-row-2`).getAttribute('data-chosen')).toBe('true')
      expect(screen.getByTestId(`${id}-key-chosen`)).toBeTruthy()
      // The app's out-of-date pill leads the notice.
      expect(notice.firstElementChild?.textContent).toBe('Out of date')
      // The study is out of date: none of its designs can be used again (Guided has none).
      if (id === 'front-view') expect(screen.getByTestId(`${id}-use-0`).hasAttribute('disabled')).toBe(true)
      else expect(screen.queryByTestId(`${id}-use-0`)).toBeNull()
    })

  it('names an app update that corrected the study', async () => {
    serve(record({ edited_since_study: false, corrected_since_study: true }))
    await renderExpert()
    const notice = screen.getByTestId('front-view-out-of-date').textContent
    expect(notice).toContain('Out of date: an app update corrected the reliability calculation after the study ran.')
    expect(notice).not.toContain(OUT_OF_DATE_TEXT)
  })

  it.each([['expert', renderExpert, 'front-view']] as const)(
    '%s: a revision refusal is one plain line with a retry that reads the revision again', async (_m, renderIt, id) => {
      vi.mocked(frontApi.apply)
        .mockRejectedValueOnce({ response: { status: 409, data: { detail: 'expected network revision 7, it is 9' } } })
        .mockResolvedValueOnce({ applied: 1, fixed: 3, network_revision: 10 })
      await renderIt()
      fireEvent.click(screen.getByTestId(`${id}-use-1`))
      const line = await screen.findByTestId(`${id}-refusal`)
      expect(line.textContent).toBe('The network changed while you were choosing, so nothing was applied.Try again')
      vi.mocked(networkApi.undoInfo).mockResolvedValue({ depth: 0, unsaved: false, network_revision: 9 })
      fireEvent.click(screen.getByTestId(`${id}-retry`))
      await waitFor(() => expect(frontApi.apply).toHaveBeenLastCalledWith(1, 9))
      await waitFor(() => expect(screen.queryByTestId(`${id}-refusal`)).toBeNull())
    })

  it('the Energy Hub front is read-only on both surfaces, and the switch picks it', async () => {
    serve(record(), record({ source: 'eh_study', applicable: false }))
    await renderGuided()
    fireEvent.click(screen.getByTestId('hub-front-view-source-eh_study'))
    expect(screen.getByTestId('hub-front-view').getAttribute('data-source')).toBe('eh_study')
    expect(screen.queryByRole('button', { name: 'Use this design' })).toBeNull()
    expect(screen.getByTestId('hub-front-view-read-only')).toBeTruthy()
  })

  it('"Show the engineering detail" opens the Expert panel, Back named after the tile', async () => {
    render(wrap(<FrontTile />))
    fireEvent.click(await screen.findByTestId('hub-front-detail'))
    const ui = useUIStore.getState()
    expect(ui.uiMode).toBe('expert')
    expect(ui.activeSlidePanel).toBe('results')
    expect(ui.resultsTabRequest).toBe('adequacy')
    expect(ui.resultsSectionRequest).toBe('front')
    expect(ui.flowReturn?.label).toBe('Cost, reliability and CO₂ front')
    expect(ui.flowReturn?.mode).toBe('guided')
    render(<FlowReturnButton />)
    expect(screen.getByTestId('flow-return').textContent).toBe('Back to Cost, reliability and CO₂ front')
  })
})
