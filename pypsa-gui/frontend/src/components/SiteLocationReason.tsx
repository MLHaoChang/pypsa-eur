import { openSiteAnchor } from '../layout/flowNavigation'

/** Why a run is disabled on an unlocated project: the shared `site_location.MESSAGE` words and
 *  the link to the site's Latitude/Longitude drawer (Guided: in place; Expert: the horizon panel). */
export default function SiteLocationReason({ message, testId = 'site-location-reason' }: { message: string; testId?: string }) {
  return (
    <p className="flex flex-wrap items-center gap-x-2 text-[11px] text-warn" data-testid={testId}>
      <span>{message}</span>
      <button type="button" onClick={() => openSiteAnchor()} data-testid={`${testId}-open`}
        className="text-link underline underline-offset-2">
        Set latitude and longitude ›
      </button>
    </p>
  )
}
