// One set of reliability verdict words for Guided and Expert (asset-
// investment walkthrough 2026-11-17; EXPERT-GUIDED-1).
/** The reliability check's verdict in words, one set for Guided's headline and
 *  Expert's Reliability badge (EXPERT-GUIDED-1). */
export function verdictWord(verdict: string): string {
  if (verdict === 'pass') return 'Reliability goal reached'
  if (verdict === 'inconclusive') return 'Reliability goal not decided'
  return 'Reliability goal not reached'
}
