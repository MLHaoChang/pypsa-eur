// GET /results/party-scenarios (site-commercial-ux 15, K5 slice 2): one party's
// NPV in each sensitivity run and branched scenario of the open project, read from each scenario's stored
// investment-case report (`backend/routers/party_scenarios.py`).
import client from './client'

export type PartyScenarioState = 'figure' | 'not_established' | 'not_run' | 'out_of_date'
  | 'not_comparable' | 'no_report' | 'party_missing'

export interface PartyScenarioRow {
  name: string
  project_id: string | null
  state: PartyScenarioState
  npv: number | null
  reason: string | null
  message: string | null
}

/** A scenario branched from the project that is not listed, and why (no stored case). */
export interface PartyScenarioOmitted {
  name: string
  project_id: string | null
  why: string // the bare reason, e.g. 'it is not solved'
  message: string
}

export interface PartyScenarios {
  scenarios: PartyScenarioRow[]
  omitted: PartyScenarioOmitted[]
  not_read: number // branched scenarios past the read cap, in neither list
  read_cap: number // the cap, from the route
}

export const partyScenariosApi = {
  get: (party: string) =>
    client.get<PartyScenarios>('/results/party-scenarios', { params: { party } })
      .then(r => ({ scenarios: r.data.scenarios, omitted: r.data.omitted ?? [], not_read: r.data.not_read ?? 0, read_cap: r.data.read_cap ?? 0 })),
}
