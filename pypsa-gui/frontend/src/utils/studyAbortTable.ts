// Where each study is stopped (template-e2e 59 item 3). The backend owns the
// table (`STUDY_ABORT_PATHS` in services/project_context.py) and writes it to
// `test/fixtures/studyAbortTable.generated.json`; `stopRunningStudy.test.ts` ("the abort table")
// holds this copy equal to that file, and the backend suite holds the file
// equal to the backend table and every path to a mounted route.
import type { RunningStudyRow } from '../api/simulation'

export const STUDY_ABORT_TABLE = {
  api_prefix: '/api',
  studies: [
    { key: 'fmea_sweep', label: 'an FMEA sweep', abort_path: '/results/fmea_sweep/abort' },
    { key: 'frontier', label: 'a frontier study', abort_path: '/results/frontier/abort' },
    { key: 'mc', label: 'a sequential-MC study', abort_path: '/results/mc/abort' },
    { key: 'coupling_loop', label: 'a coupling-loop study', abort_path: '/results/coupling_loop/abort' },
    { key: 'margin_loop', label: 'a margin-loop study', abort_path: '/results/margin_loop/abort' },
    { key: 'eh_study', label: 'an Energy Hub study', abort_path: '/results/eh_study/abort' },
    { key: 'investment_case', label: 'an investment-case run', abort_path: '/results/investment_case/abort' },
    { key: 'business_case', label: 'a business-case run', abort_path: '/results/business_case/abort' },
    { key: 'decision_study', label: 'a decision study', abort_path: '/projects/{name}/studies/{study_id}/run/abort' },
    { key: 'report_job', label: 'report generation', abort_path: '/projects/{name}/reports/generate/abort' },
    { key: 'front', label: 'a cost/reliability/CO2 front study', abort_path: '/results/front/abort' },
  ],
  decision_study_kinds: {
    run: '/projects/{name}/studies/{study_id}/run/abort',
    tornado: '/projects/{name}/studies/{study_id}/findings/tornado/abort',
    supply_architectures: '/projects/{name}/studies/{study_id}/supply-architectures/abort',
    system_type_map: '/projects/{name}/studies/{study_id}/system-type-map/abort',
  } as Record<string, string>,
}

/** The study's label from the table ("a margin-loop study"), or null for an unknown key. */
export function studyLabel(key: string): string | null {
  return STUDY_ABORT_TABLE.studies.find(s => s.key === key)?.label ?? null
}

/** "a margin-loop study" → "A margin-loop study". */
export function capitalised(label: string): string {
  return label.charAt(0).toUpperCase() + label.slice(1)
}

/**
 * The filled-in abort path (under the client's `/api` base) for a live study,
 * or null when its key or kind is not in the table or a placeholder cannot be
 * filled.
 */
export function studyAbortPath(row: Pick<RunningStudyRow, 'study' | 'kind' | 'study_id'>,
                               project: string | null): string | null {
  const template = row.study === 'decision_study'
    ? STUDY_ABORT_TABLE.decision_study_kinds[row.kind ?? 'run']
    : STUDY_ABORT_TABLE.studies.find(s => s.key === row.study)?.abort_path
  if (!template) return null
  const values: Record<string, string | null> = { name: project, study_id: row.study_id }
  let missing = false
  const path = template.replace(/\{(\w+)\}/g, (_, k: string) => {
    const v = values[k]
    if (!v) { missing = true; return '' }
    return encodeURIComponent(v)
  })
  return missing ? null : path
}
