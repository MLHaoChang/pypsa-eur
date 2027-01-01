// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
// The two ways out while this tab and the server have different projects open.
import { useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { projectsApi } from '../api/projects'
import { authEnabled } from '../auth/config'
import { appLog } from '../store/simulationStore'
import { useUIStore } from '../store/uiStore'
import { blockerMessage } from '../utils/blockerMessage'
import {
  acquireProjectLock, invalidateNetworkQueries, lastHeldLockProject, switchToProject,
} from '../utils/projectActions'
import { nk } from '../utils/queryKeys'
import { abortAndSwitch } from '../utils/studySwitchToast'

export function useOtherProject() {
  const mismatch = useUIStore(s => s.projectMismatch)
  const qc = useQueryClient()
  const [busy, setBusy] = useState<'reload' | 'switch' | null>(null)
  const [reloadError, setReloadError] = useState<string | null>(null)
  // The running study's label when the switch was refused for it: the error
  // line then offers "Abort and switch" (template-e2e 59 item 3).
  const [studyLabel, setStudyLabel] = useState<string | null>(null)
  const [switchError, setSwitchError] = useState<string | null>(null)

  if (!mismatch) return null
  const { tab, backend } = mismatch

  const reload = async () => {
    setBusy('reload'); setReloadError(null); setSwitchError(null); setStudyLabel(null)
    try {
      await projectsApi.load(tab)
      useUIStore.getState().setProjectMismatch(null)
      // Auth mode (P27b gate B1): take back the edit lock this tab held on
      // its project — a mismatch can outlive the lock (it expires, or a
      // heartbeat was lost). Acquire is idempotent for the holder; a lock
      // another user took meanwhile leaves the tab read-only, as it should.
      if (authEnabled && lastHeldLockProject() === tab) await acquireProjectLock(tab)
      invalidateNetworkQueries(qc, tab)
      void qc.invalidateQueries({ queryKey: nk(tab, 'results') })
      appLog('INFO', `Reloaded '${tab}' — the backend was on '${backend}'`)
    } catch (e) {
      setReloadError(blockerMessage(e))
    } finally {
      setBusy(null)
    }
  }

  const adopt = async () => {
    setBusy('switch'); setReloadError(null); setSwitchError(null); setStudyLabel(null)
    const ui = useUIStore.getState()
    ui.setProjectSwitchInProgress(true)
    try {
      const r = await switchToProject(backend, qc)
      if (r?.status === 'switched' || r?.status === 'noop') {
        useUIStore.getState().setProjectMismatch(null)
        appLog('INFO', `Switched this tab to '${backend}' (the backend's project)`)
      } else if (r?.status !== 'stayed') {
        setSwitchError(r?.status === 'busy-study' ? r.message
          : `Could not switch to ${backend} (${r?.status ?? 'error'}).`)
        if (r?.status === 'busy-study' && r.label) setStudyLabel(r.label)
      }
    } catch (e) {
      setSwitchError(blockerMessage(e))
    } finally {
      useUIStore.getState().setProjectSwitchInProgress(false)
      setBusy(null)
    }
  }

  // Nothing else can be started while the study is being stopped.
  const abort = studyLabel === null ? undefined : async () => {
    setBusy('switch')
    try {
      await abortAndSwitch(adopt, studyLabel)
    } finally {
      setBusy(null)
    }
  }

  return { mismatch, busy, reload, adopt, abort, reloadError, switchError, studyLabel }
}
