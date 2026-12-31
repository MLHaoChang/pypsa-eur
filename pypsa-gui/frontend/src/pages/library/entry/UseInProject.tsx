// SPDX-License-Identifier: MIT
import { useEffect, useRef, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import type { EditReceipt } from '../../../components/EditCard'
import {
  libraryReferencesApi, type Confirmation, type ReferenceApplied, type ReferenceApplyArgs, type ReferenceDetail, type ReferencePreview,
} from '../../../api/libraryReferences'
import { networkApi } from '../../../api/network'
import { useUIStore } from '../../../store/uiStore'
import { libraryEntryText as w } from '../../../texts/pages/libraryEntry'
import { Button, MainButton } from '../../../ui/Button'
import { CheckBox } from '../../../ui/Choice'
import { Dialog } from '../../../ui/Dialog'
import { Field } from '../../../ui/Field'
import { nk } from '../../../utils/queryKeys'
import { refusal, stalePreview, unavailable, writeReason } from './entryApi'

export interface ApplyTargets {
  onApplied?: (projectId: string, result: ReferenceApplied) => void
  /** The project change owner must verify this receipt is still the top undo step. */
  undoReceipt?: (projectId: string, receipt: EditReceipt) => Promise<void>
}

interface UseProps extends ApplyTargets {
  projectId: string
  unitId?: string
  reference: NonNullable<ReferenceDetail['reference']>
  target: ReferenceApplyArgs['component_class']
}

interface PreviewSnapshot {
  revision: number
  args: ReferenceApplyArgs
  data: ReferencePreview
}

const roots = { Generator: 'generators', Link: 'links' } as const

function displayed(value: unknown): string {
  return value == null ? w.unknown : typeof value === 'boolean' ? (value ? '✓' : '✗') : String(value)
}

function ChangeRows({ data, currency }: { data: ReferencePreview; currency: string }) {
  const rows = data.card?.rows.filter(row => row.role !== 'note' && (row.old != null || row.new != null))
  if (!rows?.length) return null
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-left text-ui">
        <caption className="text-left font-semibold">{w.preview}</caption>
        <thead><tr>{[w.field, w.old, w.new, w.unitColumn, w.source].map(word =>
          <th key={word} scope="col" className="border-b border-line px-2 py-1">{word}</th>,
        )}</tr></thead>
        <tbody>{rows.map((row, index) => {
          const supplied = data.rows.find(source => source.field === row.field)?.reference
          const moneyYear = row.money?.money_year ?? supplied?.currency_year
          const moneyCurrency = row.money?.currency ?? currency
          return <tr key={`${row.field}-${index}`} className="border-b border-line">
            <th scope="row" className="px-2 py-1">{row.label}</th>
            <td className="px-2 py-1">{displayed(row.old_known === false || row.old_applies === false ? null : row.old)}</td>
            <td className="px-2 py-1">{displayed(row.new)}</td>
            <td className="px-2 py-1">
              {row.unit || supplied?.unit}{moneyYear != null && <> · {w.moneyYear(moneyYear)} {moneyCurrency}</>}
            </td>
            <td className="px-2 py-1">{supplied?.label}{supplied?.source && <> · {supplied.source}</>}</td>
          </tr>
        })}</tbody>
      </table>
    </div>
  )
}

export function UseInProject({ projectId, unitId, reference, target, onApplied, undoReceipt }: UseProps) {
  const client = useQueryClient()
  const reason = useUIStore(state => writeReason(projectId, state))
  const [open, setOpen] = useState(false)
  const [unit, setUnit] = useState(unitId ?? '')
  const [confirm, setConfirm] = useState<Confirmation[]>([])
  const [revision, revise] = useState(0)
  const [snapshot, setSnapshot] = useState<PreviewSnapshot | null>(null)
  const [questions, setQuestions] = useState<ReferencePreview['needs']>([])
  const [previewError, setPreviewError] = useState<string | null>(null)
  const [applyError, setApplyError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const sent = useRef(false)
  const [result, setResult] = useState<ReferenceApplied | null>(null)
  const [undone, setUndone] = useState(false)

  const units = useQuery<{ name: string }[]>({
    queryKey: nk(projectId, roots[target]), queryFn: () => target === 'Generator' ? networkApi.getGenerators() : networkApi.getLinks(),
    enabled: open && !reason, retry: false,
  })
  const selected = units.isSuccess && units.data.some(row => row.name === unit) ? unit : ''

  function changeUnit(next: string) {
    setUnit(next)
    setConfirm([])
    setQuestions([])
    setApplyError(null)
    revise(n => n + 1)
  }

  useEffect(() => {
    if (!open || reason || !selected || result) return
    let live = true
    const args = { component_class: target, name: selected, technology: reference.technology, projection_year: reference.projection_year, confirm }
    setPreviewError(null)
    void libraryReferencesApi.preview(args).then(data => {
      if (!live || writeReason(projectId, useUIStore.getState())) return
      setSnapshot({ args, revision, data })
      setQuestions(data.needs)
    }, error => {
      if (live) setPreviewError(refusal(error, w.readFailed))
    })
    return () => { live = false }
  }, [open, reason, selected, target, reference.technology, reference.projection_year, confirm, revision, result, projectId])

  const preview = snapshot?.revision === revision && snapshot.args.name === selected ? snapshot : null
  const disabled = reason ?? (busy ? w.applyBusy : !selected ? w.chooseUnit :
    previewError ? w.previewNeeded : !preview ? w.loadingPreview :
    preview.data.missing.length ? w.answerQuestions :
    !preview.data.card?.complete || !preview.data.card.digest ? w.previewNeeded : undefined)
  const cardNotes = preview?.data.card?.rows.filter(row => row.role === 'note' && row.note) ?? []
  const previewNotes = [...new Set([...(preview?.data.notes ?? []), ...cardNotes.map(row => row.note!)])]
  const cardHasLicence = cardNotes.some(row => row.field === 'licence')

  const refresh = () => {
    setSnapshot(null)
    revise(n => n + 1)
  }
  const invalidate = () => {
    void client.invalidateQueries({ queryKey: nk(projectId, roots[target]) })
    void client.invalidateQueries({ queryKey: nk(projectId, 'results') })
    void client.invalidateQueries({ queryKey: nk(projectId, 'flow') })
  }

  async function apply() {
    if (sent.current || disabled || !preview?.data.card || writeReason(projectId, useUIStore.getState())) return
    sent.current = true
    setBusy(true)
    setApplyError(null)
    try {
      const out = await libraryReferencesApi.apply({ ...preview.args, digest: preview.data.card.digest })
      setResult(out)
      invalidate()
      try { onApplied?.(projectId, out) } catch { setApplyError(w.appliedFollowup) }
    } catch (error) {
      setApplyError(refusal(error, w.failed))
      if (stalePreview(error)) {
        // A new preview can ask a different question under the same confirmation key.
        setConfirm([])
        setQuestions([])
        refresh()
      } else {
        setSnapshot(null)
        setPreviewError(unavailable(error) ? w.previewNeeded : w.retry)
      }
    } finally {
      sent.current = false
      setBusy(false)
    }
  }

  async function undo() {
    if (!result || !undoReceipt || sent.current || writeReason(projectId, useUIStore.getState())) return
    sent.current = true
    setBusy(true)
    setApplyError(null)
    try {
      await undoReceipt(projectId, result.receipt)
      setUndone(true)
      invalidate()
    } catch (error) {
      setApplyError(refusal(error, w.undoFailed))
    } finally {
      sent.current = false
      setBusy(false)
    }
  }

  const close = () => {
    if (sent.current) return
    setOpen(false)
    setSnapshot(null)
    setResult(null)
    setUndone(false)
    setUnit(unitId ?? '')
    setConfirm([])
    setApplyError(null)
    setPreviewError(null)
    setQuestions([])
    revise(n => n + 1)
  }

  return (
    <>
      {!open && <MainButton label={w.use} onClick={() => setOpen(true)} />}
      <Dialog title={projectId} open={open} onClose={close}
        main={result ? undefined : { label: w.useThese, disabled, onClick: () => { void apply() } }}>
        <div className="grid gap-3">
          {!result && <>
            {units.isPending && <p role="status">{w.unitsLoading}</p>}
            {units.isError && <div role="alert"><p>{w.unitsUnavailable}</p><Button label={w.retry} onClick={() => { void units.refetch() }} /></div>}
            {units.isSuccess && (units.data.length ? (
              <Field id="library-entry-unit" label={w.unit} value={selected} onChange={changeUnit}
                readOnly={busy ? w.applyBusy : undefined}
                input={{ type: 'select', options: [{ id: '', label: w.chooseUnit }, ...units.data.map(row => ({ id: row.name, label: row.name }))] }} />
            ) : <p>{w.noUnits}</p>)}
            {questions.length > 0 && <fieldset className="grid gap-2"><legend>{w.question}</legend>
              {questions.map(need => <CheckBox key={need.confirmation} label={need.text} checked={confirm.includes(need.confirmation)}
                disabled={busy ? w.applyBusy : reason}
                onChange={checked => {
                  setConfirm(old => checked ? [...old, need.confirmation] : old.filter(value => value !== need.confirmation))
                  revise(n => n + 1)
                }} />)}
            </fieldset>}
            {previewError && <div role="alert"><p>{previewError}</p><Button label={w.retry} onClick={refresh} /></div>}
            {preview && <>
              <ChangeRows data={preview.data} currency={reference.currency} />
              {previewNotes.map(note => <p key={note}>{note}</p>)}
              {!cardHasLicence && <p>{w.licence} {preview.data.licence} · {w.attribution} {preview.data.attribution}</p>}
            </>}
          </>}
          {applyError && <p className="text-failed" role="alert">{applyError}</p>}
          {result && <div className="grid gap-2">
            <p role="status">{undone ? w.undone : result.receipt.outcome === 'verified' ? w.applied : w.uncertain}</p>
            {!undone && <>
              <p>{result.receipt.says}</p>
              {result.receipt.rows.filter(row => row.role === 'typed').map(row => (
                <p key={row.field}>{row.label} · {displayed(row.readback)} {row.unit}</p>
              ))}
              {result.receipt.results_stale && <p>{w.resultsStale}</p>}
              <p>{w.licence} {result.licence} · {w.attribution} {result.attribution}</p>
              {undoReceipt && result.receipt.undo.available && result.receipt.undo.tool === 'undo_last' &&
                <Button label={w.undo} disabled={reason ?? (busy ? w.applyBusy : undefined)} onClick={() => { void undo() }} />}
            </>}
          </div>}
        </div>
      </Dialog>
    </>
  )
}
