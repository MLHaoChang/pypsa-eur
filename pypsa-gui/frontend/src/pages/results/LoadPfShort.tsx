import { useQuery } from '@tanstack/react-query'
import { resultsApi } from '../../api/simulation'
import { useUIStore } from '../../store/uiStore'
import { nk } from '../../utils/queryKeys'

/** Beside figures of the AC power flow outside its own page: how many loads rest on an assumed power factor,
 *  or that the flow is out of date (that page, which gives the reason, is Expert only). */
export default function LoadPfShort({ className = '' }: { className?: string }) {
  const currentProject = useUIStore(s => s.currentProject)
  const shown = useUIStore(s => s.resultSource) === 'ac_pf'
  const guided = useUIStore(s => s.uiMode) === 'guided'
  const { data } = useQuery({
    queryKey: nk(currentProject, 'results', 'ac_pf', 'status'), queryFn: resultsApi.getAcPfStatus, enabled: shown,
  })
  if (!shown || !data?.available) return null
  if (data.load_pf_outdated) {
    return (
      <p data-testid="load-pf-short" className={`text-[11px] text-warn ${className}`}>
        AC power flow: out of date. {guided ? 'Run again.' : 'The Load Flow page says why.'}
      </p>
    )
  }
  if (!data.load_pf_assumed) return null
  return <p data-testid="load-pf-short" className={`text-[11px] text-muted ${className}`}>AC power flow: {data.load_pf_assumed}</p>
}
