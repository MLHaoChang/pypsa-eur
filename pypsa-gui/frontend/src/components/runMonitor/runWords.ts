// Study harness issue 08: a run's plan card in the user's words (design §10,
// UX conditions 2, 7 and 8). The backend's ids stay internal; nothing here
// shows a raw key. `backend/tests/test_harness_run_monitor.py` checks that
// every profile envelope's component, field and run tool has words here.
import type { EnvelopeEdit, EnvelopeRun } from '../../api/runMonitor'
import { COMPONENT_LABEL } from '../../utils/componentLabels'
import { fieldWord } from '../../catalogue/fieldWords'
import { displayName } from '../../utils/displayName'

/** The stage names (design §10), in run order. */
export const STAGE_WORDS: Record<string, string> = {
  intake: 'Brief', setup: 'Set up', inputs: 'Inputs', input_gate: 'Check inputs', solve: 'Solve',
  result_gate: 'Check results', explore: 'Explore options', report: 'Report', handoff: 'Hand-off',
}

export const STAGE_STATUS_WORDS: Record<string, string> = {
  pending: 'to do', active: 'now', passed: 'done', failed: 'failed', skipped: 'skipped',
}

export const stageWords = (stage: string): string => STAGE_WORDS[stage] ?? 'A later step'

/** A gate rule by the fact it reads (`services/run_gates.FACTS`). */
export const FACT_WORDS: Record<string, string> = {
  'brief.valid': 'The brief is complete',
  'profile.resolved': 'The study type is known',
  'run.mode': 'The run mode is set',
  'project.exists': 'The project exists',
  'project.template': 'The project type fits the study',
  'validate.errors': 'The model has no errors',
  'readiness.ready': 'The model is ready to solve',
  'diagnose.unserved_islands': 'Every load is connected',
  'loads.without_series': 'Every load has a demand profile',
  'solve.state': 'The solve finished',
  'solve.status': 'The solve found a solution',
  fresh: 'The results match the inputs',
  'ic.counterfactual': 'The comparison case exists',
  'ic.baseline_keeps': 'The comparison keeps the baseline',
  'adequacy.loop.converged': 'The plan meets the reliability goal',
  'eh.readiness.ready': 'The Energy Hub study can run every stage it asks for',
  'eh.site.context': 'The map context of the site was fetched in full',
  'eh.energization.min_mw': 'Each growth stage has a grid connection size',
  'eh.study.status': 'The Energy Hub study finished every stage',
  'eh.review.blockers': 'The Energy Hub review found no serious problem',
  'kpi.unserved_mwh': 'No load goes unserved',
  'explore.unsettled': 'Every what-if case has a result',
  'explore.study.status': 'The decision study finished',
  'report.status': 'The report is saved',
  'report.unsupported_listed': 'The report names every chapter it cannot back up',
  'handoff.kpis_read': 'Every headline result was read back, or is shown as not evaluated with its reason',
  // Study harness 10a: the data-centre run.
  'dc.gridcode.published': 'A grid-code profile is published for the run',
  'dc.gridcode.frequency_match': 'The campus runs at the grid frequency you gave',
  'dc.gridcode.unchanged': 'The grid-code profile did not change during the run',
  'dc.campus.study': 'The campus study finished under the published grid code',
  // DC study chain 35: each stage's record, and the stages it depends on.
  'chain.inputs.status': 'The study chain has a current record of the inputs',
  'chain.load.status': 'The study chain has a current record of the load',
  'chain.load.upstream_open': 'Every stage before the load is finished and current',
  'chain.time_base.status': 'The study chain has a current record of the time base',
  'chain.time_base.upstream_open': 'Every stage before the time base is finished and current',
  'chain.ram.status': 'The study chain has a current record of the reliability check',
  'chain.ram.upstream_open': 'Every stage before the reliability check is finished and current',
  'chain.planning.status': 'The study chain has a current record of the plan',
  'chain.planning.upstream_open': 'Every stage before the plan is finished and current',
  'chain.dispatch.status': 'The study chain has a current record of the operating study',
  'chain.dispatch.upstream_open': 'Every stage before the operating study is finished and current',
  'chain.dynamics.status': 'The study chain has a current record of the dynamic checks',
  'chain.dynamics.upstream_open': 'Every stage before the dynamic checks is finished and current',
  'chain.report.status': 'The study chain has a current record of the report',
  'chain.report.upstream_open': 'Every stage before the report is finished and current',
  // Study harness 11: the hydrogen hubs.
  'h2.offtake.shed_hours': 'The hydrogen offtake is served in every hour',
  'h2.electrolyser.utilisation': 'The electrolyser runs within its sizing band',
  // Study harness 10b: the staged data-centre run.
  'dc.campus.contingency': 'The campus checks pass in the intact case and in each transformer outage the study solves',
  'ic.returns': 'The investment case reports its NPV and IRR',
  // Study harness 12b: the microgrid's island facts.
  'mg.island.survival': 'The island check finds the plan rides through losing the grid tie',
  'mg.island.critical_served': 'The critical load is served in each islanding contingency the study solves',
  'mg.island.frequency': 'The island keeps its frequency in every island hour the campus run judges',
  'mg.tie.open': 'The grid tie is open when the site runs as an island',
  'mg.critical.tagged': 'The critical load is marked in the model',
  'mg.fuel.autonomy': 'The genset fuel lasts as long as the island must run alone',
  // Study harness 13: the ammonia hub's process facts.
  'process.units': 'The process units are filled in, with their capacity and efficiency',
  'process.binary_check': 'The plan holds when the process units start and stop for real (no period flagged)',
  'process.delivery.shortfall': 'The product delivery is met within its tolerance in every period',
  // Study harness 14: the renewables IPP's export and investment-case figures.
  'ipp.export.over_limit_mw': 'The power exported never passes the export connection\'s rating',
  'ic.min_dscr': 'The investment case\'s lowest debt cover is at or above the assumed floor (not the lender\'s covenant)',
  'ic.project_pre_tax_irr': 'The investment case reports the project\'s pre-tax IRR',
  // Study harness 16: the staged mining concentrator's process and comparison facts.
  'process.mass_balance': 'The ore and concentrate tonnes balance at every tonne bus in every period',
  'process.motor_start': 'The large process motors start without breaking the site\'s voltage dip limit',
  'process.restart': 'Every process unit restarts in time after a grid trip',
  'process.n_1.site_transformer': 'Losing one site transformer cuts off no process unit',
  'ic.counterfactual.basis': 'The comparison case is the site as it runs today',
  'process.lost_production': 'The concentrate lost to grid events is reported (lost production, not shipped)',
  'process.shed_level': 'The highest process load shed is reported',
  // Study harness 15: the grid-only profile.
  'grid.template.source': 'The grid template\'s source data is in place',
  'grid.pf.converged': 'The load flow converged in every hour',
  'grid.pf.loading_pct': 'Every line and transformer stays within its rating in the load flow',
  'grid.pf.voltage_violations': 'Every bus voltage stays within its own band in the load flow',
  'grid.n1.secured': 'The grid survives the loss of any one line or transformer',
}

/** The unit a counted gate fact is read in, when the rule sends none,
 *  singular and plural: "Every load is connected · 1 unconnected load group". */
export const FACT_UNITS: Record<string, { one: string; other: string }> = {
  'validate.errors': { one: 'error', other: 'errors' },
  'diagnose.unserved_islands': { one: 'unconnected load group', other: 'unconnected load groups' },
  'explore.unsettled': { one: 'case still running', other: 'cases still running' },
}

/** A counted gate fact's unit for `n`: "1 error", "2 errors". */
export function factUnit(fact: string, n: number): string | undefined {
  const unit = FACT_UNITS[fact]
  return unit && (n === 1 ? unit.one : unit.other)
}

/** An envelope edit's component class: the panels' own word (`COMPONENT_LABEL`).
 *  Written as one entry per class so the backend's parity test
 *  (`test_harness_run_monitor.py`) can read the keys from this file. */
export const COMPONENT_WORDS: Record<string, { words: string }> = {
  Generator: { words: COMPONENT_LABEL.Generator },
  StorageUnit: { words: COMPONENT_LABEL.StorageUnit },
  Store: { words: COMPONENT_LABEL.Store },
  Link: { words: COMPONENT_LABEL.Link },
  Load: { words: COMPONENT_LABEL.Load },
}

/** The names a profile's envelope globs over, in words. */
export const NAME_WORDS: Record<string, string> = {
  'genset_new_*': 'New gensets', 'pv_new_*': 'New PV', 'bess_new_*': 'New batteries',
  // Study harness 11: the hydrogen hubs' levers.
  'wind_new*': 'New wind', 'solar_new*': 'New solar', 'bess_new*': 'New batteries',
  electrolyser: 'The electrolyser', 'electrolyser_new_*': 'New electrolysers', h2_storage: 'The hydrogen store',
  // Study harness 12c: the single-year microgrid's battery candidate.
  bess_new: 'The new battery',
  // Study harness 14: the IPP's battery candidate.
  bess: 'The battery',
  // Study harness 13: the ammonia hub's levers.
  'wind_new_*': 'New wind', 'solar_new_*': 'New solar', nh3_tank: 'The ammonia tank',
  // Study harness 16: the concentrator's buffer lever.
  'coarse_ore_stockpile_new_*': 'New coarse-ore stockpiles',
}

/** An envelope edit's field: the catalogue's plain name (`fieldWord`) and its unit. */
export const FIELD_WORDS: Record<string, { words: string; unit: string }> = {
  p_nom: { words: fieldWord('p_nom')!, unit: 'MW' },
  p_nom_max: { words: fieldWord('p_nom_max')!, unit: 'MW' },
  p_nom_min: { words: fieldWord('p_nom_min')!, unit: 'MW' },
  max_hours: { words: fieldWord('max_hours')!, unit: 'h' },
  e_nom: { words: fieldWord('e_nom')!, unit: 'MWh' },
  e_nom_max: { words: fieldWord('e_nom_max')!, unit: 'MWh' },
  marginal_cost: { words: fieldWord('marginal_cost')!, unit: '€/MWh' },
}

/** The runs an envelope can cover. */
export const RUN_WORDS: Record<string, string> = {
  solve_queue_enqueue: 'Queued solves', run_simulation: 'Solves', run_ac_pf_stage: 'Load-flow checks',
  generate_report: 'Study reports', run_investment_case: 'Investment case',
  update_solver_config: 'Switching Load flow on',
}

const number = (x: number) => (Number.isInteger(x) ? String(x) : x.toFixed(2).replace(/\.?0+$/, ''))

/** "New gensets · Maximum capacity" */
export function editSubject(edit: EnvelopeEdit): string {
  const { component, name, attr } = edit.target
  const who = NAME_WORDS[name] ?? `${COMPONENT_WORDS[component]?.words ?? 'Asset'} “${displayName(name)}”`
  return `${who} · ${FIELD_WORDS[attr]?.words ?? 'A design value'}`
}

/** "0 MW or more, within ±50 % of today's value" · "1 h to 8 h" · "one of: a, b" */
export function editLimits(edit: EnvelopeEdit): string {
  if (edit.enum) return `one of: ${edit.enum.join(', ')}`
  const unit = FIELD_WORDS[edit.target.attr]?.unit
  const u = (x: number) => (unit ? `${number(x)} ${unit}` : number(x))
  const { min, max, rel } = edit.bounds ?? {}
  const parts: string[] = []
  if (min !== undefined && max !== undefined) parts.push(`${u(min)} to ${u(max)}`)
  else if (min !== undefined) parts.push(`${u(min)} or more`)
  else if (max !== undefined) parts.push(`up to ${u(max)}`)
  if (rel !== undefined) parts.push(`within ±${Math.round(rel * 100)} % of today's value`)
  return parts.join(', ') || 'no limit'
}

export const runWords = (run: EnvelopeRun): string => RUN_WORDS[run.tool] ?? 'Other runs'

/** "28 Oct 18:00", in the viewer's time zone. */
export function when(iso: string | null | undefined): string {
  if (!iso) return 'no expiry'
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return 'no expiry'
  const day = d.toLocaleDateString('en-GB', { day: 'numeric', month: 'short' })
  const time = d.toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit' })
  return `${day} ${time}`
}

/** Why "Approve and run unattended" cannot work here (UX condition 3). */
export const UNATTENDED_BLOCK_WORDS: Record<string, string> = {
  runner_off: 'Unattended runs are off on this server',
  no_provider: 'Needs a model key: chat is off',
  locked: 'Another user is editing this project',
  no_notice: 'Unattended needs a way to tell you when the run stops: email is not set up on this server, and in-app notices cannot be saved right now.',
}

/** The fix a stopped run offers: a link in words (UX condition 8).
 *  `issues`, `results` and `solve_log` open a panel; `budget`, `new_brief`
 *  and `review` ask the assistant on the user's click; `resume` resumes. */
export type RunFix = 'resume' | 'issues' | 'results' | 'solve_log' | 'budget' | 'new_brief' | 'review'

/** A run the runner stopped, in words, with its fix. `reason` is the
 *  backend's `run.reason`; an unknown one still reads in words. */
export function stopWords(reason: string | undefined, stage: string): { words: string; fix: RunFix | null; fixWords: string } {
  const at = stageWords(stage)
  switch (reason) {
    case 'user': return { words: `Paused at ${at}`, fix: 'resume', fixWords: 'Resume' }
    case 'budget': return { words: 'Cost budget used up: the run waits for you', fix: 'budget', fixWords: 'Change the budget' }
    case 'envelope_exhausted': return { words: 'Solve budget used up: the run waits for you', fix: 'budget', fixWords: 'Change the budget' }
    case 'envelope_expired': return { words: 'Unattended approval expired', fix: 'resume', fixWords: 'Continue step by step' }
    case 'envelope_revoked': return { words: 'Unattended approval withdrawn', fix: 'resume', fixWords: 'Continue step by step' }
    case 'envelope_drift':
    case 'envelope_fingerprint_unreadable':
      return { words: 'The project changed outside the run', fix: 'resume', fixWords: 'Continue step by step' }
    case 'brief_stale':
    case 'envelope_brief_stale':
      return { words: 'Inputs out of date', fix: 'new_brief', fixWords: 'Review a new brief' }
    case 'step_failed':
      return stage === 'solve'
        ? { words: 'Solve did not finish', fix: 'solve_log', fixWords: 'Open the solve log' }
        : { words: `A step in ${at} did not finish`, fix: 'review', fixWords: 'Review the step' }
    case 'step_cancelled':  // live-voice 16: the step's job was stopped on purpose; same fix as step_failed
      return stage === 'solve'
        ? { words: 'The solve was stopped: the run waits for you', fix: 'solve_log', fixWords: 'Open the solve log' }
        : { words: `A step in ${at} was stopped: the run waits for you`, fix: 'review', fixWords: 'Review the step' }
    case 'uncertain':
    case 'step_uncertain':
      return { words: 'A step may or may not have run', fix: 'review', fixWords: 'Review the step' }
    case 'exhausted': return { words: 'The assistant used all its rounds: the run waits for you', fix: 'resume', fixWords: 'Resume' }
    case 'no_progress': return { words: 'The assistant stopped making progress: the run waits for you', fix: 'resume', fixWords: 'Resume' }
    case 'unverified_write': return { words: 'The assistant made a change that could not be verified: the run waits for you', fix: 'review', fixWords: 'Review the step' }
    case 'model_unusable':
    case 'model_no_price':
      return { words: 'The model of this run can\u2019t be used: the run waits for you', fix: null, fixWords: '' }
    case 'locked': return { words: 'Another user is editing this project', fix: 'resume', fixWords: 'Try again' }
    case 'access': return { words: 'You can no longer edit this project', fix: null, fixWords: '' }
    case 'restarts':
    case 'runner_errors':
    case 'recheck':
      return { words: 'The run stopped after repeated errors', fix: 'resume', fixWords: 'Try again' }
    default: return { words: `Stopped at ${at}`, fix: 'resume', fixWords: 'Resume' }
  }
}

/** A research gap's name, one per gap key in a profile's `research.gaps` (parity: runWords.test.ts). */
export const GAP_WORDS: Record<string, string> = { import_tariff: 'Import tariff' }

// ── SH-07d: report revision drafts on the run card ──────────────────────────

/** A draft row's status in words (`run_revise.STATUSES`, every one). */
export const DRAFT_STATUS_WORDS: Record<string, string> = {
  requested: 'Waiting to draft',
  drafting: 'Drafting',
  drafted: 'Ready for you to confirm',
  rejected: 'Could not be used',
  refused: 'Not made',
  lost: 'Interrupted',
  applying: 'Applying',
  applied: 'Applied to the report',
  discarded: 'Discarded',
}

/** A drafted row for a user who may not confirm it: no "for you". */
export const DRAFT_DRAFTED_VIEW_ONLY = 'Drafted, not yet confirmed'
/** A status this card does not know yet: never read as a refusal. */
export const DRAFT_STATUS_UNKNOWN = 'Status not known'

/** A refused row whose confirm 07c refused: the draft was made, not applied. */
export const DRAFT_NOT_APPLIED = 'Not applied'

/** Why a draft could not be used or applied: 07c's `REASON_TEXT`, and the
 *  two reasons a reply is rejected (`run_revise.DRAFT_*`). */
export const DRAFT_REASON_WORDS: Record<string, string> = {
  no_edit_target: 'The comment names a whole section, not one paragraph, bullet list or table, so no edit can address it.',
  outside_edit_set: 'The comment names a part a revision may not edit: a disclosure, gap or not-established box, a figure or a field.',
  calculated_text: 'The app writes this chapter from the stored design, so a comment cannot change it. Run the design again and make a new report.',
  edit_kind_mismatch: "The edit's kind does not fit the commented block.",
  changes_number: 'The edit changes a number. A revision may re-spell a number to an equal value, never round, convert, move or change it.',
  drops_number: 'The edit drops a number the report states.',
  changes_structure: 'The edit adds, removes or reorders blocks or sections.',
  changes_disclosure: 'The edit changes a disclosure, gap or not-established box.',
  changes_audit: "The number check of the new text differs from the report's.",
  changes_evidence_ref: 'The edit changes an evidence reference (a table or figure reference, or a source path).',
  changes_chart: 'The edit changes a figure.',
  changes_evidence_hash: 'The edit changes the evidence the report was made from.',
  changes_table_shape: "The edit changes a table's shape.",
  edit_outside_anchor: 'The edit changes something outside the commented block.',
  draft_budget: "The run's model budget cannot cover a draft for this comment.",
  draft_no_model: "The run's model can't be used, and no other model was asked.",
  draft_unavailable: 'No draft could be made for this comment last time.',
  draft_unreadable: "The model's reply could not be read as an edit.",
  draft_truncated: "The model's reply was cut off before the edit ended.",
}

/** Why a row was refused, by its `error`; any other error has the fallback. */
export const DRAFT_ERROR_WORDS: Record<string, string> = {
  budget: "The run's model budget cannot cover a draft.",
  revision_stale_base: 'The report changed after this draft was made, so it cannot be applied.',
  report_revision_unsupported: "The draft does not pass the report's checks.",
}
export const DRAFT_ERROR_FALLBACK = 'No draft could be made.'
export const draftErrorWords = (error: string | undefined): string =>
  (error && DRAFT_ERROR_WORDS[error]) || DRAFT_ERROR_FALLBACK

/** A refused Draft a fix, Confirm or Discard click, by its error kind. A kind
 *  with no entry shows the server's own message (GK B (68) R6). */
export const DRAFT_REFUSAL_WORDS: Record<string, string> = {
  revision_draft_run_state: 'Only a finished run can draft a fix.',
  revision_draft_not_run_report: 'This run did not make this report, so it cannot draft for it.',
  revision_draft_limit: 'This run is already drafting, or has made all its drafts.',
  revision_draft_not_found: 'This draft is no longer there.',
  revision_draft_not_drafted: 'This draft was already decided.',
  revision_stale_base: 'The report changed after this draft was made, so it cannot be applied.',
  report_comment_closed: 'This comment is no longer open.',
  report_job_in_flight: 'A report job is running: try again when it ends.',
  project_locked: 'Another user is editing this project: try again when they finish.',
  project_view_only: 'View only: ask the project owner for edit access.',
  task_not_found: 'This run is no longer available to you.',
}
/** A run record's `error` leads with its kind (`project_view_only: …`, backend
 *  `project_write_gate.REFUSAL`); null when it does not. */
export function runErrorKind(error: string | null | undefined): string | null {
  const m = /^([a-z][a-z0-9_]*):\s/.exec(error ?? '')
  return m ? m[1] : null
}
export function draftRefusalWords(kind: string | null | undefined, message: string | null | undefined): string {
  return (kind && DRAFT_REFUSAL_WORDS[kind]) || message || 'That did not go through: try again.'
}
