import { useEffect, useRef, useState } from 'react'
import type { Load } from '../../../api/types'
import { Button } from '../../../ui/Button'
import { Dialog } from '../../../ui/Dialog'
import { Field } from '../../../ui/Field'
import { useStepDraft } from '../shell/stepDraft'
import { loadFields as f } from '../../../texts/fields/load'
import { guidedLoadText as t } from '../../../texts/pages/guidedLoad'

export type LoadRenameRequest = Pick<Load, 'name' | 'bus'>

export function LoadPanel({ load, readOnly, onClose, onUpdate, onRemove, verifyCurrent, dependencyInfo }: {
  load: Load
  readOnly: boolean
  onClose: () => void
  /** The caller sends this only after verifying active project, actor and current load snapshot. */
  verifyCurrent: (snapshot: Load) => boolean
  onUpdate: (currentName: string, request: LoadRenameRequest) => void | Promise<void>
  onRemove: (name: string) => void | Promise<void>
  dependencyInfo?: { dependents: readonly string[] } | null
}) {
  const [name, setName] = useStepDraft(`load.${load.name}.name`, load.name)
  const [confirming, setConfirming] = useState(false)
  const [busy, setBusy] = useState(false)
  const [fault, setFault] = useState<string>()
  const keepRef = useRef<HTMLButtonElement>(null)
  const disabled = readOnly || busy
  useEffect(() => { if (confirming) keepRef.current?.focus() }, [confirming])
  const save = async () => {
    if (disabled || !name.trim() || name.trim() === load.name) return
    setBusy(true); setFault(undefined)
    try {
      if (!verifyCurrent(load)) throw new Error(t.stale)
      await onUpdate(load.name, { name: name.trim(), bus: load.bus })
    } catch (error) { setFault(error instanceof Error ? error.message : t.saveFailed) }
    finally { setBusy(false) }
  }
  const remove = async () => {
    if (disabled) return
    setBusy(true); setFault(undefined)
    try {
      if (!verifyCurrent(load)) throw new Error(t.stale)
      await onRemove(load.name)
      setConfirming(false)
    } catch (error) { setFault(error instanceof Error ? error.message : t.removeFailed) }
    finally { setBusy(false) }
  }
  const dependencyCopy = dependencyInfo
    ? dependencyInfo.dependents.length ? t.knownDependents(dependencyInfo.dependents) : t.noKnownDependents
    : t.dependenciesUnavailable
  return <section aria-label={load.name} className="grid gap-3">
    <header className="flex items-center justify-between gap-3">
      <h2 className="text-ui font-semibold">{load.name}</h2>
      <Button label={f.close} onClick={onClose} />
    </header>
    <p>{f.nativeLoad}</p>
    <Field id="guided-load-name" label={f.name} value={name} input={{ type: 'text' }} readOnly={disabled ? (readOnly ? t.viewOnly : t.pending) : undefined} onChange={setName} />
    <p>{f.bus}: {load.bus}</p>
    <p>{f.peakLoad(load.p_set_peak)}</p>
    <p role="note">{t.criticalUnavailable}</p>
    <p role="note">{t.waitUnavailable}</p>
    {readOnly && <p role="status">{t.viewOnly}</p>}
    {fault && <p role="alert">{fault}</p>}
    <div className="flex gap-2">
      <Button label={f.saveName} disabled={disabled || !name.trim() || name.trim() === load.name ? (readOnly ? t.viewOnly : t.noNameChange) : undefined} onClick={() => { void save() }} />
      <Button label={f.remove} disabled={disabled ? (readOnly ? t.viewOnly : t.pending) : undefined} onClick={() => setConfirming(true)} />
    </div>
    <Dialog title={f.remove} open={confirming} onClose={() => { if (!busy) setConfirming(false) }}>
      <p>{t.removalQuestion(load.name)}</p>
      <p>{dependencyCopy}</p>
      {fault && <p role="alert">{fault}</p>}
      <div className="flex justify-end gap-2">
        <button ref={keepRef} type="button" disabled={busy} onClick={() => setConfirming(false)}>{f.cancel}</button>
        <Button label={f.remove} disabled={busy ? t.pending : undefined} onClick={() => { void remove() }} />
      </div>
    </Dialog>
  </section>
}
