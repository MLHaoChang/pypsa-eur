// DC COH 11: the Guided front tile starts the Guided study with its opt-in
// front stage (GK A (54) plan GO, option A). The stage list and what the run
// would leave out are read off readiness, the runner's own budget rule; no
// stage rule is restated here.
import type { EhPipelineStage, EhReadiness } from '../../api/simulation'
import { STAGE_DOES } from './studySteps'

/** The pack's default stages (readiness rows that are requested), then the front once. */
export function frontRunStages(defaults: EhReadiness | null): string[] | null {
  if (!defaults) return null
  const stages = defaults.stages.filter(r => r.prediction !== 'not_requested').map(r => r.stage)
  return stages.includes('front') ? stages : [...stages, 'front']
}

/** What the stored study ran that a run with the front would leave out (GK A condition 1), in the
 *  words the steps hint uses; empty when nothing is lost or either side is unknown. */
export function frontRunLoss(stored: readonly EhPipelineStage[] | null | undefined,
  preview: EhReadiness | null): string[] {
  if (!stored || !preview) return []
  const next = new Map(preview.stages.map(r => [r.stage, r.prediction]))
  const lost = stored
    .filter(s => s.status === 'run' && s.stage !== 'front' && next.get(s.stage) !== 'run')
    .map(s => STAGE_DOES[s.stage] ?? null)
    .filter((w): w is string => w !== null)
  return [...new Set(lost)]
}

/** Why the front would not run, from its own preview row; null when it would. */
export function frontRunBlocked(preview: EhReadiness | null): string | null {
  const row = preview?.stages.find(r => r.stage === 'front')
  if (!row || row.prediction === 'run') return null
  const reason = row.reason?.trim().replace(/[.:]+$/, '')
  return reason ? `The front cannot run: ${reason}.` : 'The front cannot run at this study size.'
}

/** "A, B or C": the loss line's list. */
export function listWords(words: readonly string[]): string {
  return words.length <= 1 ? (words[0] ?? '') : `${words.slice(0, -1).join(', ')} and ${words[words.length - 1]}`
}
