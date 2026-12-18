// SCU 05 L3 — the "Update available" chip on a pinned Library item (a tariff in 7a, a
// contract or the connection agreement in 7b): a visible key, what would change before the
// click (never a tooltip), the fields the user changed marked as kept, and one action.
import { useState } from 'react'
import { ACTION } from './actionStyle'
import type { UpdateEntry } from '../../../api/types'
import { updateRows, wouldChange } from './libraryUpdates'

const WARN_CHIP = 'border border-warn rounded px-1 text-warn text-[10px]'

export default function LibraryUpdateNotice({ entry, current, blocked, onUpdate }: {
  entry: UpdateEntry
  /** The stored item the pin belongs to (the user's values decide which fields are kept). */
  current: Record<string, unknown>
  /** Why the click is not offered now (unsaved edits in the form), in words. */
  blocked?: string
  onUpdate: (entry: UpdateEntry) => Promise<string | null>
}) {
  const [busy, setBusy] = useState(false)
  const [note, setNote] = useState<string | null>(null)
  const rows = updateRows(entry, current)
  const act = wouldChange(rows)
  const id = `${entry.slot}-${entry.contract_id ?? 'item'}`
  return (
    <div className="space-y-1" data-testid={`library-update-${id}`}>
      <details open>
        <summary className="cursor-pointer">
          <span className={WARN_CHIP} data-testid="library-update-chip">Update available</span>{' '}
          <span className="text-muted">The Library has version {entry.latest.version} of “{entry.pinned.id}”.{' '}
            This project keeps version {entry.pinned.version}.</span></summary>
        <ul className="pl-3 list-disc" data-testid="library-update-changes">
          {rows.map(r => (
            <li key={r.key} data-kept={r.kept || undefined}>
              {r.kept
                ? <>{r.label}: stays {r.stays} <span className="text-muted">(kept: you changed this) · Library {r.old} → {r.new}</span></>
                : <>{r.label}: {r.old} → {r.new}</>}
            </li>))}
        </ul>
        <p className="text-muted" data-testid="library-update-key">
          Update available: the Library has a newer version than the one pinned here. Nothing changes until you update.
          A field you changed stays yours.</p>
        {act && (
          <button type="button" className={ACTION} disabled={busy || !!blocked}
                  onClick={async () => {
                    setBusy(true); setNote(null)
                    try { setNote(await onUpdate(entry)) } finally { setBusy(false) }
                  }}>
            Update to version {entry.latest.version}</button>)}
        {act && blocked && <p className="text-muted">{blocked}</p>}
        {!act && <p className="text-muted">Every changed field is one you changed, so there is nothing to update.</p>}
      </details>
      {note && <p role="alert" className="text-warn" data-testid="library-update-note">{note}</p>}
    </div>
  )
}
