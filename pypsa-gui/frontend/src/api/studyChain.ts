// The study chain's assumptions summary, `GET /projects/{name}/study-chain/assumptions`
// (`services/study_chain/data_gaps.py`, DC chain 05). One row per assumption.
import client from './client'

export type AssumptionProvenance =
  'library' | 'user' | 'imported' | 'measured' | 'assumed' | 'client-supplied' | 'datasheet'

export type AssumptionStatus = 'confirmed' | 'provisional'

/** One cell the read-back refused (DC chain 41): where it is and what is allowed. */
export interface DataRequestProblem {
  sheet: string
  cell: string
  key: string
  problem: string
  allowed?: [number | null, number | null]
}

export interface DataRequestResult { applied: number, problems: DataRequestProblem[] }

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
  /** A supplied answer's status (`confirmed` / `provisional`); null otherwise. */
  status?: AssumptionStatus | null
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

  /** The data-request workbook: one sheet per asset class for the assumptions still open. */
  downloadDataRequest: (project: string) =>
    client.get(`/projects/${encodeURIComponent(project)}/study-chain/data-request`,
      { skipErrorToast: true, responseType: 'blob' } as never).then(r => r.data as Blob),
  /** Reads the filled workbook back; a refused cell is in `problems`, not applied. */
  uploadDataRequest: (project: string, file: File) => {
    const fd = new FormData()
    fd.append('file', file)
    return client.post(`/projects/${encodeURIComponent(project)}/study-chain/data-request`, fd,
      { skipErrorToast: true } as never).then(r => r.data as DataRequestResult)
  },
}
