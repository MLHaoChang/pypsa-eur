import { openSiteAnchor } from '../layout/flowNavigation'
import { useSiteAnchor } from '../site3d/SiteAnchorField'
import { AssumedChip } from './AssumedChip'

/** SITE-EXAMPLE-1: the mark on a view that draws a new template project's example site. */
export default function ExampleSiteNotice({ fromSite3D = false, className = '' }: { fromSite3D?: boolean; className?: string }) {
  const q = useSiteAnchor()
  if (q.data?.anchor?.source !== 'example') return null
  return (
    <div data-testid="example-site-notice" className={`flex flex-wrap items-baseline gap-x-2 text-[11px] ${className}`}>
      <AssumedChip bare />
      <span className="text-text">Example location: {q.data.example?.place}, not your site.</span>
      <button type="button" onClick={() => openSiteAnchor({ fromSite3D })} className="text-link underline underline-offset-2">
        Set your location &gt;
      </button>
    </div>
  )
}
