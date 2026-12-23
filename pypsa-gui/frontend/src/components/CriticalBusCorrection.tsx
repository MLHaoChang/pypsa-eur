/** A data centre saved with a critical bus below its IT load is corrected when it is opened (E6-04).
 *  The server decides, once per project: only a share the app set (never one somebody typed) and a load
 *  series nobody edited, on a project without unsaved edits. An undo holds for everyone; the card's own notice then stays. */
import { useEffect, useRef } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { campusApi } from '../api/campusElectrical'
import { networkApi } from '../api/network'
import { criticalBusMoved } from '../pages/hubDesign/dcCardWords'
import { useDcLoadInputs } from '../pages/hubDesign/cards/useDcLoadInputs'
import { useUIStore } from '../store/uiStore'
import { appLog } from '../store/simulationStore'
import { invalidateDcLoad } from '../utils/invalidateDcLoad'
import { saveProjectQuietly } from '../utils/projectActions'
import { showUndoToast } from '../utils/toasts'

export function CriticalBusCorrection() {
  const project = useUIStore(s => s.currentProject)
  const readOnly = useUIStore(s => s.readOnly)
  const qc = useQueryClient()
  const row = useDcLoadInputs(project).byKey('critical_share')
  const due = !!row?.notice && row.notice_fix !== false && row.source === 'template default'
  const tried = useRef<string | null>(null)
  useEffect(() => { tried.current = null }, [project])
  useEffect(() => {
    if (!project || !due || readOnly || tried.current === project) return
    tried.current = project
    void (async () => {
      try {
        const moved = (await campusApi.setDcLoad(project, { correct_on_opening: true })).critical_bus
        if (!moved) return
        invalidateDcLoad(qc, project)
        const info = await networkApi.undoInfo()
        const after = info.network_revision
        // The stored set-up moved with the network: a close without a save must not part them. Only while
        // the correction is the one unsaved change (the server makes it on a saved project alone).
        if (info.depth === 1) await saveProjectQuietly(project)
        const words = `Corrected on opening. ${criticalBusMoved(moved)} Results from before are out of date.`
        appLog('INFO', `${project}: ${words}`)
        showUndoToast(words, async () => {
          if (useUIStore.getState().currentProject !== project || (await networkApi.undoInfo()).network_revision !== after) {
            throw new Error('The project was changed since. Use Undo in the status bar, or type a Critical share.')
          }
          await networkApi.undo()
          invalidateDcLoad(qc, project)
          await saveProjectQuietly(project)
        }, { duration: 30000 })
      } catch {
        // Refused (an edited series, a running study, another user's lock): the card's notice says what is wrong.
        appLog('INFO', `${project}: the critical bus is below the IT load and was not corrected on opening`)
      }
    })()
  }, [project, due, readOnly, qc])
  return null
}
