/** The data-centre set-up values that stay editable after creation (te 04,
 *  TEMPLATE-GAPS-1 Q3 (a); te 20, TE2E-20-EDIT-1): backup mode and power architecture in the backup section
 *  (`DcBackupArchFields`). Each saves through `PUT .../dc-load`, which checks
 *  the merged spec as the create form does; a refusal names the field and
 *  nothing changes. Shown only on a project created with a `dc_load`. */
import { useEffect, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { campusApi, errorText, type CoolingPlantSpec, type DcArchitecture, type DcBackupMode, type DcCandidateUnit, type DcFuelCellKind, type DcLoadPatch } from '../../../api/campusElectrical'
import { resultsApi } from '../../../api/simulation'
import { AssumedChip, AssumedOnlyKey, DEFAULT_VALUE_KEY } from '../../../components/AssumedChip'
import { Seg } from '../../../components/PageKit'
import { useUIStore } from '../../../store/uiStore'
import { openBackupInputs } from '../../../layout/flowNavigation'
import { nk } from '../../../utils/queryKeys'
import { invalidateNetworkQueries } from '../../../utils/projectActions'
import type { LayoutResolved, LayoutSpec } from '../dcLayout'
import { ARCH_HINT, BACKUP_HINT, DC_ARCH_OPTIONS, DC_BACKUP_OPTIONS, DC_CANDIDATE_LABEL, DC_FIELD_LABEL, DC_FUEL_CELL_OPTIONS } from '../dcLoadForm'
import { ISLAND_SOURCE_WORDS } from '../../islandWords'
import { useDcLoadInputs } from './useDcLoadInputs'

interface DcSpec {
  phases?: { cod: string; it_mw: number }[]
  pue_at_design?: number
  critical_share?: number
  architecture?: DcArchitecture
  backup?: { mode?: DcBackupMode }
  /** DC 13: the cooling plant; set, PUE is the plant's result, not an input. */
  cooling?: CoolingPlantSpec | null
  /** DC 14: the deployment-unit layout as stored (spec fields only). */
  layout?: LayoutSpec | null
}

const READ_ONLY_LINE = 'Read-only: you cannot change these values on this project.'
const SHARE_SUM_ERROR = 'Critical share: with the other shares, it adds up to more than 100 %. Lower it.'

const INPUT = 'h-6 rounded border border-border bg-bg px-1.5 text-xs text-text'

/** A DC load field the set-up marks (the server's `dc_load.assumed` names). */
type DcAssumedField = 'phases' | 'pue_at_design' | 'critical_share' | 'backup.mode' | 'architecture'
interface DcBlock { spec?: DcSpec; assumed?: DcAssumedField[]; layout?: LayoutResolved }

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

/** DC 14: the stored layout and its resolution (counts, N), or nulls without one. */
export function useDcLayout(project: string | null | undefined): { spec: LayoutSpec | null; resolved: LayoutResolved | null; dc: boolean } {
  const block = useDcBlock(project)
  return { spec: block?.spec?.layout ?? null, resolved: block?.layout ?? null, dc: !!block?.spec }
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
  phases: DC_FIELD_LABEL.it_load, pue_at_design: DC_FIELD_LABEL.pue, critical_share: 'Critical share',
  architecture: DC_FIELD_LABEL.architecture, backup: DC_FIELD_LABEL.backup, layout: DC_FIELD_LABEL.layout,
  ccgt_candidate: DC_CANDIDATE_LABEL.ccgt, scgt_candidate: DC_CANDIDATE_LABEL.scgt, fuel_cell_candidate: DC_CANDIDATE_LABEL.fuel_cell,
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

export function useSaveDcLoad(project: string) {
  const qc = useQueryClient()
  const [refusal, setRefusal] = useState<string | null>(null)
  const [edited, setEdited] = useState<DcLoadPatch | null>(null)
  // Another project's refusal never shows on this one.
  useEffect(() => { setRefusal(null); setEdited(null) }, [project])
  const save = useMutation({
    mutationFn: (patch: DcLoadPatch) => campusApi.setDcLoad(project, patch),
    onMutate: () => { setRefusal(null); setEdited(null) },
    onSuccess: () => {
      for (const queryKey of [nk(project, 'adequacy', 'eh_template'), ['eh-template', project],
        nk(project, 'loads'), nk(project, 'dc-load'), ['series-current', project]]) void qc.invalidateQueries({ queryKey })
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
      {only !== 'architecture' && !embedded && key(['backup.mode', 'architecture'], 'dc-backup-arch-assumed-key')}
      {refusal && <p role="alert" data-testid="dc-backup-arch-refusal" className="text-red-600">{refusal}</p>}
    </div>
  )
}

const CANDIDATE_KEY = { ccgt: 'ccgt_candidate', scgt: 'scgt_candidate', fuel_cell: 'fuel_cell_candidate' } as const
/** What a candidate is, true for every run that reads the network (UX 52 1). */
export const CANDIDATES_LINE = 'A candidate is a unit the optimisation may build. Off, it is not in the model.'

/** DC COH 12b: the gas and fuel-cell candidates in the Backup and power card, each with where its assumed
 *  cost comes from as visible text. Each change saves through `PUT .../dc-load` (one undo step); a refusal
 *  opens with the row label. */
export function DcCandidateFields() {
  const project = useUIStore(s => s.currentProject)
  const { data, isLoading, isError, refetch } = useDcLoadInputs(project)
  const { save, refusal } = useSaveDcLoad(project ?? '')
  const [last, setLast] = useState<DcCandidateUnit>('ccgt')
  useEffect(() => { setLast('ccgt') }, [project])
  const readOnly = useUIStore(s => s.readOnly)
  const candidates = data?.candidates
  // A project priced from another defaults pack can only refuse a candidate: the block says why, once.
  const blocked = data?.candidate_pack?.usable === false ? data.candidate_pack.reason : null
  // A refusal without a field (a running study, a busy or failed write) still opens with the row label.
  const labels = Object.values(DC_CANDIDATE_LABEL) as string[]
  const said = refusal && !labels.some(l => refusal.startsWith(`${l}: `)) ? `${DC_CANDIDATE_LABEL[last]}: ${refusal}` : refusal
  if (!project) return null
  if (isLoading) return <p role="status" data-testid="dc-candidate-loading" className="text-xs text-muted">Loading the candidates…</p>
  if (isError) {
    return (
      <div role="alert" data-testid="dc-candidate-load-error" className="flex items-center gap-2 text-xs text-red-600">
        <span>The candidates could not be loaded.</span>
        <button type="button" className="underline" onClick={() => void refetch()}>Retry</button>
      </div>
    )
  }
  if (!candidates) return null
  const off = readOnly || save.isPending || !!blocked
  const sourceLine = (unit: DcCandidateUnit) => {
    const { text, illustrative } = candidates[unit].cost_source
    return (
      <p className="pl-[9.5rem] text-muted" data-testid={`dc-candidate-${unit}-source`}>
        Cost source: {text} · {ISLAND_SOURCE_WORDS.assumed}{illustrative ? ' · illustrative' : ''}
      </p>
    )
  }
  return (
    <div data-testid="dc-candidate-fields" className="flex flex-col gap-1 text-xs">
      <span className="font-semibold text-text">Candidates</span>
      <p className="text-muted">{CANDIDATES_LINE}</p>
      {blocked && <p role="status" data-testid="dc-candidate-blocked" className="text-text">{blocked}</p>}
      {(['ccgt', 'scgt'] as const).map(unit => (
        <div key={unit}>
          <label className="flex items-center gap-2">
            <span className="w-36 text-muted">{DC_CANDIDATE_LABEL[unit]}</span>
            <input type="checkbox" aria-label={DC_CANDIDATE_LABEL[unit]} data-testid={`dc-candidate-${unit}`}
              checked={candidates[unit].value === true} disabled={off}
              onChange={e => { setLast(unit); save.mutate({ [CANDIDATE_KEY[unit]]: e.target.checked ? true : null }) }} />
            {candidates[unit].assumed && <AssumedChip bare testId={`dc-assumed-${unit}`} />}
          </label>
          {sourceLine(unit)}
        </div>
      ))}
      <div>
        <label className="flex items-center gap-2">
          <span className="w-36 text-muted">{DC_CANDIDATE_LABEL.fuel_cell}</span>
          <select aria-label={DC_CANDIDATE_LABEL.fuel_cell} data-testid="dc-candidate-fuel_cell" className={INPUT}
            value={typeof candidates.fuel_cell.value === 'string' ? candidates.fuel_cell.value : ''} disabled={off}
            onChange={e => { setLast('fuel_cell'); save.mutate({ fuel_cell_candidate: (e.target.value || null) as DcFuelCellKind | null }) }}>
            {DC_FUEL_CELL_OPTIONS.map(([v, label]) => <option key={v} value={v}>{label}</option>)}
          </select>
          {candidates.fuel_cell.assumed && <AssumedChip bare testId="dc-assumed-fuel_cell" />}
        </label>
        {sourceLine('fuel_cell')}
      </div>
      {save.isPending && <p role="status" data-testid="dc-candidate-saving" className="text-muted">Saving the change…</p>}
      {said && <p role="alert" data-testid="dc-candidate-refusal" className="text-red-600">{said}</p>}
    </div>
  )
}
