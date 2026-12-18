// DC chain 19: the four-stage BESS requirement table of each design intent in the latest intent comparison
// (GET /api/projects/{name}/bess-requirement, `bess_four_stage` SCHEMA 1). Every number is the backend's.
import { client } from './client'

export type BessGroup = 'load_side' | 'generation_side'
export type BessQuantityKey = 'power_mw' | 'energy_mwh' | 'inverter_mva' | 'strings'

export interface BessDriver {
  name: string
  label: string
  value: number
  unit: string
  basis: string | null
  source: string
}

export interface BessStage {
  stage: 1 | 2 | 3 | 4
  name: string
  quantity: BessQuantityKey
  drivers: BessDriver[]
  status: 'sized' | 'not_sized'
  value: number | null
  /** The binding driver's `name`; null when not sized. */
  binding: string | null
  reason: string | null
}

export interface BessQuantity {
  label: string
  unit: string
  status: 'sized' | 'not_sized'
  value: number | null
  binding_stage: number | null
  reason: string | null
  /** What the solved network holds for this group; null when nothing is held against it. */
  held: number | null
  shortfall: number | null
  short: boolean | null
}

export interface BessAvailability {
  key: string
  label: string
  availability: number
  value_pct: number
  downtime_minutes_per_year: number
  target: number
  target_pct: number
  meets_target: boolean
  strings: number
  k: number
  reliability_source: string
  indicative: boolean
  verdict_note: string | null
  /** The subsystem caveat (GK A F2). */
  note: string
  target_basis?: { criterion: string; label: string; value: number; unit: string }
}

export interface BessGroupTable {
  units: string[]
  stages: BessStage[]
  quantities: Record<BessQuantityKey, BessQuantity>
  availability: BessAvailability | null
  note: string | null
}

export interface BessTable {
  schema: number
  site_metric: { label: string; [k: string]: unknown }
  notes: string[]
  groups: Record<BessGroup, BessGroupTable>
}

export interface BessIntentRow {
  intent: string
  outcome: string | null
  /** The table, the engine's refusal, or null (the loop solved no round, or was stopped or failed). */
  bess_requirement: BessTable | { refused: string } | null
  /** Only on a `?intent=` row the comparison has not finished. */
  state?: string
}

export interface BessRequirement {
  job_id: string
  status: string
  error: string | null
  finished_at: string | null
  intents: BessIntentRow[]
  sidecars_changed: unknown
  out_of_date: string[]
  could_not_check: string[]
}

export const BESS_SOURCES = ['measured', 'datasheet', 'assumed', 'placeholder'] as const
export type BessReliabilitySource = (typeof BESS_SOURCES)[number]

export const isRefused = (t: BessIntentRow['bess_requirement']): t is { refused: string } =>
  t != null && 'refused' in t

const quiet = { skipErrorToast: true } as const

export const bessRequirementApi = {
  /** null: this server session holds no intent comparison for the project. */
  get: (project: string) =>
    client.get<BessRequirement | null>(`/projects/${encodeURIComponent(project)}/bess-requirement`, quiet)
      .then(r => r.data ?? null),
}
