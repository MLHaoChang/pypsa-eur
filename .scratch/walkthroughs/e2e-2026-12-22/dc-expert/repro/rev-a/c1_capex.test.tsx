import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { render, screen, cleanup, fireEvent, waitFor, within } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { useUIStore } from '../../store/uiStore'
import { resultsApi, simulationApi } from '../../api/simulation'
import { networkApi } from '../../api/network'
import type { Line, StorageUnit } from '../../api/types'
import CapacityExpansion from './CapacityExpansion'
import { getKpiValueWithin } from '../../test/kpi'
import * as shared from './shared'

vi.mock('../../api/simulation', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../api/simulation')>()
  return {
    ...actual,
    resultsApi: { ...actual.resultsApi, getCostBreakdown: vi.fn(), getEconomicsByCarrier: vi.fn() },
    simulationApi: { ...actual.simulationApi, getAssetCosts: vi.fn(), getStatus: vi.fn() },
  }
})

// The tab reads the cost breakdown and economics as one bound view (A5.2 S3b);
// it carries what the two mocked routes return.
vi.mock('../../api/displayedResults', async () => {
  const { resultsApi } = await import('../../api/simulation')
  return {
    displayedResultsApi: {
      capex: () => Promise.all([resultsApi.getCostBreakdown(), resultsApi.getEconomicsByCarrier()])
        .then(([cost, economics]) => cost && {
          status: 'ok', data: { cost_breakdown: cost, economics_by_carrier: economics }, binding: { version: 1, project_id: 'p', scope: 'current', view: 'capex', data_sha256: 'a'.repeat(64) },
        }),
    },
  }
})
vi.mock('../../api/network', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../api/network')>()
  return {
    ...actual,
    networkApi: {
      ...actual.networkApi,
      getGenerators: vi.fn(),
      getStorageUnits: vi.fn(),
      getStores: vi.fn(),
      getLinks: vi.fn(),
      getLines: vi.fn(),
      getTransformers: vi.fn(),
      listVintageResults: vi.fn(),
    },
  }
})

afterEach(() => cleanup())

beforeEach(() => {
  useUIStore.setState({ currentProject: 'Demo' })
  // Full CostBreakdown shape (api/simulation.ts:62-110). Checked directly
  // against CapacityExpansion.tsx: it reads `cost.by_component` only inside
  // `exportCostCSV` (:789), a click handler never invoked by this render-only
  // test, and reads `cost.by_period` only behind an `&&` guard (:813) — so
  // this file would NOT have crashed with the old `{ total: 0 }` stub
  // (unlike AggregatedOverview.tsx and Dispatch.tsx, which read the
  // equivalent fields unguarded in their JSX render path — see their own
  // test-file comments). Populated fully anyway for consistency with the
  // real contract, so a future edit that hoists one of these reads to the
  // render path doesn't reintroduce that crash silently.
  vi.mocked(resultsApi.getCostBreakdown).mockReset().mockResolvedValue({
    capex: 0, capex_lifetime: 0, capex_expansion: 0, capex_expansion_lifetime: 0,
    opex: 0, total: 0, curtailment_cost: 0,
    storage_capex_expansion: 0, storage_capex_expansion_lifetime: 0,
    // The backend emits this on every response. `true` is the ordinary case:
    // every component class's upfront cost resolved and the `*_lifetime`
    // figures above are real numbers rather than nulls.
    capex_lifetime_available: true,
    by_component: [], by_carrier: [], by_period: [],
  })
  // Real shape is `{ by_carrier?: Record<...> }` (api/simulation.ts:337-350);
  // CapacityExpansion.tsx reads it as `econByCarrier?.by_carrier` (:824), so
  // an empty object (rather than `[]`) is the accurate empty fixture.
  vi.mocked(resultsApi.getEconomicsByCarrier).mockReset().mockResolvedValue({})
  vi.mocked(simulationApi.getAssetCosts).mockReset().mockResolvedValue({})
  vi.mocked(simulationApi.getStatus).mockReset().mockResolvedValue(SOLVED)
  vi.mocked(networkApi.getGenerators).mockReset().mockResolvedValue([])
  vi.mocked(networkApi.getStorageUnits).mockReset().mockResolvedValue([])
  vi.mocked(networkApi.getStores).mockReset().mockResolvedValue([])
  vi.mocked(networkApi.getLinks).mockReset().mockResolvedValue([])
  // s_nom_opt is a real column PyPSA's Line dataframe carries post-solve;
  // GET /api/network/lines returns every column, so this is a direct
  // passthrough of the mocked network response, not a computed aggregate.
  //
  // Deviation from the brief's literal fixture: the brief's object literal
  // only listed 9 of the 18 `Line` fields (api/types.ts:8-21) and added
  // `s_nom_opt`, which is not a `Line` field at all — CapacityExpansion.tsx
  // reads it through its own `attr()` helper (:46-48), precisely because the
  // TS type omits a few columns PyPSA's dataframe actually carries. As
  // written it would neither satisfy `Line[]` (missing fields) nor compile
  // without an excess-property error (`s_nom_opt`). Per task instructions,
  // missing required fields are filled with inert defaults that nothing in
  // `sizedLines` (CapacityExpansion.tsx:251-289) reads, and `s_nom_opt` is
  // added back via an intersection type annotation on this local — not a
  // cast — so the object literal is checked against `Line & { s_nom_opt:
  // number }` (which legitimately has that property) rather than bare
  // `Line`. The resulting array is structurally a subtype of `Line[]`, so it
  // is assignable to `mockResolvedValue`'s parameter without widening
  // `networkApi.getLines`'s or `CapacityExpansion.tsx`'s own types.
  const lineWithOptimalSize: Line & { s_nom_opt: number } = {
    name: 'Line 1', bus0: 'Bus 0', bus1: 'Bus 1', length: 10, r: 0, x: 0, b: 0,
    s_nom: 100, s_nom_extendable: true, s_nom_min: 0, s_nom_max: null,
    capital_cost: 1000, fom_cost: 0, overnight_cost: null, discount_rate: null,
    carrier: '', build_year: 2026, lifetime: null,
    s_nom_opt: 424.24,
  }
  vi.mocked(networkApi.getLines).mockReset().mockResolvedValue([lineWithOptimalSize])
  vi.mocked(networkApi.getTransformers).mockReset().mockResolvedValue([])
  // Real shape is `{ results: Record<class, Record<name, {...}>> }`
  // (api/network.ts:201-207), not a bare array — `{ results: {} }` is the
  // accurate empty fixture (see the assertion comment below for why the
  // exact shape doesn't change this test's outcome either way, but it's the
  // literal contract, not a stand-in).
  vi.mocked(networkApi.listVintageResults).mockReset().mockResolvedValue({ results: {} })
})

const SOLVED = { running: false, status: 'completed', condition: 'optimal', objective: 1, solve_time: 1, dispatch: 'fresh' as const }
import { appendFileSync } from "node:fs"
const out = (...a: unknown[]) => appendFileSync("/tmp/claude-0/s/557824004393/scratchpad/rev-a/c1.log", a.map(x=>JSON.stringify(x)).join(" ")+"\n")
let client: QueryClient
function page() { client = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: 5000 } } })
  return render(<QueryClientProvider client={client}><CapacityExpansion /></QueryClientProvider>) }
const gen = (name: string, carrier: string) => ({ name, bus: 'b', carrier, p_nom: 0, p_nom_opt: 10, p_nom_extendable: true, p_nom_min: 0, p_nom_max: null, capital_cost: 1, build_year: 2027, lifetime: 20 }) as never
const cost = (c: number, pv: number | null) => ({ capital_cost: c, fom_cost: 0, fixed_cost: c, overnight_cost: pv, overnight_cost_pv: pv, overnight_cost_available: pv !== null, lifetime: 20 })
it('F1 label', async () => {
  vi.mocked(networkApi.getLines).mockResolvedValue([])
  vi.mocked(networkApi.getGenerators).mockResolvedValue([gen('genset_new','gas')])
  vi.mocked(simulationApi.getAssetCosts).mockResolvedValue({ generators: { genset_new: cost(130368.2, 1) } } as never)
  const base = await resultsApi.getCostBreakdown()
  vi.mocked(resultsApi.getCostBreakdown).mockResolvedValue({ ...base, capex: 14973002, capex_expansion: 14973002, opex: 617.7e6, total: 632.7e6, by_period: [{period:2027},{period:2030},{period:2035}] } as never)
  page(); const l = await screen.findByText('Total new investment per year')
  await waitFor(() => expect(document.body.textContent).toMatch(/14\.97|15\.0/))
  out('F1 KPI:', l.parentElement?.parentElement?.textContent?.slice(0,120))
  out('F1 per-year/present texts:', [...document.body.querySelectorAll('p,span,td,h3,h4')].map(e=>e.textContent??'').filter(t=>/per year|1\.30/.test(t) && t.length<220))
})
it('stale on project switch', async () => {
  const L = (await networkApi.getLines())
  vi.mocked(simulationApi.getAssetCosts).mockResolvedValue({ lines: { 'Line 1': cost(50000, 1) } } as never)
  page(); const cell = () => screen.getByText('Line 1').closest('tr')!.lastElementChild!.textContent
  await screen.findByText('Line 1'); await waitFor(() => expect(cell()).toContain('16.2'))
  out('S project Demo:', cell())
  vi.mocked(simulationApi.getAssetCosts).mockResolvedValue({ lines: { 'Line 1': cost(90000, 1) } } as never)
  const calls = vi.mocked(simulationApi.getAssetCosts).mock.calls.length
  const { invalidateNetworkQueries } = await import('../../utils/projectActions')
  const { nk } = await import('../../utils/queryKeys') as never as { nk: (...a: unknown[]) => unknown[] }
  useUIStore.setState({ currentProject: 'Other' })
  invalidateNetworkQueries(client, 'Other'); await client.invalidateQueries({ queryKey: nk('Other','results') })
  await new Promise(r => setTimeout(r, 800)); await screen.findByText('Line 1')
  out('S project Other (true value 29.18 M):', cell(), 'refetches:', vi.mocked(simulationApi.getAssetCosts).mock.calls.length - calls, L.length)
})
it('PV class dropped', async () => {
  vi.mocked(networkApi.getLines).mockResolvedValue([])
  vi.mocked(networkApi.getGenerators).mockResolvedValue([gen('genset_new','gas')])
  vi.mocked(networkApi.getStorageUnits).mockResolvedValue([{ ...(gen('bess_new','battery') as object), max_hours: 4 }] as never)
  vi.mocked(simulationApi.getAssetCosts).mockResolvedValue({ generators: { genset_new: cost(5, 600000) }, storage_units: { bess_new: cost(5, null) } } as never)
  page(); fireEvent.click(await screen.findByText(/Total investment/)); await new Promise(r => setTimeout(r, 300))
  out('PV:', [...document.body.querySelectorAll('p,span,h3,h4,div')].map(e=>e.textContent??'').filter(t=>/present value/i.test(t) && t.length<300))
})
