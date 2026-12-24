// Phase 2 plan Task 6.4: the timeline is the 3D view's only time control, so
// its slider has an accessible name and reads out the timestamp.
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import SnapshotPicker from './SnapshotPicker'
import { networkApi } from '../api/network'
import { resultsApi, simulationApi } from '../api/simulation'
import { useUIStore } from '../store/uiStore'

vi.mock('../api/network')
vi.mock('../api/simulation')

beforeEach(() => {
  useUIStore.setState({ currentProject: 'p', resultsOverlayEnabled: true, resultsSnapshotIdx: 2, activeSlidePanel: null, paletteMode: null })
  vi.mocked(networkApi.getSnapshots).mockResolvedValue({ count: 4, snapshots: ['2030-01-01T00:00:00', '2030-01-01T01:00:00', '2030-01-01T02:00:00', '2030-01-01T03:00:00'] } as never)
  vi.mocked(simulationApi.getStatus).mockResolvedValue({ status: 'completed', condition: 'optimal', solve_time: 1, dispatch: 'fresh' } as never)
  vi.mocked(resultsApi.getAcPfStatus).mockResolvedValue({ available: false } as never)
  vi.mocked(networkApi.listVintageResults).mockResolvedValue({ results: {}, study: null } as never)
})

describe('SnapshotPicker slider', () => {
  it('has an accessible name and the timestamp as its value text', async () => {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    render(<QueryClientProvider client={qc}><SnapshotPicker /></QueryClientProvider>)
    const slider = await waitFor(() => screen.getByRole('slider'))
    expect(slider.getAttribute('aria-label')).toBe('Snapshot')
    expect(slider.getAttribute('aria-valuetext')).toBe('2030-01-01 02:00 (3 of 4)')
  })
})

it.each([
  ['a run of its own', null, 'Hide results overlay'],
  ['the Guided study', { sizes: {}, results: {} }, 'Hide results overlay. From the last Guided study. The sizes are the ones it chose.'],
])('the Results button says where the results come from: %s', async (_, study, title) => {
  vi.mocked(networkApi.listVintageResults).mockResolvedValue({ results: {}, study } as never)
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(<QueryClientProvider client={qc}><SnapshotPicker /></QueryClientProvider>)
  await screen.findByRole('slider')
  await waitFor(() => expect(networkApi.listVintageResults).toHaveBeenCalled())
  expect(await screen.findByTitle(title)).toBeTruthy()
})

it('moves the period selector to an externally selected snapshot without clamping it', async () => {
  vi.mocked(networkApi.getSnapshots).mockResolvedValue({
    count: 6,
    snapshots: ['2030-01-01T00:00:00', '2030-01-01T01:00:00', '2030-01-01T02:00:00',
      '2030-01-01T00:00:00', '2030-01-01T01:00:00', '2030-01-01T02:00:00'],
    periods: [2030, 2030, 2030, 2040, 2040, 2040],
  } as never)
  useUIStore.setState({ resultsSnapshotIdx: 0 })
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(<QueryClientProvider client={qc}><SnapshotPicker /></QueryClientProvider>)
  const selector = await screen.findByTitle('Investment period to display') as HTMLSelectElement
  await waitFor(() => expect(selector.value).toBe('2030'))
  act(() => useUIStore.getState().setResultsSnapshotIdx(4))
  await waitFor(() => expect(selector.value).toBe('2040'))
  expect(useUIStore.getState().resultsSnapshotIdx).toBe(4)
  fireEvent.change(selector, { target: { value: '2030' } })
  await waitFor(() => expect(selector.value).toBe('2030'))
  expect(useUIStore.getState().resultsSnapshotIdx).toBe(0)
})

describe('SnapshotPicker AC PF convergence badge (AA-12)', () => {
  const rows = (ok: boolean | null) => ['2030-01-01T00:00:00', '2030-01-01T01:00:00', '2030-01-01T02:00:00', '2030-01-01T03:00:00']
    .map((snapshot, i) => ({ snapshot, period: null, ok: i === 2 ? ok : true }))

  it.each([
    [null, '?', 'AC PF convergence not reported for this snapshot', 'text-muted'],
    [false, '✗', 'AC PF did not converge for this snapshot', 'text-danger'],
    [true, '✓', 'AC PF converged for this snapshot', 'text-success'],
  ] as const)('ok=%s renders %s', async (ok, glyph, title, tone) => {
    useUIStore.setState({ resultSource: 'ac_pf' })
    const list = rows(ok)
    vi.mocked(resultsApi.getAcPfStatus).mockResolvedValue({
      available: true, converged_list: list,
      converged_per_snapshot: Object.fromEntries(list.map(r => [r.snapshot, r.ok])),
    } as never)
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    render(<QueryClientProvider client={qc}><SnapshotPicker /></QueryClientProvider>)
    const badge = await screen.findByTitle(title)
    expect(badge.textContent).toBe(glyph)
    expect(badge.className).toContain(tone)
    if (ok === null) {
      expect(badge.getAttribute('aria-label')).toBe(title)
      expect(badge.className).not.toMatch(/text-(success|danger)/)
    }
  })
})

it('enables the Results toggle once a solve run through the queue lands, without switching the canvas on', async () => {
  vi.mocked(simulationApi.getStatus)
    .mockResolvedValueOnce({ status: 'idle', condition: null, solve_time: null } as never)
    .mockResolvedValue({ status: 'completed', condition: 'optimal', solve_time: 1, dispatch: 'fresh' } as never)
  useUIStore.setState({ resultsOverlayEnabled: false })
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(<QueryClientProvider client={qc}><SnapshotPicker /></QueryClientProvider>)
  await screen.findByText('Run a simulation to enable')
  const toggle = screen.getByRole('button', { name: /Results/ }) as HTMLButtonElement
  expect(toggle.disabled).toBe(true)
  await waitFor(() => expect(toggle.disabled).toBe(false), { timeout: 8000 })
  expect(useUIStore.getState().resultsOverlayEnabled).toBe(false)
}, 12000)

it('shows the results of a finished Guided study, which records no solve of its own', async () => {
  vi.mocked(simulationApi.getStatus).mockResolvedValue({
    status: 'idle', condition: null, solve_time: null, dispatch: 'fresh', objective: 3_473_806 } as never)
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(<QueryClientProvider client={qc}><SnapshotPicker /></QueryClientProvider>)
  const toggle = await screen.findByRole('button', { name: /Results/ }) as HTMLButtonElement
  await waitFor(() => expect(toggle.disabled).toBe(false))
  expect(screen.queryByText('Run a simulation to enable')).toBeNull()
})
