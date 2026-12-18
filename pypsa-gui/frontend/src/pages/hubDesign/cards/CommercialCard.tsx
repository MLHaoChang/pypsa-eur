import { CommercialShellGuided } from '../../commercial/CommercialShell'
import { openSectionInExpert } from '../../../layout/flowNavigation'

// Guided section 7, Commercial & parties: the five-block shell
// (commercial-finance.md §2, K1), each block's key parameters above the same
// editors Expert mounts (one editor per value, design §2.2).
export function CommercialCard() {
  return (
    <div data-testid="hub-card-commercial" className="flex flex-col gap-4 rounded border border-border bg-panel p-4">
      <CommercialShellGuided />
      <div>
        <button type="button" data-testid="section-open-expert-commercial" onClick={() => openSectionInExpert('commercial')}
          className="inline-flex items-center gap-1 rounded border border-border px-2.5 py-1 text-[11px] text-muted hover:border-accent hover:text-accent">
          Open commercial &amp; parties in Expert ›
        </button>
      </div>
    </div>
  )
}
