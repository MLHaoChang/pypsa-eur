// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { useUIStore } from '../../../../store/uiStore'
import { reportsText as text } from '../../../../texts/pages/reports'

type ProjectState = Pick<ReturnType<typeof useUIStore.getState>, 'currentProject' | 'projectMismatch' | 'readOnlyReason'>

export function isOpenReportProject(project: string, state: ProjectState): boolean {
  return state.currentProject === project && state.projectMismatch == null
}

export function reportWriteReason(project: string, state: ProjectState): string | undefined {
  if (!isOpenReportProject(project, state)) return text.closed
  if (state.readOnlyReason === 'viewer') return text.viewOnly
  if (state.readOnlyReason === 'locked-by-user') return text.locked
  if (state.readOnlyReason === 'solving') return text.solving
}
