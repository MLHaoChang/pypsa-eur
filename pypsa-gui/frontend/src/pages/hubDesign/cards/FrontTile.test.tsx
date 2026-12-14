// DC COH 11: the Guided front tile runs the front in place, with the Goal's
// defaults (the Guided study plus its front stage), and shows each state as
// visible text (UX (49) plan GO; GK A (54) condition 1).
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import type { ReactNode } from 'react'
import { useUIStore } from '../../../store/uiStore'
import { frontApi, type FrontRecord } from '../../../api/front'
import { FrontTile } from './FrontTile'

const run = vi.fn()
const abort = vi.fn()
let goal: Record<string, unknown>
let preview: unknown

const rows = (r: Array<[string, string, string?]>) => ({
  budget_solves: 20, estimated_solves: 20,
  stages: r.map(([stage, prediction, reason]) => ({ stage, prediction, solves: 1, basis: 'exact', reason: reason ?? null })),
})
const DEFAULTS = rows([['apply_pack', 'run'], ['ens_solve', 'run'], ['mc_certify', 'run'], ['fmea_top', 'run']])

vi.mock('../useGoalStudy', () => ({ useGoalStudy: () => goal }))
vi.mock('../useHubData', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../useHubData')>()),
  useHubReadiness: () => ({ readiness: preview, isError: false, refetch: vi.fn() }),
}))
vi.mock('../../../hooks/useRunGate', () => ({ useRunGate: () => ({ blocked: false, reason: null }) }))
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

function wrap(children: ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return <QueryClientProvider client={qc}>{children}</QueryClientProvider>
}

/** An Energy Hub front whose every point was refused for a missing island sidecar. */
function refused(guided: boolean): FrontRecord {
  return {
    source: 'eh_study', applicable: false, status: 'done', error: null, edited_since_study: false,
    result: {
      lever: 'ens_cap', points: [{ status: 'island_refused: x', level: 10, co2_cap_t_per_yr: null }],
      degenerate: {
        all: false, axes: {},
        text: 'Island requirements: not saved yet. Save them in the Island block of Grid study. No point solved, so there is no front to read.',
        ...(guided ? {
          text_guided: 'Island requirements: not saved yet. No point solved, so there is no front to read.',
          guided_links: [{ label: 'Save them in the Island block of Grid study (Expert)', target: 'island' }],
        } : {}),
      },
    },
  } as unknown as FrontRecord
}

beforeEach(() => {
  useUIStore.setState({ currentProject: 'Demo', uiMode: 'guided', activeSlidePanel: 'hubDesign', flowReturn: null,
    readOnly: false })
  vi.mocked(frontApi.get).mockResolvedValue(null)
  vi.mocked(frontApi.getEh).mockResolvedValue(null)
  preview = rows([['apply_pack', 'run'], ['ens_solve', 'run'], ['front', 'run'], ['mc_certify', 'run'], ['fmea_top', 'run']])
  goal = {
    study: null, running: false, template: {}, templateUnknown: false, readiness: DEFAULTS, vollMissing: false,
    built: { body: { archetype: 'weak_flexible' }, error: null }, problem: null, steps: { value: null },
    run: { mutate: run, isPending: false }, abort: { mutate: abort }, aborting: false,
  }
})
afterEach(() => { cleanup(); vi.clearAllMocks() })

describe('Guided front tile', () => {
  it('runs the Guided study with the front added once to its default stages', async () => {
    render(wrap(<FrontTile />))
    const btn = await screen.findByTestId('hub-front-run')
    expect(btn.textContent).toBe(' Run the front')
    expect(screen.getByTestId('hub-front-not-run')).toBeTruthy()
    fireEvent.click(btn)
    expect(run).toHaveBeenCalledWith(['apply_pack', 'ens_solve', 'mc_certify', 'fmea_top', 'front'])
  })

  it('greys the button with its reason as visible text', async () => {
    preview = rows([['front', 'skipped_budget', 'budget leaves room for fewer than two points']])
    render(wrap(<FrontTile />))
    expect((await screen.findByTestId('hub-front-run')).hasAttribute('disabled')).toBe(true)
    expect(screen.getByTestId('hub-front-blocked').textContent)
      .toBe('The front cannot run: budget leaves room for fewer than two points.')
  })

  it('says another study is running rather than that the front has not run', async () => {
    goal = { ...goal, running: true, study: { status: 'running', stages: null } }
    render(wrap(<FrontTile />))
    expect((await screen.findByTestId('hub-front-blocked')).textContent)
      .toBe('The study is running. Run the front when it finishes.')
  })

  it('while the front runs: the running line beside Stop', async () => {
    goal = { ...goal, running: true, study: { status: 'running', stages: ['apply_pack', 'ens_solve', 'front'] } }
    render(wrap(<FrontTile />))
    expect(await screen.findByText('The front study is running…')).toBeTruthy()
    expect(screen.queryByTestId('hub-front-run')).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: 'Stop' }))
    expect(abort).toHaveBeenCalled()
  })

  it('asks before a run that would leave out a stage the last study ran', async () => {
    goal = { ...goal, study: { status: 'done', stages: null,
      report: { pipeline: { stages: [{ stage: 'ens_solve', status: 'run' }, { stage: 'mc_certify', status: 'run' }] } } } }
    preview = rows([['apply_pack', 'run'], ['ens_solve', 'run'], ['front', 'run'], ['mc_certify', 'skipped_budget']])
    render(wrap(<FrontTile />))
    fireEvent.click(await screen.findByTestId('hub-front-run'))
    expect(run).not.toHaveBeenCalled()
    expect(screen.getByTestId('hub-front-loss').textContent).toBe(
      'At this study size, the run with the front leaves out what the last study ran: it no longer checks '
      + 'reliability over many sampled years. Run the front anyway, or raise Calculation steps in Readiness and run.')
    fireEvent.click(screen.getByTestId('hub-front-run'))
    expect(run).toHaveBeenCalledTimes(1)
  })

  it('a failed front run reads the shared unavailable state', async () => {
    goal = { ...goal, study: { status: 'failed', stages: ['apply_pack', 'ens_solve', 'front'], error: 'solver crashed' } }
    render(wrap(<FrontTile />))
    expect(await screen.findByText('Not available for this run')).toBeTruthy()
    expect(screen.getByText('The last front study failed: solver crashed. Run it again.')).toBeTruthy()
  })

  it('a study refused for its island requirements: the plain lead and the fix in Expert', async () => {
    goal = { ...goal, study: { status: 'failed', stages: ['apply_pack', 'ens_solve', 'front'],
      error: 'ens_solve error: island_refused: island constraints are on, but the project has no island_config.json' } }
    render(wrap(<FrontTile />))
    expect(await screen.findByText('The study stopped before the front: the island requirements cannot be used for this solve.')).toBeTruthy()
    fireEvent.click(screen.getByTestId('hub-front-fix-island'))
    expect(useUIStore.getState().activeSlidePanel).toBe('campusStudy')
    expect(useUIStore.getState().flowReturn?.label).toBe('Cost, reliability and CO₂ front')
  })

  it('with a result: "Run the front again" and the engineering detail', async () => {
    vi.mocked(frontApi.getEh).mockResolvedValue(refused(true))
    render(wrap(<FrontTile />))
    expect((await screen.findByTestId('hub-front-run')).textContent).toBe(' Run the front again')
    expect(screen.getByTestId('hub-front-detail').textContent).toBe('Show the engineering detail ›')
  })

  it('an island refusal reads in Guided words and links to Expert, Back named after the tile', async () => {
    vi.mocked(frontApi.getEh).mockResolvedValue(refused(true))
    render(wrap(<FrontTile />))
    await waitFor(() => expect(screen.getAllByTestId('hub-front-view-notice')[0].textContent)
      .toBe('Island requirements: not saved yet. No point solved, so there is no front to read.'))
    const link = screen.getByTestId('hub-front-view-fix-island')
    expect(link.textContent).toBe('Save them in the Island block of Grid study (Expert) ›')
    fireEvent.click(link)
    const ui = useUIStore.getState()
    expect(ui.uiMode).toBe('expert')
    expect(ui.activeSlidePanel).toBe('campusStudy')
    expect(ui.flowReturn?.label).toBe('Cost, reliability and CO₂ front')
  })

  it("shows the tile's own study's front first when Expert's record exists too", async () => {
    vi.mocked(frontApi.get).mockResolvedValue({ ...refused(false), source: 'front', applicable: true })
    vi.mocked(frontApi.getEh).mockResolvedValue(refused(true))
    render(wrap(<FrontTile />))
    await waitFor(() => expect(screen.getByTestId('hub-front-view').getAttribute('data-source')).toBe('eh_study'))
  })

  it('a record without Guided words falls back to the engine text, with no link', async () => {
    vi.mocked(frontApi.getEh).mockResolvedValue(refused(false))
    render(wrap(<FrontTile />))
    await waitFor(() => expect(screen.getAllByTestId('hub-front-view-notice')[0].textContent)
      .toBe('Island requirements: not saved yet. Save them in the Island block of Grid study. No point solved, so there is no front to read.'))
    expect(screen.queryByTestId('hub-front-view-fix-island')).toBeNull()
  })
})
