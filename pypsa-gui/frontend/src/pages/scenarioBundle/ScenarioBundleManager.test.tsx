// DC chain 31 PR B: the "Three futures" manager reads the server's run status,
// its failed list and the comparison as they are (UX (41), GK B (83)).
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import ScenarioBundleManager, { pollMs } from './ScenarioBundleManager'
import { scenarioBundleApi, type BundleView } from '../../api/scenarioBundle'

vi.mock('../../api/scenarioBundle', async (orig) => {
  const real = await orig<typeof import('../../api/scenarioBundle')>()
  return {
    ...real,
    scenarioBundleApi: {
      get: vi.fn(), create: vi.fn(), run: vi.fn(), abort: vi.fn(), setOverrides: vi.fn(), remove: vi.fn(),
    },
  }
})

const stages = (planning: { status: string; freshness: string }) => [
  { stage: 'time_base', label: 'Time base', status: 'skipped', freshness: 'fresh' },
  { stage: 'planning', label: 'Capacity planning', ...planning },
]
const fork = (slot: number, name: string, overrides = {}, planning = { status: 'done', freshness: 'fresh' }) => ({
  slot, name, project_id: `p${slot}`, overrides, exists: true, result: null,
  chain: { stages: stages(planning) },
})

const VIEW: BundleView = {
  bundle: {
    bundle_id: 'b1', status: 'ready',
    run: {
      run_id: 'r1', status: 'done_with_failures', reason: 'futures 3 did not finish',
      steps: { 1: { status: 'done' }, 2: { status: 'done' }, 3: { status: 'failed', error_kind: 'fork_deleted' } },
      failed: [{ slot: 3, status: 'failed', error_kind: 'fork_deleted', reason: "the fork 'x' was deleted" }],
    },
  },
  forks: [
    fork(1, 'Mild', { load_growth: 1.0 }),
    fork(2, 'High load', { load_growth: 1.5, availability_target: 0.99 }),
    fork(3, 'Dear fuel', { fuel_price: 2 }, { status: 'out_of_date', freshness: 'stale' }),
  ],
  comparison: {
    variant: 'lowest_lifecycle_cost', rule: 'lowest first', judged: 2,
    rows: [
      { option_id: 'future-1', label: 'Mild', cost: 1_200_000, reason: null, skipped_stages: ['Time base'], judged_on: null, rank: 1 },
      { option_id: 'future-2', label: 'High load', cost: 1_500_000, reason: null, skipped_stages: [], judged_on: null, rank: 2 },
      { option_id: 'future-3', label: 'Dear fuel', cost: null, reason: 'no lifecycle cost: the planning stage is out of date', skipped_stages: [], judged_on: null, rank: null },
    ],
  },
  override_bounds: { load_growth: [0.5, 3], fuel_price: [0.1, 10], availability_target: [0.9, 0.999999] },
  stress_members: ['best', 'average', 'worst'],
}

// The same view with every planning record fresh, and future 3 failed in the run.
const FRESH: BundleView = {
  ...VIEW,
  forks: VIEW.forks.map(f => ({ ...f, chain: { stages: stages({ status: 'done', freshness: 'fresh' }) } })),
  comparison: { ...VIEW.comparison!, rows: VIEW.comparison!.rows.map(r => r.option_id === 'future-3'
    ? { ...r, reason: 'no lifecycle cost: this future is failed in the current run' } : r) },
}

const mount = (props: Partial<Parameters<typeof ScenarioBundleManager>[0]> = {}) => {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(<QueryClientProvider client={qc}><ScenarioBundleManager project="site" {...props} /></QueryClientProvider>)
}

beforeEach(() => { vi.mocked(scenarioBundleApi.get).mockResolvedValue(VIEW) })
afterEach(() => { cleanup(); vi.clearAllMocks() })

describe('a run that did not finish every future', () => {
  it('shows the banner naming the future and one plain row per failure', async () => {
    mount()
    const box = await screen.findByTestId('bundle-failures')
    expect(within(box).getByText('1 of 3 futures did not finish: Dear fuel')).toBeTruthy()
    expect(screen.getAllByTestId('bundle-failure-row').map(r => r.textContent)).toEqual(['Dear fuel · failed · its copy was deleted'])
    expect(screen.getByTestId('bundle-run-chip').textContent).toBe('Finished, not all futures')
  })
  it('shows the out-of-date sentence in place of the table, never stale ranks', async () => {
    mount()
    expect((await screen.findByTestId('bundle-out-of-date')).textContent).toBe(
      'Out of date: the inputs changed after the last run. Run again to see the figures.')
    expect(screen.queryAllByTestId('bundle-row')).toHaveLength(0)
    expect(screen.queryByTestId('bundle-judged')).toBeNull()
  })
  it('lists an unranked future with its reason, the skipped stages in the rows only', async () => {
    vi.mocked(scenarioBundleApi.get).mockResolvedValue(FRESH)
    mount()
    const rows = await screen.findAllByTestId('bundle-row')
    expect(rows[2].textContent).toContain('Not ranked')
    expect(rows[2].textContent).toContain('This future did not finish in the current run.')
    expect(rows[0].textContent).toContain('€1.2 m')
    expect(rows[0].textContent).toContain('Judged on capacity planning: time base not run yet.')
    expect(screen.getByTestId('bundle-judged').textContent).toBe('Judged 2 of 3')
    expect(screen.getAllByText(/Judged on capacity planning/)).toHaveLength(1)
  })
  it('says a skipped-stage sentence every future shares once, above the table', async () => {
    const rows = FRESH.comparison!.rows.map(r => ({ ...r, skipped_stages: ['Load and load-side BESS'] }))
    vi.mocked(scenarioBundleApi.get).mockResolvedValue({ ...FRESH, comparison: { ...FRESH.comparison!, rows } })
    mount()
    expect((await screen.findByTestId('bundle-skipped-shared')).textContent).toBe(
      'Judged on capacity planning: load and load-side battery not run yet.')
    expect(screen.getAllByText(/Judged on capacity planning/)).toHaveLength(1)
  })
})

describe('run statuses', () => {
  const withRun = (status: string, reason: string | null = null) => ({
    ...VIEW, bundle: { ...VIEW.bundle!, run: { run_id: 'r1', status, reason, steps: {} } },
  })
  it('disables Run with its reason while running and polls only then', async () => {
    vi.mocked(scenarioBundleApi.get).mockResolvedValue(withRun('running'))
    mount()
    expect((await screen.findByTestId('bundle-run-reason')).textContent).toBe('The three futures are running…')
    expect((screen.getByTestId('bundle-run') as HTMLButtonElement).disabled).toBe(true)
    expect(pollMs(withRun('running'))).toBe(2000)
    for (const s of ['done', 'done_with_failures', 'aborted', 'interrupted', 'failed', 'whatever']) {
      expect(pollMs(withRun(s))).toBe(false)
    }
  })
  it('gives aborted its own chip with the reason', async () => {
    vi.mocked(scenarioBundleApi.get).mockResolvedValue(withRun('aborted', 'stopped'))
    mount()
    expect((await screen.findByTestId('bundle-run-chip')).textContent).toBe('Stopped')
  })
  it('never reads an unknown status as done', async () => {
    vi.mocked(scenarioBundleApi.get).mockResolvedValue(withRun('brand_new'))
    mount()
    expect((await screen.findByTestId('bundle-run-chip')).textContent).toBe('Status not recognised')
  })
  it("shows a 409's own sentence", async () => {
    vi.mocked(scenarioBundleApi.get).mockResolvedValue(withRun('done'))
    vi.mocked(scenarioBundleApi.run).mockRejectedValue({
      response: { status: 409, data: { detail: { error_kind: 'scenario_bundle_running', message: 'a bundle run is already running' } } },
      message: 'Request failed with status code 409',
    })
    mount()
    fireEvent.click(await screen.findByTestId('bundle-run'))
    expect((await screen.findByTestId('bundle-action-error')).textContent).toBe('a bundle run is already running')
  })
})

describe('overrides', () => {
  it('sends a PATCH only on a real change, with the whole block', async () => {
    mount()
    const save = await screen.findByTestId('bundle-2-save') as HTMLButtonElement
    expect(save.disabled).toBe(true)
    expect((screen.getByTestId('bundle-2-availability_target') as HTMLInputElement).value).toBe('99')
    fireEvent.change(screen.getByTestId('bundle-2-load_growth'), { target: { value: '1.5' } })
    expect(save.disabled).toBe(true)
    fireEvent.change(screen.getByTestId('bundle-2-load_growth'), { target: { value: '2' } })
    vi.mocked(scenarioBundleApi.setOverrides).mockResolvedValue(VIEW)
    fireEvent.click(save)
    await waitFor(() => expect(scenarioBundleApi.setOverrides).toHaveBeenCalledTimes(1))
    expect(scenarioBundleApi.setOverrides).toHaveBeenCalledWith('site', 2, { load_growth: 2, availability_target: 0.99 })
  })
  it('the availability target shows its h/yr equivalent, as the Goal reads shortfall (DC COH 03)', async () => {
    mount()
    expect((await screen.findByTestId('bundle-2-availability_target-hours')).textContent).toBe('Up to 87.6 h/yr unavailable')
    fireEvent.change(screen.getByTestId('bundle-2-availability_target'), { target: { value: '99.99' } })
    expect(screen.getByTestId('bundle-2-availability_target-hours').textContent).toBe('Up to 0.876 h/yr unavailable')
    fireEvent.change(screen.getByTestId('bundle-2-availability_target'), { target: { value: '' } })
    expect(screen.queryByTestId('bundle-2-availability_target-hours')).toBeNull()
    fireEvent.change(screen.getByTestId('bundle-2-availability_target'), { target: { value: '120' } })
    expect(screen.queryByTestId('bundle-2-availability_target-hours')).toBeNull()
  })
  it('opens a refusal with the field label, never the key', async () => {
    vi.mocked(scenarioBundleApi.setOverrides).mockRejectedValue({
      response: { status: 422, data: { detail: { error_kind: 'x', message: "load_growth 9 is outside 0.5 to 3.0" } } },
    })
    mount()
    fireEvent.change(await screen.findByTestId('bundle-1-load_growth'), { target: { value: '9' } })
    fireEvent.click(screen.getByTestId('bundle-1-save'))
    expect((await screen.findByTestId('bundle-1-error')).textContent).toBe('Load growth (×) 9 is outside 0.5 to 3.0')
  })
  it('offers the real stress members and the server bounds as hints', async () => {
    mount()
    const pick = await screen.findByTestId('bundle-1-stress_member')
    expect([...pick.querySelectorAll('option')].map(o => o.textContent)).toEqual(['No stress event', 'Best case', 'Average case', 'Worst case'])
    expect(screen.getByTestId('bundle-1-fuel_price').getAttribute('placeholder')).toBe('Blank: as the base project')
    expect(screen.getByTestId('bundle-1-load_growth').getAttribute('max')).toBe('3')
    expect(screen.getByTestId('bundle-1-availability_target').getAttribute('max')).toBe('99.9999')
  })
})

describe('reads', () => {
  it('names an unreadable index, never "no bundle"', async () => {
    vi.mocked(scenarioBundleApi.get).mockResolvedValue({ bundle: null, forks: [], comparison: null, problem: 'the index is not JSON' })
    mount()
    expect((await screen.findByTestId('bundle-problem')).textContent).toBe('The three futures cannot be read: the index is not JSON')
    expect(screen.queryByTestId('bundle-create')).toBeNull()
  })
  it('compact: the comparison first, the overrides folded', async () => {
    mount({ compact: true })
    const fold = await screen.findByTestId('bundle-overrides-fold')
    expect(fold.hasAttribute('open')).toBe(false)
    const cmp = screen.getByTestId('bundle-comparison')
    expect(cmp.compareDocumentPosition(fold) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
  })
  it('deletes only through the confirm dialog', async () => {
    vi.mocked(scenarioBundleApi.remove).mockResolvedValue({})
    mount()
    fireEvent.click(await screen.findByTestId('bundle-delete'))
    expect(scenarioBundleApi.remove).not.toHaveBeenCalled()
    fireEvent.click(screen.getByRole('button', { name: 'Delete' }))
    await waitFor(() => expect(scenarioBundleApi.remove).toHaveBeenCalledWith('site'))
  })
})

describe('review fixes', () => {
  it('reads a bundle being made as busy: Run off with its reason, polling on', async () => {
    const making = { ...VIEW, bundle: { bundle_id: 'b1', status: 'creating', run: null }, forks: [] }
    vi.mocked(scenarioBundleApi.get).mockResolvedValue(making)
    mount()
    expect((await screen.findByTestId('bundle-run-reason')).textContent).toBe('The three futures are being made…')
    expect((screen.getByTestId('bundle-run') as HTMLButtonElement).disabled).toBe(true)
    expect(pollMs(making)).toBe(2000)
  })
  it('shows the current project lock reason when no reason is passed', async () => {
    const { useUIStore } = await import('../../store/uiStore')
    useUIStore.setState({ currentProject: 'site', readOnly: true, readOnlyReason: 'viewer' })
    mount({ compact: true })
    const btn = await screen.findByTestId('bundle-run') as HTMLButtonElement
    expect(btn.disabled).toBe(true)
    expect(screen.getByTestId('bundle-run-reason').textContent).not.toBe('')
    useUIStore.setState({ readOnly: false })
  })
})
