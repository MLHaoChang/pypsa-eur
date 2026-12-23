/** A data centre saved with a critical bus below its IT load is corrected when it is opened (E6-04).
 *  Only a share the app set (never one somebody typed) and a load series nobody edited: the save route
 *  refuses the rest, and the card's own notice stays. One undo step; a correction that was undone in
 *  this browser is not made again. */
import { useEffect, useRef } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { campusApi } from '../api/campusElectrical'
import { networkApi } from '../api/network'
import { criticalBusMoved } from '../pages/hubDesign/dcCardWords'
import { useDcLoadInputs } from '../pages/hubDesign/cards/useDcLoadInputs'
import { useUIStore } from '../store/uiStore'
import { appLog } from '../store/simulationStore'
import { invalidateDcLoad } from '../utils/invalidateDcLoad'
import { showUndoToast } from '../utils/toasts'

const keptKey = (project: string) => `pypsa-critical-bus-kept:${project}`
const wasKept = (project: string) => {
  try { return localStorage.getItem(keptKey(project)) === '1' } catch { return false }
}
const keep = (project: string) => {
  try { localStorage.setItem(keptKey(project), '1') } catch { /* corrected again on the next opening */ }
}

export function CriticalBusCorrection() {
  const project = useUIStore(s => s.currentProject)
  const readOnly = useUIStore(s => s.readOnly)
  const qc = useQueryClient()
  const row = useDcLoadInputs(project).byKey('critical_share')
  const due = !!row?.notice && row.notice_fix !== false && row.source === 'template default'
  const tried = useRef<string | null>(null)
  useEffect(() => { tried.current = null }, [project])
  useEffect(() => {
    if (!project || !due || readOnly || tried.current === project || wasKept(project)) return
    tried.current = project
    void (async () => {
      try {
        const moved = (await campusApi.setDcLoad(project, { critical_share: null })).critical_bus
        invalidateDcLoad(qc, project)
        if (!moved) return
        const after = (await networkApi.undoInfo()).network_revision
        const words = `Corrected on opening. ${criticalBusMoved(moved)} Results from before are out of date.`
        appLog('INFO', `${project}: ${words}`)
        showUndoToast(words, async () => {
          if (useUIStore.getState().currentProject !== project || (await networkApi.undoInfo()).network_revision !== after) {
            throw new Error('The project was changed since. Use Undo in the status bar, or type a Critical share.')
          }
          await networkApi.undo()
          keep(project)
          invalidateDcLoad(qc, project)
        }, { duration: 30000 })
      } catch {
        // Refused (an edited series, a running study, another user's lock): the card's notice says what is wrong.
        appLog('INFO', `${project}: the critical bus is below the IT load and was not corrected on opening`)
      }
    })()
  }, [project, due, readOnly, qc])
  return null
}
