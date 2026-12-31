// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { useCallback, useLayoutEffect, useRef } from 'react'
import { TextLink } from '../ui/Button'
import type { SavedStateProps, SaveState } from '../ui/contracts'

function word(save: SaveState): string {
  switch (save.state) {
    case 'saved': return 'Saved'
    case 'saving': return 'Saving'
    case 'viewOnly': return 'View only'
    case 'unknown': return 'Not known if saved'
    case 'unsaved':
    case 'refused':
    case 'interrupted': return 'Not saved'
  }
}

/** Why the work is not saved, or not known to be. Only this is read out: an autosave every few minutes is not. */
function fault(save: SaveState | null): string | null {
  if (save?.state === 'refused') return save.sentence
  if (save?.state === 'interrupted') return `The server did not answer.${save.again ? ' Trying again.' : ''}`
  if (save?.state === 'unknown' && !save.otherProject) return 'The server does not answer. Keep this page open until it says “Saved”.'
  return null
}

/** "Save". When it goes away it hands the keyboard focus on, or the focus would be lost. */
function SaveLink({ onSave, focusNext }: { onSave: () => void; focusNext: () => void }) {
  const place = useRef<HTMLSpanElement>(null)
  useLayoutEffect(() => {
    const here = place.current
    return () => { if (here?.contains(document.activeElement)) focusNext() }
  }, [focusNext])
  return <span className="contents" ref={place}><TextLink label="Save" onClick={onSave} /></span>
}

/** Whether the work is saved, why not, and "Save" while there is something to save. */
export function SavedState({ save, onOpenVersions, onSave }: SavedStateProps) {
  const state = useRef<HTMLButtonElement>(null)
  const focusState = useCallback(() => state.current?.focus(), [])
  const why = fault(save)
  return (
    <div className="flex flex-wrap items-center gap-x-3">
      <button
        className="ui-focus relative min-h-ui-control cursor-pointer rounded-ui text-ui-small text-ink-600 underline underline-offset-3"
        onClick={onOpenVersions}
        ref={state}
        type="button"
      >
        {save ? <>{word(save)}<span className="sr-only">, versions</span></> : 'Versions'}
      </button>
      {onSave && <SaveLink focusNext={focusState} onSave={onSave} />}
      {/* Always there: a live region that arrives together with its text is often not read. */}
      <p className="max-w-ui-steps text-ui-small font-semibold text-attention" role="status">{why}</p>
    </div>
  )
}
