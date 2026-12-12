// The model-file import preview's words (project-io 04, RAW-NAMES-1): plain names
// only; the same headings the glossary defines (CONTEXT.md "Import preview").
import type { HEADINGS } from './workbookWords'

export const MODEL_HEADINGS: Record<keyof typeof HEADINGS, string> = {
  holds: 'What it holds',
  unmapped: 'Not carried',
  assumed: 'Assumed',
  warnings: 'Warnings',
  suggestions: 'Suggestions',
  rederived: 'Costs worked out again',
  notCarried: 'Not carried',
}

export const CONFIDENCE_WORDS = { high: 'high confidence', medium: 'medium confidence', low: 'low confidence' } as const
export const ADVICE_ONLY = 'Advice only: change it after the project is created.'
const suggestions = (n: number) => (n === 1 ? '1 suggestion' : `${n} suggestions`)
/** The line beside Create project. */
export const willApply = (n: number) => (n === 0 ? 'No suggestions will be applied' : `${suggestions(n)} will be applied`)
/** The success toast once accepted suggestions were applied. */
export const createdToast = (name: string, applied: number) =>
  (applied > 0 ? `Created and opened ‘${name}’ · ${suggestions(applied)} applied` : `Created and opened ‘${name}’`)
