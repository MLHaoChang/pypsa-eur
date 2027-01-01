// The investment case's sensitivities (business-case 20, TRIAGE-1201): five
// drivers stepped low and high from the case, each step a re-solve of the
// saved project through the run queue (`routers/results.py`,
// `services/ic_sensitivity.py`).
import client from './client'

const QUIET = { skipErrorToast: true } as const

export type SensitivityStepStatus = 'queued' | 'running' | 'done' | 'failed' | 'stopped' | 'stale'
export type SensitivityRunStatus = 'running' | 'done' | 'aborted' | 'stale'

export interface SensitivityDriver {
  key: string
  label: string
  /** A fraction: 0.10 is ±10 % (relative) or ±10 pp (points). */
  step: number
  mode: 'relative' | 'points'
  unit: '%' | 'pp' | 'pp/yr'
}

export interface SensitivityStep {
  status: SensitivityStepStatus
  npv?: number | null
  irr?: number | null
  /** Beside an IRR that hangs on its early income. */
  irr_note?: string
  /** How far the solver's precision can move this NPV, in the case's currency; null where not known. */
  precision?: number | null
  /** The note's two IRRs alone: "4.3 % instead of 10.8 %". */
  irr_note_figures?: string
  /** A failed step's reason, in plain words. */
  reason?: string
  contracts?: string[]
  assets?: string[]
  floored?: string[]
}

export interface SensitivitiesPayload {
  run_id: string
  status: SensitivityRunStatus
  drivers: SensitivityDriver[]
  /** `<driver>:low` / `<driver>:high` → the step. */
  steps: Record<string, SensitivityStep>
  base: { npv: number | null; irr: number | null; irr_note?: string; precision?: number | null; currency?: string | null; owner?: string | null }
  out_of_date: boolean
  stale_reason: string | null
}

/** The refusal's message (`detail.message`), else the error's own. */
export function refusalMessage(e: unknown): string {
  const d = (e as { response?: { data?: { detail?: unknown } } })?.response?.data?.detail
  if (d && typeof d === 'object' && typeof (d as { message?: unknown }).message === 'string') {
    return (d as { message: string }).message
  }
  return typeof d === 'string' ? d : 'the request was refused'
}

export const icSensitivitiesApi = {
  /** The stored run; 204 (never run) → null. */
  get: () => client.get<SensitivitiesPayload>('/results/investment_case/sensitivities', QUIET)
    .then(r => (r.status === 204 ? null : r.data)),
  start: () => client.post<SensitivitiesPayload>('/results/investment_case/sensitivities', {}, QUIET)
    .then(r => r.data),
  abort: () => client.post<{ status: string; run_id: string }>(
    '/results/investment_case/sensitivities/abort', {}, QUIET).then(r => r.data),
}
