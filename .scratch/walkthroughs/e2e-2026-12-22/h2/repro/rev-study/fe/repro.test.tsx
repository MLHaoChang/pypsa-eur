import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { cleanup, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { resultsApi, simulationApi } from '/home/user/pypsa-eur/pypsa-gui/frontend/src/api/simulation'
import { useUIStore } from '/home/user/pypsa-eur/pypsa-gui/frontend/src/store/uiStore'
import { EhReferenceDesignPanel } from '/home/user/pypsa-eur/pypsa-gui/frontend/src/pages/results/EhReferenceDesignPanel'
import { ResultsCard } from '/home/user/pypsa-eur/pypsa-gui/frontend/src/pages/hubDesign/cards/ResultsCard'
import SummaryTab from '/home/user/pypsa-eur/pypsa-gui/frontend/src/pages/results/SummaryTab'
import { useProjectFlow } from '/home/user/pypsa-eur/pypsa-gui/frontend/src/hooks/useProjectFlow'
import fs from 'node:fs'
vi.mock('/home/user/pypsa-eur/pypsa-gui/frontend/src/hooks/useProjectFlow', () => ({ useProjectFlow: vi.fn() }))
vi.mock('/home/user/pypsa-eur/pypsa-gui/frontend/src/pages/hubDesign/cards/FrontTile', async (o) => ({ ...(await o() as object), FrontTile: () => null }))
vi.mock('/home/user/pypsa-eur/pypsa-gui/frontend/src/api/simulation', async (o) => {
  const a = await o() as any; const none = () => vi.fn().mockResolvedValue(null)
  return { ...a, resultsApi: { ...a.resultsApi, getEhStudy: vi.fn(), getEhReview: vi.fn(), getEhReferenceDesign: vi.fn(), getEhRedundancy: none(), getEhLevers: none(), getEhDtc: none(), getEhDtcPlanning: none(), getEhReadiness: none(), getEhTemplate: vi.fn() }, simulationApi: { ...a.simulationApi, getStatus: vi.fn() } }
})
const D = JSON.parse(fs.readFileSync('/tmp/claude-0/s/285990941961/scratchpad/rev-study/unmet.json','utf8'))
beforeEach(() => {
  Element.prototype.scrollIntoView = vi.fn()
  useUIStore.setState({ currentProject: 'Demo' })
  vi.mocked(useProjectFlow).mockReturnValue({ section: () => null, flow: { deferred: false, run_request: { optimisation: true, study: true, loadflow: false },
    sections: [{ section: 'results', freshness_by_kind: { optimisation: D.edited ? 'not_run':'fresh', study: 'stale' } }] } } as never)
  vi.mocked(simulationApi.getStatus).mockResolvedValue(D.status)
  vi.mocked(resultsApi.getEhTemplate).mockResolvedValue(D.template)
})
const L = (...a: any[]) => fs.appendFileSync('/tmp/claude-0/s/285990941961/scratchpad/rev-study/fe.out', a.map(x => typeof x === 'string' ? x : JSON.stringify(x)).join(' ') + '\n')
afterEach(cleanup)
const wrap = (el: any) => render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>{el}</QueryClientProvider>)
const set = (e: boolean) => {
  vi.mocked(resultsApi.getEhStudy).mockResolvedValue({ ...D.study, edited_since_study: e })
  vi.mocked(resultsApi.getEhReview).mockResolvedValue(D.review)
  vi.mocked(resultsApi.getEhReferenceDesign).mockResolvedValue({ ...D.report, stale: false, edited_since_study: e, inputs_freshness: e ? { state: 'stale', reason: 'network_changed' } : D.report.inputs_freshness })
}
it('expert panel after an edit', async () => {
  set(true); wrap(<EhReferenceDesignPanel />)
  await userEvent.setup().click(screen.getByTestId('eh-reference-design-toggle'))
  const r = await screen.findByTestId('eh-report')
  await new Promise(f => setTimeout(f, 300))
  L('EXPERT marker', screen.queryByTestId('eh-report-stale')?.textContent ?? null, '| any out-of-date word:', /out of date|edited|stale|changed/i.test(document.body.textContent ?? ''))
  L('EXPERT TEXT', document.querySelector('[data-testid="eh-report"]')?.textContent?.slice(0, 700))
  L('ME', document.body.textContent?.match(/.{60}hydrogen.{80}/gi))
})
it('guided after an edit', async () => { set(true); wrap(<ResultsCard />); expect((await screen.findByTestId('hub-results-edited')).textContent).toContain('edited since'); L('GUIDED edited banner: yes') })
it('guided with unmet H2', async () => { set(false); wrap(<ResultsCard />); await screen.findByTestId('hub-results-cost'); await new Promise(f => setTimeout(f, 300))
  L('GUIDED TEXT', document.body.textContent); L('mentions unmet:', /unmet|unserved|not met|159/i.test(document.body.textContent ?? '')) })
it('expert summary study only after edit', async () => { set(true); const S: any = SummaryTab; wrap(<S/>); await new Promise(f => setTimeout(f, 800)); L('SUMMARY', document.body.textContent?.slice(0,900)) })
