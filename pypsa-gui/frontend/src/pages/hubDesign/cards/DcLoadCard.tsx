/** The Data centre card (DC COH 05, owner DC-COH-D1 (a)): the inputs that size the facility load, in one
 *  place after create: IT load per phase, workload, critical share, PUE at design, cooling (derived) and
 *  the ambient used. Reads GET .../dc-load (each input with its source, so a default reads "Assumed") and
 *  saves through PUT .../dc-load (DC COH 05a). With the cooling plant on, PUE and cooling are read-only
 *  and link to the plant in Assets & sizing; the plant's own fields stay there. Guided §4 and Expert's
 *  Campus electrical › Inputs show it; the `it_load` Properties drawer shows the same component. */
import { useState } from 'react'
import { AssumedChip, AssumedKey } from '../../../components/AssumedChip'
import { Btn, PageSection } from '../../../components/PageKit'
import { useUIStore } from '../../../store/uiStore'
import type { DcLoadPatch } from '../../../api/campusElectrical'
import { MIX_DEFAULTS, MIX_FIELDS, MIX_SPEC_KEY, type DcUtilisation, type MixKey } from '../dcLoadForm'
import {
  AMBIENT_LEAD, AMBIENT_RANGE, NOTHING_CHANGED, SOURCE_WORDS, UNSAVED, rangeRefusal, COOLING_FROM_PLANT, COOLING_FROM_PUE, COOLING_LABEL, DC_CARD_TITLE, DC_CARD_WORDS,
  CRITICAL_SHARE_FIX, CRITICAL_SHARE_HELP, criticalBusMoved, WORKLOAD_HELP, WORKLOAD_OPTIONS, type DcCardKey,
} from '../dcCardWords'
import { PlantPueField } from './coolingPlantData'
import { useSaveDcLoad } from './DcSetupFields'
import { useDcLoadInputs } from './useDcLoadInputs'

const INPUT = 'h-6 rounded border border-border bg-bg px-1.5 text-xs text-text tabular-nums'
const AMBIENT_KEYS = ['ambient_annual_mean_c', 'ambient_seasonal_amplitude_k', 'ambient_diurnal_amplitude_k'] as const
type AmbientKey = typeof AMBIENT_KEYS[number]
const num = (s: string) => (s.trim() === '' || !Number.isFinite(Number(s)) ? NaN : Number(s))

export function DcLoadCard({ embedded = false }: { embedded?: boolean }) {
  const project = useUIStore(s => s.currentProject)
  const readOnly = useUIStore(s => s.readOnly)
  const inputs = useDcLoadInputs(project)
  const { save, refusal, edited, clearEdited } = useSaveDcLoad(project ?? '')
  const [its, setIts] = useState<Record<number, string>>({})
  const [kind, setKind] = useState<DcUtilisation | null>(null)
  const [mix, setMix] = useState<Partial<Record<MixKey, string>>>({})
  const [share, setShare] = useState<string | null>(null)
  const [pue, setPue] = useState<string | null>(null)
  const [amb, setAmb] = useState<Partial<Record<AmbientKey, string>>>({})
  const W = DC_CARD_WORDS
  if (!project || !inputs.data) return null
  const row = inputs.byKey
  const phases = (row('phases')?.value ?? []) as { cod: string; it_mw: number }[]
  const storedKind = ((row('utilisation')?.value as string | undefined) ?? 'ai_training') as DcUtilisation
  const storedMix = (row('workload_mix')?.value ?? {}) as Record<string, number>
  const plant = row('pue_at_design')?.source === 'cooling plant (derived)'
  const shown = kind ?? storedKind
  const mixText = (k: MixKey) => mix[k] ?? String(storedMix[MIX_SPEC_KEY[k]] ?? MIX_DEFAULTS[k])
  const shareRow = row('critical_share')
  const shareFollows = shareRow?.value == null // no stored share: the bus follows the IT load (E6-04)
  const shareStored = shareRow?.display_value ?? 0
  const shareText = share ?? (shareFollows ? '' : String(shareStored))
  const shareBlank = shareText.trim() === ''
  const shareDirty = share !== null && (shareBlank ? !shareFollows : shareFollows || num(share) !== shareStored)
  const pueStored = Number(row('pue_at_design')?.stated_value_unused ?? row('pue_at_design')?.value ?? 0)
  const pueText = pue ?? String(pueStored)
  const ambText = (k: AmbientKey) => amb[k] ?? String(row(k)?.value ?? '')

  const itBad = phases.map((_p, i) => its[i] !== undefined && !(num(its[i]) > 0))
  const mixBad = (k: MixKey) => (mix[k] !== undefined || kind !== null) && !(num(mixText(k)) >= 0)
  const shareBad = share !== null && !shareBlank && !(num(share) > 0 && num(share) <= 100)
  const pueBad = !plant && pue !== null && !(num(pue) >= 1)
  const ambBad = (k: AmbientKey) => amb[k] !== undefined
    && !(num(amb[k]!) >= AMBIENT_RANGE[k][0] && num(amb[k]!) <= AMBIENT_RANGE[k][1])
  const problems = [
    ...phases.flatMap((p, i) => itBad[i] ? [rangeRefusal('phases', phases.length > 1 ? `${W.phases.label} from ${p.cod.slice(0, 4)}` : undefined)] : []),
    ...MIX_FIELDS[shown].filter(([k]) => mixBad(k)).map(([, label]) => rangeRefusal('workload_mix', label)),
    ...(shareBad ? [rangeRefusal('critical_share')] : []), ...(pueBad ? [rangeRefusal('pue_at_design')] : []),
    ...AMBIENT_KEYS.filter(ambBad).map(k => rangeRefusal(k)),
  ]
  const bad = problems.length > 0

  const patch: DcLoadPatch = {}
  if (phases.some((p, i) => its[i] !== undefined && num(its[i]) !== p.it_mw)) {
    patch.phases = phases.map((p, i) => ({ it_mw: its[i] !== undefined ? num(its[i]) : p.it_mw }))
  }
  if (shareDirty) patch.critical_share = shareBlank ? null : num(shareText) / 100
  if (!plant && pue !== null && num(pue) !== pueStored) patch.pue_at_design = num(pue)
  const mixTouched = MIX_FIELDS[shown].some(([k]) => mix[k] !== undefined)
  if (kind !== null && kind !== storedKind || mixTouched) {
    patch.utilisation = shown
    patch.workload_mix = shown === 'ai_training' ? null
      : Object.fromEntries(MIX_FIELDS[shown].map(([k]) => [MIX_SPEC_KEY[k], num(mixText(k))]))
  }
  for (const k of AMBIENT_KEYS) if (amb[k] !== undefined && num(amb[k]!) !== row(k)?.value) patch[k] = num(amb[k]!)
  const empty = Object.keys(patch).length === 0
  const reset = () => { setIts({}); setKind(null); setMix({}); setShare(null); setPue(null); setAmb({}) }
  const chip = (k: DcCardKey, dirty: boolean) => {
    const r = row(k)
    if (!r) return null
    if (dirty || r.source === 'user') return <AssumedChip typed testId={`dc-card-chip-${k}`} />
    return <AssumedChip bare testId={`dc-card-chip-${k}`} />
  }
  const src = (k: DcCardKey) => {
    const r = row(k)
    return r && r.source === 'template default'
      ? <span className="text-muted" data-testid={`dc-card-source-${k}`}>{r.derived_from ? SOURCE_WORDS.site_location : SOURCE_WORDS['template default']}</span> : null
  }
  const mark = (k: DcCardKey, dirty: boolean) => <>{chip(k, dirty)}{!dirty && src(k)}</>
  return (
    <div data-testid="dc-load-card"
      className={`flex flex-col gap-1.5 text-xs${embedded ? '' : ' rounded border border-border bg-panel p-4'}`}>
      {!embedded && <p className="font-medium text-text">{DC_CARD_TITLE}</p>}
      {readOnly && <p role="status" data-testid="dc-read-only" className="text-muted">Read-only: you cannot change these values on this project.</p>}
      {phases.map((p, i) => {
        const label = phases.length > 1 ? `${W.phases.label} from ${p.cod.slice(0, 4)}` : W.phases.label
        return (
          <label key={p.cod} className="flex flex-wrap items-center gap-2">
            <span className="w-40 text-muted">{label}</span>
            <input aria-label={label} data-testid={`dc-card-it-${i}`} inputMode="decimal"
              className={`${INPUT} w-20${itBad[i] ? ' border-red-600' : ''}`} aria-invalid={itBad[i]} disabled={readOnly}
              value={its[i] ?? String(p.it_mw)} onChange={e => { const v = e.target.value; setIts(s => ({ ...s, [i]: v })) }} />
            <span className="w-8 text-muted">{W.phases.unit}</span>
            {mark('phases', its[i] !== undefined && num(its[i]) !== p.it_mw)}
          </label>
        )
      })}
      <div className="flex flex-col gap-1">
        <label className="flex flex-wrap items-center gap-2">
          <span className="w-40 text-muted">{W.utilisation.label}</span>
          <select aria-label={W.utilisation.label} data-testid="dc-card-workload" className={`${INPUT} w-32`} disabled={readOnly}
            value={shown} onChange={e => { setKind(e.target.value as DcUtilisation); setMix({}) }}>
            {WORKLOAD_OPTIONS.map(([v, label]) => <option key={v} value={v}>{label}</option>)}
          </select>
          {mark('utilisation', kind !== null && kind !== storedKind)}
        </label>
        <p className="pl-[10.5rem] text-muted" data-testid="dc-card-workload-help">{WORKLOAD_HELP[shown]}</p>
        {MIX_FIELDS[shown].map(([k, label, unit]) => (
          <label key={k} className="flex flex-wrap items-center gap-2 pl-[10.5rem]">
            <span className="w-36 text-muted">{label}</span>
            <input aria-label={label} data-testid={`dc-card-mix-${k}`} inputMode="decimal"
              className={`${INPUT} w-16${mixBad(k) ? ' border-red-600' : ''}`} aria-invalid={mixBad(k)} disabled={readOnly}
              value={mixText(k)} onChange={e => { const v = e.target.value; setMix(s => ({ ...s, [k]: v })) }} />
            <span className="text-muted">{unit}</span>
          </label>
        ))}
      </div>
      <label className="flex flex-wrap items-center gap-2">
        <span className="w-40 text-muted">{W.critical_share.label}</span>
        <input aria-label={`${W.critical_share.label} (%)`} data-testid="dc-card-share" inputMode="decimal"
          aria-describedby="dc-card-share-help"
          className={`${INPUT} w-20${shareBad ? ' border-red-600' : ''}`} aria-invalid={shareBad} disabled={readOnly}
          value={shareText} onChange={e => setShare(e.target.value)} />
        <span className="w-8 text-muted">{W.critical_share.unit}</span>
        {shareBlank ? <AssumedChip bare testId="dc-card-chip-critical_share" /> : mark('critical_share', shareDirty)}
        {shareBlank && !shareDirty && src('critical_share')}
      </label>
      <p id="dc-card-share-help" className="pl-[10.5rem] text-muted" data-testid="dc-card-share-help">
        {plant ? CRITICAL_SHARE_HELP.plant
          : !shareBlank ? (readOnly || shareRow?.notice_fix === false ? null : CRITICAL_SHARE_HELP.typed)
            : shareFollows ? CRITICAL_SHARE_HELP.follows(shareStored) : CRITICAL_SHARE_HELP.cleared}
      </p>
      {shareRow?.notice && !shareDirty && (
        <div role="status" className="space-y-1">
          <p data-testid="dc-card-share-notice" className="text-warn">{shareRow.notice}</p>
          {!readOnly && shareRow.notice_fix !== false && (
            <Btn disabled={save.isPending} onClick={() => save.mutate({ critical_share: null })}>{CRITICAL_SHARE_FIX}</Btn>)}
        </div>
      )}
      {plant ? <PlantPueField project={project} label={W.pue_at_design.label} origin={DC_CARD_TITLE} /> : (
        <label className="flex flex-wrap items-center gap-2">
          <span className="w-40 text-muted">{W.pue_at_design.label}</span>
          <input aria-label={W.pue_at_design.label} data-testid="dc-card-pue" inputMode="decimal"
            className={`${INPUT} w-20${pueBad ? ' border-red-600' : ''}`} aria-invalid={pueBad} disabled={readOnly}
            value={pueText} onChange={e => setPue(e.target.value)} />
          <span className="w-8" aria-hidden="true" />
          {mark('pue_at_design', pue !== null && num(pue) !== pueStored)}
        </label>
      )}
      <p className="flex flex-wrap items-center gap-2" data-testid="dc-card-cooling">
        <span className="w-40 text-muted">{COOLING_LABEL}</span>
        <span className="text-text">{plant ? COOLING_FROM_PLANT : COOLING_FROM_PUE}</span>
      </p>
      <p className="mt-1 font-medium text-text">{AMBIENT_LEAD}</p>
      {AMBIENT_KEYS.map(k => (
        <label key={k} className="flex flex-wrap items-center gap-2">
          <span className="w-40 text-muted">{W[k].label}</span>
          <input aria-label={W[k].label} data-testid={`dc-card-${k}`} inputMode="decimal"
            className={`${INPUT} w-20${ambBad(k) ? ' border-red-600' : ''}`} aria-invalid={ambBad(k)} disabled={readOnly}
            value={ambText(k)} onChange={e => { const v = e.target.value; setAmb(s => ({ ...s, [k]: v })) }} />
          <span className="w-8 text-muted">{W[k].unit}</span>
          {mark(k, amb[k] !== undefined && num(amb[k]!) !== row(k)?.value)}
        </label>
      ))}
      <AssumedKey testId="dc-card-assumed-key" />
      {bad && <p role="alert" data-testid="dc-card-invalid" className="text-red-600">{problems.join(' ')}</p>}
      {!empty && !save.isPending && <p role="status" data-testid="dc-card-unsaved" className="text-muted">{UNSAVED}</p>}
      <div className="flex items-center gap-2">
        <Btn variant="primary" disabled={readOnly || save.isPending || bad || empty}
          onClick={() => save.mutate(patch, { onSuccess: reset })}>Save</Btn>
        {!empty && <Btn onClick={reset}>Discard</Btn>}
        {!readOnly && <span className="text-muted" data-testid="dc-card-save-note">
          {empty && !bad ? `${NOTHING_CHANGED} ` : ''}Rewrites the IT load and cooling profile. Undo restores it.</span>}
      </div>
      {save.data?.critical_bus && shareFollows && ( // an undo brings the stored share back
        <p role="status" data-testid="dc-card-bus-moved" className="text-text">
          {criticalBusMoved(save.data.critical_bus)}
        </p>
      )}
      {refusal && <p role="alert" data-testid="dc-load-refusal" className="text-red-600">{refusal}</p>}
      {edited && (
        <p role="alert" data-testid="dc-series-edited" className="text-amber-700">
          The IT load or cooling profile was edited after creation. Saving replaces it.{' '}
          <Btn onClick={() => save.mutate({ ...edited, overwrite_series: true }, { onSuccess: reset })}>Replace the edited profile</Btn>{' '}
          <Btn onClick={clearEdited}>Keep it</Btn>
        </p>
      )}
    </div>
  )
}

/** Expert's home for the card: Campus electrical › Inputs, as the cooling plant has. */
export function DcLoadSection() {
  const project = useUIStore(s => s.currentProject)
  const inputs = useDcLoadInputs(project)
  if (!project || !inputs.data) return null
  return (
    <PageSection title={DC_CARD_TITLE} hint="IT load, workload, critical share, PUE and the ambient the cooling sees">
      <DcLoadCard embedded />
    </PageSection>
  )
}
