// A project with investment periods has one reliability diagram per period. The FMECA shows the period with the
// lowest availability and lists every one (owner decision STAGED-OUTAGE-1). Guided and Expert read the same
// words; a project without periods shows none of this.
import { isAxiosError } from 'axios'
import type { FmecaPayload } from './FmecaSection'
import { assetLabel, sentenceStart } from './investment/financeModel'

export interface FmecaPeriod {
  period: number
  availability: number | null
  lole_hours_per_year: number | null
  spofs: string[] | null
  truncated: boolean | null
  capped: boolean | null
  reason?: string
  common_cause_not_applied?: string[]
}

export const PERIOD_HEADERS = [
  'Period', 'Availability (%)', 'Without supply (h per year)', 'Single points of failure',
] as const

const names = (list: string[]) => list.map(s => sentenceStart(assetLabel(s))).join(', ')

/** A capped search never claims there are none. */
export function periodSpofWords(r: FmecaPeriod): string {
  if (r.spofs === null) return 'No critical load'
  if (r.spofs.length > 0) return names(r.spofs)
  return r.capped ? 'Not established' : 'None'
}

/** Why a period has no diagram, in the backend's words ("in 2030, nothing supplies ..."), or null for any other refusal. */
export function periodRefusal(error: unknown): string | null {
  const detail = isAxiosError(error) && error.response?.status === 422 ? error.response.data?.detail : null
  return typeof detail === 'string' && /^in \d+, /.test(detail) ? detail : null
}

export function PeriodLine({ data }: { data: Pick<FmecaPayload, 'period' | 'common_cause_not_applied'> }) {
  const idle = data.common_cause_not_applied ?? []
  return (
    <>
      {data.period != null && (
        <p className="mb-1.5 text-[11px] text-text" data-testid="fmeca-period">
          Investment period {data.period} is shown. It has the lowest availability, with the saved common-cause
          groups counted.
        </p>
      )}
      {idle.length > 0 && (
        <p className="mb-1.5 text-[11px] text-text" data-testid="fmeca-groups-idle">
          Common-cause groups not applied, with fewer than two members in service: {idle.join(', ')}.
        </p>
      )}
    </>
  )
}

export function PeriodTable({ periods }: { periods: FmecaPeriod[] }) {
  const cell = 'py-1 pr-3 text-left align-top'
  const fig = 'py-1 pr-3 text-right font-mono tabular-nums align-top'
  return (
    <div className="mt-2" data-testid="fmeca-periods">
      <h4 className="text-[10px] font-semibold text-muted uppercase tracking-wide">All investment periods</h4>
      <div className="overflow-x-auto max-w-full">
        <table className="text-[10.5px]">
          <thead>
            <tr className="text-muted border-b border-border">
              {PERIOD_HEADERS.map((h, i) => (
                <th key={h} scope="col"
                  className={`py-1 pr-3 font-semibold whitespace-nowrap ${i === 1 || i === 2 ? 'text-right' : 'text-left'}`}>{h}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {periods.map(r => (
              <tr key={r.period} className="border-b border-border/40">
                <th scope="row" className={`${cell} font-normal`}>{r.period}</th>
                <td className={fig}>{r.availability === null ? '' : (r.availability * 100).toFixed(3)}</td>
                <td className={fig}>{r.lole_hours_per_year === null ? '' : r.lole_hours_per_year.toFixed(1)}</td>
                <td className={cell}>{periodSpofWords(r)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}
