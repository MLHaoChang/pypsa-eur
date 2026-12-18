// The Tariff section (IC P3 WP3.7b), moved out of InvestmentTab.tsx unchanged so
// Expert → Economics can mount it too (Economics in Expert, E0).
import { useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { commercialApi, StaleEditError } from '../../../api/commercial'
import { useUIStore } from '../../../store/uiStore'
import { nk } from '../../../utils/queryKeys'
import LibraryUpdateNotice from './LibraryUpdateNotice'
import { buildUpdate } from './libraryUpdates'
import MarketPricesBlock from './MarketPricesBlock'
import TariffBuilder from './TariffBuilder'
import { blankTariff } from './tariffModel'

/** The project's import tariff in the builder; a blank one when there is none. */
export default function TariffSection() {
  const project = useUIStore(s => s.currentProject)
  const current = useQuery({ queryKey: nk(project, 'commercial', 'config'),
                             queryFn: () => commercialApi.getCommercial() })
  // SCU 05 L3: the pinned tariff's later Library version, when there is one.
  const qc = useQueryClient()
  // The builder holds unsaved edits: the update waits for a save or discard.
  const [dirty, setDirty] = useState(false)
  const updates = useQuery({ queryKey: nk(project, 'commercial', 'library_updates'),
                             queryFn: () => commercialApi.getLibraryUpdates(), retry: false })
  const update = updates.data?.find(u => u.slot === 'tariff')
  // An open PoC (an island's normally open tie): no grid in operation, so no tariff to set.
  const poc = useQuery({ queryKey: nk(project, 'commercial', 'poc'), queryFn: () => commercialApi.getPocState() })
  if (poc.data?.open === true) {
    return <p className="text-[11px] text-muted py-2" data-testid="ic-tariff-island">
      No tariff: the island buys no grid power.</p>
  }
  if (current.isPending) return <p className="text-[11px] text-muted py-2">Loading the tariff…</p>
  // A failed read must not open a blank builder whose save would replace the
  // real tariff (WP3.7b review #11).
  if (current.isError) {
    return <p className="text-[11px] text-warn py-2" data-testid="ic-tariff-error">
      The project's tariff could not be read; reload before editing it.</p>
  }
  const tariff = current.data?.import_tariff
  const ref = current.data?.import_tariff_ref
  return (
    <div className="space-y-2">
      {current.data && <MarketPricesBlock cfg={current.data} />}
      <p className="text-[11px] text-muted">
        {tariff ? `Editing the project's import tariff ${tariff.name || tariff.id}.`
          : 'No import tariff is set. It is optional: to bill imports under one, fill this in and choose Save as the project tariff.'}</p>
      {ref && (
        <p className="text-[11px] text-warn" data-testid="ic-tariff-library-ref">
          This tariff is Library item {ref.id} v{ref.version}. Saving it as the project tariff
          detaches it from the Library (the project keeps your edited copy).</p>
      )}
      {ref && update && (
        <LibraryUpdateNotice entry={update} // The stored copy IS the pinned item (an edit detaches it): no field is the user's, so none is kept.
          current={Object.fromEntries(update.changes.map(c => [c.key, c.old]))}
          blocked={dirty ? 'Save or discard the changes first, then update.' : undefined}
          onUpdate={async entry => {
            try {
              const done = await commercialApi.saveCommercialIf(stored => {
                const built = buildUpdate(stored, entry)
                return built.stale ? null : built.patch
              })
              await qc.invalidateQueries({ queryKey: nk(project, 'commercial') })
              if (done.stale) return 'This tariff changed since the list was read. The list is refreshed; nothing was updated.'
              await qc.invalidateQueries({ queryKey: nk(project, 'results') })
              return null
            } catch (e) {
              await qc.invalidateQueries({ queryKey: nk(project, 'commercial') })
              return e instanceof StaleEditError
                ? 'The project changed since the list was read. The list is refreshed; nothing was updated.'
                : 'Not updated: the server refused it.'
            }
          }} />)}
      <TariffBuilder key={`${tariff?.id ?? 'new'}:${ref?.version ?? ''}`} initial={tariff ?? blankTariff()} onDirty={setDirty} />
    </div>
  )
}
