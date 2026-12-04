// The study chain's assumptions summary, `GET /projects/{name}/study-chain/assumptions`
// (`services/study_chain/data_gaps.py`, DC chain 05). One row per assumption.
import client from './client'

export type AssumptionProvenance = 'library' | 'user' | 'imported' | 'measured' | 'assumed'

export interface AssumptionFix {
  card: string
  section: string
  component: string
  entity: string
  field: string
}

export interface AssumptionRow {
  key: string
  stage: string
  label: string
  shown: string
  provenance: AssumptionProvenance
  /** true moves the result, false does not, null is not known yet. */
  moves_result: boolean | null
  source: string | null
  /** record: a current stage record measured it; static: the app expects it; unknown: nothing says. */
  moves_source: 'record' | 'static' | 'unknown'
  stale: boolean
  unreadable: boolean
  /** Keys of rows from other sources that name the same input with a different value. */
  conflicts_with: string[]
  /** The input that edits it; null where no GUI field does (no "›"). */
  fix: AssumptionFix | null
}

export const studyChainApi = {
  getAssumptions: (project: string) =>
    client.get(`/projects/${encodeURIComponent(project)}/study-chain/assumptions`,
      { skipErrorToast: true } as never)
      .then(r => (r.data as { rows: AssumptionRow[] }).rows),
}
