/** The data-centre set-up values that stay editable after creation (te 04,
 *  TEMPLATE-GAPS-1 Q3 (a); te 20, TE2E-20-EDIT-1): the IT load (one field per
 *  phase on the staged campus), PUE at design and critical share on the IT load
 *  (`DcLoadFields`), backup mode and power architecture in the backup section
 *  (`DcBackupArchFields`). Each saves through `PUT .../dc-load`, which checks
 *  the merged spec as the create form does; a refusal names the field and
 *  nothing changes. Shown only on a project created with a `dc_load`. */
import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { campusApi, errorText, type CoolingPlantSpec, type DcArchitecture, type DcBackupMode, type DcLoadPatch } from '../../../api/campusElectrical'
import { resultsApi } from '../../../api/simulation'
import { AssumedChip, AssumedOnlyKey, DEFAULT_VALUE_KEY } from '../../../components/AssumedChip'
import { Btn, Seg } from '../../../components/PageKit'
import { useUIStore } from '../../../store/uiStore'
import { openBackupInputs } from '../../../layout/flowNavigation'
import { nk } from '../../../utils/queryKeys'
import { invalidateNetworkQueries } from '../../../utils/projectActions'
import { PlantPueField } from './coolingPlantData'
import { ARCH_HINT, BACKUP_HINT, DC_ARCH_OPTIONS, DC_BACKUP_OPTIONS, DC_FIELD_LABEL } from '../dcLoadForm'

interface DcSpec {
  phases?: { cod: string; it_mw: number }[]
  pue_at_design?: number
  critical_share?: number
  architecture?: DcArchitecture
  backup?: { mode?: DcBackupMode }
  /** DC 13: the cooling plant; set, PUE is the plant's result, not an input. */
  cooling?: CoolingPlantSpec | null
}

const READ_ONLY_LINE = 'Read-only: you cannot change these values on this project.'
const PUE_ERROR = 'PUE at design: enter 1 or more.'
const SHARE_SUM_ERROR = 'Critical load share (%): with the other shares, it adds up to more than 100 %. Lower it.'
const SHARE_ERROR = 'Critical load share (%): enter a value above 0 and up to 100.'
const IT_ERROR = `${DC_FIELD_LABEL.it_load}: enter a number above 0 (MW).`

const INPUT = 'h-6 rounded border border-border bg-bg px-1.5 text-xs text-text'

/** A DC load field the set-up marks (the server's `dc_load.assumed` names). */
type DcAssumedField = 'phases' | 'pue_at_design' | 'critical_share' | 'backup.mode' | 'architecture'
interface DcBlock { spec?: DcSpec; assumed?: DcAssumedField[] }

function useDcBlock(project: string | null | undefined): DcBlock | null {
  const { data } = useQuery({
    queryKey: nk(project ?? '', 'adequacy', 'eh_template'),
    queryFn: () => resultsApi.getEhTemplate(project as string, { quiet: true }),
    enabled: !!project, staleTime: Infinity,
  })
  return (data as { dc_load?: DcBlock } | null)?.dc_load ?? null
}

/** The stored spec of a data-centre project, or null when it has no `dc_load`. */
export function useDcSpec(project: string | null | undefined): DcSpec | null {
  return useDcBlock(project)?.spec ?? null
}

/** The fields still at the template's value (te 20 S2): the server's list, which
 *  it reads or works out for a project made before it. */
export function useDcAssumed(project: string | null | undefined): DcAssumedField[] {
  return useDcBlock(project)?.assumed ?? []
}

/** The bare chips after each value, and the panel's one key (UX 36 U1, U2). */
function useMarks(project: string | null | undefined) {
  const assumed = useDcAssumed(project)
  const chip = (f: DcAssumedField) => assumed.includes(f) ? <AssumedChip bare testId={`dc-assumed-${f}`} /> : null
  const key = (fields: DcAssumedField[], testId: string) => fields.some(f => assumed.includes(f))
    ? <AssumedOnlyKey words={DEFAULT_VALUE_KEY} testId={testId} /> : null
  return { chip, key }
}

const REFUSAL_LABEL: Record<string, string> = {
  phases: DC_FIELD_LABEL.it_load, pue_at_design: DC_FIELD_LABEL.pue, critical_share: 'Critical load share (%)',
  architecture: DC_FIELD_LABEL.architecture, backup: DC_FIELD_LABEL.backup,
}

/** A refusal opens with the label of the field it names, as the form errors do. */
function refusalText(e: unknown): string {
  const text = errorText(e)
  const field = (e as { response?: { data?: { detail?: { field?: string } } } })?.response?.data?.detail?.field
  if (field?.endsWith('critical_share') && /exceed/i.test(text)) return SHARE_SUM_ERROR
  const label = field ? REFUSAL_LABEL[field.replace(/^dc_load\./, '').split('.')[0].replace(/\[\d+\]$/, '')] : undefined
  // The server names the field by its key ("dc_load.phases: …"): the label replaces it.
  const words = label ? text.replace(/^dc_load\.[\w.[\]]+:\s*/, '') : text
  return label && !words.startsWith(label) ? `${label}: ${words}` : words
}

function useSaveDcLoad(project: string) {
  const qc = useQueryClient()
  const [refusal, setRefusal] = useState<string | null>(null)
  const [edited, setEdited] = useState<DcLoadPatch | null>(null)
  const save = useMutation({
    mutationFn: (patch: DcLoadPatch) => campusApi.setDcLoad(project, patch),
    onMutate: () => { setRefusal(null); setEdited(null) },
    onSuccess: () => {
      for (const queryKey of [nk(project, 'adequacy', 'eh_template'), ['eh-template', project],
        nk(project, 'loads'), ['series-current', project]]) void qc.invalidateQueries({ queryKey })
      // Results re-read their state, so a run that predates the edit reads "Out of date".
      invalidateNetworkQueries(qc, project)
    },
    onError: (e, patch) => {
      const kind = (e as { response?: { data?: { detail?: { error_kind?: string } } } })?.response?.data?.detail?.error_kind
      if (kind === 'dc_series_edited') setEdited(patch)
      else setRefusal(refusalText(e))
    },
  })
  return { save, refusal, edited, clearEdited: () => setEdited(null) }
}

/** The IT load label of phase `i`: the field alone, or with its year on the staged campus. */
function itLabel(phases: { cod: string }[], i: number): string {
  return phases.length > 1 ? `${DC_FIELD_LABEL.it_load} from ${phases[i].cod.slice(0, 4)}` : DC_FIELD_LABEL.it_load
}

/** The IT load, PUE at design and critical share, on the IT load. */
export function DcLoadFields() {
  const project = useUIStore(s => s.currentProject)
  const spec = useDcSpec(project)
  const { save, refusal, edited, clearEdited } = useSaveDcLoad(project ?? '')
  const { chip, key } = useMarks(project)
  const [pue, setPue] = useState<string | null>(null)
  const [share, setShare] = useState<string | null>(null)
  const [its, setIts] = useState<Record<number, string>>({})
  const readOnly = useUIStore(s => s.readOnly)
  if (!project || !spec) return null
  const pueText = pue ?? String(spec.pue_at_design ?? '')
  const plant = spec.cooling != null
  const shareText = share ?? String(Math.round((spec.critical_share ?? 0) * 1000) / 10)
  const phases = spec.phases ?? []
  const itText = (i: number) => its[i] ?? String(phases[i].it_mw)
  const patch = (): DcLoadPatch => {
    const out: DcLoadPatch = {}
    if (phases.some((p, i) => its[i] !== undefined && Number(its[i]) !== p.it_mw)) {
      out.phases = phases.map((_p, i) => ({ it_mw: Number(itText(i)) }))
    }
    if (!plant && pue !== null && Number(pue) !== spec.pue_at_design) out.pue_at_design = Number(pue)
    if (share !== null && Number(share) / 100 !== spec.critical_share) out.critical_share = Number(share) / 100
    return out
  }
  const next = patch()
  const pueBad = !plant && pue !== null && !(Number(pue) >= 1 && Number.isFinite(Number(pue)))
  const shareBad = share !== null && !(Number(share) > 0 && Number(share) <= 100)
  const itBad = phases.map((_p, i) => its[i] !== undefined && !(Number(its[i]) > 0 && Number.isFinite(Number(its[i]))))
  const anyItBad = itBad.some(Boolean)
  const bad = pueBad || shareBad || anyItBad
  const reset = () => { setPue(null); setShare(null); setIts({}) }
  return (
    <div data-testid="dc-load-fields" className="mt-2 flex flex-col gap-1 text-xs">
      {readOnly && <p role="status" data-testid="dc-read-only" className="text-muted">{READ_ONLY_LINE}</p>}
      {phases.map((p, i) => (
        <label key={p.cod} className="flex items-center gap-2">
          <span className="w-36 text-muted">{itLabel(phases, i)}</span>
          <input aria-label={itLabel(phases, i)} data-testid={`dc-it-${i}`} className={`${INPUT} w-20${itBad[i] ? ' border-red-600' : ''}`}
            inputMode="decimal" value={itText(i)} onChange={e => { const v = e.target.value; setIts(s => ({ ...s, [i]: v })) }}
            aria-invalid={itBad[i]} disabled={readOnly} />
          <span className="w-8 text-muted">MW</span>
          {chip('phases')}
        </label>
      ))}
      {plant ? <PlantPueField project={project} label={DC_FIELD_LABEL.pue} /> : (
        <label className="flex items-center gap-2">
          <span className="w-36 text-muted">{DC_FIELD_LABEL.pue}</span>
          <input aria-label={DC_FIELD_LABEL.pue} className={`${INPUT} w-20${pueBad ? ' border-red-600' : ''}`} inputMode="decimal"
            value={pueText} onChange={e => setPue(e.target.value)} aria-invalid={pueBad} disabled={readOnly} />
          <span className="w-8" aria-hidden="true" />
          {chip('pue_at_design')}
        </label>
      )}
      <label className="flex items-center gap-2">
        <span className="w-36 text-muted">Critical load share (%)</span>
        <input aria-label="Critical load share (%)" className={`${INPUT} w-20${shareBad ? ' border-red-600' : ''}`} inputMode="decimal"
          value={shareText} onChange={e => setShare(e.target.value)} aria-invalid={shareBad} disabled={readOnly} />
        <span className="w-8" aria-hidden="true" />
        {chip('critical_share')}
      </label>
      {key(plant ? ['phases', 'critical_share'] : ['phases', 'pue_at_design', 'critical_share'], 'dc-load-assumed-key')}
      {bad && (
        <p role="alert" data-testid="dc-load-invalid" className="text-red-600">
          {[anyItBad && IT_ERROR, pueBad && PUE_ERROR, shareBad && SHARE_ERROR].filter(Boolean).join(' ')}
        </p>
      )}
      <div className="flex items-center gap-2">
        <Btn variant="primary" disabled={readOnly || save.isPending || bad || Object.keys(next).length === 0}
          onClick={() => save.mutate(next, { onSuccess: reset })}>
          Save
        </Btn>
        {!readOnly && (
          <span className="text-muted" data-testid="dc-load-save-note">
            {!bad && Object.keys(next).length === 0 ? 'Nothing changed yet. ' : ''}Rewrites the IT load and cooling profile. Undo restores it.
          </span>
        )}
      </div>
      {refusal && <p role="alert" data-testid="dc-load-refusal" className="text-red-600">{refusal}</p>}
      {edited && (
        <p role="alert" data-testid="dc-series-edited" className="text-amber-700">
          The IT load or cooling profile was edited after creation. Saving replaces it.{' '}
          <Btn onClick={() => save.mutate({ ...edited, overwrite_series: true }, { onSuccess: reset })}>
            Replace the edited profile
          </Btn>{' '}
          <Btn onClick={clearEdited}>Keep it</Btn>
        </p>
      )}
    </div>
  )
}

/** Backup mode and power architecture, in the backup section. */
export function DcBackupArchFields({ only, embedded = false }: { only?: 'architecture'; embedded?: boolean } = {}) {
  const project = useUIStore(s => s.currentProject)
  const spec = useDcSpec(project)
  const { save, refusal } = useSaveDcLoad(project ?? '')
  const { chip, key } = useMarks(project)
  const readOnly = useUIStore(s => s.readOnly)
  if (!project || !spec) return null
  const mode = spec.backup?.mode ?? 'genset'
  const arch = spec.architecture ?? 'ac'
  return (
    <div data-testid="dc-backup-arch-fields"
      className={`flex flex-col gap-1 text-xs${embedded ? '' : ' rounded border border-border bg-panel p-4'}`}>
      {readOnly && <p role="status" data-testid="dc-read-only" className="text-muted">{READ_ONLY_LINE}</p>}
      {only !== 'architecture' && (
        <>
          <div className="flex items-center gap-2">
            <span className="w-36 text-muted">{DC_FIELD_LABEL.backup}</span>
            <Seg value={mode} onChange={m => { if (!readOnly && m !== mode) save.mutate({ backup: { mode: m } }) }} options={DC_BACKUP_OPTIONS.map(([value, label]) => ({ value, label }))} />
            {chip('backup.mode')}
          </div>
          <p className="text-muted" data-testid="dc-backup-hint">{BACKUP_HINT[mode]}</p>
        </>
      )}
      <label className="flex items-center gap-2">
        <span className="w-36 text-muted">{DC_FIELD_LABEL.architecture}</span>
        <select aria-label={DC_FIELD_LABEL.architecture} className={INPUT} value={arch} disabled={readOnly || save.isPending}
          onChange={e => save.mutate({ architecture: e.target.value as DcArchitecture })}>
          {DC_ARCH_OPTIONS.map(([v, label]) => <option key={v} value={v}>{label}</option>)}
        </select>
        {chip('architecture')}
      </label>
      <p className="text-muted" data-testid="dc-arch-hint">{ARCH_HINT[arch]}</p>
      {/* Expert Grid study: the architecture section right below keys this chip, one key for the block. */}
      {only !== 'architecture' && key(['backup.mode', 'architecture'], 'dc-backup-arch-assumed-key')}
      {refusal && <p role="alert" data-testid="dc-backup-arch-refusal" className="text-red-600">{refusal}</p>}
    </div>
  )
}

/** Grid study's read-only lines for the backup mode and the power architecture: their one editor is the
 *  "Backup and power" card in Assets & sizing (COH 16). */
export function DcBackupArchReadOnly({ only }: { only?: 'architecture' } = {}) {
  const project = useUIStore(s => s.currentProject)
  const spec = useDcSpec(project)
  if (!project || !spec) return null
  const mode = spec.backup?.mode ?? 'genset'
  const arch = spec.architecture ?? 'ac'
  const label = (opts: readonly (readonly [string, string])[], v: string) => opts.find(([k]) => k === v)?.[1] ?? v
  return (
    <p data-testid="dc-backup-arch-readonly" className="text-xs text-muted">
      {only !== 'architecture' && <>{DC_FIELD_LABEL.backup}: {label(DC_BACKUP_OPTIONS, mode)} · </>}
      {DC_FIELD_LABEL.architecture}: {label(DC_ARCH_OPTIONS, arch)}{' '}
      <button type="button" data-testid="dc-backup-arch-open" className="text-link underline underline-offset-2"
        onClick={() => openBackupInputs('Grid study')}>Set in Assets &amp; sizing ›</button>
    </p>
  )
}
