// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
// Coherence 07b: the PCC grid checks of the campus study, as the scorecard's "after the run" rows. They
// are the rows the one count's after-the-run figures count (`count.after_run`), in the same words as the
// campus results table.
import { useQuery } from '@tanstack/react-query'
import { campusApi, type CampusState, type ComplianceRow, type InvestedComplianceRow } from '../../api/campusElectrical'
import { useUIStore } from '../../store/uiStore'
import { CHECK_LABEL, CONNECTION_WORDS, STATUS_TEXT } from './gridConnectionWords'

const CAMPUS_STATE_KEY = (name: string) => ['campusElectrical', 'state', name] as const

export function afterRunRows(state: CampusState | undefined): (ComplianceRow | InvestedComplianceRow)[] {
  return state?.results?.compliance_invested ?? state?.results?.compliance ?? []
}

export function AfterRunChecks({ count }: { count: { after_run: { state: string } } }) {
  const project = useUIStore(s => s.currentProject)
  const q = useQuery({
    queryKey: CAMPUS_STATE_KEY(project ?? ''), queryFn: () => campusApi.state(project ?? ''),
    enabled: !!project && count.after_run.state !== 'not_run', retry: false,
  })
  const rows = afterRunRows(q.data)
  return (
    <section data-testid="gr-after-run" aria-label={CONNECTION_WORDS.afterRun} className="border-t border-border px-4 py-2">
      <h4 className="text-[11px] font-semibold text-text">{CONNECTION_WORDS.afterRun}</h4>
      {count.after_run.state === 'not_run' || rows.length === 0 ? (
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
            return (
              <li key={r.check} data-testid={`gr-after-run-${r.check}`} className="flex gap-2 text-[11.5px]">
                <span className="flex-1 text-text">{CHECK_LABEL[r.check] ?? r.check}</span>
                <span data-status={status} className="text-muted">{STATUS_TEXT[status]}</span>
              </li>
            )
          })}
        </ul>
        </>
      )}
    </section>
  )
}
