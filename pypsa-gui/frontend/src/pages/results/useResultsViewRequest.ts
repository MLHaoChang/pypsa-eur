import { useEffect, useRef } from 'react'
import { useUIStore, type ResultsViewRequest } from '../../store/uiStore'

/**
 * AA 33: apply a chat navigation's period, window and week to Energy flow or
 * Load shape once, then clear it, so the tab fetches the view the navigation's
 * ACK was bound to. The tab passes how to apply it to its own state.
 */
export function useResultsViewRequest(tab: ResultsViewRequest['tab'], apply: (request: ResultsViewRequest) => void) {
  const request = useUIStore(s => s.resultsViewRequest)
  const clearRequest = useUIStore(s => s.clearResultsViewRequest)
  const applyRef = useRef(apply)
  applyRef.current = apply
  useEffect(() => {
    if (request?.tab !== tab) return
    applyRef.current(request)
    clearRequest()
  }, [request, tab, clearRequest])
}
