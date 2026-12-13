// The Campus file as a form: one labelled field per value, a source choice beside
// each number, one row per list item. It edits a parsed tree and hands the whole
// tree back; the caller turns it into YAML text and saves it.
import { useEffect, useState } from 'react'
import { Trash2 } from 'lucide-react'
import { campusLabel, isTagged, parseEdit, removeAt, setAt, SOURCES, type Path, type Tree } from './campusFileForm'

const INPUT = 'bg-bg border border-border rounded px-2 py-1 text-[12px] text-text'
const isObj = (v: unknown): v is Record<string, unknown> => !!v && typeof v === 'object' && !Array.isArray(v)
const keyOf = (path: Path) => path.join('.')

/** A text input that holds what is being typed ("", "1.", "-") and passes up only text that is a number. */
function NumField({ label, value, className, onValue }: { label: string; value: unknown; className: string; onValue: (n: number) => void }) {
  const [draft, setDraft] = useState(value == null ? '' : String(value))
  useEffect(() => {
    setDraft(d => (Number(d) === value && d.trim() !== '' ? d : value == null ? '' : String(value)))
  }, [value])
  return (
    <input aria-label={label} className={className} inputMode="decimal" value={draft}
           onChange={e => {
             setDraft(e.target.value)
             const n = Number(e.target.value)
             if (e.target.value.trim() !== '' && Number.isFinite(n)) onValue(n)
           }} />
  )
}

interface Edit { tree: Tree; onChange: (tree: Tree) => void }

function Scalar({ label, path, value, tree, onChange }: Edit & { label: string; path: Path; value: unknown }) {
  const common = { 'aria-label': label, className: `${INPUT} w-[160px]` }
  if (typeof value === 'boolean') {
    return (
      <label className="flex items-center gap-2 text-[12px]">
        <input type="checkbox" aria-label={label} checked={value} onChange={e => onChange(setAt(tree, path, e.target.checked))} />
        {label}
      </label>
    )
  }
  if (typeof value === 'number') {
    return (
      <div className="flex flex-col gap-0.5 text-[11.5px] text-muted">
        {label}
        <NumField label={label} value={value} className={common.className} onValue={n => onChange(setAt(tree, path, n))} />
      </div>
    )
  }
  return (
    <label className="flex flex-col gap-0.5 text-[11.5px] text-muted">
      {label}
      <input {...common} inputMode={typeof value === 'number' ? 'decimal' : undefined}
             value={value == null ? '' : String(value)}
             onChange={e => onChange(setAt(tree, path, parseEdit(e.target.value, value)))} />
    </label>
  )
}

function Tagged({ label, path, value, tree, onChange }: Edit & { label: string; path: Path; value: { value: unknown; source: unknown } }) {
  return (
    <div className="flex flex-col gap-0.5 text-[11.5px] text-muted">
      {label}
      <div className="flex gap-1">
        <NumField label={label} value={value.value} className={`${INPUT} w-[110px]`}
                  onValue={n => onChange(setAt(tree, [...path, 'value'], n))} />
        <select aria-label={`${label}: source`} className={INPUT} value={String(value.source)}
                onChange={e => onChange(setAt(tree, [...path, 'source'], e.target.value))}>
          {!(SOURCES as readonly string[]).includes(String(value.source)) && <option value={String(value.source)}>{String(value.source)}</option>}
          {SOURCES.map(s => <option key={s} value={s}>{s[0].toUpperCase() + s.slice(1)}</option>)}
        </select>
      </div>
    </div>
  )
}

function Node({ name, path, value, tree, onChange }: Edit & { name: string; path: Path; value: unknown }) {
  const label = campusLabel(name)
  if (isTagged(value)) return <Tagged label={label} path={path} value={value} tree={tree} onChange={onChange} />
  if (Array.isArray(value)) {
    return (
      <fieldset className="border border-border rounded p-2 w-full" data-testid={`campus-form-${keyOf(path)}`}>
        <legend className="text-[11.5px] font-semibold px-1">{label}</legend>
        {value.map((item, i) => (
          <div key={i} className="flex flex-wrap items-end gap-2 py-1 border-b border-border last:border-0">
            <Node name={`${label} ${i + 1}`} path={[...path, i]} value={item} tree={tree} onChange={onChange} />
            <button type="button" aria-label={`Remove ${label.toLowerCase()} ${i + 1}`} className="text-muted hover:text-danger p-1"
                    onClick={() => onChange(removeAt(tree, [...path, i]))}><Trash2 size={13} /></button>
          </div>
        ))}
        {!value.length && <p className="text-[11.5px] text-muted">None yet.</p>}
      </fieldset>
    )
  }
  if (isObj(value)) {
    return (
      <fieldset className="border border-border rounded p-2 w-full" data-testid={`campus-form-${keyOf(path)}`}>
        <legend className="text-[11.5px] font-semibold px-1">{label}</legend>
        <div className="flex flex-wrap gap-3">
          {Object.entries(value).map(([k, v]) => (
            <Node key={k} name={k} path={[...path, k]} value={v} tree={tree} onChange={onChange} />
          ))}
        </div>
      </fieldset>
    )
  }
  return <Scalar label={label} path={path} value={value} tree={tree} onChange={onChange} />
}

/** The form for a parsed Campus file (`{campus: {...}}`). */
export default function CampusFileForm({ tree, onChange }: Edit) {
  const campus = isObj(tree) ? tree.campus : undefined
  if (!isObj(campus)) return <p className="text-[12px] text-danger">The file has no campus description to show as a form.</p>
  return (
    <div className="flex flex-col gap-3" data-testid="campus-file-form">
      {Object.entries(campus).map(([k, v]) => (
        <Node key={k} name={k} path={['campus', k]} value={v} tree={tree} onChange={onChange} />
      ))}
    </div>
  )
}
