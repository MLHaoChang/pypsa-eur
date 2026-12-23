// The Campus file as a form: one labelled field per value, a source choice beside
// each number, one row per list item. It edits a parsed tree and hands the whole
// tree back; the caller turns it into YAML text and saves it.
import { createContext, useContext, useEffect, useState } from 'react'
import { Trash2 } from 'lucide-react'
import { campusLabel, isTagged, itemLabel, parseEdit, RELAY_SIDE_WORDS, relayNeedsSide, relaySideHint, type FormEdits, type Path, type Tree } from './campusFileForm'
import { ISLAND_SOURCE_WORDS } from './islandWords'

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

type Edit = FormEdits

/** The whole campus description, for a field that depends on another part of the file. */
const CampusContext = createContext<unknown>(undefined)

/** Where a relay on a transformer measures. The grid study gives it no verdict until this is stated. */
function RelaySide({ path, value, hint, onSet, onRemove }: Edit & { path: Path; value: unknown; hint: string }) {
  const label = 'Side of the transformer where the relay measures'
  const known = value == null || String(value) in RELAY_SIDE_WORDS
  return (
    <div className="flex flex-col gap-0.5 text-[11.5px] text-muted">
      {label}
      <select aria-label={label} className={`${INPUT} w-[160px]`} value={value == null ? '' : String(value)}
              onChange={e => (e.target.value ? onSet(path, e.target.value) : onRemove(path))}>
        <option value="">Not stated</option>
        {!known && <option value={String(value)}>Unrecognised side</option>}
        {Object.entries(RELAY_SIDE_WORDS).map(([k, w]) => <option key={k} value={k}>{w}</option>)}
      </select>
      <span>{hint}</span>
    </div>
  )
}

function Scalar({ label, path, value, onSet }: Pick<Edit, 'onSet'> & { label: string; path: Path; value: unknown }) {
  const common = { 'aria-label': label, className: `${INPUT} w-[160px]` }
  if (typeof value === 'boolean') {
    return (
      <label className="flex items-center gap-2 text-[12px]">
        <input type="checkbox" aria-label={label} checked={value} onChange={e => onSet(path, e.target.checked)} />
        {label}
      </label>
    )
  }
  if (typeof value === 'number') {
    return (
      <div className="flex flex-col gap-0.5 text-[11.5px] text-muted">
        {label}
        <NumField label={label} value={value} className={common.className} onValue={n => onSet(path, n)} />
      </div>
    )
  }
  return (
    <label className="flex flex-col gap-0.5 text-[11.5px] text-muted">
      {label}
      <input {...common} inputMode={typeof value === 'number' ? 'decimal' : undefined}
             value={value == null ? '' : String(value)}
             onChange={e => onSet(path, parseEdit(e.target.value, value))} />
    </label>
  )
}

function Tagged({ label, path, value, onSet }: Pick<Edit, 'onSet'> & { label: string; path: Path; value: { value: unknown; source: unknown } }) {
  return (
    <div className="flex flex-col gap-0.5 text-[11.5px] text-muted">
      {label}
      <div className="flex gap-1">
        <NumField label={label} value={value.value} className={`${INPUT} w-[110px]`}
                  onValue={n => onSet([...path, 'value'], n)} />
        <select aria-label={`${label}: source`} className={INPUT} value={String(value.source)}
                onChange={e => onSet([...path, 'source'], e.target.value)}>
          {!(String(value.source) in ISLAND_SOURCE_WORDS) && <option value={String(value.source)}>Unrecognised source</option>}
          {Object.entries(ISLAND_SOURCE_WORDS).map(([k, w]) => <option key={k} value={k}>{w}</option>)}
        </select>
      </div>
    </div>
  )
}

function Node({ name, label: given, path, value, onSet, onRemove }: Edit & { name: string; label?: string; path: Path; value: unknown }) {
  const label = given ?? campusLabel(name)
  const campus = useContext(CampusContext)
  if (isTagged(value)) return <Tagged label={label} path={path} value={value} onSet={onSet} />
  if (Array.isArray(value)) {
    return (
      <fieldset className="border border-border rounded p-2 w-full" data-testid={`campus-form-${keyOf(path)}`}>
        <legend className="text-[11.5px] font-semibold px-1">{label}</legend>
        {value.map((item, i) => (
          <div key={i} className="flex flex-wrap items-end gap-2 py-1 border-b border-border last:border-0">
            <Node name={name} label={itemLabel(name, i)} path={[...path, i]} value={item} onSet={onSet} onRemove={onRemove} />
            <button type="button" aria-label={`Remove ${itemLabel(name, i).toLowerCase()}`} className="text-muted hover:text-danger p-1"
                    onClick={() => onRemove([...path, i])}><Trash2 size={13} /></button>
          </div>
        ))}
        {!value.length && <p className="text-[11.5px] text-muted">None yet.</p>}
      </fieldset>
    )
  }
  if (isObj(value)) {
    const withSide = relayNeedsSide(campus, path, value)
    return (
      <fieldset className="border border-border rounded p-2 w-full" data-testid={`campus-form-${keyOf(path)}`}>
        <legend className="text-[11.5px] font-semibold px-1">{label}</legend>
        <div className="flex flex-wrap gap-3">
          {Object.entries(value).filter(([k]) => !(withSide && k === 'side')).map(([k, v]) => (
            <Node key={k} name={k} path={[...path, k]} value={v} onSet={onSet} onRemove={onRemove} />
          ))}
          {withSide && <RelaySide path={[...path, 'side']} value={value.side} hint={relaySideHint(campus, value.branch, value.side)}
                                  onSet={onSet} onRemove={onRemove} />}
        </div>
      </fieldset>
    )
  }
  return <Scalar label={label} path={path} value={value} onSet={onSet} />
}

/** The form for a parsed Campus file (`{campus: {...}}`). */
export default function CampusFileForm({ tree, onSet, onRemove }: FormEdits & { tree: Tree }) {
  const campus = isObj(tree) ? tree.campus : undefined
  if (!isObj(campus)) return <p className="text-[12px] text-muted">The file has no campus description to show as a form.</p>
  return (
    <CampusContext.Provider value={campus}>
      <div className="flex flex-col gap-3" data-testid="campus-file-form">
        {Object.entries(campus).map(([k, v]) => (
          <Node key={k} name={k} path={['campus', k]} value={v} onSet={onSet} onRemove={onRemove} />
        ))}
      </div>
    </CampusContext.Provider>
  )
}
