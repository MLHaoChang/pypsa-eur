import { useProjectFlow } from './useProjectFlow'

/** The header's sentence then, in place of "… results are older than the inputs." */
export const RULES_CHANGED_SENTENCE = 'The app now solves this project more accurately. Run it again.'

/** Whether the optimisation is out of date only because the app now solves the project more accurately
 *  (`results.only_rules_changed`): nobody edited an input. */
export function useOnlyRulesChanged(): boolean {
  const { flow } = useProjectFlow()
  return !!flow?.sections?.find(s => s.section === 'results')?.only_rules_changed
}
