import { isAxiosError } from 'axios'

/** When the server gives no reason in plain words: what the diagram needs. */
export const DIAGRAM_NEEDS_WORDS = 'The diagram needs one bus marked as critical, and every other critical load on the bus that supplies it. '
  + 'Select the bus on the map and tick “Critical bus” in its properties.'

/** Why this network has no reliability diagram, and what to do (`rbd.NoDiagram`). */
export function noDiagramWords(err: unknown): string {
  const d = isAxiosError(err) ? err.response?.data?.detail : undefined
  return d && typeof d === 'object' && typeof d.plain === 'string' && d.plain ? d.plain : DIAGRAM_NEEDS_WORDS
}
