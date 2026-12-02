import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { useUIStore } from '../../store/uiStore'
import { loadShapeApi, type LoadShapePayload } from '../../api/loadShape'
import LoadShapeTab from './LoadShapeTab'
import { WEEK } from './loadShape.test'
import { expectAllButtonsNamed } from '../../test-utils/accessibleName'

vi.mock('../../api/loadShape', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../api/loadShape')>()
  const get = vi.fn()
  // The tab reads the bound view (A5.2); it carries the same payload `get` returns.
  // AA 33: a fetched period rides on the binding, as the route records it.
  const displayed = (q?: { period?: number | null }) => Promise.resolve(get(q))
    .then((d: unknown) => d && { status: 'ok', data: d, binding: { version: 1, project_id: 'p', scope: 'current', view: 'loadshape', data_sha256: 'a'.repeat(64),
      ...(typeof q?.period === 'number' ? { period: q.period } : {}) } })
  return { ...actual, loadShapeApi: { get, displayed } }
})

const heat = (peak: number) => ({
  status: 'ok' as const,
  mean_mw: Array.from({ length: 7 }, (_, d) => Array.from({ length: 24 }, (_, h) => (d === 0 && h === 0 ? peak : d === 0 && h === 1 ? null : 1))),
  snapshots: Array.from({ length: 7 }, (_, d) => Array.from({ length: 24 }, (_, h) => (d === 0 && h === 1 ? 0 : 1))),
})

const OK: LoadShapePayload = {
  status: 'ok', unit: 'MW', period: null, periods: [null],
  window: { from: 0, to: 167, snapshots: 168, start: '2030-03-04 00:00:00', end: '2030-03-10 23:00:00' },
  series_status: {
    grid: { status: 'ok' }, solar: { status: 'ok' }, wind: { status: 'not_modelled', reason: 'no wind generation in this network' },
    ev: { status: 'not_modelled', reason: 'no EV load in this network' }, unserved: { status: 'unavailable', reason: 'this solve recorded no lost-load capture' },
  },
  heatmaps: { import: heat(8), export: { status: 'not_modelled', reason: 'no grid connection in this network' } },
  week: WEEK,
  monthly: { status: 'unavailable', reason: 'the run uses representative snapshots (each weighs 52.1 h of a 1 h step), so calendar months are not modelled' },
  annual: [
    { status: 'ok', period: 2030, load_served: 100, solar: 30, wind: null, genset: 10, grid: 60, export: 0, excess: 5 },
    { status: 'ok', period: 2035, load_served: 120, solar: 50, wind: null, genset: 10, grid: 60, export: 0, excess: 8 },
  ],
}

function mount() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(<QueryClientProvider client={client}><LoadShapeTab /></QueryClientProvider>)
}

beforeEach(() => {
  useUIStore.setState({ currentProject: 'Demo' })
  vi.mocked(loadShapeApi.get).mockReset().mockResolvedValue(OK)
})
afterEach(() => cleanup())

describe('LoadShapeTab', () => {
  it('a failed read says the load shape could not be read, never "run a solve" (UX 31)', async () => {
    vi.mocked(loadShapeApi.get).mockRejectedValue(new Error('500'))
    mount()
    expect(await screen.findByTestId('ls-error')).toBeTruthy()
    expect(screen.queryByText(/Run a solve/)).toBeNull()
  })

  it('marks its root with the bound view, for the navigation ACK (A5.2)', async () => {
    mount()
    const root = await screen.findByTestId('ls-view')
    expect(root.getAttribute('data-result-tab')).toBe('loadshape')
    expect(JSON.parse(root.getAttribute('data-result-binding')!).view).toBe('loadshape')
  })

  it('draws the import heatmap, shows a gap as blank and an unmodelled export as not modelled', async () => {
    const { container } = mount()
    const imp = await screen.findByTestId('ls-heat-import')
    const cells = imp.querySelectorAll('[data-cell]')
    expect(cells).toHaveLength(7 * 24)
    expect(imp.querySelector('[data-cell="0-0"]')!.getAttribute('data-value')).toBe('8')
    expect(imp.querySelector('[data-cell="0-1"]')!.getAttribute('data-value')).toBe('')          // no snapshot
    expect(imp.querySelector('[data-cell="0-1"]')!.getAttribute('title')).toContain('no snapshot')
    expect((imp.querySelector('[data-cell="0-1"]') as HTMLElement).style.background).toContain('repeating-linear-gradient')
    expect((imp.querySelector('[data-cell="0-0"]') as HTMLElement).style.background).not.toContain('repeating')
    // ui-modern 02 slice 6: the shared frame, and a key that writes both ends of the scale.
    expect(screen.getByTestId('ls-heatmaps').hasAttribute('data-chart-frame')).toBe(true)
    const key = imp.querySelector('[data-heat-key]')!.textContent!
    expect(key).toContain('stronger colour is higher')
    expect(key).toContain('no snapshot')
    expect(key).toMatch(/0(\.0+)? MW.*MW/)
    expect(within(screen.getByTestId('ls-heat-export')).getByText(/no grid connection/)).toBeTruthy()
    expect(screen.queryByTestId('ls-heat-export')!.querySelector('[data-cell]')).toBeNull()
    expectAllButtonsNamed(container)
  })

  it('names every group that is not drawn, with the reason', async () => {
    mount()
    expect((await screen.findByTestId('ls-missing-wind')).textContent).toContain('not modelled')
    expect(screen.getByTestId('ls-missing-unserved').textContent).toContain('not available for this run')
    expect(screen.getByTestId('ls-missing-unserved').textContent).toContain('no lost-load capture')
  })

  it('says why the monthly view is unavailable instead of drawing it', async () => {
    mount()
    const monthly = await screen.findByTestId('ls-monthly')
    expect(within(monthly).getByText(/representative snapshots/)).toBeTruthy()
    expect(monthly.querySelector('svg')).toBeNull()
    // one line, not a framed empty section
    expect(monthly.tagName).toBe('P')
    expect(within(monthly).queryByRole('heading')).toBeNull()
  })

  it('explains the flags and the picker has the weeks', async () => {
    mount()
    expect((await screen.findByTestId('ls-flags')).textContent).toMatch(/grid import at 40 MW connection.*1 of 4/)
    expect(within(screen.getByTestId('ls-week-select')).getAllByRole('option')).toHaveLength(1)
  })

  it('picks the annual year and shows the supply stack with what is not modelled', async () => {
    mount()
    await screen.findByTestId('ls-annual-stack')
    expect(screen.getByTestId('ls-annual-solar').textContent).toContain('30')
    expect(screen.getByTestId('ls-annual').textContent).toContain('Not modelled here: Wind')
    fireEvent.change(screen.getByTestId('ls-year'), { target: { value: '2035' } })
    await waitFor(() => expect(screen.getByTestId('ls-annual-solar').textContent).toContain('50'))
    expect(screen.getByTestId('ls-annual-load').textContent).toContain('120')
  })

  it('asks for another week and for a narrowed heatmap window', async () => {
    vi.mocked(loadShapeApi.get).mockResolvedValue({
      ...OK, week: { ...WEEK, weeks: [WEEK.weeks[0], { ...WEEK.weeks[0], key: '2030-W11', from: 4, to: 7 }] },
    })
    mount()
    fireEvent.change(await screen.findByTestId('ls-week-select'), { target: { value: '1' } })
    await waitFor(() => expect(loadShapeApi.get).toHaveBeenLastCalledWith(expect.objectContaining({ week: 1 })))
    fireEvent.change(screen.getByLabelText('Window end'), { target: { value: '23' } })
    expect(screen.getByTestId('ls-window-label').textContent).toContain('24 of 168')
    await waitFor(() => expect(loadShapeApi.get).toHaveBeenLastCalledWith(
      expect.objectContaining({ from: 0, to: 23 })), { timeout: 2000 })
  })

  it('shows an unproven run as unavailable with no charts', async () => {
    vi.mocked(loadShapeApi.get).mockResolvedValue({ ...OK, status: 'not_established', reason: 'bus x is in t/h, not an energy unit' })
    mount()
    expect(await screen.findByTestId('ls-unavailable')).toBeTruthy()
    expect(screen.queryByTestId('ls-heatmaps')).toBeNull()
  })

  it('says "run a solve" before there is one', async () => {
    vi.mocked(loadShapeApi.get).mockResolvedValue(null)
    mount()
    expect(await screen.findByText(/Run a solve/)).toBeTruthy()
  })
})

// AA 33: a chat navigation opens the period, window and week its ACK was bound to.
describe('LoadShapeTab chat view request', () => {
  it('opens on the named period, window and week, then clears the request', async () => {
    useUIStore.setState({ resultsViewRequest: { tab: 'loadshape', period: 2040, window: [24, 47], week: 3 } })
    mount()
    await waitFor(() => expect(loadShapeApi.get).toHaveBeenCalledWith({ period: 2040, from: 24, to: 47, week: 3 }))
    expect(useUIStore.getState().resultsViewRequest).toBeNull()
  })

  it('moves a pinned Horizon period to the named one, so the shell and the tab show one period', async () => {
    const { ResultsFilterProvider } = await import('./filterContext')
    const { useState } = await import('react')
    let shown: number | string | 'all' = 2030
    function Shell() {
      const [selected, setSelected] = useState<number | string | 'all'>(2030)
      shown = selected
      const controls = { setSelectedPeriod: setSelected } as unknown as NonNullable<import('./filterContext').ResultsFilter['controls']>
      return (
        <ResultsFilterProvider value={{ fromIso: null, toIso: null, selectedPeriod: selected === 'all' ? null : selected, controls }}>
          <LoadShapeTab />
        </ResultsFilterProvider>)
    }
    useUIStore.setState({ resultsViewRequest: { tab: 'loadshape', period: 2040, window: null, week: 2 } })
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    render(<QueryClientProvider client={client}><Shell /></QueryClientProvider>)
    await waitFor(() => expect(loadShapeApi.get).toHaveBeenLastCalledWith(expect.objectContaining({ period: 2040, week: 2 })))
    expect(shown).toBe(2040)
  })

  it('keeps a pinned Horizon period when the request names none (UX 38)', async () => {
    const { ResultsFilterProvider } = await import('./filterContext')
    const { useState } = await import('react')
    let shown: number | string | 'all' = 2040
    function Shell() {
      const [selected, setSelected] = useState<number | string | 'all'>(2040)
      shown = selected
      const controls = { setSelectedPeriod: setSelected } as unknown as NonNullable<import('./filterContext').ResultsFilter['controls']>
      return (
        <ResultsFilterProvider value={{ fromIso: null, toIso: null, selectedPeriod: selected === 'all' ? null : selected, controls }}>
          <div data-assurance-panel="results" data-assurance-project="Demo"><div data-assurance-tab="loadshape">
            <LoadShapeTab />
          </div></div>
        </ResultsFilterProvider>)
    }
    useUIStore.setState({ resultsViewRequest: { tab: 'loadshape', period: null, window: null, week: 0 } })
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    render(<QueryClientProvider client={client}><Shell /></QueryClientProvider>)
    await waitFor(() => expect(loadShapeApi.get).toHaveBeenLastCalledWith(expect.objectContaining({ period: 2040, week: 0 })))
    expect(shown).toBe(2040)
    expect(useUIStore.getState().resultsViewRequest).toBeNull()
    // GK B (80) ask 3: the mechanism that makes the chat say "opened". The
    // server bound the first period (no period named); the tab rendered the
    // pinned 2040, so the browser's ACK watcher never confirms that binding.
    const { client: http } = await import('../../api/client')
    const { acknowledgeMountedView } = await import('../../utils/verifiedNavigation')
    const post = vi.spyOn(http, 'post').mockResolvedValue({ data: { outcome: 'completed' } })
    try {
      const marker = document.querySelector<HTMLElement>('[data-result-tab="loadshape"][data-result-binding]')
      await waitFor(() => expect(JSON.parse(marker?.dataset.resultBinding ?? 'null')?.period).toBe(2040))
      const rendered = JSON.parse(document.querySelector<HTMLElement>('[data-result-tab="loadshape"][data-result-binding]')!.dataset.resultBinding!)
      const ack = (binding: typeof rendered) => ({
        version: 2 as const, action_id: 'a-1', turn_id: 't-1', binding_generation: 1, project_id: 'p',
        project_name: 'Demo', input_sha256: 'a'.repeat(64),
        target: { panel_id: 'results', results_tab: 'loadshape' }, source_binding: binding })
      const stop = acknowledgeMountedView(ack({ ...rendered, period: null }), () => true)
      await new Promise(resolve => setTimeout(resolve, 0))
      expect(post).not.toHaveBeenCalled()
      stop()
      // Control: the binding the tab did render is confirmed.
      acknowledgeMountedView(ack(rendered), () => true)
      await waitFor(() => expect(post).toHaveBeenCalledWith('/chat/ui-ack', expect.objectContaining({ source_binding: rendered }), { skipErrorToast: true }))
    } finally {
      post.mockRestore()
    }
  })

  it('a request with no window or week opens the whole period on week 0', async () => {
    useUIStore.setState({ resultsViewRequest: { tab: 'loadshape', period: null, window: null, week: 0 } })
    mount()
    await waitFor(() => expect(loadShapeApi.get).toHaveBeenLastCalledWith({ period: null, from: undefined, to: undefined, week: 0 }))
  })
})
