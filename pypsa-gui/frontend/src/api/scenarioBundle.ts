// Scenario bundle ("Three futures", DC chain 31): three forks of a base
// project, each run through the study chain and compared on lifecycle cost.
// The routes are routers/scenario_bundle.py; the server is the only check.
import client from './client'

/** The run's statuses as bundle_run.py writes them (GK B (83) Q4). A status
 *  outside this list reads "Status not recognised", never done. */
export const RUN_STATUSES = [
  'queued', 'running', 'done', 'done_with_failures', 'failed', 'interrupted', 'aborted',
] as const
export type RunStatus = (typeof RUN_STATUSES)[number]
/** A future's step in the current run. */
export const STEP_STATUSES = ['queued', 'running', 'done', 'failed', 'stopped'] as const
export type StepStatus = (typeof STEP_STATUSES)[number]
export const ACTIVE_RUN_STATUSES: readonly string[] = ['queued', 'running']
/** The bundle's own lifecycle: its forks are being made, or it is ready. */
export const BUNDLE_STATUSES = ['creating', 'ready'] as const
export type BundleStatus = (typeof BUNDLE_STATUSES)[number]
/** A server status: one of the union, or a newer one the words do not know. */
type Status<T extends string> = T | (string & {})

export interface BundleStep {
  status?: Status<StepStatus>
  error_kind?: string | null
  reason?: string | null
}

export interface BundleFailure {
  slot: number
  status: Status<StepStatus> | null
  error_kind: string | null
  reason: string | null
}

export interface BundleRun {
  run_id: string
  status: Status<RunStatus>
  reason?: string | null
  steps?: Record<string, BundleStep>
  failed?: BundleFailure[]
  started_at?: string
  finished_at?: string | null
}

export type Overrides = Partial<{
  stress_member: string
  load_growth: number
  fuel_price: number
  availability_target: number
}>

export interface ChainStage {
  stage: string
  label: string
  status: string
  freshness: string
  stale_because?: unknown
  problem?: string | null
}

export interface BundleFork {
  slot: number
  name: string
  project_id: string
  overrides: Overrides
  overrides_problem?: string | null
  exists: boolean
  chain: { stages: ChainStage[]; problems?: string[] } | null
  result: unknown
}

export interface ComparisonRow {
  option_id: string
  label: string
  cost: number | null
  reason: string | null
  skipped_stages: string[]
  judged_on: string | null
  rank: number | null
}

export interface Comparison {
  variant: string
  rule: string | null
  judged: number
  refused?: { error_kind: string; message: string }
  rows: ComparisonRow[]
}

export interface BundleView {
  bundle: ({ bundle_id: string; status: Status<BundleStatus>; run?: BundleRun | null } & Record<string, unknown>) | null
  forks: BundleFork[]
  comparison: Comparison | null
  /** The index cannot be read: a named problem, never "no bundle". */
  problem?: string
  /** The bounds the writes validate with (bundle.BOUNDS): hints only. */
  override_bounds?: Record<string, [number, number]>
  /** The stress bundle's members, or null when they cannot be read. */
  stress_members?: string[] | null
}

const url = (project: string) => `/projects/${encodeURIComponent(project)}/scenario-bundle`

export const scenarioBundleApi = {
  get: (project: string) => client.get<BundleView>(url(project)).then(r => r.data),
  create: (project: string) => client.post<BundleView>(url(project)).then(r => r.data),
  run: (project: string) => client.post<BundleView>(`${url(project)}/run`).then(r => r.data),
  abort: (project: string) => client.post<BundleView>(`${url(project)}/abort`).then(r => r.data),
  setOverrides: (project: string, slot: number, overrides: Overrides) =>
    client.patch<BundleView>(`${url(project)}/forks/${slot}`, { overrides }).then(r => r.data),
  remove: (project: string) => client.delete(url(project)).then(r => r.data),
}

export const scenarioBundleKey = (project: string | null) => ['scenarioBundle', project] as const
