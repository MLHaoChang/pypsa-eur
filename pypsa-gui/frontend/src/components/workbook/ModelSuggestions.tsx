// The model preview's suggestions (project-io 05 S2): each one reads
// "<target>: <parameter> <current> → <proposed>", then one muted "why · source ·
// confidence" line. An applicable row has one Accept toggle (Skip by default); an
// advice-only row has none. "Accept all" waits until every row is shown.
import { useState } from 'react'
import type { ModelSuggestion } from '../../api/modelImport'
import { Fold, Section } from './WorkbookReport'
import { SHOWN_AT_FIRST, assumedValue, parameterWord } from './workbookWords'
import { ADVICE_ONLY, CONFIDENCE_WORDS } from './modelImportWords'

const TOGGLE = 'shrink-0 px-2 py-0.5 rounded border border-border text-[11px] text-text hover:bg-border/30 disabled:opacity-40'
// A pressed toggle reads as pressed without its label: the app's accent border and ink (UX 46).
const PRESSED = 'shrink-0 px-2 py-0.5 rounded border border-accent text-[11px] text-accent hover:bg-border/30 disabled:opacity-40'
const FOLDED_REASON = 'Show all the suggestions first'
const shownValue = (parameter: string, v: unknown) => (v === null || v === undefined ? 'not set' : assumedValue(parameter, v))

export function ModelSuggestions({ title, suggestions, accepted, onChange, disabled }: {
  title: string
  suggestions: ModelSuggestion[]
  accepted: string[]
  onChange: (accepted: string[]) => void
  disabled?: boolean
}) {
  const [allShown, setAllShown] = useState(false)
  if (suggestions.length === 0) return null
  const applicable = suggestions.filter(s => s.applicable).map(s => s.id)
  const folded = suggestions.length > SHOWN_AT_FIRST && !allShown
  const toggle = (id: string) => onChange(accepted.includes(id) ? accepted.filter(a => a !== id) : [...accepted, id])
  return (
    <Section title={`${title} (${suggestions.length})`} testId="model-suggestions">
      <Fold items={suggestions} testId="model-suggestions-list" onOpenChange={setAllShown}
        row={s => {
          const on = accepted.includes(s.id)
          return (
            <div className="flex items-start gap-2 py-0.5" data-testid="model-suggestion-row">
              <div className="flex-1 min-w-0">
                <div className="text-text">
                  {s.target}: {parameterWord(s.parameter)} {shownValue(s.parameter, s.current)} → {shownValue(s.parameter, s.proposed)}
                </div>
                <div className="text-muted">{[s.why, s.source, CONFIDENCE_WORDS[s.confidence]].filter(Boolean).join(' · ')}</div>
                {!s.applicable && <div className="text-muted">{ADVICE_ONLY}</div>}
              </div>
              {s.applicable && (
                <button type="button" className={on ? PRESSED : TOGGLE} aria-pressed={on} data-testid="model-suggestion-toggle"
                  disabled={disabled} onClick={() => toggle(s.id)}>
                  {on ? '✓ Accepted' : 'Accept'}
                </button>
              )}
            </div>
          )
        }} />
      {applicable.length > 1 && (
        <div className="flex items-center gap-2">
          <button type="button" className={TOGGLE} data-testid="model-suggestions-accept-all"
            disabled={disabled || folded || applicable.every(id => accepted.includes(id))}
            aria-describedby={folded ? 'model-suggestions-accept-all-why' : undefined}
            onClick={() => onChange(applicable)}>
            Accept all
          </button>
          {folded && <span id="model-suggestions-accept-all-why" className="text-muted" data-testid="model-suggestions-accept-all-why">{FOLDED_REASON}</span>}
        </div>
      )}
    </Section>
  )
}
