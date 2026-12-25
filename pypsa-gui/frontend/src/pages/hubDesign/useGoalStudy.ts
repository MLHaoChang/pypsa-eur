// The Guided study's inputs and its start/abort, read in one place: the Goal
// card edits the project's one reliability goal, section 9 (Readiness and run)
// runs the study. Both go through the Expert panel's own
// `buildGoalFreeStudyBody`: the request carries no goal field and the backend
// fills them from the stored goal (W3b-R), so the same study starts wherever
// it is started from.
import { useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { resultsApi } from '../../api/simulation'
import { useUIStore } from '../../store/uiStore'
import { blockerMessage } from '../../utils/blockerMessage'
import { studyTimeNote } from '../../utils/realStarts'
import { buildGoalFreeStudyBody, ehStudyQueryKeys, useDebounced } from '../results/EhReferenceDesignPanel'
import { parseSteps, STEPS_INVALID, STEPS_MAX, stepsHint } from './studySteps'
import { useStudyAbort } from '../../hooks/useStudyAbort'
import { useReliabilityGoal } from '../../hooks/useReliabilityGoal'
import {
  importBlock, useTemplateForm, useHubReadiness, useHubSolverConfig, useHubStudy, useHubTemplate,
} from './useHubData'

// `enabled` false (a project with no goal study, the header's Run) reads nothing.
export function useGoalStudy(enabled = true) {
  const project = useUIStore(s => s.currentProject)
  const qc = useQueryClient()
  const { study, running, isPending: studyPending } = useHubStudy(enabled)
  const { template, isPending: templatePending, isError: templateError,
    refetch: refetchTemplate } = useHubTemplate(enabled)
  const ready = enabled && !studyPending && !templatePending
  const { readiness } = useHubReadiness(template, running, ready)
  const { data: solverConfig } = useHubSolverConfig(enabled)
  const { archetype, goal, isError: goalError } = useReliabilityGoal(enabled)
  const [blocked, setBlocked] = useState<string | null>(null)

  // Until the goal is read, the site type the rules below depend on is not
  // known: no body, so the Run waits rather than guess.
  const templateForm = useTemplateForm(template)
  // "Calculation steps" (template-e2e 09 (a)): the study size, starting at the template's
  // recommendation (blank = the pack's own); edited here, sent as Expert sends it.
  const [stepsEdit, setSteps] = useState<string | null>(null)
  const steps = stepsEdit ?? templateForm.budget
  const stepsValue = parseSteps(steps)
  const stepsInvalid = steps.trim() !== '' && stepsValue === null
  const form = { ...templateForm, budget: steps }
  // A weak-grid study runs on the network's connection limit: none while it is read, and the
  // server's reason where the network fixes none (template-e2e 02, GK B C3).
  const importBlocked = template ? importBlock(archetype, form) : null
  const built = !goal
    ? { body: null, error: goalError ? 'The reliability goal could not be read.' : null }
    : importBlocked !== null ? { body: null, error: importBlocked || null }
      : stepsInvalid ? { body: null, error: STEPS_INVALID }
        : buildGoalFreeStudyBody(archetype, form)
  // The hint: the preview at the settled size against the largest (only when the size is set).
  const hintSize = useDebounced(stepsValue, 400)
  // The note: the template's recommendation, else the pack's own (the blank field's placeholder).
  const recommended = typeof template?.budget_solves === 'number' ? template.budget_solves : null
  const atSize = useHubReadiness(template, running, ready && hintSize !== null,
    { budgetSolves: hintSize ?? undefined })
  const atMax = useHubReadiness(template, running, ready && (hintSize !== null || recommended !== null),
    { budgetSolves: STEPS_MAX })
  const hint = hintSize === null || atSize.isError || atMax.isError ? null
    : stepsHint(hintSize, atSize.readiness, atMax.readiness)
  // Whether the recommendation itself leaves stages out (UX 36): the note then says why, so it never
  // sits beside a hint that seems to contradict it. Read at the recommendation, whatever is typed.
  const atRecommended = useHubReadiness(template, running, ready && recommended !== null,
    { budgetSolves: recommended ?? undefined })
  const recommendedShort = recommended !== null && !atRecommended.isError && !atMax.isError
    && stepsHint(recommended, atRecommended.readiness, atMax.readiness) !== null
  const packSteps = typeof readiness?.budget_solves === 'number' ? readiness.budget_solves : null
  const voll = typeof solverConfig?.voll === 'number' ? solverConfig.voll : null
  const vollMissing = voll != null && !(voll > 0)

  const run = useMutation({
    // `stages` (DC COH 11): the front tile's run, the same body with the front stage added.
    mutationFn: (stages: string[] | void) =>
      resultsApi.startEhStudy(stages ? { ...built.body!, stages } : built.body!),
    onMutate: () => setBlocked(null),
    onSuccess: () => {
      for (const key of ehStudyQueryKeys(project)) void qc.invalidateQueries({ queryKey: key })
    },
    onError: (e: unknown) => setBlocked(blockerMessage(e)),
  })
  const { abort, aborting } = useStudyAbort(project, running)

  return {
    project, study, running, template, templateError, refetchTemplate, readiness,
    // P24-FE re-gate note 2: without the template the study would silently run
    // the default site type's instead of the template's recommended one.
    templateUnknown: templateError && !template,
    voll, vollMissing, built, run, abort, aborting,
    steps: { text: steps, value: stepsValue, set: setSteps, invalid: stepsInvalid, hint, recommended, recommendedShort, packSteps,
      timeNote: studyTimeNote(hintSize !== null && atSize.readiness ? atSize.readiness : readiness) },
    problem: built.error ?? blocked,
  }
}
