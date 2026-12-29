// "Already there, or bought?" (E1-14): an asset with a price and a start size above 0 that the
// comparison site keeps. The app cannot know which it is and the NPV rests on it, so the case asks and
// states no NPV until it is answered. The answer is the finance input `start_size_by_asset`; one given
// after the report's run is stated with "Run the case again."
import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { financeApi, SolverInFlightError, StaleEditError, StudyBusyError } from '../../../api/finance'
import type { FinanceState, InvestmentCaseReportPayload } from '../../../api/types'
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

const ANSWER: Record<StartSizeAnswer, string> = { there: 'already on the site', bought: 'bought by the project' }

/** The report's start sizes, each with the answer stored today (`stored`, undefined for none);
 *  `loading` until the stored answers are read. */
export function useStartSizes(report: InvestmentCaseReportPayload) {
  const project = useUIStore(s => s.currentProject)
  const rows = startSizes(report)
  const finance = useQuery({ queryKey: nk(project, 'simulation', 'finance'), queryFn: () => financeApi.getFinance(),
                             enabled: rows.length > 0 })
  const stored = finance.data?.finance?.start_size_by_asset
  return { rows: rows.map(r => ({ ...r, stored: stored?.[r.asset] })), loading: rows.length > 0 && finance.isPending }
}

export default function StartSizeQuestion({ report }: { report: InvestmentCaseReportPayload }) {
  const project = useUIStore(s => s.currentProject)
  const qc = useQueryClient()
  const [changing, setChanging] = useState<string | null>(null)
  const save = useMutation({
    mutationFn: async ({ asset, answer }: { asset: string; answer: StartSizeAnswer }) => {
      const now = await financeApi.getFinance()
      if (!now.finance) throw new Error('no finance inputs')
      const finance = { ...now.finance, start_size_by_asset: { ...now.finance.start_size_by_asset, [asset]: answer } }
      await financeApi.putFinance(finance, now.digest)
      return finance
    },
    onSuccess: finance => {
      const key = nk(project, 'simulation', 'finance')
      qc.setQueryData<FinanceState>(key, prev => prev && { ...prev, finance })
      setChanging(null)
      void qc.invalidateQueries({ queryKey: key })
      void qc.invalidateQueries({ queryKey: nk(project, 'results', 'investment_case') })
    },
  })
  const { rows, loading } = useStartSizes(report)
  if (!rows.length || loading) return null
  const open = rows.filter(r => !r.answer && !r.stored), told = rows.filter(r => r.answer || r.stored)
  const buttons = (asset: string, answer?: StartSizeAnswer | null) => (
    <span className="inline-flex gap-2">
      {([['there', 'Already there'], ['bought', 'The project buys it']] as const).map(([value, label]) => (
        <button key={value} type="button" className={ACTION} disabled={save.isPending}
                aria-label={`${label}: ${asset}`} aria-pressed={answer === value}
                onClick={() => save.mutate({ asset, answer: value })}>{label}</button>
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
      <div role="status" className="space-y-1 text-muted">
        {told.map(r => (
          <p key={r.asset}>
            {r.stored && r.stored !== r.answer ? `“${r.asset}”, ${r.size}: ${ANSWER[r.stored]}. Run the case again.` : r.note}{' '}
            {changing === r.asset ? buttons(r.asset, r.stored ?? r.answer)
              : <button type="button" className="underline" aria-label={`Change the answer: ${r.asset}`}
                        onClick={() => setChanging(r.asset)}>Change the answer</button>}
          </p>
        ))}
      </div>
      {save.isError && <p role="alert" className="text-danger">{refusal(save.error)}</p>}
    </div>
  )
}
