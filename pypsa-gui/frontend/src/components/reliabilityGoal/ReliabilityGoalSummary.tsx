// The reliability goal, read-only, where a Results study runs (W3b-R): the
// values the study will use, then a "›" link to the one editor (Guided's Goal
// card, Expert's Solver settings) and, where the study reads it, to the site
// type. The study sends none of these: the backend fills them from the goal.
import type { GoalValue } from '../../api/flow'
import { openReliabilityGoal, openSiteType } from '../../layout/flowNavigation'
import { Fragment } from 'react'
import {
  ASSUMED_GOAL_SOURCE, assumedLole, GOAL_DEFAULT_KEY, goalIsDefault, firstLook, goalWords, MAX_GOAL_DRAWS, MAX_STUDY_DRAWS, MIN_FIRST_LOOK, useReliabilityGoal,
} from '../../hooks/useReliabilityGoal'
import { AssumedChip, AssumedOnlyKey } from '../AssumedChip'
import { siteTypeShort } from './SiteTypeSelect'

export const NO_GOAL = 'No reliability goal set.'
/** A stored 0 h/yr is a valid goal (the EH study certifies against it), but a
 *  loop searches for the margin that meets a shortfall above zero. */
export const ZERO_TARGET = 'The loop needs an allowed shortfall above 0 h/yr.'

export type GoalItem = 'target' | 'ens' | 'draws' | 'mc_budget' | 'site'

/** The sequential MC's stopping rule (`mc_adequacy`'s default `cov_target`). */
export const MC_COV_TARGET = 0.05

// 0.05 → "5", never "5.000000000000001".
const pct = (v: number): string => (v * 100).toLocaleString('en-GB', { maximumFractionDigits: 2 })
/** When a study stops drawing; the spread only counts without a goal. */
const decidedWhen = (cov: number): string =>
  `it is clear whether the goal is met (without a goal: until the estimate's spread is under ${pct(cov)} %)`

// A default carries no words: its part gets the shared "Assumed" chip.
const sourceNote = (f: GoalValue<unknown>): string => (f.source === 'template' ? ' (template)' : '')

/** True when the goal has an allowed shortfall a loop can search against. */
export function hasTarget(target: number | null): target is number {
  return target != null && Number.isFinite(target) && target > 0
}

export function ReliabilityGoalSummary({ items, testId, requireTarget = false, mcBudget = null, appliedTarget = null, ranDraws = null }: {
  items: GoalItem[]
  testId: string
  /** `mc_budget` only: the last run's own batching (`result.draws`), read
   *  instead of the defaults when a run carries it. */
  mcBudget?: { first_batch: number; max: number; cov_target: number } | null
  /** A study that cannot run without a shortfall target (the loops): with
   *  none (or 0), say so and link to where it is set instead of the values.
   *  A goal that could not be read falls through to "could not be read". */
  requireTarget?: boolean
  /** The goal a verdict was judged against (`certification.target`): when
   *  nobody set one and the site type gives none, it is shown as assumed,
   *  never "not set" beside a pass. */
  appliedTarget?: number | null
  /** The draws the last run used (`certification.n_samples`): the goal's
   *  draws are only its first batch, so name both. */
  ranDraws?: number | null
}) {
  const { goal, target, isPending, isError } = useReliabilityGoal()
  const link = 'text-link underline underline-offset-2'
  if (requireTarget && goal && !hasTarget(target)) {
    return (
      <div data-testid={testId} className="flex flex-wrap items-center gap-x-2 text-[10px]">
        <span data-testid={`${testId}-no-goal`} className="text-warn">
          {target === 0 ? ZERO_TARGET : NO_GOAL}</span>
        <button type="button" data-testid={`${testId}-set`} className={link}
          onClick={openReliabilityGoal}>Set it in Scenarios &amp; optimisation ›</button>
      </div>
    )
  }
  // The same words the editor shows in both modes (`goalWords`).
  // Each part with whether it is a default (an "Assumed" chip follows it).
  const parts: { text: string; assumed: boolean }[] = []
  const push = (text: string, assumed = false) => parts.push({ text, assumed })
  // A goal nobody set reads the site type's, marked with the shared chip.
  const assumed = items.includes('target') && goal?.target_lole_h.value == null
    ? assumedLole(goal) ?? (appliedTarget != null && Number.isFinite(appliedTarget) ? appliedTarget : null) : null
  if (goal) {
    for (const it of items) {
      if (it === 'target') push(`allowed shortfall ${assumed != null ? `${assumed} h/yr`
        : goalWords(goal, 'target_lole_h')}`)
      else if (it === 'ens') push(`ENS target ${goalWords(goal, 'ens_cap_permyriad')}`,
        goalIsDefault(goal, 'ens_cap_permyriad'))
      else if (it === 'draws') push(ranDraws != null && ranDraws !== goal.mc_draws.value
        ? `${ranDraws.toLocaleString('en-GB')} draws in the last run · first look at ${firstLook(goal.mc_draws.value ?? MIN_FIRST_LOOK).toLocaleString('en-GB')} draws`
        : `first look at ${firstLook(goal.mc_draws.value ?? MIN_FIRST_LOOK).toLocaleString('en-GB')} draws`, goalIsDefault(goal, 'mc_draws'))
      // The studies draw until the goal is decided (E4-32): the goal's draws
      // are the first look, not the whole run.
      else if (it === 'mc_budget') push(mcBudget && mcBudget.max <= MAX_GOAL_DRAWS
        // A run from before E4-32 stopped on the estimate's spread.
        ? `MC draws ${mcBudget.first_batch.toLocaleString('en-GB')} first, then more until the estimate's `
          + `spread is under ${pct(mcBudget.cov_target)} %, up to ${mcBudget.max.toLocaleString('en-GB')}`
        : mcBudget
        ? `first look at ${firstLook(mcBudget.first_batch).toLocaleString('en-GB')} draws, then more until ${decidedWhen(mcBudget.cov_target)}, `
          + `up to ${mcBudget.max.toLocaleString('en-GB')}`
        : `first look at ${firstLook(goal.mc_draws.value ?? MIN_FIRST_LOOK).toLocaleString('en-GB')} draws, then more until ${decidedWhen(MC_COV_TARGET)}, `
          + `up to ${MAX_STUDY_DRAWS.toLocaleString('en-GB')}`, !mcBudget && goalIsDefault(goal, 'mc_draws'))
      else {
        push(`grid connection: ${siteTypeShort(goal.site_archetype.value)}${sourceNote(goal.site_archetype)}`,
          goalIsDefault(goal, 'site_archetype'))
      }
    }
  }
  // Inline text, not a wrapping flex row: a long row wraps inside its words
  // and each link follows the values on the same line, as its own element.
  const inlineLink = `${link} ml-2 whitespace-nowrap`
  return (
    <p data-testid={testId} className="text-[10px] text-muted">
      <span className="font-semibold">Reliability goal:</span>{' '}
      <span data-testid={`${testId}-values`} className={goal ? 'font-mono' : undefined}>
        {goal ? parts.map((p, i) => (
          <Fragment key={i}>
            {i > 0 && ' · '}{p.text}
            {p.assumed && (
              <>{' '}<span className="font-sans"><AssumedChip bare testId={`${testId}-default-${i}`} /></span></>
            )}
          </Fragment>
        )) : isError ? 'could not be read' : '…'}
      </span>
      {assumed != null && (
        <>{' '}<AssumedChip source={ASSUMED_GOAL_SOURCE} testId={`${testId}-assumed`} /></>
      )}
      <button type="button" data-testid={`${testId}-change`} className={inlineLink}
        onClick={openReliabilityGoal}>Change in Scenarios &amp; optimisation ›</button>
      {items.includes('site') && (
        <button type="button" data-testid={`${testId}-site`} className={inlineLink}
          onClick={openSiteType}>Site type in Connection &amp; grid ›</button>
      )}
      {parts.some(p => p.assumed) && (
        <AssumedOnlyKey words={GOAL_DEFAULT_KEY} testId={`${testId}-key`} />
      )}
    </p>
  )
}
