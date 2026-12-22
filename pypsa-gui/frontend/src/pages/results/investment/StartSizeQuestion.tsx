// "Already there, or bought?" (E1-14): an asset with a price and a start size above 0 that the
// comparison site keeps. The app cannot know which it is and the NPV rests on it, so the case asks and
// states no NPV until it is answered. The answer is the finance input `start_size_by_asset`.
import { useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { financeApi, SolverInFlightError, StaleEditError, StudyBusyError } from '../../../api/finance'
import type { InvestmentCaseReportPayload } from '../../../api/types'
import { useUIStore } from '../../../store/uiStore'
import { nk } from '../../../utils/queryKeys'
import { openPanel } from '../openPanel'
import { ACTION } from './actionStyle'
import { startSizes, type StartSizeAnswer } from './financeModel'

const SHOWN = 5

const refusal = (e: unknown) =>
  e instanceof SolverInFlightError ? 'Not saved: a solve is running; answer after it finishes.'
    : e instanceof StaleEditError ? 'Not saved: the finance inputs changed meanwhile. Answer again.'
      : e instanceof StudyBusyError ? `Not saved: ${e.message}` : 'The answer could not be saved.'

export default function StartSizeQuestion({ report }: { report: InvestmentCaseReportPayload }) {
  const project = useUIStore(s => s.currentProject)
  const qc = useQueryClient()
  const [changing, setChanging] = useState<string | null>(null)
  const [answered, setAnswered] = useState<Record<string, StartSizeAnswer>>({})
  const save = useMutation({
    mutationFn: async ({ asset, answer }: { asset: string; answer: StartSizeAnswer }) => {
      const now = await financeApi.getFinance()
      if (!now.finance) throw new Error('no finance inputs')
      await financeApi.putFinance({ ...now.finance,
        start_size_by_asset: { ...now.finance.start_size_by_asset, [asset]: answer } }, now.digest)
    },
    onSuccess: (_d, { asset, answer }) => {
      setAnswered(prev => ({ ...prev, [asset]: answer }))
      setChanging(null)
      void qc.invalidateQueries({ queryKey: nk(project, 'simulation', 'finance') })
      void qc.invalidateQueries({ queryKey: nk(project, 'results', 'investment_case') })
    },
  })
  const rows = startSizes(report)
  const open = rows.filter(r => r.answer === null), told = rows.filter(r => r.answer !== null)
  if (!rows.length) return null
  const buttons = (asset: string) => (
    <span className="inline-flex gap-2">
      {([['there', 'Already there'], ['bought', 'The project buys it']] as const).map(([answer, label]) => (
        <button key={answer} type="button" className={ACTION} disabled={save.isPending}
                aria-label={`${label}: ${asset}`} aria-pressed={answered[asset] === answer}
                onClick={() => save.mutate({ asset, answer })}>{label}</button>
      ))}
    </span>
  )
  return (
    <div className="space-y-1 basis-full text-[11px]" data-testid="ic-start-sizes">
      {open.length > 0 && (
        <ul role="note" className="text-warn space-y-1" data-testid="ic-start-size-question">
          {open.slice(0, SHOWN).map(r => <li key={r.asset}>{r.note} {buttons(r.asset)}</li>)}
          {open.length > SHOWN && (
            <li><button type="button" className="underline" onClick={() => openPanel('commercial', 'economics')}>
              and {open.length - SHOWN} more in the finance inputs</button></li>
          )}
        </ul>
      )}
      {told.map(r => (
        <p key={r.asset} className="text-muted">{r.note}{' '}
          {changing === r.asset ? buttons(r.asset)
            : <button type="button" className="underline" aria-label={`Change the answer: ${r.asset}`}
                      onClick={() => setChanging(r.asset)}>Change the answer</button>}
        </p>
      ))}
      {Object.keys(answered).length > 0 && !save.isError && (
        <p role="status">Saved. Run the case again.</p>
      )}
      {save.isError && <p role="alert" className="text-danger">{refusal(save.error)}</p>}
    </div>
  )
}
