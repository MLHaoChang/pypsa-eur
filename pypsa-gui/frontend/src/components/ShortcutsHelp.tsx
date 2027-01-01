import { X } from 'lucide-react'
import { Dialog } from './Dialog'
import { shortcuts } from '../frame/keys'

export default function ShortcutsHelp({ open, onClose }: { open: boolean; onClose: () => void }) {
  return (
    // z-[10000] is deliberately above the 9999 band every other Dialog uses,
    // so it stays on top of every other overlay in the app; preserved via z.
    // aria-label (not title) preserves the exact accessible name the backdrop
    // carried by hand before this migration, with no extra sr-only DOM node.
    <Dialog open={open} onClose={onClose} aria-label="Keyboard shortcuts" z={10000}>
      <div className="flex items-center justify-between px-5 py-3.5 border-b border-border">
        <div>
          <p className="text-[9px] font-bold text-eyebrow uppercase tracking-widest">HELP</p>
          <p className="text-sm font-semibold text-text">Keyboard shortcuts</p>
        </div>
        <button onClick={onClose} className="p-1 text-muted hover:text-text transition-colors" aria-label="Close">
          <X size={16} />
        </button>
      </div>
      <div className="p-5 space-y-2.5">
        {shortcuts().map(s => (
          <div key={s.label} className="flex items-center justify-between gap-4">
            <span className="text-[12px] text-text">{s.label}</span>
            <kbd className="px-2 py-0.5 rounded border border-border bg-bg-2 text-[11px] font-mono text-muted whitespace-nowrap">
              {s.keys.join(' + ')}
            </kbd>
          </div>
        ))}
      </div>
      <div className="px-5 pb-4 text-[10px] text-muted text-center">
        Press <span className="font-mono">?</span> any time to reopen this.
      </div>
    </Dialog>
  )
}
