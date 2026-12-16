// GET /results/party-scenarios (site-commercial-ux 15, K5 slice 2): one party's
// NPV in each scenario of the open project, read from each scenario's stored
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

export const partyScenariosApi = {
  get: (party: string) =>
    client.get<{ scenarios: PartyScenarioRow[] }>('/results/party-scenarios', { params: { party } })
      .then(r => r.data.scenarios),
}
