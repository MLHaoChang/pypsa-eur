import React from 'react'
import { render, cleanup, act } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { afterEach, it, vi } from 'vitest'
import StudyChainStepper from '@fe/components/studyChain/StudyChainStepper'
import OverviewPanel from '@fe/pages/OverviewPanel'
import { studyChainApi, studyStagesApi } from '@fe/api/studyChain'
import { campusApi } from '@fe/api/campusElectrical'
import { networkApi } from '@fe/api/network'
import { simulationApi, resultsApi } from '@fe/api/simulation'
import { useUIStore } from '@fe/store/uiStore'
import { useNetworkRevisionInvalidation } from '@fe/hooks/useNetworkRevisionInvalidation'
afterEach(()=>{cleanup();vi.restoreAllMocks()})
const S=['inputs','load','time_base','ram','planning','dispatch','dynamics','report']
const chain=(st:string)=>({started:true,readable:true,stages:S.map(s=>({stage:s,label:s,status:s==='planning'?st:'done',stale_because:st==='done'?[]:['network'],problem:null}))})
const wait=(ms:number)=>act(async()=>{await new Promise(r=>setTimeout(r,ms))})
function Host(){ useNetworkRevisionInvalidation(true); return <StudyChainStepper/> }
it('D mounted stepper after an edit and a solve', async()=>{
  useUIStore.setState({currentProject:'p',uiMode:'guided'} as never)
  let rev=1, status:any={running:false,status:'completed',condition:'optimal',dispatch:'fresh',objective:1,solve_time:1}, served='done'
  vi.spyOn(networkApi,'undoInfo').mockImplementation(async()=>({depth:0,network_revision:rev}) as never)
  vi.spyOn(simulationApi,'getStatus').mockImplementation(async()=>status)
  vi.spyOn(campusApi,'islandReport').mockResolvedValue({caveat:'',missing:[],tables:[]} as never)
  vi.spyOn(campusApi,'controlStrategy').mockResolvedValue({state:'not_run'} as never)
  const study=vi.spyOn(resultsApi,'getEhStudy').mockResolvedValue({status:'done'} as never)
  const get=vi.spyOn(studyStagesApi,'get').mockImplementation(async()=>chain(served) as never)
  vi.spyOn(studyChainApi,'getAssumptions').mockResolvedValue([])
  const qc=new QueryClient({defaultOptions:{queries:{retry:1,staleTime:5000,refetchOnWindowFocus:false}}}) // main.tsx
  render(<QueryClientProvider client={qc}><Host/></QueryClientProvider>); await wait(200)
  const p=()=>document.querySelector('[data-testid="stage-planning"]')?.textContent
  console.log('D before:',p(),'| stage reads',get.mock.calls.length,'study reads',study.mock.calls.length)
  served='out_of_date'; rev=2; status={...status,objective:2,solve_time:2}; await wait(12000)
  console.log('D 12 s after edit+solve, server says out_of_date:',p(),'| stage reads',get.mock.calls.length,'study reads',study.mock.calls.length)
},30000)
it('E Overview Last solve after a value edit', async()=>{
  useUIStore.setState({currentProject:'p',uiMode:'expert'} as never)
  vi.spyOn(simulationApi,'getStatus').mockResolvedValue({status:'completed',condition:'optimal',objective:2800,dispatch:'stale',solve_time:1} as never)
  const qc=new QueryClient({defaultOptions:{queries:{retry:false}}})
  render(<QueryClientProvider client={qc}><OverviewPanel/></QueryClientProvider>); await wait(500)
  console.log('E dispatch=stale ->', document.body.textContent?.match(/Last solve.{0,60}/)?.[0])
})
