import { beforeEach, expect, it } from 'vitest'
import { applyUiNavigate } from './uiNavigate'
import { useUIStore } from '../store/uiStore'

// AA 33: a chat navigation to a Results tab on the shared window opens on the
// window (and, for Dispatch, the source) its ACK was bound to.
beforeEach(() => {
  useUIStore.setState({ resultsWindowRequest: null, resultSource: 'lopf', resultsHighlight: null })
})

it.each(['dispatch', 'storage', 'curtailment', 'prices'])('%s opens on the named window', tab => {
  applyUiNavigate({ kind: 'navigate', panel_id: 'results', results_tab: tab, window_from: 1, window_to: 2 })
  expect(useUIStore.getState().resultsWindowRequest).toEqual({ fromIndex: 1, toIndex: 2 })
})

it('dispatch opens on the named source', () => {
  applyUiNavigate({ kind: 'navigate', panel_id: 'results', results_tab: 'dispatch', loadflow_source: 'ac_pf' })
  expect(useUIStore.getState().resultSource).toBe('ac_pf')
})

it.each(['storage', 'curtailment', 'prices'])('%s leaves the source alone (it shows the LP only)', tab => {
  applyUiNavigate({ kind: 'navigate', panel_id: 'results', results_tab: tab, loadflow_source: 'ac_pf' })
  expect(useUIStore.getState().resultSource).toBe('lopf')
})

it.each(['emissions', 'flows', 'capex'])('%s takes no Horizon window from a navigation', tab => {
  applyUiNavigate({ kind: 'navigate', panel_id: 'results', results_tab: tab, window_from: 1, window_to: 2 })
  expect(useUIStore.getState().resultsWindowRequest).toBeNull()
})

it('a half window is not applied', () => {
  applyUiNavigate({ kind: 'navigate', panel_id: 'results', results_tab: 'dispatch', window_from: 1 })
  expect(useUIStore.getState().resultsWindowRequest).toBeNull()
})

it.each(['flows', 'loadshape'])('%s opens on the named period, window and week', tab => {
  useUIStore.setState({ resultsViewRequest: null })
  applyUiNavigate({ kind: 'navigate', panel_id: 'results', results_tab: tab, results_period: 2040,
    window_from: 2, window_to: 5, results_week: 3 })
  expect(useUIStore.getState().resultsViewRequest).toEqual({ tab, period: 2040, window: [2, 5], week: 3 })
  expect(useUIStore.getState().resultsWindowRequest).toBeNull()  // never the shared Horizon window
})

it('flows with no view params is left as it is (as on master)', () => {
  useUIStore.setState({ resultsViewRequest: null })
  applyUiNavigate({ kind: 'navigate', panel_id: 'results', results_tab: 'flows' })
  expect(useUIStore.getState().resultsViewRequest).toBeNull()
})

it('loadshape with no view params opens on week 0, the view its ACK binds', () => {
  useUIStore.setState({ resultsViewRequest: null })
  applyUiNavigate({ kind: 'navigate', panel_id: 'results', results_tab: 'loadshape' })
  expect(useUIStore.getState().resultsViewRequest).toEqual({ tab: 'loadshape', period: null, window: null, week: 0 })
})

// GK B (80) (5): a pending view request is dropped on a project or run change.
const PENDING = { tab: 'loadshape' as const, period: 2040, window: null, week: 3 }

it('a project change drops a pending view request', () => {
  useUIStore.setState({ resultsViewRequest: PENDING })
  useUIStore.getState().setCurrentProject('Other')
  expect(useUIStore.getState().resultsViewRequest).toBeNull()
})

it('a run change drops a pending view request', () => {
  useUIStore.setState({ resultsViewRequest: PENDING })
  useUIStore.getState().requestRunResult({ runId: 'r2' } as Parameters<ReturnType<typeof useUIStore.getState>['requestRunResult']>[0])
  expect(useUIStore.getState().resultsViewRequest).toBeNull()
  useUIStore.setState({ resultsViewRequest: PENDING })
  useUIStore.getState().clearDiscussedRun()
  expect(useUIStore.getState().resultsViewRequest).toBeNull()
})
