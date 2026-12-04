// DC 22 PR B: Results › Summary's "Cover the loss of a unit" card. A run with
// SCUC on names the losses covered, the response time and the runtime (per
// window when rolling); off and a solve in flight render nothing; the engine's
// name for the method never reaches the card.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, cleanup, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import type { ScucPayload } from '../../api/scuc'
import { useUIStore } from '../../store/uiStore'
import ScucResult, { seconds } from './ScucResult'

const api = vi.hoisted(() => ({ get: vi.fn() }))
const sim = vi.hoisted(() => ({ getStatus: vi.fn() }))
vi.mock('../../api/scuc', async () => {
  const real = await vi.importActual<typeof import('../../api/scuc')>('../../api/scuc')
  return { ...real, scucApi: api }
})
vi.mock('../../api/simulation', async () => {
  const real = await vi.importActual<typeof import('../../api/simulation')>('../../api/simulation')
  return { ...real, simulationApi: { ...real.simulationApi, getStatus: sim.getStatus } }
})

function payload(over: Partial<ScucPayload> = {}): ScucPayload {
  return {
    title: 'Cover the loss of a unit',
    on: true,
    response_min: 10,
    losses: [{ kind: 'Unit', name: 'GT 3' }, { kind: 'Battery', name: 'BESS A' }, { kind: 'Grid link', name: 'Import' }],
    windows: [{ window: null, snapshots: 24, rows: 72, build_s: 0.123, solve_s: 1.5 }],
    rows: 72,
    build_s: 0.123,
    solve_s: 1.5,
    ...over,
  }
}

const text = (el: HTMLElement) => (el.textContent ?? '').replace(/\s+/g, ' ')

function renderIt() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(<QueryClientProvider client={client}><ScucResult /></QueryClientProvider>)
}

beforeEach(() => {
  useUIStore.setState({ currentProject: 'p', uiMode: 'expert' })
  sim.getStatus.mockResolvedValue({ running: false, status: 'ok', condition: 'optimal', objective: 1, solve_time: 1 })
})
afterEach(() => { cleanup(); vi.clearAllMocks() })

describe('Cover the loss of a unit card', () => {
  it('names the losses, the response time and the runtime', async () => {
    api.get.mockResolvedValue(payload())
    renderIt()
    const card = await screen.findByTestId('summary-scuc')
    expect(text(card)).toContain('Cover the loss of a unit')
    expect(text(screen.getByTestId('scuc-lead'))).toContain('within 10 min')
    expect(text(screen.getByTestId('scuc-losses'))).toBe('Unit GT 3Battery BESS AGrid link Import')
    expect(text(screen.getByTestId('scuc-runtime'))).toBe('Runtime: 0.12 s adding 72 rows, 1.50 s solving.')
    expect(screen.queryByTestId('scuc-windows')).toBeNull()
    expect(text(card)).not.toMatch(/SCUC|contingency|Generator|StorageUnit|Link\b/)
  })

  it('shows the runtime of every rolling window, numbered from 1', async () => {
    api.get.mockResolvedValue(payload({
      windows: [
        { window: 0, snapshots: 24, rows: 72, build_s: 0.1, solve_s: 1 },
        { window: 1, snapshots: 24, rows: 72, build_s: 0.2, solve_s: null },
      ],
      rows: 144, build_s: 0.3, solve_s: null,
    }))
    renderIt()
    await screen.findByTestId('summary-scuc')
    expect(text(screen.getByTestId('scuc-runtime'))).toBe('Runtime: 0.30 s adding 144 rows, — solving, over 2 windows.')
    const cells = (i: number) => [...screen.getByTestId(`scuc-window-${i}`).querySelectorAll('td')].map(td => td.textContent)
    expect(cells(0)).toEqual(['Window 1', '24', '72', '0.10 s', '1.00 s'])
    expect(cells(1)).toEqual(['Window 2', '24', '72', '0.20 s', '—'])
  })

  it('says so when there was nothing to cover', async () => {
    api.get.mockResolvedValue(payload({ losses: [] }))
    renderIt()
    expect(await screen.findByTestId('scuc-no-losses')).toBeTruthy()
  })

  it('renders nothing when the run did not cover the loss of a unit', async () => {
    api.get.mockResolvedValue({ title: 'Cover the loss of a unit', on: false, message: 'off' })
    renderIt()
    await waitFor(() => expect(api.get).toHaveBeenCalled())
    expect(screen.queryByTestId('summary-scuc')).toBeNull()
  })

  it('renders nothing while a solve runs', async () => {
    sim.getStatus.mockResolvedValue({ running: true })
    api.get.mockResolvedValue(payload())
    renderIt()
    await waitFor(() => expect(api.get).toHaveBeenCalled())
    await waitFor(() => expect(sim.getStatus).toHaveBeenCalled())
    expect(screen.queryByTestId('summary-scuc')).toBeNull()
  })

  it('formats seconds', () => {
    expect(seconds(0.4)).toBe('0.40 s')
    expect(seconds(12.34)).toBe('12.3 s')
    expect(seconds(null)).toBe('—')
  })
})
