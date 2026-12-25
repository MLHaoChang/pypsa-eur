// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT

// The one "Backup and power" card in section 5, Assets & sizing, in Guided and Expert (DC COH 16): the
// backup mode, the power architecture, the gas and fuel-cell candidates (DC COH 12b) and the four backup requirements, with the reliability goal that
// drives backup sizing read-only above them. Grid study, the island card and the chat show these as
// read-only lines that link here.
import { useQuery } from '@tanstack/react-query'
import { campusApi } from '../../../api/campusElectrical'
import { useReliabilityGoal, goalWords, RELIABILITY_GOAL_LABEL } from '../../../hooks/useReliabilityGoal'
import { openReliabilityGoalFrom } from '../../../layout/flowNavigation'
import { useUIStore } from '../../../store/uiStore'
import { ISLAND_KEY } from '../../CampusIslandSection'
import { BackupInputs } from './BackupInputs'
import { AssumedOnlyKey, DEFAULT_VALUE_KEY } from '../../../components/AssumedChip'
import { DcBackupArchFields, DcCandidateFields, useDcAssumed, useDcSpec } from './DcSetupFields'
import { useDcLoadInputs } from './useDcLoadInputs'

export function BackupAndPowerCard({ origin = 'Backup and power' }: { origin?: string } = {}) {
  const project = useUIStore(s => s.currentProject)
  const spec = useDcSpec(project)
  const island = useQuery({
    queryKey: ISLAND_KEY(project ?? ''), queryFn: () => campusApi.island(project as string),
    enabled: !!project, retry: false,
  })
  const { goal } = useReliabilityGoal()
  const dcAssumed = useDcAssumed(project)
  const reqs = (island.data?.config?.requirements ?? {}) as Record<string, { source?: string } | unknown>
  const candidates = useDcLoadInputs(project).data?.candidates
  const anyAssumed = dcAssumed.length > 0 || Object.values(candidates ?? {}).some(c => c.assumed) || Object.values(reqs).some(v => (v as { source?: string })?.source === 'assumed')
  if (!project || (!spec && !island.data?.config)) return null
  return (
    <div data-testid="backup-and-power"
      className="flex flex-col gap-2 rounded border border-border bg-panel p-4">
      <span className="text-[12px] font-semibold text-text">Backup and power</span>
      <p data-testid="backup-goal-line" className="text-[12px] text-text">
        {RELIABILITY_GOAL_LABEL}: {goalWords(goal, 'target_lole_h')}{' '}
        <button type="button" data-testid="backup-goal-open" className="text-link underline underline-offset-2"
          onClick={() => openReliabilityGoalFrom(origin)}>Set in Goal ›</button>
      </p>
      <DcBackupArchFields embedded />
      {/* The gas and fuel-cell candidates belong to a data-centre load: no other site has any to read. */}
      {spec && <DcCandidateFields />}
      <BackupInputs embedded />
      {anyAssumed && <AssumedOnlyKey words={DEFAULT_VALUE_KEY} testId="backup-assumed-key" />}
      {!island.isLoading && !island.data?.config && (
        <p data-testid="backup-requirements-unavailable" className="text-[12px] text-muted">
          Not yet available: backup requirements need the island settings, which this project does not have yet.
        </p>
      )}
    </div>
  )
}
