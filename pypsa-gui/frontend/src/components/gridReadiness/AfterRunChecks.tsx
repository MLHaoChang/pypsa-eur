// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
// Coherence 07b: the PCC grid checks of the campus study, as the scorecard's "after the run" rows. They
// are the rows the one count's after-the-run figures count (`count.after_run`), in the same words as the
// campus results table.
import { useEffect, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { campusApi, type CampusState, type ComplianceRow, type InvestedComplianceRow } from '../../api/campusElectrical'
import { useUIStore } from '../../store/uiStore'
import { sentence } from '../series/SeriesKit'
import { CHECK_LABEL, CONNECTION_WORDS, GENERIC_CHECK_LABEL, STATUS_TEXT } from './gridConnectionWords'

const CAMPUS_STATE_KEY = (name: string) => ['campusElectrical', 'state', name] as const

export function afterRunRows(state: CampusState | undefined): (ComplianceRow | InvestedComplianceRow)[] {
  return state?.results?.compliance_invested ?? state?.results?.compliance ?? []
}

const NOT_JUDGED = /^Not judged: /

/** Why a check is "not checked" although it ran, the same on every such row: gridspine starts that detail with
 *  "Not judged: " and puts the row's own figures after "As drawn: ". */
function reasonOf(r: ComplianceRow | InvestedComplianceRow): string | null {
  const detail = 'detail_with_measures' in r ? r.detail_with_measures : r.detail
  return r.status_with_measures === 'unknown' && NOT_JUDGED.test(detail ?? '') ? sentence(detail.replace(NOT_JUDGED, '').split(' As drawn: ')[0]) : null
}

/** A pending read says nothing for the first moment, then a busy status (never "Not run yet"). */
function DelayedBusy() {
  const [late, setLate] = useState(false)
  useEffect(() => { const t = setTimeout(() => setLate(true), 400); return () => clearTimeout(t) }, [])
  return late
    ? <p data-testid="gr-after-run-busy" role="status" aria-busy="true" className="text-[11px] text-muted">Reading the after-run checks…</p>
    : <p aria-busy="true" className="min-h-4" />
}

export function AfterRunChecks({ count }: { count: { after_run: { state: string } } }) {
  const project = useUIStore(s => s.currentProject)
  const q = useQuery({
    queryKey: CAMPUS_STATE_KEY(project ?? ''), queryFn: () => campusApi.state(project ?? ''),
    enabled: !!project && count.after_run.state !== 'not_run', retry: false,
  })
  const rows = afterRunRows(q.data)
  const reasons = [...new Set(rows.map(reasonOf).filter(r => r != null))]
  return (
    <section data-testid="gr-after-run" aria-label={CONNECTION_WORDS.afterRun} className="border-t border-border px-4 py-2">
      <h4 className="text-[11px] font-semibold text-text">{CONNECTION_WORDS.afterRun}</h4>
      {q.isError ? (
        <p data-testid="gr-after-run-error" role="alert" className="text-[11px] text-warn">
          The after-run checks could not be read. Try again in a moment.</p>
      ) : q.isPending && q.fetchStatus !== 'idle' ? (
        <DelayedBusy />
      ) : count.after_run.state === 'not_run' || rows.length === 0 ? (
        <p data-testid="gr-after-run-empty" className="text-[11px] text-muted">
          Not run yet: these fill in after the campus study runs.</p>
      ) : (
        <>
        {count.after_run.state === 'stale' && (
          <p data-testid="gr-after-run-stale" className="text-[11px] text-warn">
            Out of date: the network changed since these checks ran. Run the campus study again.</p>
        )}
        <ul className="mt-1 flex flex-col gap-0.5">
          {rows.map(r => {
            const status = r.status_with_measures
            const reason = reasonOf(r)
            return (
              <li key={r.check} data-testid={`gr-after-run-${r.check}`} className="flex flex-wrap gap-x-2 text-[11.5px]">
                <span className="flex-1 text-text">{CHECK_LABEL[r.check] ?? GENERIC_CHECK_LABEL}</span>
                <span data-status={status} className="text-muted">{STATUS_TEXT[status]}</span>
                {reason && <span data-testid={`gr-after-run-reason-${r.check}`} className="w-full text-[11px] text-muted">Two links may be one connection.</span>}
              </li>
            )
          })}
        </ul>
        {reasons.map(r => <p key={r} data-testid="gr-after-run-why" className="mt-1 text-[11px] text-muted">{r}</p>)}
        </>
      )}
    </section>
  )
}
