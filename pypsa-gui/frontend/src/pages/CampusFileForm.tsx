// The Campus file as a form: one labelled field per value, a source choice beside
// each number, one row per list item. It edits a parsed tree and hands the whole
// tree back; the caller turns it into YAML text and saves it.
import { useEffect, useState, type ReactNode } from 'react'
import { Trash2 } from 'lucide-react'
import { campusLabel, isTagged, itemLabel, parseEdit, type FormEdits, type Path, type Tree } from './campusFileForm'
import { ISLAND_SOURCE_WORDS } from './islandWords'
import type { SiteClass } from '../api/campusElectrical'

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

const CLASS_PATH: Path = ['campus', 'pcc', 'generating_plant']
const classWord = (plant: boolean) => (plant ? 'generating plant' : 'demand site')

/** A demand site or a generating plant: calculated at each run, unless the file states it. "Calculated" removes
 *  the file's own answer. */
function SiteClassField({ stated, calculated, unsaved, onSet, onRemove }: FormEdits & {
  stated: unknown; calculated?: SiteClass | null; unsaved: boolean
}) {
  return (
    <div className="flex flex-col gap-0.5 text-[11.5px] text-muted w-full" data-testid="campus-site-class">
      <label className="flex flex-col gap-0.5 self-start">
        Site class
        <select className={INPUT} value={stated === undefined ? '' : String(stated)}
                onChange={e => (e.target.value === '' ? onRemove(CLASS_PATH) : onSet(CLASS_PATH, e.target.value === 'true'))}>
          <option value="">{calculated ? `Calculated: ${classWord(calculated.generating_plant)}` : 'Calculated'}</option>
          <option value="true">Generating plant</option>
          <option value="false">Demand site</option>
        </select>
      </label>
      <p>
        {calculated && `Calculated as a ${classWord(calculated.generating_plant)}: ${calculated.why.replace(/^calculated: /, '')}.`}
        {unsaved && ' Save the file to calculate it again.'}
      </p>
    </div>
  )
}

function Node({ name, label: given, path, value, onSet, onRemove, children }: Edit & {
  name: string; label?: string; path: Path; value: unknown; children?: ReactNode
}) {
  const label = given ?? campusLabel(name)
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
    return (
      <fieldset className="border border-border rounded p-2 w-full" data-testid={`campus-form-${keyOf(path)}`}>
        <legend className="text-[11.5px] font-semibold px-1">{label}</legend>
        <div className="flex flex-wrap gap-3">
          {Object.entries(value).map(([k, v]) => (
            <Node key={k} name={k} path={[...path, k]} value={v} onSet={onSet} onRemove={onRemove} />
          ))}
          {children}
        </div>
      </fieldset>
    )
  }
  return <Scalar label={label} path={path} value={value} onSet={onSet} />
}

/** The form for a parsed Campus file (`{campus: {...}}`). `siteClass` is the saved file's; `unsaved` says the tree
 *  has edits it does not hold yet. */
export default function CampusFileForm({ tree, siteClass, unsaved = false, onSet, onRemove }: FormEdits & {
  tree: Tree; siteClass?: SiteClass | null; unsaved?: boolean
}) {
  const campus = isObj(tree) ? tree.campus : undefined
  if (!isObj(campus)) return <p className="text-[12px] text-muted">The file has no campus description to show as a form.</p>
  return (
    <div className="flex flex-col gap-3" data-testid="campus-file-form">
      {Object.entries(campus).map(([k, v]) => {
        if (k !== 'pcc' || !isObj(v)) {
          return <Node key={k} name={k} path={['campus', k]} value={v} onSet={onSet} onRemove={onRemove} />
        }
        const { generating_plant: stated, ...rest } = v
        return (
          <Node key={k} name={k} path={['campus', k]} value={rest} onSet={onSet} onRemove={onRemove}>
            <SiteClassField stated={stated} calculated={siteClass} unsaved={unsaved} onSet={onSet} onRemove={onRemove} />
          </Node>
        )
      })}
    </div>
  )
}
