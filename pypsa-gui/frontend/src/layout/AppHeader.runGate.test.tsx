// W3a: the Run is disabled exactly when the server would refuse, says why by
// section, and its reason opens the field. (Header mocks follow runRequest.)
// UX template audit H2: a result tab's "Run the solve" asks the header to run,
// so the one run path (pre-save, enqueue, log attach) is reused, and it works
// in Guided where the header's idle Run button is hidden.
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, fireEvent, render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import AppHeader from './AppHeader'
import * as flowApi from '../api/flow'
import { useUIStore } from '../store/uiStore'
import { WRITABLE } from '../utils/lockState'

const { enqueue } = vi.hoisted(() => ({ enqueue: vi.fn(async () => ({ status: 'running', position: 0 })) }))

vi.mock('../api/flow', async (orig) => ({
  ...(await orig<typeof import('../api/flow')>()),
  getProjectFlow: vi.fn(),
}))
vi.mock('../hooks/useSolveQueue', () => ({
  useSolveQueue: () => ({ data: { jobs: [], running: [], paused: false } }),
  useEnqueueSolve: () => ({ mutateAsync: enqueue, isPending: false }),
  useAbortJob: () => ({ mutateAsync: vi.fn(), isPending: false }),
  activeJobForProject: vi.fn(() => undefined),
}))
vi.mock('../utils/projectActions', async (orig) => ({
  ...(await orig<typeof import('../utils/projectActions')>()),
  saveProjectQuietly: vi.fn(async () => true),
}))
vi.mock('../api/network', () => ({
  networkApi: {
    getBuses: vi.fn().mockResolvedValue([]), getLines: vi.fn().mockResolvedValue([]),
    getGenerators: vi.fn().mockResolvedValue([]), getStorageUnits: vi.fn().mockResolvedValue([]),
    getLoads: vi.fn().mockResolvedValue([]), getLinks: vi.fn().mockResolvedValue([]),
    getMeta: vi.fn().mockResolvedValue({ bus_count: 0 }), undoInfo: vi.fn().mockResolvedValue({ depth: 0 }),
  },
}))
vi.mock('../api/simulation', async (orig) => ({
  ...(await orig<typeof import('../api/simulation')>()),
  simulationApi: {
    getSolverConfig: vi.fn().mockResolvedValue({}),
    getStatus: vi.fn().mockResolvedValue({ running: false }),
  },
  createLogStream: vi.fn(() => () => {}),
}))
vi.mock('../api/projects', () => ({ projectsApi: { list: vi.fn().mockResolvedValue([]) } }))
vi.mock('../auth/AuthModeProvider', () => ({
  useAuthMode: () => ({ ready: true, authEnabled: false, enableAuth: () => {} }),
}))


const target = { section: 'connection', panel: null, component: 'Link', entity: 'grid_import', field: 'p_nom' } as const
const note = { section: 'project', message: 'Project & site: no location',
  target: { section: 'project', panel: 'horizon', component: null, entity: null, field: null } } as const

function flow(over: Record<string, unknown>) {
  return {
    sections: [], run_request: { optimisation: true, study: false }, notes: [], deferred: false,
    deferred_reason: null, run_ready: true, run_blocker: null,
    verdicts: { optimisation: { ready: true, blocker: null }, study: null }, ...over,
  } as never
}

function renderHeader() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(<QueryClientProvider client={qc}><MemoryRouter><AppHeader /></MemoryRouter></QueryClientProvider>)
}

beforeEach(() => {
  useUIStore.setState({ currentProject: 'demo', projectName: 'demo', uiMode: 'expert', activeSlidePanel: null })
  useUIStore.getState().setLockState(WRITABLE)
  useUIStore.getState().setSolvingReadOnly(false)
})

describe('AppHeader — the Run gate', () => {
  it('disables Run with the reason by section, and the reason opens the field', async () => {
    const blocker = { section: 'connection', message: 'Connection & grid: no import connection for the reliability study', target }
    vi.mocked(flowApi.getProjectFlow).mockResolvedValue(flow({
      run_ready: false, run_blocker: blocker, verdicts: { optimisation: { ready: false, blocker }, study: null },
    }))
    renderHeader()
    const reason = await screen.findByTestId('run-blocker')
    expect(reason.textContent).toBe(blocker.message)
    const run = screen.getByRole('button', { name: /Run/ }) as HTMLButtonElement
    expect(run.disabled).toBe(true)
    expect(run.title).toContain(blocker.message)
    expect(run.title).toBe(`Cannot run yet. ${blocker.message}`)
    fireEvent.click(reason)
    expect(useUIStore.getState().selectedComponent).toEqual({ type: 'Link', name: 'grid_import' })
  })

  it('keeps Run enabled with a note for a display-only gap', async () => {
    vi.mocked(flowApi.getProjectFlow).mockResolvedValue(flow({ notes: [note] }))
    renderHeader()
    const n = await screen.findByTestId('run-notes')
    expect(n.textContent).toBe('1 note')
    expect(n.className).toContain('whitespace-nowrap')
    expect((screen.getByRole('button', { name: /Run/ }) as HTMLButtonElement).disabled).toBe(false)
    expect(screen.queryByTestId('run-blocker')).toBeNull()
  })

  it('does not disable Run when the flow could not be read (the server still refuses)', async () => {
    vi.mocked(flowApi.getProjectFlow).mockRejectedValue(new Error('x'))
    renderHeader()
    await act(async () => { await new Promise(r => setTimeout(r, 20)) })
    expect((screen.getByRole('button', { name: /Run/ }) as HTMLButtonElement).disabled).toBe(false)
  })

  it('never blames the inputs when only a corrected solve rule made the results out of date', async () => {
    const results = { section: 'results', label: 'Results', state: null, required: false, items: [], summary: null,
      freshness: 'stale', freshness_by_kind: { optimisation: 'stale', study: null, loadflow: 'stale' },
      only_rules_changed: true }
    vi.mocked(flowApi.getProjectFlow).mockResolvedValue(flow({
      sections: [results], run_request: { optimisation: true, study: false, loadflow: true },
    }))
    renderHeader()
    expect((await screen.findByTestId('run-stale')).title)
      .toBe('The app now solves this project more accurately. Run it again.')
  })

  it('counts the requested kinds whose results are stale beside Run', async () => {
    const results = { section: 'results', label: 'Results', state: null, required: false, items: [], summary: null,
      freshness: 'stale', freshness_by_kind: { optimisation: 'stale', study: 'stale', loadflow: 'stale' } }
    vi.mocked(flowApi.getProjectFlow).mockResolvedValue(flow({
      sections: [results], run_request: { optimisation: true, study: false, loadflow: true },
    }))
    renderHeader()
    // The study is stale but the Run does not request it.
    expect((await screen.findByTestId('run-stale')).textContent).toBe('(2 out of date)')
    expect(screen.getByTestId('run-stale').title).toBe('Optimisation and load flow results are older than the inputs.')
  })

  it('counts results never checked against the inputs as unchecked, never as current (PG-04b)', async () => {
    const results = { section: 'results', label: 'Results', state: null, required: false, items: [], summary: null,
      freshness: 'uncompared', freshness_by_kind: { optimisation: 'uncompared', study: null, loadflow: 'fresh' } }
    vi.mocked(flowApi.getProjectFlow).mockResolvedValue(flow({
      sections: [results], run_request: { optimisation: true, study: false, loadflow: true },
    }))
    renderHeader()
    expect((await screen.findByTestId('run-stale')).textContent).toBe('(1 unchecked)')
    expect(screen.getByTestId('run-unchecked').textContent).toBe('1 unchecked')
    expect(screen.getByTestId('run-stale').title).toBe(
      'Optimisation results came with the project and were not checked against its inputs. Run to check them.')
  })

  it('says why the last run could not be checked, when its own record falls short', async () => {
    const reason = "the last run did not record its island settings, so the app can't tell whether they changed"
    const results = { section: 'results', label: 'Results', state: null, required: false, items: [], summary: null,
      freshness: 'uncompared', freshness_by_kind: { optimisation: 'uncompared', study: null, loadflow: 'fresh' },
      unchecked_reason: reason }
    vi.mocked(flowApi.getProjectFlow).mockResolvedValue(flow({
      sections: [results], run_request: { optimisation: true, study: false, loadflow: true },
    }))
    renderHeader()
    expect((await screen.findByTestId('run-stale')).title).toBe(`Out of date: ${reason}. Run again.`)
  })

  it('shows out of date and unchecked in one count', async () => {
    const results = { section: 'results', label: 'Results', state: null, required: false, items: [], summary: null,
      freshness: 'stale', freshness_by_kind: { optimisation: 'uncompared', study: 'stale', loadflow: 'stale' } }
    vi.mocked(flowApi.getProjectFlow).mockResolvedValue(flow({
      sections: [results], run_request: { optimisation: true, study: true, loadflow: true },
    }))
    renderHeader()
    expect((await screen.findByTestId('run-stale')).textContent).toBe('(2 out of date · 1 unchecked)')
    expect(screen.getByTestId('run-stale').title).toBe(
      'Study and load flow results are older than the inputs. '
      + 'Optimisation results came with the project and were not checked against its inputs. Run to check them.')
  })

  it('does not count an unchecked kind the Run does not request (PG-04b C6)', async () => {
    const results = { section: 'results', label: 'Results', state: null, required: false, items: [], summary: null,
      freshness: 'stale', freshness_by_kind: { optimisation: 'stale', study: null, loadflow: 'uncompared' } }
    vi.mocked(flowApi.getProjectFlow).mockResolvedValue(flow({
      sections: [results], run_request: { optimisation: true, study: false, loadflow: false },
    }))
    renderHeader()
    expect((await screen.findByTestId('run-stale')).textContent).toBe('(1 out of date)')
    expect(screen.queryByTestId('run-unchecked')).toBeNull()
    expect(screen.getByTestId('run-stale').title).toBe('Optimisation results are older than the inputs.')
  })

  it('shows no count when nothing the Run requests is stale', async () => {
    const results = { section: 'results', label: 'Results', state: null, required: false, items: [], summary: null,
      freshness: 'fresh', freshness_by_kind: { optimisation: 'fresh', study: null, loadflow: 'stale' } }
    vi.mocked(flowApi.getProjectFlow).mockResolvedValue(flow({ sections: [results] }))
    renderHeader()
    await screen.findByRole('button', { name: /Run/ })
    expect(screen.queryByTestId('run-stale')).toBeNull()
  })
})
