import { useEffect, useRef, useState } from 'react'
import { X } from 'lucide-react'
import { projectsApi } from '../api/projects'

// ── Save name prompt modal ─────────────────────────────────────────────────────
export function SaveNameModal({
  initial, onSave, onClose, onlyFreeName = false,
}: {
  initial: string; onSave: (name: string) => void; onClose: () => void
  /** Refuse the name of a project that exists: the save would overwrite it. */
  onlyFreeName?: boolean
}) {
  const [name, setName] = useState(initial)
  const inputRef = useRef<HTMLInputElement>(null)
  useEffect(() => { inputRef.current?.focus(); inputRef.current?.select() }, [])
  const [refusal, setRefusal] = useState<string | null>(null)
  const commit = async () => {
    const n = name.trim()
    if (!n) return
    if (onlyFreeName) {
      try {
        const taken = (await projectsApi.list()).some(p => p.name.toLowerCase() === n.toLowerCase())
        if (taken) return setRefusal(`A project named ‘${n}’ already exists. Choose another name.`)
      } catch {
        return setRefusal('Could not check whether the name is free. Try again in a moment.')
      }
    }
    onSave(n)
  }
  return (
    <div className="fixed inset-0 z-[9999] flex items-center justify-center"
      style={{ background: 'var(--scrim)' }}
      onClick={e => { if (e.target === e.currentTarget) onClose() }}
    >
      <div className="bg-bg rounded-xl shadow-2xl w-80 overflow-hidden">
        <div className="flex items-center justify-between px-4 py-3 border-b border-border">
          <span className="text-sm font-semibold text-text">Save project</span>
          <button onClick={onClose} aria-label="Close" className="p-1 text-muted hover:text-text"><X size={15} /></button>
        </div>
        <div className="p-4 space-y-3">
          <label className="flex flex-col gap-1">
            <span className="text-xs font-medium text-text">Project name</span>
            <input
              ref={inputRef}
              type="text"
              value={name}
              onChange={e => { setName(e.target.value); setRefusal(null) }}
              onKeyDown={e => { if (e.key === 'Enter') void commit(); if (e.key === 'Escape') onClose() }}
              className="px-2.5 py-1.5 text-xs border border-border rounded focus:outline-none focus:border-accent focus:ring-1 focus:ring-accent/20"
              placeholder="my_project"
            />
            <span className="text-[10px] text-muted">Saved to the backend projects folder</span>
            {refusal && <span role="alert" className="text-[10px] text-danger">{refusal}</span>}
          </label>
          <div className="flex gap-2 justify-end">
            <button onClick={onClose} className="px-3 py-1.5 border border-border rounded text-xs text-muted hover:text-text transition-colors">Cancel</button>
            <button
              onClick={() => { void commit() }}
              disabled={!name.trim()}
              className="px-4 py-1.5 bg-accent text-on-accent rounded text-xs font-semibold hover:bg-accent/90 disabled:opacity-40 transition-colors"
            >Save</button>
          </div>
        </div>
      </div>
    </div>
  )
}
