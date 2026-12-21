// Test helper (A5.2 S6a, S6b): the Summary, Lost load, FMEA, Economics and Products tabs read one bound view each
// (`displayedResultsApi`). Tests written against the per-route reads keep mocking
// `resultsApi.*`; this builds each bound view from those mocks, as the server's view reads
// the same routes, so their rendering assertions stand unchanged. A null read is a part
// "not run", a rejected one "unreadable" (GK B S1).
//   vi.mock('../../api/displayedResults', async (orig) =>
//     (await import('../../test/displayedFromRoutes')).displayedFromRoutes(await orig()))
import { resultsApi, type TSRange } from '../api/simulation'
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
    },
  }
}
