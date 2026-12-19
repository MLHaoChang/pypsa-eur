// "Across scenarios" (site-commercial-ux 15, K5 slice 2): one party's NPV change
// against the counterfactual in each of the project's scenarios, one row per
// scenario. Each figure is the `party_npv` row of that scenario's own stored
// report (no second calculation); a scenario without one says why in a sentence.
import { useQuery } from '@tanstack/react-query'
import { partyScenariosApi, type PartyScenarioOmitted, type PartyScenarioRow } from '../../../api/partyScenarios'
import { Skeleton, useDelayedShow } from '../../../components/Skeleton'
import { useUIStore } from '../../../store/uiStore'
import { nk } from '../../../utils/queryKeys'
import { signedChange } from '../../../utils/money'
import { partyReasonWords, roundedNpv } from './PartyNpv'

export const SCENARIOS_FAILED = 'The scenario figures could not be read. Try again in a moment.'

const sentence = (text: string) => (/[.!?]$/.test(text) ? text : `${text}.`)

/** What a scenario row without a figure reads as. */
export function scenarioWords(r: PartyScenarioRow): string {
  switch (r.state) {
    case 'not_established': return partyReasonWords(r.reason)
    case 'not_run': return 'Not run yet.'
    case 'no_report': return 'Not run yet: its investment case has no result.'
    case 'out_of_date': return `Out of date: ${sentence(r.message ?? 'its inputs changed since it was run')} Run it again to see its figure.`
    case 'not_comparable': return `Not comparable: ${sentence(r.message ?? 'it differs from the base')}`
    case 'party_missing': return 'This party is not in that scenario.'
    default: return 'Not established.'
  }
}

export function PartyScenariosTable({ rows, currency, omitted = [], notRead = 0, readCap = 0 }:
  { rows: PartyScenarioRow[]; currency: string | null; omitted?: PartyScenarioOmitted[]; notRead?: number; readCap?: number }) {
  if (rows.length === 0 && omitted.length === 0 && notRead === 0) return null
  return (
    <div className="space-y-1" data-testid="ic-party-view-scenarios">
      {rows.length > 0 && <table className="w-full tabular-nums">
        <caption className="sr-only">Across scenarios</caption>
        <thead><tr className="text-muted text-left">
          <th scope="col">Scenario</th>
          <th scope="col" className="text-right">Change against the counterfactual</th>
        </tr></thead>
        <tbody>{rows.map(r => (
          <tr key={r.project_id ?? r.name} data-testid="ic-party-view-scenario" data-state={r.state}>
            <th scope="row" className="text-left font-normal">{r.name}</th>
            {r.state === 'figure' && r.npv !== null
              ? <td className="text-right font-mono">{signedChange(roundedNpv(r.npv), currency)}</td>
              : <td className="text-muted whitespace-normal">{scenarioWords(r)}</td>}
          </tr>))}
        </tbody>
      </table>}
      {rows.length > 0 && (
        <p className="text-muted">NPV change against the counterfactual per scenario, at each scenario's own WACC.</p>)}
      {omitted.map(o => (
        <p key={o.project_id ?? o.name} className="text-muted" data-testid="ic-party-view-scenario-omitted">
          {o.name}: not shown because {sentence(o.why)}
        </p>))}
      {notRead > 0 && (
        <p className="text-muted" data-testid="ic-party-view-scenarios-not-read">
          Showing the first {readCap} of {readCap + notRead} branched scenarios.
        </p>)}
    </div>
  )
}

export default function PartyScenarios({ party, currency }: { party: string; currency: string | null }) {
  const project = useUIStore(s => s.currentProject)
  const q = useQuery({ queryKey: nk(project, 'results', 'party-scenarios', party),
                       queryFn: () => partyScenariosApi.get(party), retry: false })
  const showSkeleton = useDelayedShow()
  if (q.isPending) {
    return (
      <div role="status" aria-busy="true" data-testid="ic-party-view-scenarios-loading">
        <span className="sr-only">Loading the scenario figures…</span>
        {showSkeleton && <Skeleton className="h-3 w-full" />}
      </div>
    )
  }
  if (q.isError) {
    return <p role="alert" className="text-muted" data-testid="ic-party-view-scenarios-error">{SCENARIOS_FAILED}</p>
  }
  return <PartyScenariosTable rows={q.data.scenarios} omitted={q.data.omitted} notRead={q.data.not_read} readCap={q.data.read_cap} currency={currency} />
}
