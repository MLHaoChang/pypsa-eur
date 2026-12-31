// The Campus file as a form: one labelled field per value, a source choice beside
// each number, one row per list item. It edits a parsed tree and hands the whole
// tree back; the caller turns it into YAML text and saves it.
import { createContext, useContext, useEffect, useId, useState } from 'react'
import { Trash2 } from 'lucide-react'
import { campusLabel, isTagged, itemLabel, parseEdit, type FormEdits, type Path, type Tree } from './campusFormData'
import { CAMPUS_SOURCE_WORDS, ONLY_THE_APP, WRITTEN_BY_DRAFT } from './islandWords'
import type { SiteLoadDemand, SiteMissing, SiteValues } from '../api/campusElectrical'
import { samePf, defaultLoadPf, kindOption, LOAD_KINDS, NOT_STATED } from './loadKinds'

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
  const source = String(value.source)
  const words: Record<string, string> = source in ONLY_THE_APP
    ? { [source]: ONLY_THE_APP[source], ...CAMPUS_SOURCE_WORDS } : CAMPUS_SOURCE_WORDS
  return (
    <div className="flex flex-col gap-0.5 text-[11.5px] text-muted">
      {label}
      <div className="flex gap-1">
        <NumField label={label} value={value.value} className={`${INPUT} w-[110px]`}
                  // a typed number is the user's own: no check varies it as assumed and no load kind replaces it
                  onValue={n => (WRITTEN_BY_DRAFT.has(source) ? onSet(path, { ...value, value: n, source: 'user' })
                    : onSet([...path, 'value'], n))} />
        <select aria-label={`${label}: source`} className={INPUT} value={source}
                onChange={e => onSet([...path, 'source'], e.target.value)}>
          {!(source in words) && <option value={source}>Unrecognised source</option>}
          {Object.entries(words).map(([k, w]) => <option key={k} value={k}>{w}</option>)}
        </select>
      </div>
      {source === 'project' && path[path.length - 1] === 'sk_max_mva' && <p>The project’s fault level, taken as the highest.</p>}
      <BehindNote path={path} value={value} />
    </div>
  )
}

const UNITS: [string, string][] = [
  ['_ohm_per_km', 'Ω/km'], ['_nf_per_km', 'nF/km'], ['_mwh', 'MWh'], ['_mw', 'MW'], ['_mva', 'MVA'], ['_km', 'km'], ['_ka', 'kA'],
]

/** What the project and its solve give now for the element at the path of a value, by field. */
const SiteItem = createContext<SiteValues[string][string] | undefined>(undefined)
const SiteGone = createContext<SiteMissing[string] | undefined>(undefined)
const SiteMissingNow = createContext<SiteMissing>({})
const SiteValuesNow = createContext<SiteValues>({})

/** A value the draft took over that the project or its last solve now gives otherwise. */
function BehindNote({ path, value }: { path: Path; value: { value: unknown; source: unknown } }) {
  const field = String(path[path.length - 1])
  const now = useContext(SiteItem)?.[field]
  const gone = useContext(SiteGone)
  const inFile = Number(value.value)
  if (!(String(value.source) in ONLY_THE_APP)) return null
  if (gone && field === 'p_mw' && inFile > 0) {
    return (
      <p data-testid={`campus-behind-${keyOf(path)}`} className="text-warn max-w-[340px]">
        {gone === 'unbuilt' ? 'The last solve no longer builds this.' : 'This is no longer in the project.'} The study still
        uses {Number(inFile.toPrecision(4))} MW from this file. {gone === 'unbuilt' ? 'To follow the solve' : 'To take it out'}, choose
        “Draft again”. This replaces your edits.
      </p>
    )
  }
  if (!now) return null
  if (Math.abs(now.value - inFile) <= 1e-3 * Math.abs(now.value)) return null  // rounding, not another value
  const unit = UNITS.find(([end]) => field.endsWith(end))?.[1]
  const n = (v: number) => `${Number(v.toPrecision(4))}${unit ? ` ${unit}` : ''}`
  return (
    <p data-testid={`campus-behind-${keyOf(path)}`} className="text-warn max-w-[340px]">
      {now.source === 'calculated' ? `Calculated from the project as it is now, this is ${n(now.value)}.`
        : `${now.source === 'result' ? 'The last solve' : 'The project'} now gives ${n(now.value)}.`} The study still uses {n(inFile)} from this
      file. To use the new value, enter it above.
    </p>
  )
}

/** What the project knows of each load, `{element name: load kind}`, for a file that does not state it. */
const SiteLoadKinds = createContext<Record<string, string>>({})
/** What the project states of each load's reactive demand now, `{element name: demand}`. */
const SiteLoadDemands = createContext<Record<string, SiteLoadDemand>>({})
/** The loads of which the project gives no reactive demand and no power factor now. */
const SiteLoadsOpen = createContext<string[]>([])

/** Where a load's stated power factor comes from, or that the project's own demand is another one now. A measured
 *  power factor stands on its own, but no number in the file can say "leading". */
function DemandNote({ pf, demand, openAt }: { pf: unknown; demand?: SiteLoadDemand; openAt?: number }) {
  if (openAt !== undefined && isTagged(pf) && pf.source === 'project') {
    return (
      <p data-testid="load-demand-note" className="text-warn">
        The project no longer gives a power factor for this load, so the study assumes {openAt}. To use your own, enter it above.
      </p>
    )
  }
  if (!demand || !isTagged(pf)) return null
  const n = (v: number) => String(Number(v.toPrecision(3)))
  const inFile = Number(pf.value)
  const from = `${n(demand.q_mvar)} Mvar at ${n(demand.p_mw)} MW`
  if (demand.typed) {
    const same = samePf(inFile, demand.pf)
    return (
      <p data-testid="load-demand-note" className={same ? undefined : 'text-warn'}>
        {same ? `Power factor ${n(demand.pf)}, typed on the load in the project.`
          : `The project says ${n(demand.pf)} for this load. That value is used.`}
      </p>
    )
  }
  if (demand.q_leading_mvar > 0) {
    return (
      <p data-testid="load-demand-note" className="text-warn">
        In the project this load supplies {n(demand.q_leading_mvar)} Mvar (leading). This file can’t hold that, so the
        study {inFile === 1 ? 'counts no reactive power for it' : `uses a power factor of ${n(inFile)} for it`}.
      </p>
    )
  }
  if (pf.source === 'measured') return null
  if (samePf(inFile, demand.pf)) {
    return <p data-testid="load-demand-note">Power factor {n(demand.pf)}, from {from}.</p>
  }
  return (
    <p data-testid="load-demand-note" className="text-warn">
      The project now gives a power factor of {n(demand.pf)} ({from}). The study still uses {n(inFile)} from this file.
      To use the new value, enter it above.
    </p>
  )
}

/** gridspine's word for a kind the user leaves open: an answer, which a file without the key is not. */
const OPEN = 'not_stated'

/** What a load is. A kind the user did not pick is marked as the project's, whether the file holds it or the project
 *  supplies it to an older file; showing it changes nothing in the file. Every pick is saved as the user's. */
function LoadKindField({ path, unit, onSet }: Pick<Edit, 'onSet'> & { path: Path; unit: Record<string, unknown> }) {
  const site = useContext(SiteLoadKinds)
  const markId = useId()
  const inFile = unit.load_kind
  const known: unknown = site[String(unit.pypsa_name)]
  const demand = useContext(SiteLoadDemands)[String(unit.pypsa_name)]
  const open = useContext(SiteLoadsOpen).includes(String(unit.pypsa_name))
  const { value, source } = isTagged(inFile) ? inFile
    : inFile !== undefined ? { value: inFile, source: 'user' }
      : typeof known === 'string' ? { value: known, source: 'template' } : { value: OPEN, source: 'user' }
  const shown = String(value)
  const fromProject = source === 'template'
  const moved = fromProject && typeof known === 'string' && known !== shown  // the study uses neither kind
  const unanswered = inFile === undefined && !fromProject  // "Not stated" shows, but the user has not said it
  const word = shown === OPEN ? `“${NOT_STATED}”` : kindOption(shown)
  const pf = unit.pf
  // Only the default of the kind shown until now follows the pick: any other number may be somebody's own.
  const onDefault = isTagged(pf) && pf.source === 'assumed' && pf.value === defaultLoadPf(shown)
  const pick = (kind: string) => {
    const load_kind = { value: kind, source: 'user' }
    if (onDefault && defaultLoadPf(kind) !== pf.value) onSet(path, { ...unit, pf: { ...pf, value: defaultLoadPf(kind) }, load_kind })
    else onSet([...path, 'load_kind'], load_kind)
  }
  return (
    <div className="flex flex-col gap-0.5 text-[11.5px] text-muted">
      Load kind
      <div className="flex items-center gap-1.5">
        <select aria-label="Load kind" aria-describedby={fromProject ? markId : undefined} className={INPUT} value={shown}
                onChange={e => pick(e.target.value)}>
          {shown !== OPEN && !(shown in LOAD_KINDS) && <option value={shown}>Unrecognised kind</option>}
          <option value={OPEN}>{NOT_STATED}</option>
          {Object.entries(LOAD_KINDS).map(([k, w]) => <option key={k} value={k}>{w.option}</option>)}
        </select>
        {fromProject && (
          <span id={markId} className={moved ? 'text-warn' : undefined}>
            {moved ? `the project now says ${kindOption(known)}` : 'from the project'}
          </span>
        )}
        {(moved || unanswered) && (
          <button type="button" aria-label={`Keep ${word} for ${path[path.length - 1]}`}
                  className="text-link underline" onClick={() => pick(shown)}>Keep {word}</button>
        )}
      </div>
      {onDefault && shown === 'it' && (
        <p data-testid="load-pf-note">Power factor {defaultLoadPf('it')} is typical of IT alone. Choose another kind for a load that includes its cooling.</p>
      )}
      {onDefault && shown === 'electrolysis' && (
        <p data-testid="load-pf-note">A thyristor rectifier without filters draws more reactive power than this, above all at part load. Enter its own power factor.</p>
      )}
      <DemandNote pf={pf} demand={demand} openAt={open ? defaultLoadPf(shown) : undefined} />
    </div>
  )
}

/** A transformer or cable of the campus: `campus.transformers.<id>` or `campus.cables.<id>`. */
const isBranch = (path: Path) => path.length === 3 && path[0] === 'campus' && (path[1] === 'transformers' || path[1] === 'cables')
const SERVICE_YEARS = ['build_year', 'lifetime']

/** When a transformer or cable is in service. Both fields show in a project over several periods, also when the file
 *  has no years yet: the study then counts the branch in every period. */
function ServiceYears({ path, branch, project, onSet }: Pick<Edit, 'onSet'> & { path: Path; branch: Record<string, unknown>; project?: SiteValues[string][string] }) {
  const field = (key: string) => {
    const value = branch[key]
    if (value !== undefined && !isTagged(value)) return <Scalar label={campusLabel(key)} path={[...path, key]} value={value} onSet={onSet} />
    // the same component before and after the first digit, so that the cursor stays; the number and its source go in together
    return (
      <Tagged label={campusLabel(key)} path={[...path, key]} value={value ?? { value: undefined, source: 'user' }}
              onSet={value !== undefined ? onSet : (p, v) => { if (p[p.length - 1] === 'value') onSet([...path, key], { value: v, source: 'user' }) }} />
    )
  }
  const from = project?.build_year
  const life = project?.lifetime
  const years = !from ? '' : [from.value > 0 ? `from ${from.value}` : 'from the first period', ...(life ? [`until ${from.value + life.value}`] : [])].join(' ')
  const missing = branch.build_year === undefined
  return (
    <>
      {field('build_year')}
      {/* the file takes no lifetime without a build year */}
      {(!missing || branch.lifetime !== undefined) && field('lifetime')}
      {missing && from && (
        <div data-testid={`campus-years-${path[2]}`} className="text-[11.5px] text-muted self-end max-w-[340px]">
          In the project it is in service {years}.{' '}
          <button type="button" aria-label={`Use the project’s years for ${path[2]}`} className="text-link underline"
                  onClick={() => onSet(path, { ...branch, build_year: from, ...(life ? { lifetime: life } : {}) })}>
            Use the project’s years
          </button>
        </div>
      )}
    </>
  )
}

/** A unit of the campus that is a load: `campus.units.<id>` with `kind: load`. */
const isLoadUnit = (path: Path, value: Record<string, unknown>) =>
  path.length === 3 && path[0] === 'campus' && path[1] === 'units' && value.kind === 'load'

function Node({ name, label: given, path, value, onSet, onRemove }: Edit & { name: string; label?: string; path: Path; value: unknown }) {
  const site = useContext(SiteValuesNow)
  const missing = useContext(SiteMissingNow)
  const label = given ?? campusLabel(name)
  if (isTagged(value)) return <Tagged label={label} path={path} value={value} onSet={onSet} />
  // Set by the draft from the links' Physical connection, so shown here and not edited.
  if (name === 'pypsa_names' && Array.isArray(value)) {
    return <p className="w-full text-[11.5px] text-muted">{label}: <span className="text-text">{value.join(', ')}</span></p>
  }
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
    const load = isLoadUnit(path, value)
    const inProject = isBranch(path) ? site[String(path[1])]?.[String(value.pypsa_name)] : undefined
    const years = isBranch(path) && (inProject?.build_year !== undefined || SERVICE_YEARS.some(k => value[k] !== undefined))
    // a share of an element is the layout's: the project gives the whole, so there is nothing to compare
    const item = path[0] === 'campus' && value.pypsa_share === undefined && typeof value.pypsa_name === 'string'
      ? site[String(path[1])]?.[value.pypsa_name] : undefined
    const gone = path[0] === 'campus' && path[1] === 'units' && path.length === 3 ? missing[String(value.pypsa_name)] : undefined
    return (
      <SiteItem.Provider value={item}><SiteGone.Provider value={gone}>
      <fieldset className="border border-border rounded p-2 w-full" data-testid={`campus-form-${keyOf(path)}`}>
        <legend className="text-[11.5px] font-semibold px-1">{label}</legend>
        <div className="flex flex-wrap gap-3">
          {Object.entries(value).filter(([k]) => !(load && k === 'load_kind') && !(years && SERVICE_YEARS.includes(k))).map(([k, v]) => (
            <Node key={k} name={k} path={[...path, k]} value={v} onSet={onSet} onRemove={onRemove} />
          ))}
          {load && <LoadKindField path={path} unit={value} onSet={onSet} />}
          {years && <ServiceYears path={path} branch={value} project={inProject} onSet={onSet} />}
        </div>
      </fieldset>
      </SiteGone.Provider></SiteItem.Provider>
    )
  }
  return <Scalar label={label} path={path} value={value} onSet={onSet} />
}

const NO_KINDS: Record<string, string> = {}
const NO_DEMANDS: Record<string, SiteLoadDemand> = {}
const NONE_OPEN: string[] = []
const NO_VALUES: SiteValues = {}
const NONE_MISSING: SiteMissing = {}

/** The form for a parsed Campus file (`{campus: {...}}`). `siteLoadKinds`, `siteLoadDemands`,
 *  `siteLoadsOpen`, `siteValues` and `siteMissing` are the state's `site_…` fields. */
export default function CampusFileForm({ tree, siteLoadKinds = NO_KINDS, siteLoadDemands = NO_DEMANDS, siteLoadsOpen = NONE_OPEN, siteValues = NO_VALUES, siteMissing = NONE_MISSING, onSet, onRemove }: FormEdits & {
  tree: Tree; siteLoadKinds?: Record<string, string>; siteLoadDemands?: Record<string, SiteLoadDemand>; siteLoadsOpen?: string[]; siteValues?: SiteValues; siteMissing?: SiteMissing
}) {
  const campus = isObj(tree) ? tree.campus : undefined
  if (!isObj(campus)) return <p className="text-[12px] text-muted">The file has no campus description to show as a form.</p>
  return (
    <SiteLoadKinds.Provider value={siteLoadKinds}><SiteLoadDemands.Provider value={siteLoadDemands}><SiteLoadsOpen.Provider value={siteLoadsOpen}><SiteValuesNow.Provider value={siteValues}><SiteMissingNow.Provider value={siteMissing}>
      <div className="flex flex-col gap-3" data-testid="campus-file-form">
        {Object.entries(campus).map(([k, v]) => (
          <Node key={k} name={k} path={['campus', k]} value={v} onSet={onSet} onRemove={onRemove} />
        ))}
      </div>
    </SiteMissingNow.Provider></SiteValuesNow.Provider></SiteLoadsOpen.Provider></SiteLoadDemands.Provider></SiteLoadKinds.Provider>
  )
}
