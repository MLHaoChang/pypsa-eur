// The campus study's settings while they are being edited. They are split over
// two sections (the grid connection in 3, the study's own settings in 8) and
// only saved when a run starts, so both panels read and write this draft. A
// project with no draft shows the last run's settings (or the defaults).
import { create } from 'zustand'
import type { CampusSettings } from '../api/campusElectrical'

/** The assumptions behind the cable and switchgear ratings: each above 0 and at most `max`, with the value the
 *  study suggests (`campus_electrical_service.DEFAULTS`). */
export const RATING_FIELDS = [
  { key: 'cable_voltage_drop_pct', label: 'Voltage drop allowed along a cable (%)', suggested: 3, max: 100 },
  { key: 'cable_load_pf', label: 'Load power factor for the voltage drop', suggested: 0.95, max: 1 },
  { key: 'fault_duration_s', label: 'Fault duration (s)', suggested: 1, max: 5 },
  { key: 'switchgear_rated_duration_s', label: 'Rated short-time duration of the switchgear (s)', suggested: 1, max: 5 },
  { key: 'breaking_current_factor', label: 'Breaking-current factor', suggested: 1, max: 1 },
  { key: 'fault_heat_factor', label: 'Heat factor of the fault current', suggested: 1, max: 1 },
] as const
export type RatingKey = (typeof RATING_FIELDS)[number]['key']

/** What the panels edit: numbers as the user typed them. */
export interface CampusDraft {
  k: string
  pf: string
  profile: string
  margin: string
  n1: boolean
  invest: boolean
  byOperator: boolean
  tapsByOperator: boolean
  /** Usable share of a library cable's rated current, in percent. */
  cableShare: string
  ratings: Record<RatingKey, string>
}

const ratingsOf = <T,>(value: (f: (typeof RATING_FIELDS)[number]) => T) =>
  Object.fromEntries(RATING_FIELDS.map(f => [f.key, value(f)])) as Record<RatingKey, T>

/** Every rating assumption at the value the study suggests. */
export const SUGGESTED_RATINGS = ratingsOf(f => String(f.suggested))

export function draftFromSettings(s: CampusSettings): CampusDraft {
  return {
    k: String(s.k), pf: s.pf == null ? '' : String(s.pf), profile: s.profile,
    margin: String(Math.round(s.margin * 100)), n1: s.n_minus_1, invest: s.invest ?? true,
    // A run saved before these settings existed has neither: the defaults.
    byOperator: s.pcc_switchgear_by_operator ?? false, tapsByOperator: s.pcc_tap_control === 'grid_operator',
    cableShare: String(Math.round((s.cable_derating ?? 0.8) * 1000) / 10),
    ratings: ratingsOf(f => String(s[f.key] ?? f.suggested)),
  }
}

export function settingsFromDraft(d: CampusDraft): CampusSettings {
  return {
    k: Number(d.k), pf: d.pf.trim() === '' ? null : Number(d.pf), profile: d.profile, margin: Number(d.margin) / 100,
    n_minus_1: d.n1, invest: d.invest, pcc_switchgear_by_operator: d.byOperator,
    pcc_tap_control: d.tapsByOperator ? 'grid_operator' : 'campus', cable_derating: Number(d.cableShare) / 100,
    ...ratingsOf(f => Number(d.ratings[f.key])),
  }
}

/** What is wrong with the draft's usable cable current, or null. */
export function cableShareError(d: CampusDraft): string | null {
  const share = Number(d.cableShare)            // empty reads 0
  return share > 0 && share <= 100 ? null : 'Usable cable current must be above 0 and at most 100 %.'
}

/** What is wrong with the draft's rating assumptions, a sentence per field, or null. */
export function ratingErrors(d: CampusDraft): Partial<Record<RatingKey, string>> | null {
  const bad = RATING_FIELDS.filter(f => !(Number(d.ratings[f.key]) > 0 && Number(d.ratings[f.key]) <= f.max))
  return bad.length === 0 ? null
    : Object.fromEntries(bad.map(f => [f.key, `${f.label.replace(/ \(.+\)$/, '')} must be above 0 and at most ${f.max}.`]))
}

interface DraftStore {
  drafts: Record<string, CampusDraft>
  patch: (project: string, base: CampusDraft, p: Partial<CampusDraft>) => void
}

export const useCampusSettingsDraft = create<DraftStore>(set => ({
  drafts: {},
  patch: (project, base, p) => set(s => ({ drafts: { ...s.drafts, [project]: { ...(s.drafts[project] ?? base), ...p } } })),
}))

/** The draft of a project, falling back to `base` (the last run's settings). */
export function useCampusDraft(project: string, base: CampusSettings) {
  const stored = useCampusSettingsDraft(s => s.drafts[project])
  const patchStore = useCampusSettingsDraft(s => s.patch)
  const baseDraft = draftFromSettings(base)
  const draft = stored ?? baseDraft
  return { draft, patch: (p: Partial<CampusDraft>) => patchStore(project, baseDraft, p) }
}

/** A run whose request got no answer: what was asked, and why. */
export interface LostRun { settings: CampusSettings; why: string }

interface RunNoticeStore {
  notices: Record<string, { lost: LostRun | null; outcome: string | null }>
  set: (project: string, p: Partial<{ lost: LostRun | null; outcome: string | null }>) => void
}

/** What the study says about a run it lost track of. Shared by the panels the
 *  study is split over, so the settings and the results tell the same story. */
export const useCampusRunNotice = create<RunNoticeStore>(set => ({
  notices: {},
  set: (project, p) => set(s => ({
    notices: { ...s.notices, [project]: { ...(s.notices[project] ?? { lost: null, outcome: null }), ...p } },
  })),
}))
