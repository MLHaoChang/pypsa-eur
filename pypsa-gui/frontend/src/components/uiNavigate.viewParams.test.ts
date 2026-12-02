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

it.each(['emissions', 'flows', 'capex'])('%s takes no window from a navigation', tab => {
  applyUiNavigate({ kind: 'navigate', panel_id: 'results', results_tab: tab, window_from: 1, window_to: 2 })
  expect(useUIStore.getState().resultsWindowRequest).toBeNull()
})

it('a half window is not applied', () => {
  applyUiNavigate({ kind: 'navigate', panel_id: 'results', results_tab: 'dispatch', window_from: 1 })
  expect(useUIStore.getState().resultsWindowRequest).toBeNull()
})
