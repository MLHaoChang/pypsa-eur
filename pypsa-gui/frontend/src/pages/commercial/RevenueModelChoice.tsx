// Section 7c: "How does the site earn?" One choice for the business case's revenue model
// (DC COH 11b, DCBC-SCOPE-1). A variant applies the template's preset through the preset
// route and saves it as the business-case lines; "none" stores no lines. The prices a preset
// sets stay "Assumed" and are edited in the line table (Results › Investment); finance
// inputs stay in 7d.
import { useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { businessCaseApi, BusinessCaseRejected, StaleEditError } from '../../api/businessCase'
import { useUIStore } from '../../store/uiStore'
import { nk } from '../../utils/queryKeys'
import { keepStated } from '../results/investment/businessCaseModel'
import { useDelayedShow } from '../../components/Skeleton'
import { openSectionInExpert, withReturnFrom } from '../../layout/flowNavigation'

/** Open the business-case line table (Results › Investment) in Expert; Back returns here. */
export const showBusinessCase = (label?: string) => withReturnFrom(() => {
  openSectionInExpert('results')
  useUIStore.getState().requestResultsTab('investment')
}, label)

/** The loading state: a polite busy region, its words shown only after the usual delay (no flash). */
function LoadingLine() {
  const shown = useDelayedShow()
  return (
    <div role="status" aria-busy="true" data-testid="revenue-model-loading" className="text-[11px] text-muted">
      {shown ? 'Loading how the site earns…' : null}
    </div>
  )
}

type Msg = { tone: 'ok' | 'error'; text: string; finance?: boolean }

/** Bring the finance inputs (7d) into view: the refusal's own fix, on its own line. */
function showFinanceInputs() {
  const block = document.querySelector('[data-testid="commercial-block-finance"]')
  const edit = document.querySelector('[data-testid="commercial-edit-finance"]')
  if (edit instanceof HTMLDetailsElement) edit.open = true
  block?.scrollIntoView?.({ block: 'start' })
}

export function RevenueModelChoice() {
  const project = useUIStore(s => s.currentProject)
  const qc = useQueryClient()
  const inputsKey = nk(project, 'results', 'business_case', 'inputs')
  const optionsKey = nk(project, 'results', 'business_case', 'options')
  const inputs = useQuery({ queryKey: inputsKey, queryFn: () => businessCaseApi.getInputs() })
  const options = useQuery({ queryKey: optionsKey, queryFn: () => businessCaseApi.getOptions() })
  const [busy, setBusy] = useState(false)
  const [msg, setMsg] = useState<Msg | null>(null)
  const [confirmNone, setConfirmNone] = useState(false)
  const [retry, setRetry] = useState<string | null>(null)

  const variants = Object.entries(options.data?.variants ?? {})
  // A template with no revenue model to offer shows nothing (an empty group is a dead end).
  if (options.data && variants.length === 0) return null
  // Never read "None" before the stored lines are in: wait, or say the read failed and offer a retry.
  if (inputs.isError || options.isError) {
    return (
      <fieldset className="space-y-2 rounded border border-border p-3" data-testid="revenue-model">
        <legend className="px-1 text-[12px] font-semibold text-text">How does the site earn?</legend>
        <p className="text-[11px] text-danger" data-testid="revenue-model-read-error">
          <span role="alert">The business case could not be read.</span>{' '}
          <button type="button" data-testid="revenue-model-reload" onClick={() => { void inputs.refetch(); void options.refetch() }}
            className="text-link underline underline-offset-2">Try again</button></p>
      </fieldset>
    )
  }
  if (!options.data || !inputs.data) {
    return <LoadingLine />
  }

  const bc = inputs.data?.status === 'not_set' ? null : inputs.data?.business_case ?? null
  const stamp = bc?.inputs.preset ?? null
  const current = variants.find(([id]) => stamp?.includes(`.${id}@`))?.[0]
    ?? (bc && bc.inputs.lines.length > 0 ? 'custom' : 'none')

  const refresh = async () => {
    await qc.invalidateQueries({ queryKey: inputsKey })
    await qc.invalidateQueries({ queryKey: optionsKey })
    await qc.invalidateQueries({ queryKey: nk(project, 'results', 'business_case') })
  }

  const choose = async (id: string, confirmed = false) => {
    if (busy || !inputs.data || id === current) return
    // Removing stored lines is guarded like a discard: say what goes, then confirm.
    if (id === 'none' && !confirmed && (bc?.inputs.lines.length ?? 0) > 0) { setConfirmNone(true); return }
    setBusy(true); setMsg(null); setConfirmNone(false); setRetry(null)
    try {
      if (id === 'none') {
        await businessCaseApi.putInputs(null, inputs.data.digest)
        setMsg({ tone: 'ok', text: 'No business case: the site earns nothing in this study.' })
      } else {
        const got = await businessCaseApi.getPreset(id)
        if (!got.business_case) {
          setMsg({ tone: 'error', text: 'Not applied: the preset could not be read. Try again in a moment.' })
          return
        }
        const { config, kept } = keepStated(bc, got.business_case)
        await businessCaseApi.putInputs(config, inputs.data.digest)
        setMsg({ tone: 'ok', text: `${options.data.variants[id]} applied.${kept ? ' The values you typed were kept.' : ''}`
          + ' Its prices are assumed. Edit them in the business-case lines.' })
      }
      await refresh()
    } catch (e) {
      const code = e instanceof BusinessCaseRejected ? e.detail.code : undefined
      if (e instanceof StaleEditError) { await refresh(); setRetry(id) }
      if (e instanceof StaleEditError) {
        setMsg({ tone: 'error', text: 'The business case changed elsewhere, so nothing was saved.' })
      } else if (code === 'finance_inputs_missing') {
        setMsg({ tone: 'error', finance: true,
          text: 'Not applied: the finance inputs are not set. Their currency prices the cost defaults.' })
      } else {
        setMsg({ tone: 'error', text: 'Not applied: the model could not be saved. Try again in a moment.' })
      }
    } finally { setBusy(false) }
  }

  const n = bc?.inputs.lines.length ?? 0
  const choices: [string, string][] = [...variants, ['none', 'None (no business case)']]
  return (
    <fieldset className="space-y-2 rounded border border-border p-3" data-testid="revenue-model" disabled={busy}>
      <legend className="px-1 text-[12px] font-semibold text-text">How does the site earn?</legend>
      <div role="radiogroup" aria-label="How does the site earn?" className="flex flex-col gap-1">
        {choices.map(([id, label]) => (
          <label key={id} className="flex items-center gap-2 text-[12px] text-text">
            <input type="radio" name="revenue-model" data-testid={`revenue-model-${id}`}
              checked={current === id} onChange={() => void choose(id)} />
            {label}
          </label>
        ))}
        {current === 'custom' && (
          <>
            <label className="flex items-center gap-2 text-[12px] text-text">
              <input type="radio" name="revenue-model" data-testid="revenue-model-own" checked readOnly />
              Your own lines
            </label>
            <p className="text-[11px] text-muted" data-testid="revenue-model-custom">
              Your own business-case lines are stored. Choosing a model keeps the values you typed.</p>
          </>
        )}
      </div>
      {confirmNone && (
        <div role="alertdialog" aria-label="Remove the business case" data-testid="revenue-model-confirm"
          className="flex flex-wrap items-center gap-2 text-[11px] text-text">
          <span>None removes the {n} business-case {n === 1 ? 'line' : 'lines'}, including values you typed.</span>
          <button type="button" data-testid="revenue-model-confirm-yes" onClick={() => void choose('none', true)}
            className="rounded border border-border px-2 py-0.5 hover:border-accent">Remove the lines</button>
          <button type="button" onClick={() => setConfirmNone(false)}
            className="rounded border border-border px-2 py-0.5 hover:border-accent">Keep them</button>
        </div>
      )}
      {retry && (
        <button type="button" data-testid="revenue-model-retry" onClick={() => void choose(retry)}
          className="rounded border border-border px-2 py-0.5 text-[11px] hover:border-accent">Try again</button>
      )}
      {msg && <p role={msg.tone === 'error' ? 'alert' : 'status'} data-testid="revenue-model-message"
        className={`text-[11px] ${msg.tone === 'error' ? 'text-danger' : 'text-muted'}`}>{msg.text}
        {msg.finance && <>{' '}<button type="button" data-testid="revenue-model-finance" onClick={showFinanceInputs}
          className="text-link underline underline-offset-2">Finance inputs ›</button></>}</p>}
      <p className="text-[11px] text-muted">
        A model's prices are assumed until you type your own.
        {' '}<button type="button" data-testid="revenue-model-open-lines"
          onClick={() => showBusinessCase('How does the site earn?')} className="text-link underline underline-offset-2">
          Edit the prices in Expert ›</button>
      </p>
    </fieldset>
  )
}
