// Test helper (A5.2 S6a–S6d): the Summary, Lost load, FMEA, Economics, Products, Island, Grid-forming and Electrical
// design tabs
// read one bound view each
// (`displayedResultsApi`). Tests written against the per-route reads keep mocking
// `resultsApi.*`; this builds each bound view from those mocks, as the server's view reads
// the same routes, so their rendering assertions stand unchanged. A null read is a part
// "not run", a rejected one "unreadable" (GK B S1).
//   vi.mock('../../api/displayedResults', async (orig) =>
//     (await import('../../test/displayedFromRoutes')).displayedFromRoutes(await orig()))
import { resultsApi, type TSRange } from '../api/simulation'
import { campusApi } from '../api/campusElectrical'
import type * as Displayed from '../api/displayedResults'
import { useUIStore } from '../store/uiStore'

type State = 'shown' | 'not_run' | 'unreadable'

async function part(read: () => Promise<unknown>): Promise<[unknown, State]> {
  try {
    const value = await read()
    return [value ?? null, value == null ? 'not_run' : 'shown']
  } catch {
    return [null, 'unreadable']
  }
}

const binding = (view: string, extra: Record<string, unknown> = {}) => ({
  version: 1, project_id: 'p-1', project_name: 'Demo', scope: 'current', view,
  input_sha256: 'a'.repeat(64), data_sha256: 'b'.repeat(64), ...extra,
})

/** The server's "the island report shows a result" (`results_displayed._island_report_shown`): a table outside
 *  `inputs`. Pinned to the shared case table `backend/tests/fixtures/aa06_island_report_cases.json` (GK B S5). */
export function islandReportShown(report: unknown): boolean {
  const tables = (report as { tables?: unknown[] } | null)?.tables ?? []
  return tables.some(t => (t as { group?: string } | null)?.group !== 'inputs')
}

/** A campus part (S6c): its route never answers 204; a payload failing `shown` is that part's "not run". */
async function campusPart(read: () => Promise<unknown>, shown: (p: never) => boolean): Promise<[unknown, State]> {
  const [value, state] = await part(read)
  return [value, state === 'shown' && !shown(value as never) ? 'not_run' : state]
}

/** The equipment schedule's own answer when no DC Grid study has run (`results_displayed._SCHEDULE_NOT_RUN`):
 *  that part's "not run" (S6d). Pinned to `backend/tests/fixtures/aa06_equipment_schedule_cases.json`. */
export const SCHEDULE_NOT_RUN = {
  rows: [], assumptions: [], missing: ['no DC Grid study has run: run it in Campus electrical'], stale: false,
}
export const scheduleShown = (p: unknown) => JSON.stringify(p) !== JSON.stringify(SCHEDULE_NOT_RUN)

/** A project that is not a hub (409): the server refuses the whole view exactly as the route does; any other
 *  failure is that part's "unreadable". */
async function refusedAsTheRoute(read: () => Promise<unknown>) {
  await read().catch(e => {
    if ((e as { response?: { status?: number } }).response?.status === 409) throw e
  })
}

export function displayedFromRoutes(actual: typeof Displayed): typeof Displayed {
  return {
    ...actual,
    displayedResultsApi: {
      ...actual.displayedResultsApi,
      summary: async () => {
        const reads = {
          statistics: () => resultsApi.getStatistics(),
          cost_breakdown: () => resultsApi.getCostBreakdown(),
          emissions: () => resultsApi.getEmissions(),
          lost_load: () => resultsApi.getLostLoad(),
          reserve_margin: () => resultsApi.getReserveMargin(),
          adequacy: () => resultsApi.getAdequacy(),
        }
        const data: Record<string, unknown> = {}
        const states: Record<string, State> = {}
        for (const [name, read] of Object.entries(reads)) [data[name], states[name]] = await part(read)
        if (['statistics', 'cost_breakdown', 'emissions'].every(k => states[k] === 'not_run')) return null
        return { status: 'ok', data, binding: binding('summary',
          Object.fromEntries(Object.entries(states).map(([k, s]) => [`${k}_state`, s]))) } as never
      },
      lostload: async (range?: TSRange) => {
        const lostLoad = await resultsApi.getLostLoad(range)
        if (lostLoad == null) return null
        const [adequacy, state] = await part(() => resultsApi.getAdequacy())
        return { status: 'ok', data: { lost_load: lostLoad, adequacy },
          binding: binding('lostload', { adequacy_state: state }) } as never
      },
      fmea: async () => {
        const project = useUIStore.getState().currentProject
        const modes = await resultsApi.getFmeaModes()
        const worksheet = project ? await resultsApi.getWorksheet(project) : null
        return { status: 'ok', data: { fmea_modes: modes ?? null, worksheet: worksheet ?? null },
          binding: binding('fmea') } as never
      },
      economics: async () => {
        const [assets, assetsState] = await part(() => resultsApi.getAssetEconomics())
        const [lcoh, lcohState] = await part(() => resultsApi.getLcoh())
        if (assetsState === 'not_run' && lcohState === 'not_run') return null
        return { status: 'ok', data: { asset_economics: assets, lcoh },
          binding: binding('economics', { asset_economics_state: assetsState, lcoh_state: lcohState }) } as never
      },
      products: async () => {
        // The process view answers `available: false`, not 204, when nothing is solved: a part not run.
        const [view, viewRead] = await part(() => resultsApi.getProcessView())
        const unsolved = (view as { available?: boolean } | null)?.available === false
        const [processView, viewState] = unsolved ? [null, 'not_run' as State] : [view, viewRead]
        const [lcoh, lcohState] = await part(() => resultsApi.getLcoh())
        const [lcoa, lcoaState] = await part(() => resultsApi.getLcoa())
        if ([viewState, lcohState, lcoaState].every(s => s === 'not_run')) return null
        // The server refuses a process view not run beside a shown cost (409 products_run_changed).
        if (viewState === 'not_run' && [lcohState, lcoaState].includes('shown')) throw new Error('409')
        return { status: 'ok', data: { process_view: processView, lcoh, lcoa },
          binding: binding('products', { process_view_state: viewState, lcoh_state: lcohState, lcoa_state: lcoaState }) } as never
      },
      island: async () => {
        const name = useUIStore.getState().currentProject ?? ''
        await refusedAsTheRoute(() => campusApi.island(name))
        const [study, studyState] = await campusPart(() => campusApi.island(name), (p: { study?: unknown }) => !!p.study)
        const [report, reportState] = await campusPart(() => campusApi.islandReport(name), islandReportShown)
        const [cuts, cutsState] = await campusPart(() => campusApi.islandCuts(name),
          (p: { proposed?: unknown[]; applied?: unknown[]; trials?: unknown[] }) =>
            !!(p.proposed?.length || p.applied?.length || p.trials?.length))
        if ([studyState, reportState, cutsState].every(s => s === 'not_run')) return null
        const state = await campusApi.state(name).catch(() => null)
        return { status: 'ok', data: { study, report, cuts }, binding: binding('island', {
          study_state: studyState, report_state: reportState, cuts_state: cutsState,
          study_at: (study as { study_at?: string } | null)?.study_at ?? null,
          freshness: state == null ? 'unreadable' : state.stale ? 'stale' : 'current',
        }) } as never
      },
      gridForming: async () => {
        const name = useUIStore.getState().currentProject ?? ''
        const ran = (p: { state?: string }) => p.state !== 'not_run'
        await refusedAsTheRoute(() => campusApi.gfmSettings(name))
        const [gfm, gfmState] = await campusPart(() => campusApi.gfmSettings(name), ran)
        const [cs, csState] = await campusPart(() => campusApi.controlStrategy(name), ran)
        return { status: 'ok', data: { gfm, control_strategy: cs }, binding: binding('grid_forming', {
          gfm_state: gfmState, control_strategy_state: csState,
        }) } as never
      },
      electricalDesign: async () => {
        const name = useUIStore.getState().currentProject ?? ''
        await refusedAsTheRoute(() => campusApi.state(name))
        const [state, stateState] = await campusPart(() => campusApi.state(name), (p: { results?: unknown }) => !!p.results)
        const [schedule, scheduleState] = await campusPart(() => campusApi.equipmentSchedule(name), scheduleShown)
        if (stateState === 'not_run') return null
        return { status: 'ok', data: { state, equipment_schedule: schedule }, binding: binding('electrical_design', {
          state_state: stateState, equipment_schedule_state: scheduleState,
        }) } as never
      },
    },
  }
}
