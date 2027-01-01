import { useQuery } from '@tanstack/react-query'
import { networkApi } from '../api/network'
import { openSiteAnchor } from '../layout/flowNavigation'
import { useSiteAnchor } from '../site3d/SiteAnchorField'
import { useUIStore } from '../store/uiStore'
import { nk } from '../utils/queryKeys'
import { AssumedChip } from './AssumedChip'

/** The example's place while the layout is still there: the anchor is the example's own, or a bus
 *  stands where the example put it (after Clear, an undo, or a move that failed or waits). */
export function useExampleStanding(): { place: string; source: string | null } | null {
  const q = useSiteAnchor()
  const project = useUIStore(s => s.currentProject)
  const record = q.data?.example
  const source = q.data?.anchor?.source ?? null
  const ask = !!record?.buses && source !== 'example'
  const buses = useQuery({ queryKey: nk(project, 'buses'), queryFn: networkApi.getBuses, enabled: ask && !!project, staleTime: 30_000 })
  if (!record) return null
  const places = Object.values(record.buses ?? {})
  const there = source === 'example' || (ask && (buses.data ?? []).some(b =>
    places.some(([x, y]) => Math.abs(Number(b.x) - x) < 1e-9 && Math.abs(Number(b.y) - y) < 1e-9)))
  return there ? { place: record.place, source } : null
}

export const exampleSentence = (x: { place: string; source: string | null }) => x.source === 'example'
  ? `Example location: ${x.place}, not your site.`
  : `The layout is still at the example location: ${x.place}.`

/** SITE-EXAMPLE-1: the mark on a view that draws a new template project's example site. */
export default function ExampleSiteNotice({ fromSite3D = false, className = '' }: { fromSite3D?: boolean; className?: string }) {
  const standing = useExampleStanding()
  if (!standing) return null
  return (
    <div data-testid="example-site-notice" className={`flex flex-wrap items-baseline gap-x-2 text-[11px] ${className}`}>
      <AssumedChip bare />
      <span className="text-text">{exampleSentence(standing)}</span>
      <button type="button" onClick={() => openSiteAnchor({ fromSite3D })} className="text-link underline underline-offset-2">
        Set your location ›
      </button>
    </div>
  )
}
