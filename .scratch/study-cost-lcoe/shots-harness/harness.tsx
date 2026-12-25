// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
// Copied to pypsa-gui/frontend/src/.shots3060.tmp.tsx by run.sh; ?c=<component>&theme=&project=
import React from 'react'
import {createRoot} from 'react-dom/client'
import {QueryClient, QueryClientProvider} from '@tanstack/react-query'
import './index.css'
import {degenerateRecord} from './pages/results/front/testFixtures'
import {frontApi} from './api/front'
import {ResultsCard} from './pages/hubDesign/cards/ResultsCard'
import {ImproveCard} from './pages/hubDesign/cards/ImproveCard'
import {EhReferenceDesignPanel} from './pages/results/EhReferenceDesignPanel'
import {FrontierPanel} from './pages/results/FrontierPanel'
import {FrontPanel} from './pages/results/FrontPanel'
import SummaryTab from './pages/results/SummaryTab'
import {useUIStore} from './store/uiStore'
import {HUB_DESIGN_INITIAL, useHubDesignStore} from './pages/hubDesign/hubDesignStore'
const q = new URLSearchParams(location.search)
if (q.get('theme') === 'dark') document.documentElement.dataset.theme = 'dark'
const project = q.get('project')!, c = q.get('c')!
const guided = c === 'results' || c === 'improve'
useUIStore.setState({ currentProject: project, mode: guided ? 'guided' : 'expert' } as any)
useHubDesignStore.setState({ ...HUB_DESIGN_INITIAL, project, ready: true, step: guided ? c : 'results' } as any)
if (c === 'front') {
  const rec: any = degenerateRecord()
  Object.assign(rec.result.points[0].point, { total_eur_per_yr: null, cost_reason: "the plan was solved one period at a time, so the solve's cost covers only the last period" })
  Object.assign(frontApi, { get: async () => rec, getEh: async () => null })
}
const C: any = { results: ResultsCard, improve: ImproveCard, eh: EhReferenceDesignPanel, frontier: FrontierPanel, front: FrontPanel, summary: SummaryTab }[c]
createRoot(document.getElementById('root')!).render(
  <QueryClientProvider client={new QueryClient({defaultOptions: {queries: {retry: false}}})}>
    <div data-testid="harness" className="p-4 bg-bg"><C /></div>
  </QueryClientProvider>)
