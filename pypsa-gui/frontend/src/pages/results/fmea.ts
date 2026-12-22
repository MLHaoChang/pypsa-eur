// FMEA worksheet pure logic (Phase 3 Task 2) — extracted from the tab so the
// merge and the CSV shape are unit-testable without mounting anything.
// The merge only needs a per_mode carrier — /results/copt and the Phase 4
// aggregator /results/fmea_modes both satisfy it.
import { GOAL_CARD_TITLE, GOAL_VOLL_LABEL } from '../hubDesign/cards/goalCardWords'
import { isStudySourced, STUDY_REPRICE } from './fmeaSourceWords'

export interface ModesPayload {
  per_mode: Array<Record<string, unknown>>
  // Criticality is ΔEUE × VoLL × occurrence. With no VoLL the entire ranking
  // is €0/yr, which reads as "these modes cost nothing" rather than "these
  // modes cannot be priced" — the worksheet says which.
  voll_eur_per_mwh?: number | null
  sweep_status?: string | null
  sweep_error?: string | null
  /** Coherence 25: why a sweep left nothing to rank; sent only without rows. */
  no_rows?: string
  /** What to do about it, for someone who may edit. */
  no_rows_next?: string
  /** template-e2e 59: the sweep solves a private copy and never touches the
   *  user's network, so there is no closing re-solve; the backend reports
   *  True with `not_needed (private copy)`. A False can only come from a
   *  record written before that, and the tab renders no note for it. */
  sweep_base_restored?: boolean | null
  sweep_base_restore_status?: string | null
  /** template-e2e 24: `eh_study` when the rows are the last Energy Hub
   *  study's `fmea_top` rows (the ones the report lists), `live` for the
   *  COPT screening of the current network plus the last sweep. */
  source?: 'eh_study' | 'live' | null
  /** When the study that wrote those rows finished (epoch seconds). */
  study_finished_at?: number | null
  /** Whether the network was edited after that study (null: cannot tell). */
  edited_since_study?: boolean | null
  /** Why that is true when no edit is (`linkSweepRule.ts`); absent for an edit. */
  edited_since_study_cause?: string | null
  /** template-e2e 59 (2): whether the project changed after the last finished
   *  sweep started (it runs on a copy, so edits are allowed during it);
   *  null: no finished sweep, or cannot tell. */
  edited_since_sweep?: boolean | null
  edited_since_sweep_cause?: string | null
  /** Links with outage data the class-B sweep did not check (coherence issue 25):
   *  not in service, or on an outage-rate basis that is not accepted. */
  study_left_out?: LinkLeftOut[] | null
  study_basis_refused?: LinkBasisRefused[] | null
  sweep_left_out?: LinkLeftOut[] | null
  sweep_basis_refused?: LinkBasisRefused[] | null
}
export interface LinkLeftOut { name: string; reason: string }
export interface LinkBasisRefused { name: string; basis: string }

const LISTED = 5

/** The links the sweep did not check, a sentence per kind, or null when there are none. The basis
 *  sentence is the backend's `occurrence.not_checked_text`; both tests read the same cases. */
export function linksNotCheckedText(
  leftOut: LinkLeftOut[] | null | undefined, refused: LinkBasisRefused[] | null | undefined,
): string | null {
  const out: string[] = []
  if (leftOut?.length) {
    const items = leftOut.slice(0, LISTED).map(l => `“${l.name}”, ${l.reason}`)
    if (leftOut.length > LISTED) items.push(`and ${leftOut.length - LISTED} more`)
    out.push(`${leftOut.length === 1 ? 'Link' : 'Links'} left out: ${items.join(' · ')}.`)
  }
  if (refused?.length === 1) {
    const [{ name, basis }] = refused
    const why = basis ? `its outage-rate basis is “${basis}”` : 'it has no outage-rate basis'
    out.push(`“${name}” was not checked, because ${why}. Enter its FOR or EFORd instead.`)
  } else if (refused?.length) {
    const names = refused.slice(0, LISTED).map(l => `“${l.name}”`)
    const last = refused.length > LISTED ? `${refused.length - LISTED} more` : names.pop()
    out.push(`${names.join(', ')} and ${last} were not checked, because their outage-rate basis is not FOR or EFORd. `
      + 'Enter their FOR or EFORd instead.')
  }
  return out.length ? out.join(' ') : null
}

/**
 * The worksheet's ranking is meaningless without a VoLL: every criticality
 * is zero and modes with very different ΔEUE tie. Returns the notice to show,
 * or null when the ranking is priced.
 */
export function unpricedRankingWarning(
  modes: ModesPayload | null | undefined,
): string | null {
  if (!modes || !modes.per_mode?.length) return null
  const voll = modes.voll_eur_per_mwh
  if (voll === undefined || voll === null) return null
  if (voll > 0) return null
  return (
    'No Value of Lost Load is set, so every criticality below is €0/yr — ' +
    'the ranking is unpriced, not harmless. Set a VoLL in Solver settings ' +
    '(typical 3 000–10 000 €/MWh) to rank these modes.'
  )
}

// P29 (B3): why a computed row costs €0 — the backend's
// `worksheet.zero_reason`, forwarded on `per_mode`. One text table, read by
// the FMEA tab and the hub's Results card, so the two cannot disagree.
export type ZeroReason = 'no_shortfall' | 'no_outage_data' | 'unpriced' | 'out_of_scope'
export const ZERO_REASON_TEXT: Record<ZeroReason, string> = {
  no_shortfall: 'no shortfall — the site copes without it',
  // P29 gate S-2: also fires for an explicit rate of 0 (the unit never
  // fails), so the text must be true in both cases.
  no_outage_data: 'no outage frequency (outage rate or repair time missing or zero)',
  unpriced: 'no price set for undelivered energy',
  out_of_scope: 'not counted (outside the electricity metric)',
}
/** The text for a row's reason, or null when there is none (or unknown). */
export function zeroReasonText(reason: unknown): string | null {
  return typeof reason === 'string' && Object.prototype.hasOwnProperty.call(ZERO_REASON_TEXT, reason)
    ? ZERO_REASON_TEXT[reason as ZeroReason]
    : null
}

// One worksheet row after the client-side merge. Computed rows come from
// /results/copt and regenerate on every view; manual rows and overlays come
// from the per-project sidecar (GET /api/projects/{name}/worksheet).
export interface WorksheetRow {
  mode_id: string
  component_class: string
  name: string
  failure_class: string
  occurrence_per_year: number
  occurrence_basis: string
  // null = unpriced: the backend had no VOLL to price the mode (#1645).
  // Shown as "Not set", ranked after every priced mode, never as €0.
  severity_eur: number | null
  criticality_eur_per_year: number | null
  delta_eue_mwh?: number
  /** C#14: what the ΔEUE is (e.g. expected_per_year), as the backend sent it. */
  delta_eue_basis?: string
  in_metric_scope: boolean
  mitigability: string
  engine: string
  fidelity: string
  zero_reason?: ZeroReason | null
  // Manual (class-D, expert) rows are fully editable and deletable;
  // computed rows expose ONLY the mitigability cell.
  editable: boolean
}

export interface WorksheetSidecar {
  version: number
  manual_rows: Array<Record<string, unknown>>
  overlays: Record<string, { mitigability?: string; notes?: string }>
}

// Merge: computed rows get their overlay's mitigability re-attached by
// mode_id (that's how annotations survive a re-solve — the overlay outlives
// the regenerated row); manual rows append as editable. One ranking, €/yr
// criticality descending, computed and manual interleaved — the worksheet is
// ONE table, not two (spec §4.2).
// A computed row's € field: a number, or null when the backend sent none.
function eurOrNull(v: unknown): number | null {
  return v === null || v === undefined ? null : Number(v)
}

export function mergeWorksheet(
  copt: ModesPayload | null,
  sidecar: WorksheetSidecar | null,
): WorksheetRow[] {
  const overlays = sidecar?.overlays ?? {}
  const rows: WorksheetRow[] = []
  for (const m of copt?.per_mode ?? []) {
    const r = m as Record<string, unknown>
    const modeId = String(r.mode_id ?? '')
    rows.push({
      mode_id: modeId,
      component_class: String(r.component_class ?? ''),
      name: String(r.name ?? ''),
      failure_class: String(r.failure_class ?? ''),
      occurrence_per_year: Number(r.occurrence_per_year ?? 0),
      occurrence_basis: String(r.occurrence_basis ?? ''),
      severity_eur: eurOrNull(r.severity_eur),
      criticality_eur_per_year: eurOrNull(r.criticality_eur_per_year),
      delta_eue_mwh: typeof r.delta_eue_mwh === 'number' ? r.delta_eue_mwh : undefined,
      delta_eue_basis: typeof r.delta_eue_basis === 'string' ? r.delta_eue_basis : undefined,
      in_metric_scope: r.in_metric_scope !== false,
      mitigability: overlays[modeId]?.mitigability ?? '',
      engine: String(r.engine ?? ''),
      fidelity: String(r.fidelity ?? ''),
      zero_reason: zeroReasonText(r.zero_reason) ? (r.zero_reason as ZeroReason) : undefined,
      editable: false,
    })
  }
  for (const m of sidecar?.manual_rows ?? []) {
    const r = m as Record<string, unknown>
    rows.push({
      mode_id: String(r.mode_id ?? ''),
      component_class: String(r.component_class ?? ''),
      name: String(r.name ?? ''),
      failure_class: String(r.failure_class ?? 'D'),
      occurrence_per_year: Number(r.occurrence_per_year ?? 0),
      occurrence_basis: String(r.occurrence_basis ?? 'expert'),
      severity_eur: eurOrNull(r.severity_eur),
      criticality_eur_per_year: eurOrNull(r.criticality_eur_per_year),
      in_metric_scope: r.in_metric_scope !== false,
      mitigability: String(r.mitigability ?? ''),
      engine: String(r.engine ?? 'expert'),
      fidelity: String(r.fidelity ?? 'expert_judgement'),
      zero_reason: null,
      editable: true,
    })
  }
  // Priced modes by criticality, then the unpriced ones by name: an unpriced
  // mode is never ranked as "least critical". The study's rows keep the
  // order the report lists them in (class B, then class A, each ranked
  // within its class: two engines' criticalities are never one ranking);
  // only manual rows are ranked, after them (template-e2e 24, GK C2).
  if (isStudySourced(copt)) {
    const computed = rows.filter(r => !r.editable)
    const manual = rows.filter(r => r.editable)
    manual.sort(byCriticality)
    return [...computed, ...manual]
  }
  rows.sort(byCriticality)
  return rows
}

function byCriticality(a: WorksheetRow, b: WorksheetRow): number {
  const ca = a.criticality_eur_per_year, cb = b.criticality_eur_per_year
  if (ca === null || cb === null) {
    if (ca !== cb) return ca === null ? 1 : -1
    return a.name.localeCompare(b.name)
  }
  return cb - ca
}

/** The sentence that says why unpriced modes sit last: one wording for the
 *  tab's visible line and the CSV's note row. */
export function unpricedNote(count: number, studyRows = false): string {
  // Study rows keep the study's order (template-e2e 24), so they are not moved last.
  if (studyRows) {
    return `Not priced: ${count} mode${count === 1 ? ' has' : 's have'} no price for undelivered energy.`
  }
  return `Not priced: ${count} mode${count === 1 ? ' is' : 's are'} listed last and left out of the ranking.`
}
// The VOLL input's name where the link lands, in each mode: Solver settings'
// field label (Expert; pinned to SolverSettings.tsx by a parity test) and the
// Goal card's row (Guided). One word per input per place it is edited.
export const SOLVER_VOLL_LABEL = 'Value of Lost Load (VOLL)'
export function setVollText(guided: boolean): string {
  return guided
    ? `Set the ${GOAL_VOLL_LABEL.toLowerCase()} on the ${GOAL_CARD_TITLE} card`
    : `Set the ${SOLVER_VOLL_LABEL} in Solver settings`
}

/** How many rows the backend could not price (no VOLL). */
export function unpricedModeCount(rows: WorksheetRow[]): number {
  return rows.filter(r => r.criticality_eur_per_year === null).length
}

// IEC 60812-shaped column order: identify the mode, then occurrence,
// severity, criticality (THE ranking — no RPN, no AP, decided v2),
// mitigability, provenance last.
export const WORKSHEET_CSV_HEADER = [
  'mode_id', 'failure_class', 'component', 'name',
  'occurrence_per_year', 'occurrence_basis',
  'severity_eur', 'criticality_eur_per_year', 'delta_eue_mwh', 'delta_eue_basis',
  'in_metric_scope', 'mitigability', 'engine', 'fidelity',
]

export function worksheetCsvRows(rows: WorksheetRow[], guided = false, studyRows = false): unknown[][] {
  const out: unknown[][] = rows.map(r => [
    r.mode_id, r.failure_class, r.component_class, r.name,
    r.occurrence_per_year, r.occurrence_basis,
    r.severity_eur ?? '', r.criticality_eur_per_year ?? '', r.delta_eue_mwh ?? '',
    r.delta_eue_basis ?? '',
    r.in_metric_scope, r.mitigability, r.engine, r.fidelity,
  ])
  // The empty € cells say nothing on their own: a closing note row says why.
  const unpriced = unpricedModeCount(rows)
  if (unpriced > 0) {
    out.push([`${unpricedNote(unpriced, studyRows)} ${setVollText(guided)}.`
      + (studyRows ? ` ${STUDY_REPRICE}` : '')])
  }
  return out
}

// Build a contract-valid manual (class-D, expert) row from the add-form's
// three inputs. Criticality is COMPUTED as occurrence × severity — the f×S
// identity holds by construction, the user never types a product.
export function buildManualRow(input: {
  name: string; occurrencePerYear: number; severityEur: number;
  mitigability?: string;
}): Record<string, unknown> {
  const occ = Math.max(input.occurrencePerYear, 0)
  const sev = Math.max(input.severityEur, 0)
  return {
    mode_id: `manual:${input.name.trim().replace(/\s+/g, '_').toLowerCase()}`,
    component_class: 'Network',
    name: input.name.trim(),
    failure_class: 'D',
    occurrence_per_year: occ,
    occurrence_basis: 'expert',
    severity_eur: sev,
    criticality_eur_per_year: occ * sev,
    in_metric_scope: false,
    mitigability: input.mitigability ?? null,
    engine: 'expert',
    fidelity: 'expert_judgement',
  }
}

/** The one label for the annualised criticality column, in the FMEA tab and the EH panel. */
export const CRITICALITY_PER_YEAR_LABEL = 'Criticality €/yr'
