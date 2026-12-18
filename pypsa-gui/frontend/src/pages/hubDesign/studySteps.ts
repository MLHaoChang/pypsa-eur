// Guided section 9's "Calculation steps" (template-e2e 09 (a)): the study size
// the Expert panel calls "Budget (LP solves)", in the Guided words of the
// running line. The value and its 1–120 range are the same as Expert's.
import type { EhReadiness } from '../../api/simulation'

export const STEPS_MIN = 1
export const STEPS_MAX = 120
export const STEPS_INVALID = `Calculation steps: a whole number from ${STEPS_MIN} to ${STEPS_MAX}.`

/** The typed size as a number, or null when it is blank or not a whole number in range. */
export function parseSteps(text: string): number | null {
  if (!/^\s*\d+\s*$/.test(text)) return null
  const v = Number(text)
  return v >= STEPS_MIN && v <= STEPS_MAX ? v : null
}

/** What a study stage does, as the hint names it: what is left out, never a stage id. */
export const STAGE_DOES: Record<string, string> = {
  frontier: 'maps cost against reliability',
  front: 'maps cost against reliability',
  mc_certify: 'checks reliability over many sampled years',
  fmea_top: 'ranks the top risks',
  redundancy: 'compares the spare-equipment options',
  levers: 'compares the design options',
  dtc_stress: 'sizes running without the grid',
  dtc_planning: 'sizes running without the grid',
}

/** The hint under the field: null unless the size cuts a stage short. `atSize` is the preview at
 *  the chosen size, `atMax` at the largest; a stage is cut short when it gets fewer steps at the
 *  size than at the largest, or is skipped for want of steps. */
export function stepsHint(size: number, atSize: EhReadiness | null, atMax: EhReadiness | null): string | null {
  if (!atSize || !atMax) return null
  const full = new Map(atMax.stages.map(r => [r.stage, r]))
  const short: string[] = []
  for (const r of atSize.stages) {
    const m = full.get(r.stage)
    if (!m || m.prediction !== 'run' || !(r.stage in STAGE_DOES)) continue
    const skipped = r.prediction === 'skipped_budget' || r.prediction === 'may_skip_budget'
    if (skipped || (r.prediction === 'run' && r.solves < m.solves)) short.push(STAGE_DOES[r.stage])
  }
  const what = [...new Set(short)]
  if (what.length === 0 || atMax.estimated_solves <= size) return null
  const list = what.length === 1 ? what[0] : `${what.slice(0, -1).join(', ')} or ${what[what.length - 1]}`
  const all = atMax.estimated_solves < STEPS_MAX
    ? `${atMax.estimated_solves} steps runs every stage.` : `The largest size, ${STEPS_MAX} steps, runs the most.`
  return `At ${size} steps, the study stops before it ${list}. ${all}`
}
