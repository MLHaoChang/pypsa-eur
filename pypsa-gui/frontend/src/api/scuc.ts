// GET /results/scuc (DC study chain 22, PR B): the generator-contingency
// SCUC result of the last solve, `backend/services/solver/scuc_view.py`.
// The route never solves. 409 `solver_in_flight` while a solve runs and
// `network_busy` while a write runs (raised quietly here).
import client from './client'

export interface ScucWindow {
  /** The rolling window's index from 0; null for a full-horizon build. */
  window: number | null
  snapshots: number
  rows: number
  /** Seconds; null when that build's solve never ended. */
  build_s: number | null
  solve_s: number | null
}

export interface ScucPayload {
  title: string
  /** False when the last solve did not cover the loss of a unit. */
  on: boolean
  message?: string
  /** True on every answer of an earlier run, with that run's figures or, when no reader can serve them, with none. */
  out_of_date?: boolean
  response_min?: number
  /** `kind` is a plain noun: Unit, Battery, Storage, Energy store, Grid link or One module of. */
  losses?: { kind: string; name: string }[]
  /** Everything else that gives power to the site; empty when the losses were picked by name. */
  not_covered?: { kind: string; name: string }[]
  windows?: ScucWindow[]
  rows?: number
  /** Totals over every window; null when any part is missing. */
  build_s?: number | null
  solve_s?: number | null
}

export const scucApi = {
  get: () =>
    client.get<ScucPayload>('/results/scuc', { skipErrorToast: true })
      .then(r => r.data),
  /** `links`: the Links whose loss can be picked: grid imports, and units or batteries built as a Link.
   *  `storage`: the names of the storage units that are no battery. */
  links: () =>
    client.get<{ links: { kind: 'Unit' | 'Battery' | 'Grid link'; name: string }[]; storage: string[] }>('/results/scuc/links')
      .then(r => r.data),
}
