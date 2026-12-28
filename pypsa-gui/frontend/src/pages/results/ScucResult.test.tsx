// DC 22 PR B: Results › Summary's "Cover the loss of a unit" card. A run with
// SCUC on names the losses covered, the response time and the runtime (per
// window when rolling); off and a solve in flight render nothing; the engine's
// name for the method never reaches the card.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, cleanup, waitFor, fireEvent } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import type { ScucPayload } from '../../api/scuc'
import { useUIStore } from '../../store/uiStore'
import ScucResult, { UNFINISHED, UNFINISHED_TOTAL, seconds } from './ScucResult'
import { OUT_OF_DATE_TEXT } from '../../components/ResultsOutOfDate'

const api = vi.hoisted(() => ({ get: vi.fn() }))
const sim = vi.hoisted(() => ({ getStatus: vi.fn() }))
vi.mock('../../api/scuc', async () => {
  const real = await vi.importActual<typeof import('../../api/scuc')>('../../api/scuc')
  return { ...real, scucApi: api }
})
const stale = vi.hoisted(() => ({ value: false }))
vi.mock('../../hooks/useResultsOutOfDate', () => ({ useResultsOutOfDate: () => stale.value }))
const nav = vi.hoisted(() => ({ openScucSettings: vi.fn() }))
vi.mock('../../layout/flowNavigation', () => nav)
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
  stale.value = false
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
    expect(text(screen.getByTestId('scuc-losses'))).toBe('Unit GT 3, Battery BESS A, Grid link Import')
    expect(text(screen.getByTestId('scuc-runtime'))).toBe('Runtime: 0.12 s to set up the cover, 1.50 s to solve.')
    expect(screen.queryByTestId('scuc-windows-fold')).toBeNull()
    expect(screen.queryByTestId('scuc-losses-more')).toBeNull()
    expect(screen.queryByTestId('scuc-unfinished')).toBeNull()
    expect(text(card)).not.toMatch(/\brows?\b|snapshot/i)
    expect(text(card)).not.toMatch(/SCUC|contingency|Generator|StorageUnit|Link\b/)
  })

  it('takes the response time from the run', async () => {
    api.get.mockResolvedValue(payload({ response_min: 15 }))
    renderIt()
    expect(text(await screen.findByTestId('scuc-lead'))).toContain('within 15 min')
  })

  it('folds the runtime of every rolling window, numbered from 1, and says why a cell is blank', async () => {
    api.get.mockResolvedValue(payload({
      windows: [
        { window: 0, snapshots: 24, rows: 72, build_s: 0.1, solve_s: 1 },
        { window: 1, snapshots: 24, rows: 72, build_s: 0.2, solve_s: null },
      ],
      rows: 144, build_s: 0.3, solve_s: null,
    }))
    renderIt()
    await screen.findByTestId('summary-scuc')
    expect(text(screen.getByTestId('scuc-runtime'))).toBe(`Runtime: 0.30 s to set up the cover, over 2 windows. ${UNFINISHED_TOTAL}`)
    expect(text(screen.getByTestId('scuc-runtime'))).not.toContain('—')
    const fold = screen.getByTestId('scuc-windows-fold')
    expect(fold.textContent).toBe('▸ Runtime per window')
    expect(screen.queryByTestId('scuc-windows')).toBeNull()
    fireEvent.click(fold)
    expect(fold.textContent).toBe('▾ Show fewer')
    expect(fold.getAttribute('aria-expanded')).toBe('true')
    const heads = [...screen.getByTestId('scuc-windows').querySelectorAll('th')].map(th => th.textContent)
    expect(heads).toEqual(['Window', 'Time steps', 'Constraints added', 'Setting up', 'Solving'])
    const cells = (i: number) => [...screen.getByTestId(`scuc-window-${i}`).querySelectorAll('td')].map(td => td.textContent)
    expect(cells(0)).toEqual(['Window 1', '24', '72', '0.10 s', '1.00 s'])
    expect(cells(1)).toEqual(['Window 2', '24', '72', '0.20 s', '—'])
    const figures = [...screen.getByTestId('scuc-window-0').querySelectorAll('td')].slice(1)
    expect(figures.every(td => td.className.includes('font-mono'))).toBe(true)
    expect(screen.getByTestId('scuc-unfinished').textContent).toBe(UNFINISHED)
  })

  it('folds the losses after five', async () => {
    const losses = Array.from({ length: 7 }, (_, i) => ({ kind: 'Unit', name: `G${i + 1}` }))
    api.get.mockResolvedValue(payload({ losses }))
    renderIt()
    await screen.findByTestId('summary-scuc')
    expect(text(screen.getByTestId('scuc-losses'))).toBe('Unit G1, Unit G2, Unit G3, Unit G4, Unit G5')
    const more = screen.getByTestId('scuc-losses-more')
    expect(more.textContent).toBe('▸ (2 more) Show all')
    fireEvent.click(more)
    expect(text(screen.getByTestId('scuc-losses'))).toContain('Unit G7')
    expect(more.textContent).toBe('▾ Show fewer')
  })

  it('shows the out-of-date words in place of the figures after an input edit', async () => {
    stale.value = true
    api.get.mockResolvedValue(payload())
    renderIt()
    const card = await screen.findByTestId('summary-scuc')
    expect(card.getAttribute('data-state')).toBe('stale')
    expect(screen.getByTestId('scuc-out-of-date').textContent).toBe(OUT_OF_DATE_TEXT)
    expect(text(card)).toContain('Cover the loss of a unit')
    expect(screen.queryByTestId('scuc-runtime')).toBeNull()
    expect(screen.queryByTestId('scuc-losses')).toBeNull()
    expect(text(card)).not.toContain('Not run yet')
  })

  it('names what the run does not cover, five at first', async () => {
    const not_covered = ['PV', 'Wind', 'GT 1', 'GT 2', 'GT 3', 'GT 4', 'GT 5'].map(name => ({ kind: 'Unit', name }))
    api.get.mockResolvedValue(payload({ not_covered }))
    renderIt()
    const line = text(await screen.findByTestId('scuc-not-covered'))
    expect(line).toContain('Not covered: Unit PV, Unit Wind, Unit GT 1, Unit GT 2, Unit GT 3 and 2 more.')
    expect(line).toContain('together with all the others: only the picked ones are then covered.')
    expect(line).not.toContain('cannot be picked')
    cleanup()
    api.get.mockResolvedValue(payload({ not_covered: [{ kind: 'Energy store', name: 'Tank' }] }))
    renderIt()
    expect(text(await screen.findByTestId('scuc-not-covered'))).toMatch(/hold no reserve\. An energy store cannot be picked\.$/)
    cleanup()
    api.get.mockResolvedValue(payload({ not_covered: [{ kind: 'Energy store', name: 'Tank' }, { kind: 'Unit', name: 'PV' }] }))
    renderIt()
    expect(text(await screen.findByTestId('scuc-not-covered'))).toContain('are then covered. An energy store cannot be picked.')
    cleanup()
    api.get.mockResolvedValue(payload({ not_covered: [] }))
    renderIt()
    await screen.findByTestId('scuc-losses')
    expect(screen.queryByTestId('scuc-not-covered')).toBeNull()
  })

  it.each([
    ['with the last run\'s figures', () => payload({ out_of_date: true })],
    ['with none', () => ({ title: 'Cover the loss of a unit', on: true, out_of_date: true })],
  ])('shows the out-of-date words when the answer says so (%s), with the results band off', async (_, answer) => {
    api.get.mockResolvedValue(answer())
    renderIt()
    const card = await screen.findByTestId('summary-scuc')
    expect(card.getAttribute('data-state')).toBe('stale')
    expect(screen.getByTestId('scuc-out-of-date').textContent).toBe(OUT_OF_DATE_TEXT)
    expect(screen.queryByTestId('scuc-no-losses')).toBeNull()
    expect(screen.queryByTestId('scuc-runtime')).toBeNull()
  })

  it('says how the loss of one module counts, only where there is one', async () => {
    api.get.mockResolvedValue(payload({ losses: [{ kind: 'One module of', name: 'Engines' }] }))
    renderIt()
    expect(text(await screen.findByTestId('scuc-losses'))).toBe('One module of Engines')
    expect(text(screen.getByTestId('scuc-modules'))).toContain('not the loss of the whole unit at once.')
    expect(text(screen.getByTestId('scuc-modules'))).toContain('but not in a fuel cell or turbine built as a link.')
    expect(text(screen.getByTestId('scuc-modules'))).toContain('the lost module counts at its full output')
    cleanup()
    api.get.mockResolvedValue(payload())
    renderIt()
    await screen.findByTestId('scuc-losses')
    expect(screen.queryByTestId('scuc-modules')).toBeNull()
  })

  it('says so when there was nothing to cover', async () => {
    api.get.mockResolvedValue(payload({ losses: [] }))
    renderIt()
    expect(await screen.findByTestId('scuc-no-losses')).toBeTruthy()
    expect(screen.queryByTestId('scuc-lead')).toBeNull()  // no "any one of these" over an empty list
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

  it('links to the settings in Expert, and offers no link in Guided', async () => {
    api.get.mockResolvedValue(payload())
    renderIt()
    const link = await screen.findByTestId('scuc-open-settings')
    expect(link.textContent).toBe('Reliability settings ›')
    fireEvent.click(link)
    expect(nav.openScucSettings).toHaveBeenCalledTimes(1)
    cleanup()
    useUIStore.setState({ uiMode: 'guided' })
    renderIt()
    await screen.findByTestId('summary-scuc')
    expect(screen.queryByTestId('scuc-open-settings')).toBeNull()
  })

  it('formats seconds', () => {
    expect(seconds(0.4)).toBe('0.40 s')
    expect(seconds(12.34)).toBe('12.3 s')
    expect(seconds(null)).toBe('—')
  })
})
