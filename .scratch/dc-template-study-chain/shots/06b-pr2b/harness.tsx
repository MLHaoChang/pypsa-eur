// Component harness for shoot.mjs: served by vite from this folder (nothing is written under pypsa-gui/).
import { createRoot } from 'react-dom/client'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import '@fe/src/index.css'
import { useUIStore } from '@fe/src/store/uiStore'
import { LoadSmoothingBlock } from '@fe/src/pages/hubDesign/cards/LoadSmoothingCard'
const q = new URLSearchParams(location.search)
document.documentElement.dataset.theme = q.get('theme') ?? 'light'
const expert = (q.get('mode') ?? 'guided') === 'expert'
useUIStore.setState({ uiMode: expert ? 'expert' : 'guided', currentProject: 'Demo' })
const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
createRoot(document.getElementById('root')!).render(
  <QueryClientProvider client={qc}>
    <div id="frame" style={{ width: 760, padding: 16 }} className="bg-bg text-text"><LoadSmoothingBlock expert={expert} /></div>
  </QueryClientProvider>)
