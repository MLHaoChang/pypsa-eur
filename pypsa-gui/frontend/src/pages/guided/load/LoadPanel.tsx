import { useState } from 'react'
import type { Load } from '../../../api/types'
import { useStepDraft } from '../shell/stepDraft'
import { loadFields as f } from '../../../texts/fields/load'
import { guidedLoadText as t } from '../../../texts/pages/guidedLoad'

export function LoadPanel({ load, readOnly, onClose, onUpdate, onRemove }: {
  load: Load
  readOnly: boolean
  onClose: () => void
  onUpdate: (currentName: string, patch: Partial<Load>) => void | Promise<void>
  onRemove: (name: string) => void | Promise<void>
}) {
  const [name, setName] = useStepDraft(`load.${load.name}.name`, load.name)
  const [confirming, setConfirming] = useState(false)
  const [busy, setBusy] = useState(false)
  const [fault, setFault] = useState<string>()
  const disabled = readOnly || busy
  const save = async () => {
    if (disabled || !name.trim() || name.trim() === load.name) return
    setBusy(true); setFault(undefined)
    try { await onUpdate(load.name, { name: name.trim() }) }
    catch (error) { setFault(error instanceof Error ? error.message : 'Could not save this load.') }
    finally { setBusy(false) }
  }
  const remove = async () => {
    if (disabled) return
    setBusy(true); setFault(undefined)
    try { await onRemove(load.name); setConfirming(false) }
    catch (error) { setFault(error instanceof Error ? error.message : 'Could not remove this load.') }
    finally { setBusy(false) }
  }
  return <section aria-label={load.name} className="grid gap-3">
    <header className="flex items-center justify-between gap-3">
      <h2 className="text-ui font-semibold">{load.name}</h2>
      <button type="button" onClick={onClose}>Close</button>
    </header>
    <p>{f.nativeLoad}</p>
    <label className="grid gap-1">{f.name}
      <input aria-label={f.name} readOnly={disabled} value={name} onChange={event => setName(event.target.value)} />
    </label>
    <p>{f.bus}: {load.bus}</p>
    <p>{f.mw(load.p_set)}</p>
    <p role="note">{t.criticalUnavailable}</p>
    <p role="note">{t.waitUnavailable}</p>
    {readOnly && <p role="status">{t.viewOnly}</p>}
    {fault && <p role="alert">{fault}</p>}
    <div className="flex gap-2">
      <button type="button" disabled={disabled || !name.trim() || name.trim() === load.name} onClick={() => { void save() }}>{f.saveName}</button>
      <button type="button" disabled={disabled} onClick={() => setConfirming(true)}>{f.remove}</button>
    </div>
    {confirming && <div role="alertdialog" aria-label={f.remove}>
      <p>{t.removalQuestion(load.name)}</p>
      <button type="button" disabled={disabled} onClick={() => setConfirming(false)}>{f.cancel}</button>
      <button type="button" disabled={disabled} onClick={() => { void remove() }}>{f.remove}</button>
    </div>}
  </section>
}
