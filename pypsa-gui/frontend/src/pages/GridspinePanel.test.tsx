// The Planning → dynamics panel renders what the backend REPORTS and does one
// POST per action — nothing derived client-side that the copilot's
// `gridspine_*` tools could not also see. So these tests hold the panel to its
// inputs: a stage-status payload becomes six stage rows; a completed study
// shows its ranked hours; the ledger's provenance counts appear as tags; the
// Run button posts to the run endpoint; and the two "not applicable" answers —
// no open project, and a capacity-expansion project's 409 — render as guidance
// rather than as an error toast per poll.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, cleanup, fireEvent, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import type { CapacityRow, CapacityTable, ConnectionRow, Ledger, RankedSnapshot, StageStatus, StudyConfig } from '../api/gridspine'
import GridspinePanel, { SnapshotTable, UnsolvedHours } from './GridspinePanel'
import toast from 'react-hot-toast'

const store = vi.hoisted(() => ({
  currentProject: 'Study A' as string | null,
  request: null as { panel: string; section: string } | null,
}))

vi.mock('../store/uiStore', () => ({
  useUIStore: (sel: (s: Record<string, unknown>) => unknown) => sel({
    currentProject: store.currentProject,
    panelSectionRequest: store.request,
    clearPanelSectionRequest: () => { store.request = null },
  }),
}))

vi.mock('react-hot-toast', () => ({ default: Object.assign(vi.fn(), { success: vi.fn(), error: vi.fn() }) }))

const queue = vi.hoisted(() => ({ activeJob: undefined as { id: string } | undefined }))
vi.mock('../hooks/useSolveQueue', () => ({
  QUEUE_KEY: ['solveQueue'],
  useSolveQueue: () => ({ data: { jobs: [], current: null }, isLoading: false, isError: false }),
  activeJobForProject: () => queue.activeJob,
}))

// `vi.mock` factories are hoisted above every import and const, so the mock
// object they close over has to be hoisted with them.
const api = vi.hoisted(() => ({
  status: vi.fn(),
  snapshots: vi.fn(),
  ledger: vi.fn(),
  run: vi.fn(),
  setDispatchSource: vi.fn(),
  bundle: vi.fn(),
  config: vi.fn(),
  updateConfig: vi.fn(),
  uploadReadback: vi.fn(),
  uploadExternalDispatch: vi.fn(),
  readback: vi.fn(),
  figure: vi.fn(),
  capacity: vi.fn(),
  computeCapacity: vi.fn(),
  connection: vi.fn(),
  assessConnection: vi.fn(),
}))
const projectsList = vi.hoisted(() => vi.fn())
vi.mock('../api/projects', async () => {
  const real = await vi.importActual<typeof import('../api/projects')>('../api/projects')
  return { ...real, projectsApi: { ...real.projectsApi, list: projectsList } }
})

vi.mock('../api/gridspine', async () => {
  const real = await vi.importActual<typeof import('../api/gridspine')>('../api/gridspine')
  return { ...real, gridspineApi: api }
})

const done = (state: 'done' | 'pending' | 'running' | 'failed' | 'aborted', n = 1) => ({ state, done: n, total: n })

const completed: StageStatus = {
  status: 'completed', resumable: true, error: null,
  selected_hours: [7, 19], converged_hours: [7, 19],
  bundles: { '7': 'bundle_h7', '19': 'bundle_h19' },
  stages: {
    ingest: done('done'), dispatch: done('done'), ranking: done('done'),
    loadflow: done('done', 2), screening: done('done', 2), handoff: done('done', 2),
  },
}

const snapshots: RankedSnapshot[] = [
  { hour: 19, reasons: ['max_load_mw'], converged: true, load_mw: 6100, import_mw: 0, inertia_mws: 40000,
    inertia_excl_equiv_mws: 20000, ibr_share: 0.12, n1_severity_dc: 1.1, n1_severity_ac: 2.3 },
  { hour: 7, reasons: ['min_inertia_excl_equiv_mws', 'max_ibr_share'], converged: true, load_mw: 3200, import_mw: 0,
    inertia_mws: 9000, inertia_excl_equiv_mws: 7780, ibr_share: 0.61, n1_severity_dc: 0.5, n1_severity_ac: 41.7 },
]

const ledger: Ledger = {
  entries: ['a', 'b', 'c'], provenance_counts: { measured: 0, datasheet: 96, assumed: 72 },
  measurements: {}, hour: 19, from_run: true,
  edits: [{ unit_id: 'G_BUS_32', param: 'h_s', value: 4.25, source: 'datasheet', edited_by: 'chat', at: 'now' }],
}

const config: StudyConfig = {
  hours: 8760, k: 5, window: 168, overlap: 24, screen: true, n2_prune_threshold_pct: 0, from_dispatch: null,
  from_network: null, from_project: null,
}

const capRow = (over: Partial<CapacityRow>): CapacityRow => ({
  bus: 'BUS_16', hour: 19, kind: 'load', capacity_mw: null, dc_estimate_mw: 455.2,
  binding_kind: 'thermal_n1', binding_element: 'BUS_16-BUS_17-1', binding_contingency: 'BUS_16-BUS_19-1',
  binding_preexisting: false, method: 'dc', ...over,
})

const capacityTable = (rows?: CapacityRow[]): CapacityTable => {
  const all = rows ?? [
    capRow({}),
    capRow({ bus: 'BUS_03', dc_estimate_mw: 12.5, binding_kind: 'thermal_intact',
             binding_element: 'BUS_02-BUS_03-1', binding_contingency: null }),
    capRow({ bus: 'BUS_16', kind: 'generation', dc_estimate_mw: 2000, binding_kind: 'none_up_to_cap',
             binding_element: null, binding_contingency: null }),
    capRow({ bus: 'BUS_03', kind: 'generation', dc_estimate_mw: 906.5 }),
    capRow({ bus: 'BUS_16', hour: 7, dc_estimate_mw: 300 }),
    capRow({ bus: 'BUS_03', hour: 7, dc_estimate_mw: 44 }),
  ]
  return { rows: all, hours: [...new Set(all.map(r => r.hour))].sort((a, b) => a - b),
           buses: [...new Set(all.map(r => r.bus))].sort() }
}

const project = (name: string, extra: Record<string, unknown> = {}) => ({
  id: name, name, created_at: '2026-09-01T00:00:00Z', has_solver_config: false,
  bus_count: 39, snapshot_count: 24, objective: 1.0, parent_project: null, ...extra,
})

function renderPanel() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(<QueryClientProvider client={client}><GridspinePanel /></QueryClientProvider>)
}

beforeEach(() => {
  store.currentProject = 'Study A'
  store.request = null
  queue.activeJob = undefined
  vi.clearAllMocks()
  api.config.mockResolvedValue(config)
  api.setDispatchSource.mockImplementation(async (_p: string, s: { kind: string; project?: string; dir?: string }) => ({
    ...config,
    from_network: s.kind === 'from_project' ? `/projects/${s.project}/network.nc` : null,
    from_project: s.kind === 'from_project' ? s.project : null,
    from_dispatch: s.kind === 'from_dispatch' ? s.dir : null,
  }))
  projectsList.mockResolvedValue([
    project('Solved 39'),
    project('Unsolved 39', { objective: null }),
    project('Another Study', { project_kind: 'planning_dynamics' }),
    project('Study A', { project_kind: 'planning_dynamics' }),
  ])
  api.updateConfig.mockImplementation(async (_p: string, patch: Partial<StudyConfig>) => ({ ...config, ...patch }))
  api.status.mockResolvedValue(completed)
  api.snapshots.mockResolvedValue(snapshots)
  api.ledger.mockResolvedValue(ledger)
  api.capacity.mockResolvedValue(capacityTable())
  api.connection.mockResolvedValue({ rows: [] })
  api.run.mockResolvedValue({ id: 'job-1', project_id: 'Study A', kind: 'gridspine', status: 'queued', position: 1 })
})
afterEach(() => cleanup())

describe('GridspinePanel', () => {
  it('renders every stage from the status payload, with per-hour counts', async () => {
    renderPanel()
    for (const stage of ['ingest', 'dispatch', 'ranking', 'loadflow', 'screening', 'handoff']) {
      expect(await screen.findByTestId(`stage-${stage}`)).toBeTruthy()
    }
    expect(screen.getByTestId('stage-loadflow').textContent).toContain('2/2 hours')
    expect(api.status).toHaveBeenCalledWith('Study A')
  })

  it('shows the ranked hours of a completed study, sorted by hour, with their reasons', async () => {
    renderPanel()
    const rows = await screen.findAllByTestId(/^snapshot-/)
    expect(rows.map(r => r.getAttribute('data-testid'))).toEqual(['snapshot-7', 'snapshot-19'])
    expect(screen.getByTestId('snapshot-7').textContent).toContain('min inertia')
    expect(screen.getByTestId('snapshot-7').textContent).toContain('max IBR share')
    expect(screen.getByTestId('snapshot-19').textContent).toContain('peak load')
  })

  it('says why an hour has no load-flow solution, and what an hour that has one leaves open', async () => {
    const note = 'The load flow found no solution with every generator within its reactive power limits'
    const row = { reasons: ['max_load_mw'], load_mw: 1, import_mw: 0, inertia_mws: 1, inertia_excl_equiv_mws: 1,
      ibr_share: 0, n1_severity_dc: 0, n1_severity_ac: 0 }
    const table = render(<SnapshotTable name="Study A" bundles={{}} rows={[
      { ...row, hour: 3, converged: false, reactive_note: note },
      { ...row, hour: 4, converged: true, reactive_note: 'No reactive power limit is stated for G1' },
      { ...row, hour: 5, converged: true },
    ]} />)
    expect(table.getByTestId('snapshot-3').textContent).toContain(`no solution${note}`)
    expect(table.getByTestId('snapshot-4').textContent).toContain('checkNo reactive power limit is stated for G1')
    expect(table.getByTestId('snapshot-5').textContent).toMatch(/ok—$/)
  })

  it('counts the hours of the year without a solution apart, and says nothing when there are none', () => {
    const { container, rerender } = render(<UnsolvedHours hours={[3, 27]} />)
    expect(container.textContent).toContain('not judged 2 hours of this study have no load-flow solution')
    expect(container.textContent).toContain('reactive power limits: 3, 27. They are left out of the N-1 '
      + "severity ranking, so a worse hour may be among them. Check the generators' limits in the grid data.")
    rerender(<UnsolvedHours hours={Array.from({ length: 15 }, (_, i) => i)} />)
    expect(container.textContent).toContain('11 and 3 more.')
    rerender(<UnsolvedHours hours={[7]} />)
    expect(container.textContent).toContain('1 hour of this study has')
    expect(container.textContent).toContain('It is left out of the N-1 severity ranking, and may be the worst one.')
    rerender(<UnsolvedHours hours={[]} />)
    expect(container.textContent).toBe('')
  })

  it('shows the ledger provenance counts and the recorded edits with who made them', async () => {
    renderPanel()
    const counts = await screen.findByTestId('provenance-counts')
    expect(counts.textContent).toContain('96 datasheet')
    expect(counts.textContent).toContain('72 assumed')
    expect(screen.getByTestId('template-edits').textContent).toContain('G_BUS_32.h_s = 4.25 (datasheet, edited by chat)')
  })

  it('posts to the run endpoint for the open project when Run is clicked', async () => {
    renderPanel()
    const btn = await screen.findByRole('button', { name: /run study|resume/i })
    await waitFor(() => expect((btn as HTMLButtonElement).disabled).toBe(false))
    await userEvent.click(btn)
    await waitFor(() => expect(api.run).toHaveBeenCalledWith('Study A'))
  })

  it('does not fetch snapshots for a study that has not completed', async () => {
    api.status.mockResolvedValue({
      ...completed, status: 'running', selected_hours: [], bundles: {},
      stages: { ...completed.stages, dispatch: done('running'), ranking: done('pending', 0),
                loadflow: done('pending', 0), screening: done('pending', 0), handoff: done('pending', 0) },
    })
    renderPanel()
    await screen.findByTestId('stage-dispatch')
    expect(api.snapshots).not.toHaveBeenCalled()
    expect(screen.queryByText(/ranked snapshots/i)).toBeNull()
  })

  it('says it is loading, and why Run study is off, until the status arrives (pio/08)', async () => {
    let resolve!: (v: StageStatus) => void
    api.status.mockReturnValue(new Promise<StageStatus>(r => { resolve = r }))
    renderPanel()
    expect((await screen.findByTestId('study-loading')).textContent).toMatch(/loading the study/i)
    expect(screen.getByTestId('run-blocked').textContent).toMatch(/loading the study/i)
    expect((screen.getByRole('button', { name: /run study/i }) as HTMLButtonElement).disabled).toBe(true)
    resolve(completed)
    await waitFor(() => expect(screen.queryByTestId('study-loading')).toBeNull())
    expect(screen.queryByTestId('run-blocked')).toBeNull()
  })

  it('says a running study is why Run study is off', async () => {
    api.status.mockResolvedValue({
      ...completed, status: 'running', selected_hours: [], bundles: {},
      stages: { ...completed.stages, dispatch: done('running'), ranking: done('pending', 0),
                loadflow: done('pending', 0), screening: done('pending', 0), handoff: done('pending', 0) },
    })
    renderPanel()
    await waitFor(() => expect(screen.getByTestId('run-blocked').textContent).toMatch(/the study is running/i))
  })

  it('shows dispatch progress by window, with a bar and the elapsed time (pio/08)', async () => {
    api.status.mockResolvedValue({
      ...completed, status: 'running', selected_hours: [], bundles: {},
      stages: { ...completed.stages,
                dispatch: { state: 'running', done: 1, total: 3, elapsed_s: 192.4 },
                ranking: done('pending', 0), loadflow: done('pending', 0),
                screening: done('pending', 0), handoff: done('pending', 0) },
    })
    renderPanel()
    await waitFor(() => expect(screen.getByTestId('stage-dispatch').textContent).toContain('window 2 of 3, 1 solved'))
    expect(screen.queryByTestId('stage-dispatch-elapsed')).toBeNull()   // no job: no clock
    const bar = screen.getByRole('progressbar', { name: /unit commitment progress/i })
    expect(bar.getAttribute('aria-valuenow')).toBe('1')
    expect(bar.getAttribute('aria-valuemax')).toBe('3')
  })

  it('shows the elapsed time only while the queue holds a job for the study', async () => {
    queue.activeJob = { id: 'j1' }
    api.status.mockResolvedValue({
      ...completed, status: 'running', selected_hours: [], bundles: {},
      stages: { ...completed.stages,
                dispatch: { state: 'running', done: 1, total: 3, elapsed_s: 192.4 },
                ranking: done('pending', 0), loadflow: done('pending', 0),
                screening: done('pending', 0), handoff: done('pending', 0) },
    })
    try {
      renderPanel()
      expect((await screen.findByTestId('stage-dispatch-elapsed')).textContent).toBe('3:12')
    } finally { queue.activeJob = undefined }
  })

  it('shows no window count or clock on a finished dispatch', async () => {
    renderPanel()
    const row = await screen.findByTestId('stage-dispatch')
    expect(row.textContent).not.toMatch(/window/)
    expect(screen.queryByTestId('stage-dispatch-elapsed')).toBeNull()
  })

  it('renders an aborted run’s error artifact inline', async () => {
    api.status.mockResolvedValue({
      ...completed, status: 'aborted', bundles: {},
      error: { stage: 'dispatch', cause: "StudyAborted('aborted during dispatch')", element_ids: [] },
      stages: { ...completed.stages, dispatch: done('aborted') },
    })
    renderPanel()
    expect((await screen.findByTestId('study-error')).textContent).toContain('aborted during dispatch')
  })

  it('names the failed stage by the label its row has', async () => {
    api.status.mockResolvedValue({
      ...completed, status: 'failed',
      error: { stage: 'dispatch', element_ids: ['BESS'], cause: 'The planning study cannot carry it.' },
    })
    renderPanel()
    expect((await screen.findByTestId('study-error')).textContent).toBe('Unit commitment: The planning study cannot carry it.')
  })

  it('names what the study does not carry of its source project, and says nothing when there is nothing', async () => {
    const note = "Storage unit “BESS” on BUS_16 (50 MW) has no solved power in the saved project. "
      + 'The study leaves out its fault contribution and its outage.'
    api.status.mockResolvedValue({ ...completed, source_notes: [note], source_unchecked: ['Not checked: x.'] })
    const view = renderPanel()
    const [first, second] = within(await screen.findByTestId('source-notes')).getAllByRole('listitem')
    expect(first.textContent).toBe('Not checked: x.')
    expect(first.className).toContain('text-warn')
    expect(second.textContent).toBe(note)
    expect(second.className).not.toContain('text-warn')
    view.unmount()
    api.status.mockResolvedValue({ ...completed, source_notes: [] })
    renderPanel()
    await screen.findByTestId('stage-dispatch')
    expect(screen.queryByTestId('source-notes')).toBeNull()
  })

  it('explains a capacity-expansion project instead of erroring, on the 409 the backend returns', async () => {
    api.status.mockRejectedValue({ response: { status: 409, data: { detail: 'not planning' } } })
    renderPanel()
    expect(await screen.findByText(/not a planning → dynamics project/i)).toBeTruthy()
    expect(api.snapshots).not.toHaveBeenCalled()
  })

  it('shows the config the next run will use and PUTs only the fields that were edited', async () => {
    renderPanel()
    const k = await screen.findByLabelText('k (hours per criterion)') as HTMLInputElement
    expect(k.value).toBe('5')
    expect((screen.getByLabelText('Hours') as HTMLInputElement).value).toBe('8760')
    const save = screen.getByRole('button', { name: 'Save' }) as HTMLButtonElement
    expect(save.disabled).toBe(true)                       // nothing changed yet
    await userEvent.clear(k)
    await userEvent.type(k, '3')
    await userEvent.click(screen.getByLabelText(/screen n-1/i))
    await waitFor(() => expect(save.disabled).toBe(false))
    await userEvent.click(save)
    await waitFor(() => expect(api.updateConfig).toHaveBeenCalledWith('Study A', { k: 3, screen: false }))
    expect(api.updateConfig).toHaveBeenCalledTimes(1)
    await waitFor(() => expect(save.disabled).toBe(true))  // the draft is spent
    expect(api.config).toHaveBeenCalledWith('Study A')
  })

  it('locks the config while a job for this project is queued or running', async () => {
    queue.activeJob = { id: 'job-9' }
    renderPanel()
    const k = await screen.findByLabelText('k (hours per criterion)') as HTMLInputElement
    expect(k.disabled).toBe(true)
    expect((screen.getByRole('button', { name: 'Save' }) as HTMLButtonElement).disabled).toBe(true)
    expect(screen.getAllByText(/locked while the study is queued or running/i).length).toBeGreaterThan(0)
  })

  it('offers a solved project as the dispatch source, never a study or an unsolved one, and posts the choice', async () => {
    renderPanel()
    expect((await screen.findByTestId('dispatch-source-current')).textContent).toContain('generated here')
    await userEvent.selectOptions(screen.getByLabelText('Dispatch source'), 'from_project')
    const picker = await screen.findByLabelText('Source project') as HTMLSelectElement
    await waitFor(() => expect(projectsList).toHaveBeenCalled())
    await screen.findByRole('option', { name: 'Solved 39' })
    const names = Array.from(picker.options).map(o => o.textContent)
    expect(names).toContain('Solved 39')
    expect(names).toContain('Unsolved 39 (not solved yet)')
    expect(names.some(n => n?.includes('Study'))).toBe(false)
    expect((screen.getByRole('option', { name: 'Unsolved 39 (not solved yet)' }) as HTMLOptionElement).disabled).toBe(true)
    const apply = screen.getByRole('button', { name: 'Apply' }) as HTMLButtonElement
    expect(apply.disabled).toBe(true)                    // nothing chosen yet
    await userEvent.selectOptions(picker, 'Solved 39')
    await userEvent.click(apply)
    await waitFor(() => expect(api.setDispatchSource).toHaveBeenCalledWith('Study A', { kind: 'from_project', project: 'Solved 39' }))
    await waitFor(() => expect(screen.getByTestId('dispatch-source-current').textContent).toContain('the solved network of Solved 39'))
  })

  it('takes the client\u2019s own tables as a fourth source, both files, and reports what was read', async () => {
    api.uploadExternalDispatch.mockResolvedValue({
      external: '/p/Study A/gridspine/uploads/external/market_dispatch.csv',
      external_sha256: 'a'.repeat(64),
      loads: '/p/Study A/gridspine/uploads/external/market_loads.csv',
      loads_sha256: 'b'.repeat(64),
      hours: 24, units: 10,
    })
    api.config.mockResolvedValueOnce(config).mockResolvedValue({
      ...config,
      from_external: '/p/Study A/gridspine/uploads/external/market_dispatch.csv',
      from_external_loads: '/p/Study A/gridspine/uploads/external/market_loads.csv',
      from_external_name: 'market_dispatch.csv',
      from_external_loads_name: 'market_loads.csv',
    })
    renderPanel()
    await screen.findByTestId('dispatch-source-current')
    await userEvent.selectOptions(screen.getByLabelText('Dispatch source'), 'from_external')

    const apply = screen.getByRole('button', { name: 'Apply' }) as HTMLButtonElement
    expect(apply.disabled).toBe(true)                    // no file chosen yet

    const dispatch = new File(['unit_id,hour,p_mw,q_mvar,status\n'], 'market_dispatch.csv', { type: 'text/csv' })
    const loads = new File(['bus,hour,p_mw,q_mvar\n'], 'market_loads.csv', { type: 'text/csv' })
    await userEvent.upload(screen.getByLabelText(/dispatch table/i), dispatch)
    // A CSV dispatch cannot carry the demand, so Apply waits for the second file
    // rather than sending one the backend would refuse.
    expect((screen.getByRole('button', { name: 'Apply' }) as HTMLButtonElement).disabled).toBe(true)
    await userEvent.upload(screen.getByLabelText(/demand table/i), loads)
    await userEvent.click(screen.getByRole('button', { name: 'Apply' }))

    await waitFor(() => expect(api.uploadExternalDispatch).toHaveBeenCalledWith('Study A', dispatch, loads))
    await waitFor(() => expect(screen.getByTestId('dispatch-source-current').textContent)
      .toContain('market_dispatch.csv'))
  })

  it('lets one workbook stand for both tables, and sends no demand file for it', async () => {
    // A whole summary, not {hours, units}: the mock is untyped, so a partial one
    // let the success path render undefined fields with tsc none the wiser.
    api.uploadExternalDispatch.mockResolvedValue({
      external: '/p/Study A/gridspine/uploads/external/both.xlsx',
      external_sha256: 'c'.repeat(64),
      loads: '/p/Study A/gridspine/uploads/external/both.xlsx',
      loads_sha256: 'c'.repeat(64),
      hours: 24, units: 10,
    })
    api.config.mockResolvedValueOnce(config).mockResolvedValue({
      ...config,
      from_external: '/p/Study A/gridspine/uploads/external/both.xlsx',
      from_external_name: 'both.xlsx',
    })
    renderPanel()
    await screen.findByTestId('dispatch-source-current')
    await userEvent.selectOptions(screen.getByLabelText('Dispatch source'), 'from_external')
    const book = new File(['PK'], 'both.xlsx', { type: 'application/vnd.ms-excel' })
    await userEvent.upload(screen.getByLabelText(/dispatch table/i), book)
    // An Excel dispatch MAY carry both sheets, so Apply is live with one file.
    await waitFor(() => expect((screen.getByRole('button', { name: 'Apply' }) as HTMLButtonElement).disabled).toBe(false))
    await userEvent.click(screen.getByRole('button', { name: 'Apply' }))
    await waitFor(() => expect(api.uploadExternalDispatch).toHaveBeenCalledWith('Study A', book, null))
    // What the engineer sees is the point: the source line now names their file.
    await waitFor(() => expect(screen.getByTestId('dispatch-source-current').textContent)
      .toContain('both.xlsx'))
  })

  it('forgets the files when the source mode changes, so Apply cannot send what the inputs no longer show', async () => {
    // The file inputs are unmounted when the mode changes and remount EMPTY,
    // while the React state survived: both inputs read "No file chosen", Apply
    // was live, and one click re-uploaded the invisible pair.
    renderPanel()
    await screen.findByTestId('dispatch-source-current')
    await userEvent.selectOptions(screen.getByLabelText('Dispatch source'), 'from_external')
    await userEvent.upload(screen.getByLabelText(/dispatch table/i),
                           new File(['x'], 'march_dispatch.csv', { type: 'text/csv' }))
    await userEvent.upload(screen.getByLabelText(/demand table/i),
                           new File(['x'], 'march_loads.csv', { type: 'text/csv' }))
    expect((screen.getByRole('button', { name: 'Apply' }) as HTMLButtonElement).disabled).toBe(false)

    await userEvent.selectOptions(screen.getByLabelText('Dispatch source'), 'generate')
    await userEvent.selectOptions(screen.getByLabelText('Dispatch source'), 'from_external')

    expect((screen.getByLabelText(/dispatch table/i) as HTMLInputElement).files).toHaveLength(0)
    expect((screen.getByRole('button', { name: 'Apply' }) as HTMLButtonElement).disabled).toBe(true)
    await userEvent.click(screen.getByRole('button', { name: 'Apply' }))
    expect(api.uploadExternalDispatch).not.toHaveBeenCalled()
  })

  it('lets the demand file be taken back off, so a workbook is not sent with a stale CSV', async () => {
    // With a demand file attached, a workbook dispatch goes down the TWO-FILE
    // path on the server and its sheet 0 is read as the dispatch — which may be
    // the loads sheet, producing a refusal about columns the workbook has. The
    // label said "optional", which reads as "ignored", and there was no way to
    // un-choose it.
    renderPanel()
    await screen.findByTestId('dispatch-source-current')
    await userEvent.selectOptions(screen.getByLabelText('Dispatch source'), 'from_external')
    await userEvent.upload(screen.getByLabelText(/dispatch table/i),
                           new File(['x'], 'd.csv', { type: 'text/csv' }))
    await userEvent.upload(screen.getByLabelText(/demand table/i),
                           new File(['x'], 'l.csv', { type: 'text/csv' }))
    await userEvent.click(screen.getByRole('button', { name: /clear the demand table/i }))
    expect((screen.getByRole('button', { name: 'Apply' }) as HTMLButtonElement).disabled).toBe(true)
  })

  it('clears a refusal once a different source has been applied', async () => {
    api.uploadExternalDispatch.mockRejectedValue({
      response: { status: 422, data: { detail: "external loads do not map to the detailed grid's demand buses: missing ['BUS_39'], unknown []" } },
    })
    api.setDispatchSource.mockResolvedValue({ ...config, from_dispatch: null, from_network: null })
    renderPanel()
    await screen.findByTestId('dispatch-source-current')
    await userEvent.selectOptions(screen.getByLabelText('Dispatch source'), 'from_external')
    await userEvent.upload(screen.getByLabelText(/dispatch table/i), new File(['x'], 'd.xlsx'))
    await userEvent.click(screen.getByRole('button', { name: 'Apply' }))
    await screen.findByTestId('external-refusal')

    await userEvent.selectOptions(screen.getByLabelText('Dispatch source'), 'generate')
    await userEvent.click(screen.getByRole('button', { name: 'Apply' }))
    await waitFor(() => expect(api.setDispatchSource).toHaveBeenCalled())
    expect(screen.queryByTestId('external-refusal')).toBeNull()
  })

  it('refuses a file type the server does not read, before uploading it', async () => {
    // `accept` is advisory — drag-and-drop and "All files" in the OS dialog both
    // ignore it. The server then RENAMES an unrecognised suffix to `dispatch.csv`
    // and the producer reads it as text, so the engineer gets a refusal naming a
    // filename they never used.
    renderPanel()
    await screen.findByTestId('dispatch-source-current')
    await userEvent.selectOptions(screen.getByLabelText('Dispatch source'), 'from_external')
    // `fireEvent`, not `userEvent.upload`: user-event honours the `accept`
    // attribute and drops the file without firing a change, which is precisely
    // the browser behaviour this guard exists for the cases that DON'T — a drop,
    // or "All files" in the OS dialog. The component must refuse it itself.
    const input = screen.getByLabelText(/dispatch table/i) as HTMLInputElement
    fireEvent.change(input, {
      target: { files: [new File(['x'], 'dispatch.ods', { type: 'application/vnd.oasis.opendocument.spreadsheet' })] },
    })
    const shown = await screen.findByTestId('external-refusal')
    expect(shown.textContent).toContain('.ods')
    expect((screen.getByRole('button', { name: 'Apply' }) as HTMLButtonElement).disabled).toBe(true)
    expect(api.uploadExternalDispatch).not.toHaveBeenCalled()
  })

  it('surfaces the producer\u2019s refusal inline, because that message is the actionable part', async () => {
    // Inline rather than only a toast: the refusal names the units or columns
    // that disagree, and an engineer reads it against their file. A toast that
    // vanishes after three seconds is the wrong home for a list of ids.
    api.uploadExternalDispatch.mockRejectedValue({
      response: { status: 422, data: { detail: "external dispatch does not map to the detailed grid's units: missing [], unknown ['G99']" } },
    })
    renderPanel()
    await screen.findByTestId('dispatch-source-current')
    await userEvent.selectOptions(screen.getByLabelText('Dispatch source'), 'from_external')
    await userEvent.upload(screen.getByLabelText(/dispatch table/i), new File(['x'], 'd.xlsx'))
    await userEvent.click(screen.getByRole('button', { name: 'Apply' }))
    const shown = await screen.findByTestId('external-refusal')
    expect(shown.textContent).toContain("unknown ['G99']")
  })

  it('says the upload is too large, not unreadable, when the pair is over the size cap', async () => {
    // Found in the browser: two 33 MiB tables over the shared 64 MiB cap came
    // back 413 and toasted "That dispatch could not be read" — which sends the
    // engineer to look for a fault in files the server never read. The inline
    // line already carried the server's own sentence; the toast now agrees.
    const err = vi.spyOn(toast, 'error').mockImplementation(() => '')
    api.uploadExternalDispatch.mockRejectedValue({
      response: { status: 413, data: { detail: 'The files in this upload exceed the 64 MB limit together.' } },
    })
    renderPanel()
    await screen.findByTestId('dispatch-source-current')
    await userEvent.selectOptions(screen.getByLabelText('Dispatch source'), 'from_external')
    await userEvent.upload(screen.getByLabelText(/dispatch table/i), new File(['x'], 'd.xlsx'))
    await userEvent.click(screen.getByRole('button', { name: 'Apply' }))
    const shown = await screen.findByTestId('external-refusal')
    expect(shown.textContent).toContain('exceed the 64 MB limit together')
    expect(err).toHaveBeenCalledWith('Those files are too large to upload')
    expect(err).not.toHaveBeenCalledWith('That dispatch could not be read')
    err.mockRestore()
  })

  it('greys out the generation-only fields when the source brings its own hours', async () => {
    // Found in the browser: a study fed 3 hours of the client's own tables
    // showed "Hours 8760", "UC window 168" and "UC overlap 24" — editable, and
    // describing nothing, since only a year GENERATED here uses them. An
    // engineer reading "8760" beside a 3-hour file would reasonably believe the
    // study covers a year.
    api.config.mockResolvedValue({
      ...config,
      from_external: '/p/Study A/gridspine/uploads/external/d.csv',
      from_external_name: 'd.csv',
    })
    renderPanel()
    await screen.findByTestId('dispatch-source-current')
    for (const label of ['Hours', 'UC window (h)', 'UC overlap (h)']) {
      expect((screen.getByLabelText(label) as HTMLInputElement).disabled).toBe(true)
    }
    // k, the prune threshold and screening still apply to any source.
    expect((screen.getByLabelText('k (hours per criterion)') as HTMLInputElement).disabled).toBe(false)
    expect(screen.getByTestId('config-source-hours').textContent).toMatch(/own hours/i)
  })

  it('keeps the generation fields editable when the year is generated here', async () => {
    renderPanel()
    await screen.findByTestId('dispatch-source-current')
    expect((screen.getByLabelText('Hours') as HTMLInputElement).disabled).toBe(false)
    expect(screen.queryByTestId('config-source-hours')).toBeNull()
  })

  it('shows the current source by project name when the config already names one', async () => {
    api.config.mockResolvedValue({ ...config, from_network: '/projects/Solved 39/network.nc', from_project: 'Solved 39' })
    renderPanel()
    expect((await screen.findByTestId('dispatch-source-current')).textContent).toContain('the solved network of Solved 39')
    expect((screen.getByLabelText('Dispatch source') as HTMLSelectElement).value).toBe('from_project')
  })

  it('shows a read-back row per bundle hour with the recorded verdict, and uploads a CSV for one hour', async () => {
    api.status.mockResolvedValue({
      ...completed,
      readback: { '7': { pass: false, bus: { n: 39, n_ok: 38 }, branches: null } },
    })
    api.uploadReadback.mockResolvedValue({ hour: 19, pass: true })
    renderPanel()
    const h7 = await screen.findByTestId('readback-7')
    expect(h7.textContent).toContain('fail — 38/39 buses')
    const h19 = screen.getByTestId('readback-19')
    expect(h19.textContent).toContain('not uploaded')
    const file = new File(['bus_name,vm_pu,va_degree\n'], 'case39_h19.csv', { type: 'text/csv' })
    await userEvent.upload(screen.getByLabelText('PowerFactory bus CSV for hour 19'), file)
    await userEvent.click(within(h19).getByRole('button', { name: /upload/i }))
    await waitFor(() => expect(api.uploadReadback).toHaveBeenCalledWith('Study A', 19, file, null))
    expect(api.uploadReadback).toHaveBeenCalledTimes(1)
  })

  it('renders one comparison as a per-element table when asked', async () => {
    api.status.mockResolvedValue({
      ...completed,
      readback: { '7': { pass: true, bus: { n: 39, n_ok: 39 }, branches: { n: 46, n_ok: 46 } } },
    })
    api.figure.mockResolvedValue({
      available: true, name: 'vm', hour: 7, tolerance: { vm_rel_err: 0.01 },
      rows: [{ element: 'BUS_02', pandapower: 0.985, powerfactory: 0.9846, err: 0.0004, ok: true }],
    })
    renderPanel()
    const h7 = await screen.findByTestId('readback-7')
    expect(h7.textContent).toContain('pass — 39/39 buses, 46/46 branches')
    await userEvent.selectOptions(within(h7).getByLabelText('Comparison for hour 7'), 'vm')
    const table = await screen.findByTestId('figure-7')
    expect(api.figure).toHaveBeenCalledWith('Study A', 7, 'vm')
    expect(table.textContent).toContain('BUS_02')
    expect(table.textContent).toContain('0.9846')
    expect(table.textContent).toContain('vm_rel_err < 0.01')
  })

  it('asks for a project when none is open', () => {
    store.currentProject = null
    renderPanel()
    expect(screen.getByText(/open a planning → dynamics project/i)).toBeTruthy()
    expect(api.status).not.toHaveBeenCalled()
  })
})


// ── Connection capacity (increment 9) ─────────────────────────────────────
//
// The study writes a DC estimate for every bus; the engineer asks for the AC
// answer at the buses they care about. The section shows which figure is
// which, and what binds, in words an engineer can act on.

describe('connection capacity', () => {
  it('lists every bus for the chosen hour and kind, DC figures marked as estimates', async () => {
    renderPanel()
    const section = await screen.findByTestId('capacity-section')
    // earliest selected hour first; load by default
    const row16 = await within(section).findByTestId('capacity-row-BUS_16')
    expect(row16.textContent).toContain('≈ 300.0 MW')
    await userEvent.selectOptions(await within(section).findByLabelText('Capacity hour'), '19')
    expect(within(section).getByTestId('capacity-row-BUS_16').textContent).toContain('≈ 455.2 MW')
    expect(within(section).getByTestId('capacity-row-BUS_16').textContent)
      .toContain('overload of BUS_16-BUS_17-1 after losing BUS_16-BUS_19-1')
    expect(within(section).getByTestId('capacity-row-BUS_03').textContent).toContain('overload of BUS_02-BUS_03-1')
    expect(within(section).getByTestId('capacity-row-BUS_03').textContent).not.toContain('after losing')
  })

  it('switches to generation, and reports "nothing binds" as at least the cap, never infinity', async () => {
    renderPanel()
    const section = await screen.findByTestId('capacity-section')
    await userEvent.selectOptions(await within(section).findByLabelText('Capacity hour'), '19')
    await userEvent.selectOptions(within(section).getByLabelText('Connection kind'), 'generation')
    const row = within(section).getByTestId('capacity-row-BUS_16')
    expect(row.textContent).toContain('≥ 2000.0 MW')
    expect(row.textContent).toContain('nothing binds up to the cap')
  })

  it('computes the AC answer for one bus and shows it as AC once the table refreshes', async () => {
    api.computeCapacity.mockResolvedValue({ rows: [] })
    renderPanel()
    const section = await screen.findByTestId('capacity-section')
    await userEvent.selectOptions(await within(section).findByLabelText('Capacity hour'), '19')
    api.capacity.mockResolvedValue(capacityTable([
      capRow({ method: 'ac', capacity_mw: 412.3 }),
      capRow({ bus: 'BUS_03', dc_estimate_mw: 12.5 }),
      capRow({ bus: 'BUS_16', hour: 7, method: 'ac', capacity_mw: 280.1, dc_estimate_mw: 300 }),
    ]))
    await userEvent.click(within(section).getByRole('button', { name: 'Compute AC capacity at BUS_16' }))
    await waitFor(() => expect(api.computeCapacity).toHaveBeenCalledWith('Study A', 'BUS_16', 'load'))
    const row = await within(section).findByText('412.3 MW')
    expect(row.closest('[data-testid="capacity-row-BUS_16"]')?.textContent).toContain('AC')
  })

  it('says how many hours got a figure, in green only when all did', async () => {
    const [green, plain] = [vi.mocked(toast.success), vi.mocked(toast)]
    const at = (hour: number, judged: boolean) => capRow({ hour, method: 'ac', capacity_mw: judged ? 9 : null,
      binding_kind: judged ? 'thermal_n1' : 'not_judged' })
    renderPanel()
    const section = await screen.findByTestId('capacity-section')
    const press = async (rows: CapacityRow[]) => {
      green.mockClear(); plain.mockClear()
      api.computeCapacity.mockResolvedValue({ rows })
      await userEvent.click(await within(section).findByRole('button', { name: 'Compute AC capacity at BUS_16' }))
    }
    await press([at(7, true), at(19, true)])
    await waitFor(() => expect(green).toHaveBeenCalledWith('AC capacity at BUS_16 (load) computed for every selected hour'))
    await press([at(7, true), at(19, false)])
    await waitFor(() => expect(plain).toHaveBeenCalledWith(
      'AC capacity at BUS_16 (load) computed for 1 of 2 selected hours; the others are not judged. The table says why.'))
    expect(green).not.toHaveBeenCalled()
    await press([at(7, false), at(19, false)])
    await waitFor(() => expect(plain).toHaveBeenCalledWith(
      'AC capacity at BUS_16 (load): not judged in any of the 2 selected hours. The table says why.'))
    expect(green).not.toHaveBeenCalled()
  })

  it('marks a limit set by an existing overload so it is not read as headroom', async () => {
    // Found in the browser run: 13.8 MW at BUS_16 was the worsening tolerance
    // over an N-1 overload that existed before anything connected.
    api.capacity.mockResolvedValue(capacityTable([
      capRow({ method: 'ac', capacity_mw: 13.8, binding_element: 'BUS_02-BUS_03-1',
               binding_contingency: 'BUS_25-BUS_26-1', binding_preexisting: true }),
      capRow({ bus: 'BUS_03', dc_estimate_mw: 90.0 }),
    ]))
    renderPanel()
    const section = await screen.findByTestId('capacity-section')
    const row = await within(section).findByTestId('capacity-row-BUS_16')
    expect(row.textContent).toContain('already overloaded before connection')
    expect(within(section).getByTestId('capacity-row-BUS_03').textContent).not.toContain('already')
  })

  it('says why there is no table instead of failing silently', async () => {
    api.capacity.mockRejectedValue({
      response: { status: 404, data: { detail: 'this run has no capacity table; run the study with screening on' } },
    })
    renderPanel()
    const section = await screen.findByTestId('capacity-section')
    expect(await within(section).findByText(/run the study with screening on/)).toBeTruthy()
  })

  it('cannot start an AC search while a study for the project is queued or running', async () => {
    queue.activeJob = { id: 'job-9' }
    renderPanel()
    const section = await screen.findByTestId('capacity-section')
    const btn = await within(section).findByRole('button', { name: 'Compute AC capacity at BUS_16' })
    expect((btn as HTMLButtonElement).disabled).toBe(true)
  })
})


// ── Connection-point assessment (increment 10) ────────────────────────────

const connRow = (over: Partial<ConnectionRow>): ConnectionRow => ({
  assessment_id: 'a1', hour: 7, bus: 'BUS_16', load_mw: 300, load_pf: 0.98, onsite_mw: 100,
  onsite_converter: true, profile: 'eu_rfg_dcc_ce', check: 'load_trip', status: 'fail', value: 0.69,
  unit: '%', limit: 3, detail: 'high voltage at BUS_19; high voltage at BUS_26',
  clause: 'not set by RfG/DCC; IEC TR 61000-3-7 … 3 % used', source: 'assumed', ...over,
})

const assessed = (): ConnectionRow[] => [
  connRow({ check: 'connection', status: 'pass', value: 0, unit: 'violations', limit: null,
            detail: 'no new or worsened violation', clause: 'no new or worsened violation …', source: 'code' }),
  connRow({ check: 'energisation', status: 'pass', value: -0.73, detail: 'voltage step -0.73 % at BUS_16' }),
  connRow({}),
  connRow({ check: 'q_lead', status: 'fail', value: 1.043, unit: 'pu', limit: 1.05,
            detail: 'facility injecting 144.0 Mvar at BUS_16 (0.48 x 300.0 MW); high voltage at BUS_19',
            clause: 'DCC Art. 15(1)(a): not wider than 48 percent …', source: 'code' }),
  connRow({ check: 'scr_onsite', status: 'reported', value: 90, unit: '', limit: null,
            detail: "Sk''min 9000 MVA / on-site converter 100 MVA: strong", source: 'assumed' }),
  connRow({ hour: 19, check: 'load_trip', status: 'pass', value: 1.2, detail: 'voltage step +1.20 % at BUS_16' }),
]

describe('an outage without a load flow solution', () => {
  const why = 'the load flow found no solution in 2 of 4 outages, even before anything connects (A-B-1, A-B-2)'

  it('gives no capacity figure and says why', async () => {
    api.capacity.mockResolvedValue(capacityTable([capRow({
      method: 'ac', capacity_mw: null, binding_kind: 'not_judged', binding_element: null,
      binding_contingency: null, not_evaluated: why,
    })]))
    renderPanel()
    const row = await screen.findByTestId('capacity-row-BUS_16')
    expect(row.textContent).toContain('Not judged')
    expect(row.textContent).toContain(why)
    expect(row.textContent).not.toContain('455')
    expect(within(row).getByText('AC').className).not.toMatch(/ok|success/)
  })

  it('names the outages that cut the grid beside a figure', async () => {
    api.capacity.mockResolvedValue(capacityTable([capRow({
      method: 'ac', capacity_mw: 80, not_evaluated: 'Not compared, since it cuts the grid in two: A-B-1',
    })]))
    renderPanel()
    const row = await screen.findByTestId('capacity-row-BUS_16')
    expect(row.textContent).toContain('80.0 MW')
    expect(within(row).getByText('AC').className).toMatch(/ok|success/)
    expect(row.textContent).toContain('cuts the grid in two: A-B-1')
  })

  it('shows the connection check as not judged', async () => {
    api.connection.mockResolvedValue({ rows: [connRow({
      check: 'connection', status: 'not_judged', value: null, unit: 'violations', limit: null, detail: why,
    })] })
    renderPanel()
    const row = await screen.findByTestId('connection-check-connection')
    expect(row.textContent).toContain('not judged')
    expect(row.textContent).toContain(why)
  })
})

describe('connection-point assessment', () => {
  it('assesses a facility entered from a capacity row and shows each check with its clause', async () => {
    api.assessConnection.mockResolvedValue({ assessment_id: 'a1', rows: assessed() })
    renderPanel()
    const cap = await screen.findByTestId('capacity-section')
    await userEvent.click(await within(cap).findByRole('button', { name: 'Assess a facility at BUS_16' }))
    const section = await screen.findByTestId('connection-section')
    expect((within(section).getByLabelText('Facility bus') as HTMLInputElement).value).toBe('BUS_16')
    await userEvent.clear(within(section).getByLabelText('Load (MW)'))
    await userEvent.type(within(section).getByLabelText('Load (MW)'), '300')
    await userEvent.clear(within(section).getByLabelText('On-site unit (MW)'))
    await userEvent.type(within(section).getByLabelText('On-site unit (MW)'), '100')
    api.connection.mockResolvedValue({ rows: assessed() })
    await userEvent.click(within(section).getByRole('button', { name: 'Assess' }))
    await waitFor(() => expect(api.assessConnection).toHaveBeenCalledWith('Study A', {
      bus: 'BUS_16', load_mw: 300, load_pf: 0.98, onsite_mw: 100, onsite_converter: true,
    }))
    const trip = await within(section).findByTestId('connection-check-load_trip')
    expect(trip.textContent).toContain('Load trip (on-site unit stays)')
    expect(trip.textContent).toContain('fail')
    expect(trip.textContent).toContain('+0.69 %')
    expect(trip.textContent).toContain('high voltage at BUS_19')
    expect(trip.textContent).toContain('assumed')
    const q = within(section).getByTestId('connection-check-q_lead')
    expect(q.textContent).toContain('1.043 pu')
    expect(q.textContent).toContain('≤ 1.05 pu')
    expect(q.textContent).toContain('DCC Art. 15(1)(a)')
    expect(within(section).getByTestId('connection-check-scr_onsite').textContent).toContain('reported')
  })

  it('switches hours within an assessment', async () => {
    api.connection.mockResolvedValue({ rows: assessed() })
    renderPanel()
    const section = await screen.findByTestId('connection-section')
    await userEvent.selectOptions(await within(section).findByLabelText('Assessment hour'), '19')
    expect((await within(section).findByTestId('connection-check-load_trip')).textContent).toContain('+1.20 %')
  })

  it('says it is a screen, not a certificate', async () => {
    renderPanel()
    const section = await screen.findByTestId('connection-section')
    expect(section.textContent).toContain('not a compliance certificate')
  })

  it('cannot assess while a study for the project is queued or running', async () => {
    queue.activeJob = { id: 'job-9' }
    renderPanel()
    const section = await screen.findByTestId('connection-section')
    // A complete facility, so only the lock can be what disables it.
    await userEvent.type(within(section).getByLabelText('Facility bus'), 'BUS_16')
    await userEvent.type(within(section).getByLabelText('Load (MW)'), '50')
    expect((within(section).getByRole('button', { name: 'Assess' }) as HTMLButtonElement).disabled).toBe(true)
  })

  it('shows the reason when an assessment is refused', async () => {
    api.assessConnection.mockRejectedValue({ response: { status: 422, data: { detail: "unknown bus 'BUS_99'" } } })
    renderPanel()
    const section = await screen.findByTestId('connection-section')
    await userEvent.type(within(section).getByLabelText('Facility bus'), 'BUS_99')
    await userEvent.type(within(section).getByLabelText('Load (MW)'), '50')
    await userEvent.click(within(section).getByRole('button', { name: 'Assess' }))
    expect(await within(section).findByText(/unknown bus 'BUS_99'/)).toBeTruthy()
  })
})

// LC-14 item 5: chat's panel_section scrolls the panel to a named section once its data is on screen.
describe('GridspinePanel panel_section', () => {
  const scrolled: string[] = []
  beforeEach(() => {
    scrolled.length = 0
    Element.prototype.scrollIntoView = function scroll(this: Element) {
      scrolled.push(this.getAttribute('data-panel-section') ?? '')
    }
  })

  it.each(['readback', 'ranked_snapshots', 'assumptions_ledger', 'configuration', 'dispatch_source'])(
    'scrolls to %s once the study has loaded, and clears the request', async section => {
      store.request = { panel: 'gridspine', section }
      renderPanel()
      await waitFor(() => expect(scrolled).toEqual([section]))
      expect(store.request).toBeNull()
    })

  it('clears a request for a section that is not on screen, without scrolling', async () => {
    api.status.mockResolvedValue({ ...completed, status: 'pending' })  // no snapshots, capacity or connection yet
    store.request = { panel: 'gridspine', section: 'ranked_snapshots' }
    renderPanel()
    await waitFor(() => expect(store.request).toBeNull())
    expect(scrolled).toEqual([])
  })

  it('leaves a request for another panel alone', async () => {
    store.request = { panel: 'campusStudy', section: 'island' }
    renderPanel()
    await screen.findByTestId('stage-ingest')
    expect(store.request).not.toBeNull()
    expect(scrolled).toEqual([])
  })
})
