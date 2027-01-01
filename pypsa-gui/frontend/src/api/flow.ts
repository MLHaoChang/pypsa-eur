import { client } from './client'

// The project flow (project-workflow B1): one row per flow section with its
// state and items, from `GET /api/projects/{name}/flow`. Read-only over the
// existing checks; `/run` keeps its own validation. Cached under
// `nk(project, 'flow')`, which the asset writes and network swaps invalidate
// (`COMPONENT_QUERY_ROOTS`, `ALL_NETWORK_KEYS`). 409 when `project` is not the
// open one: the flow is read from the loaded network.

/** The ten flow sections, in flow order (`services/flow_sections.py`). */
export const FLOW_SECTIONS = [
  'project', 'carriers', 'connection', 'loads', 'assets', 'profiles',
  'commercial', 'scenarios', 'readiness', 'results',
] as const
export type FlowSectionId = (typeof FLOW_SECTIONS)[number]

/** Sections 1–8. `unknown` only while the preflight is deferred; never `complete`. */
export type FlowSectionState = 'complete' | 'warning' | 'incomplete' | 'not_needed' | 'unknown'

/** A section state in the user's words (project-workflow design §3.2, the rail). */
export const FLOW_STATE_WORDS: Record<FlowSectionState, string> = {
  complete: 'complete',
  warning: 'to check',
  incomplete: 'to do',
  not_needed: 'not needed',
  unknown: 'not known yet',
}

/** Section 10's own vocabulary (`results.freshness`). */
export type FlowFreshness = 'not_run' | 'running' | 'fresh' | 'stale' | 'uncompared'

export type FlowItemSource =
  | 'validation' | 'eh_study' | 'eh_readiness' | 'commercial' | 'library' | 'template' | 'flow'
  | 'loadflow' | 'run_defaults' | 'study_chain'

/** Where an item's fix lives. `panel` is a `SlidePanel` id, or null for the
 *  component's own Properties (`component` + `entity`); unknowns are null. */
export interface FlowTarget {
  section: FlowSectionId
  panel: string | null
  component: string | null
  entity: string | null
  field: string | null
  /** Display words for the entity where the row has them (a recipe's "Haber-Bosch recipe", gap 03). */
  entityLabel?: string
}

export interface FlowItem {
  code: string
  severity: 'error' | 'warning' | 'info'
  message: string
  /** Plain title of the check where the server has one (validation codes). */
  title?: string | null
  source: FlowItemSource
  target: FlowTarget
  /** A server refusal (`validate_for_run`, or the study's own start refusal):
   *  only these make `run_ready` false. Other errors are display-only gaps. */
  blocking: boolean
  /** A warning the user has checked (`POST …/flow/ack`); it no longer counts. */
  acknowledged: boolean
  /** The work card the item belongs to (W4a), or null for the core model. */
  card: ScopeCardId | null
  /** false: its card or kind is outside the scope. It does not count toward
   *  the section's state, is not to do or to check, and never blocks; Issues
   *  lists it under "Not in scope". */
  in_scope: boolean
}

/** One thing a section holds (carriers, loads, assets, time series): raw
 *  values for Guided's list, never a state. `value` is null when it is missing;
 *  an extendable asset carries the size as entered. A time-series entry names
 *  the attribute in `field` and has no value. `unit` is null where the bus's
 *  unit is not known; `series` says a load's value is the peak of its series. */
export interface FlowHeld {
  component: string
  entity: string
  /** Section 5 asset rows: the size an extendable asset's two equal, finite bounds pin
   *  (`flow_service._pin_sizes`); null or absent when the study sizes it. */
  fixed_size?: number | null
  carrier: string | null
  field: string | null
  value: number | null
  unit: string | null
  extendable: boolean
  series: boolean
  /** Asset rows only: a Generator the model adds (slack, buy-in, shortfall).
   *  Display only; a missing or non-boolean value reads as not a helper. */
  helper?: boolean
  /** Section 2's recipe rows only (gap 03): the inputs per unit of product. */
  recipe?: FlowRecipe
}

/** A process's recipe, read from its Link's efficiencies (`services/recipes.py`). */
export interface FlowRecipe {
  /** The row's name in plain words, never the Link's id. */
  label: string
  product: { carrier: string; label: string }
  /** What the recipe counts per: a tonne of product, or a MWh of it. */
  per: 't' | 'MWh'
  /** Units of the product bus per recipe unit (MWh per t on an energy bus counted in tonnes). */
  product_per: number
  electricity: { value: number; unit: 'kWh' | 'MWh' }
  inputs: { port: number; carrier: string; label: string; value: number; unit: string }[]
}

export interface FlowConnectionLimit {
  /** The limit a person reads: each import link's p_nom × its largest p_max_pu, summed (template-e2e 51). */
  mw: number | null
  /** The links' summed p_nom: what a weak-grid study takes as its import cap and writes back as p_nom. */
  rating_mw?: number | null
  refusal: string | null
  /** `flow_service.CAP_OFF_GRID` where the tie carries no power (`mw` 0). */
  note?: string
  /** Why a weak-grid study can't run on that tie (`CAP_OFF_GRID_STUDY`), in the server's words. */
  study_refusal?: string
  /** The grid import links the limit is read from, as the study selects them. */
  links: string[]
}

/** One scheduled link's energized limit per period (template-e2e 02b): a number is flat in that period
 *  (editable), `{min, max}` varies inside it (read-only), null has no value. Keys are the periods in
 *  the schedule's order, or `"all"` on a single-period network. */
export interface FlowEnergization {
  link: string
  by_period: Record<string, number | { min: number; max: number } | null>
}

export interface FlowSection {
  section: FlowSectionId
  label: string
  /** null for `readiness` and `results`, which carry no state of their own. */
  state: FlowSectionState | null
  required: boolean
  items: FlowItem[]
  /** One line for the rail ("Grid import, 40 MW"); `readiness`: "n to do, m to check". */
  summary: string | null
  /** `connection` only: the connection limit as the study takes it
   *  (`flow_service.import_capacity`), the import links' summed capacity in MW,
   *  or why the network fixes none (`refusal`, `mw` null). */
  connection_limit?: FlowConnectionLimit
  /** `connection` only, on a staged site: each scheduled link's energized limit per period. */
  energization?: FlowEnergization[]
  /** Sections 2, 4, 5 and 6: what the section holds, for display only. */
  holds?: FlowHeld[]
  /** How many the section holds in all; `holds` stops at the server's cap. */
  holds_total?: number
  /** `results` only. */
  freshness?: FlowFreshness
  /** `results` only: one freshness per run kind (W4b); `study` is null for a
   *  project with no study. Never feeds `run_ready`. */
  /** `results` only: why the optimisation reads `uncompared`, when its own record falls short. */
  unchecked_reason?: string
  freshness_by_kind?: { optimisation: FlowFreshness, study: FlowFreshness | null, loadflow: FlowFreshness }
  /** `results` only: the optimisation is out of date because the app now solves the project more accurately,
   *  and no input changed; absent otherwise. */
  only_rules_changed?: boolean
  /** `results` only: what the frequency cuts in force mean for the figures (the server's sentences); absent
   *  without cuts, or when nothing has to be said. */
  frequency_cuts_notes?: string[]
}

/** A pointer to one item: the Run's blocker, or a display-only note. */
export interface FlowRunBlocker {
  section: FlowSectionId
  /** "Connection & grid: Bus voltage must be positive (grid)", ready for the disabled Run's reason. */
  message: string
  /** The item's own message, the detail to fix from (unchanged by the title). */
  detail?: string
  /** The validation code behind it ("sclopf_no_branches"). */
  code?: string
  target: FlowTarget
}
export type FlowNote = FlowRunBlocker

export interface FlowVerdict {
  ready: boolean
  blocker: FlowRunBlocker | null
}

export interface ProjectFlow {
  sections: FlowSection[]
  /** Exactly the server's verdict (design §3.3 R1); warnings never block
   *  (W3); false while deferred. */
  run_ready: boolean
  /** The first blocking item, in flow order. */
  run_blocker: FlowRunBlocker | null
  /** What the one Run does: the optimisation always; the study for a project
   *  made from an Energy Hub template (until section 8 has a run mode). */
  run_request: { optimisation: boolean, study: boolean, loadflow?: boolean }
  /** Each run kind's own server verdict; `run_ready` is the AND over the
   *  requested kinds. `study` is null when the Run has no study, `loadflow`
   *  when Load flow is off (Stage 2's own refusals are its items). */
  verdicts: { optimisation: FlowVerdict, study: FlowVerdict | null, loadflow?: FlowVerdict | null }
  /** What `/run` itself answers (the header's Run): the optimisation and,
   *  with Load flow on, its Stage 2, the first blocker in flow order. */
  run_verdict?: FlowVerdict
  /** Display-only gaps (non-blocking errors), shown beside an enabled Run. */
  notes: FlowNote[]
  /** What the Run computes (W4a): stored, or the template's preset. */
  scope: FlowScope
  deferred: boolean
  deferred_reason: string | null
  /** Site 3D verdicts (SC-01a): rendered verbatim, never derived here. */
  scene?: FlowScene
}

/** Where a scene blocker's "›" link lands, in each mode (UI contract rule 4). */
export type SceneHome =
  | { guided: { section: FlowSectionId; drawer: string | null; open: 'request_then_scroll' }; expert: { panel?: string; table?: string } }
  | { header_action: 'save' }
  | { site_part: SitePart }

export type SitePart = 'map' | 'generate' | 'model' | 'results'

export interface SceneBlocker { code: string; reason: string; link: '›'; home: SceneHome }

/** The one visible creation action (rule 3): one label per state. */
export interface SceneEntry {
  label: string
  enabled: boolean
  blocker: SceneBlocker | null
  reason?: string
  target?: SceneHome
}

export interface SceneAction {
  action: string
  available: boolean
  blocker: SceneBlocker | null
  required_inputs: string[]
  computes: string
}

export interface FlowScene {
  entry: SceneEntry
  /** Site ids whose origin lies over 1000 m from the confirmed anchor (D01). */
  anchor_moved: string[]
  actions: SceneAction[]
}

export interface FlowAck {
  section: FlowSectionId
  code: string
  entity: string
  value_hash: string
  at: string
}

const flowPath = (project: string) => `/projects/${encodeURIComponent(project)}/flow`

export function getProjectFlow(project: string): Promise<ProjectFlow> {
  // Read ambiently by the rail, the sidebar and the Run: a failure shows as
  // "not known yet" on the state dots, never as a toast on every poll.
  return client.get<ProjectFlow>(flowPath(project), { skipErrorToast: true }).then(r => r.data)
}

/** Acknowledge a standing warning. 404: no such item; 422: an error. */
export function ackFlowItem(project: string, code: string, entity: string | null): Promise<FlowAck> {
  return client.post<{ ack: FlowAck }>(`${flowPath(project)}/ack`, { code, entity })
    .then(r => r.data.ack)
}

/** Acknowledge several standing warnings in one write (all or none). */
export function ackFlowItems(project: string, items: { code: string, entity: string | null }[]): Promise<FlowAck[]> {
  return client.post<{ acks: FlowAck[] }>(`${flowPath(project)}/ack-many`, { items })
    .then(r => r.data.acks)
}

/** Set one period of a link's energized limit, flat across the period (template-e2e 02b). 422 with
 *  `energization_invalid_request` / `energization_invalid_mw` / `energization_no_schedule` /
 *  `energization_unknown_period` / `energization_period_not_flat`; the row shows it, so no toast. */
export function putFlowEnergization(project: string, body: { link: string; period: string; mw: number }):
  Promise<{ link: string; period: string; mw: number; note: string | null; message: string }> {
  return client.put(`${flowPath(project)}/energization`, body, { skipErrorToast: true }).then(r => r.data)
}

// ── The scope (W4a): six work cards, each with at most three sub-options ──────

export const SCOPE_CARDS = [
  'capacity', 'grid', 'control', 'reliability', 'commercial', 'handoff',
] as const
export type ScopeCardId = (typeof SCOPE_CARDS)[number]

/** `{version, groups, options}` as `flow_scope.json` stores it. A card is on
 *  when it is in `groups` with a sub-option; one switched off keeps its
 *  sub-options, so switching it on restores them. */
export interface FlowScopeValue {
  version: 1
  groups: ScopeCardId[]
  options: Record<ScopeCardId, string[]>
}

export interface FlowScope extends FlowScopeValue {
  /** `project`: stored; `preset`: none stored yet, the template's preset. */
  source: 'project' | 'preset'
  preset_id: string
}

/** `available`; `required`: on and locked; `not_yet_available`: shown, never
 *  selectable. */
export type ScopeOptionStatus = 'available' | 'required' | 'not_yet_available'

export interface ScopeCardDef {
  id: ScopeCardId
  label: string
  options: { id: string, label: string, status: ScopeOptionStatus, reason: string | null }[]
  /** Why the card cannot be switched off, or null. */
  locked_reason: string | null
  /** What the project's example intends, including sub-options not yet available. */
  intended: string[]
  /** The input sections whose blocks the card holds. */
  sections: FlowSectionId[]
  /** The section rows' chip ("Grid"), or null (Capacity, Hand-off). */
  chip: string | null
}

export interface FlowScopeRegistry {
  scope: FlowScope
  cards: ScopeCardDef[]
  preset_id: string
  /** The example's name, for "Reset to <name>'s cards". */
  preset_label: string
  preset: FlowScopeValue
  /** The solver config's size source: 'off' (sizing on), 'capacity_run' or 'nameplate'. */
  fixed_sizes?: 'off' | 'capacity_run' | 'nameplate'
  /** A generation-only plant with no load (the IPP, template-e2e 27): no reliability to study. */
  no_load?: boolean
}

export function getFlowScope(project: string): Promise<FlowScopeRegistry> {
  // A background read the sidebar chips and section 8 make: its readers show
  // (or skip) their own state, so a failure never pops the global toast.
  return client.get<FlowScopeRegistry>(`${flowPath(project)}/scope`, { skipErrorToast: true })
    .then(r => r.data)
}

/** Store the scope. 422 with `flow_scope_unavailable` / `flow_scope_required` /
 *  `flow_scope_unknown` / `flow_scope_invalid`. */
export function putFlowScope(project: string, scope: FlowScopeValue): Promise<FlowScope> {
  const { version, groups, options } = scope
  return client.put<{ scope: FlowScope }>(`${flowPath(project)}/scope`, { version, groups, options })
    .then(r => r.data.scope)
}

/** A card, or one of its sub-options, is in scope. */
export function inScope(scope: FlowScopeValue | null | undefined, card: ScopeCardId,
  option?: string): boolean {
  if (!scope || !scope.groups.includes(card)) return false
  const chosen = scope.options[card] ?? []
  return option === undefined ? chosen.length > 0 : chosen.includes(option)
}

/** Where a goal value comes from: saved by the user, the project template's,
 *  or the study's own default (`services/reliability_goal.py`). */
export type GoalSource = 'stored' | 'template' | 'default'
export interface GoalValue<T> { value: T; source: GoalSource }

/** The project's one reliability goal (W3b-R) as every study resolves it.
 *  A `default` target or ENS of null is "the site type's own value". */
export interface ReliabilityGoal {
  /** On a `default` source, `assumed` is the site type's own goal (h/yr),
   *  the one the reliability study certifies against; null when it has none.
   *  `value` stays null: nobody set it (walkthrough asset-investment 01). */
  target_lole_h: GoalValue<number | null> & { assumed?: number | null }
  ens_cap_permyriad: GoalValue<number | null>
  mc_draws: GoalValue<number>
  site_archetype: GoalValue<'strong_grid' | 'weak_flexible' | 'off_grid'>
}

/** Read the goal. Written through `PUT /simulation/solver_config` (partial). */
export function getReliabilityGoal(project: string): Promise<ReliabilityGoal> {
  return client.get<ReliabilityGoal>(`${flowPath(project)}/reliability_goal`, { skipErrorToast: true })
    .then(r => r.data)
}

// ── Demand against energization over time (DC template review 06) ─────────────

export interface EnergizationTimelinePeriod {
  period: string
  start: string | null
  end: string | null
  demand_mw: number
  grid_mw: number
  grid_set: boolean
  onsite: { kind: 'genset' | 'battery'; mw: number; units: string[] }[]
  onsite_mw: number
  shortfall_mw: number
  run?: { served_mwh: number; shed_mwh: number; curtailed_mwh: number } | null
}

export interface EnergizationTimeline {
  unit: 'MW'
  basis: 'inputs' | 'run'
  /** `not_compared`: no solve recorded the inputs of these results, so nothing was checked. */
  run_state?: 'fresh' | 'out_of_date' | 'not_compared' | null
  basis_note: string
  periods: EnergizationTimelinePeriod[]
  time_to_power:
    | { status: 'available'; months: number; first_power: string; stage: string | null }
    | { status: 'not_available'; words: string }
  stage_reason: { reason: string; detail: string | null } | null
}

/** Read from the open network: redraws after any saved edit, no solve. 422
 *  `energization_timeline_unavailable` where the project has no data-centre load. */
export function getEnergizationTimeline(project: string): Promise<EnergizationTimeline> {
  return client.get<EnergizationTimeline>(`${flowPath(project)}/energization_timeline`, { skipErrorToast: true })
    .then(r => r.data)
}
