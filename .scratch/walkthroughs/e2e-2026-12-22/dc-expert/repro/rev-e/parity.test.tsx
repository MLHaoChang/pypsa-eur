import React from 'react'
import { render, screen, cleanup, act } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { beforeEach, afterEach, it, vi } from 'vitest'
import StatusBar from '@fe/components/StatusBar'
import { networkApi } from '@fe/api/network'
import { simulationApi, resultsApi } from '@fe/api/simulation'
import { studyStagesApi } from '@fe/api/studyChain'
import { useUIStore } from '@fe/store/uiStore'
import { useSimulationStore } from '@fe/store/simulationStore'
import { freshnessOf } from '@fe/pages/results/GroupHeader'
import { RamSummary } from '@fe/pages/results/RamSummary'
import { ResultsHeadline, Co2Figure, LcoeFigure } from '@fe/pages/hubDesign/cards/ResultsHeadline'
import { studyFromEarlierSolve } from '@fe/pages/hubDesign/flow'
import { REPORT, review } from '@fe/pages/hubDesign/testFixtures'
import captured from '@fe/test/fixtures/headlineKpis.json'
import { useResultsOutOfDate } from '@fe/hooks/useResultsOutOfDate'
vi.mock('@fe/api/network'); 
vi.mock('@fe/hooks/useResultsOutOfDate', () => ({ useResultsOutOfDate: vi.fn(() => true) }))
vi.mock('@fe/api/simulation', async (o:any) => { const a=await o(); return {...a, simulationApi:{...a.simulationApi,getStatus:vi.fn()},
  resultsApi:{...a.resultsApi,getEhStudy:vi.fn(),getEhReview:vi.fn(),getEhReferenceDesign:vi.fn(),getEhTemplate:vi.fn(),getHeadlineKpis:vi.fn(),getProcessView:vi.fn()}}})
afterEach(cleanup)
const wrap=(ui:any,qc=new QueryClient({defaultOptions:{queries:{retry:false}}}))=>render(<QueryClientProvider client={qc}>{ui}</QueryClientProvider>)
const settle=()=>act(async()=>{await new Promise(r=>setTimeout(r,150))})
const STATUS={status:'completed',condition:'optimal',objective:2800,dispatch:'fresh'} as any // body test_status.py got after the edit
beforeEach(()=>{ useUIStore.setState({currentProject:'Demo',projectName:'Demo',uiMode:'expert'})
  vi.mocked(networkApi.getMeta).mockResolvedValue({bus_count:1} as never); vi.mocked(networkApi.getSnapshots).mockResolvedValue({count:24} as never)
  vi.mocked(networkApi.undoInfo).mockResolvedValue({depth:0,unsaved:false} as never)
  vi.mocked(simulationApi.getStatus).mockResolvedValue(STATUS)
  vi.mocked(resultsApi.getEhStudy).mockResolvedValue({status:'done',archetype:'weak_flexible',report:REPORT,edited_since_study:false} as never)
  vi.mocked(resultsApi.getEhReferenceDesign).mockResolvedValue(null as never); vi.mocked(resultsApi.getEhTemplate).mockResolvedValue(null as never)
  vi.mocked(resultsApi.getProcessView).mockResolvedValue(null as never)})
it('A status bar + group header after a value edit', async()=>{ wrap(<StatusBar/>); await settle()
  console.log('A bar:',document.body.textContent?.match(/(LP )?[Oo]bjective: [^A-Z]*/)?.[0],'| GroupHeader freshnessOf:',freshnessOf(STATUS)) })
it('B RamSummary after a no-edit solve', async()=>{ const r=review({stale:true,edited_since_study:false} as any) as any
  vi.mocked(resultsApi.getEhReview).mockResolvedValue(r); console.log('B DC-02 rule studyFromEarlierSolve =',studyFromEarlierSolve(r,{status:'done',edited_since_study:false} as any))
  wrap(<RamSummary spofCount={0}/>); await settle(); console.log('B RamSummary:',document.body.textContent) })
it('C Guided headline after an edit', async()=>{ const c0=(captured as any).cards.find((c:any)=>c.id==='lcoe')
  const lcoe={...c0,state:'ready',value:61.23,unit:'EUR/MWh',reason:null}, co2={...c0,id:'co2_annual',state:'ready',value:12345,unit:'t/yr',reason:null,caveat:null}
  vi.mocked(resultsApi.getHeadlineKpis).mockResolvedValue({...(captured as any),cards:[lcoe,co2]} as never)
  vi.mocked(resultsApi.getEhReview).mockResolvedValue(review())
  useUIStore.setState({uiMode:'guided'})
  wrap(<ResultsHeadline reliability={{lole:1.2,target:3,stale:true} as any} cost={null} ci={null}/>); await settle()
  for(const id of ['hub-results-lcoe','hub-results-co2','hub-results-mixed']) console.log('C',id,':',document.querySelector(`[data-testid="${id}"]`)?.textContent)
  console.log('C ids',[...document.querySelectorAll('[data-testid]')].map(e=>e.getAttribute('data-testid')).join(' ').slice(0,900)) })
