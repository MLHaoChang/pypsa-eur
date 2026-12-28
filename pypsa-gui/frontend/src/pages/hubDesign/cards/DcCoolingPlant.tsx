/** The data-centre cooling plant (DC 13 S2b; UX 43 points 1–7, owner DC-COH-D1-COOL): its one
 *  editing home is section 5, Assets & sizing. Guided picks the cooling type and chilled-water
 *  storage; Expert edits every field. Saving goes through `PUT .../dc-load` with the whole
 *  `cooling` block (null turns it off), as the other DC set-up values do. Under the fields, the
 *  plant's results from the last solve: annual PUE, water use and the hourly PUE. */
import { useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { campusApi, errorText, type CoolingPlantSpec } from '../../../api/campusElectrical'
import { AssumedChip, AssumedOnlyKey, DEFAULT_VALUE_KEY } from '../../../components/AssumedChip'
import { CHART_HEIGHT, ChartFrame, ChartSourceProvider } from '../../../components/charts/chartTheme'
import { Btn, PageSection, Seg, StatCard } from '../../../components/PageKit'
import ResultsOutOfDate, { OUT_OF_DATE_ACTION } from '../../../components/ResultsOutOfDate'
import { uncheckedKindsSentence, useStaleRunKinds } from '../../../hooks/useStaleRunKinds'
import { useUIStore } from '../../../store/uiStore'
import { openCoolingPlantInExpert } from '../../../layout/flowNavigation'
import { usePanelSectionScroll } from '../../usePanelSectionScroll'
import { nk } from '../../../utils/queryKeys'
import { invalidateNetworkQueries } from '../../../utils/projectActions'
import { CHART_AXIS, CHART_GRID, CHART_TOOLTIP, timeAxis, yAxisLabel } from '../../results/shared'
import {
  AUTO_SIZED, COOLING_FIELD, COOLING_MODE_HINT, COOLING_MODE_OPTIONS, COOLING_TITLE, COOLING_TYPE_FIELD,
  FROM_LAST_SOLVE, GUIDED_FIELDS, runFirst, STORAGE_FIELD, STORAGE_ON_DEFAULT_MWH, STORAGE_OPTIONS,
  changes, coolingRefusal, expertFields, fmtPue, fmtWater, fmtWue, isAssumed, modeOf, parseField, showsWater, shown, withField,
  type CoolingField, type CoolingMode,
} from '../coolingPlantForm'
import { INPUT, useCoolingPlant, useCoolingSpec } from './coolingPlantData'

/** The anchor "Open in Expert" and the section-4 link land on (`usePanelSectionScroll`). */
export const COOLING_PANEL_SECTION = 'dc-cooling-plant'

function useSaveCooling(project: string) {
  const qc = useQueryClient()
  const [refusal, setRefusal] = useState<string | null>(null)
  const save = useMutation({
    mutationFn: (cooling: CoolingPlantSpec | null) => campusApi.setDcLoad(project, { cooling }),
    onMutate: () => setRefusal(null),
    onSuccess: () => {
      for (const queryKey of [nk(project, 'adequacy', 'eh_template'), ['eh-template', project],
        nk(project, 'loads'), ['series-current', project]]) void qc.invalidateQueries({ queryKey })
      invalidateNetworkQueries(qc, project)
    },
    onError: e => {
      const field = (e as { response?: { data?: { detail?: { field?: string } } } })?.response?.data?.detail?.field
      setRefusal(coolingRefusal(field, errorText(e)))
    },
  })
  return { save, refusal }
}

/** One number field: its label, the value (blank chiller = "Auto-sized"), its unit, the assumed chip. */
function NumberField({ f, spec, text, onText, readOnly, error }: {
  f: CoolingField; spec: CoolingPlantSpec; text: string | undefined; onText: (v: string) => void
  readOnly: boolean; error: boolean
}) {
  const { label, unit } = COOLING_FIELD[f]
  const value = text ?? shown(spec, f)
  return (
    <label className="flex items-center gap-2">
      <span className="w-44 text-muted">{label}</span>
      <input aria-label={label} data-testid={`cooling-${f}`} inputMode="decimal"
        className={`${INPUT} w-20${error ? ' border-red-600' : ''}`} aria-invalid={error} disabled={readOnly}
        value={value} placeholder={f === 'chiller_mw_th' ? AUTO_SIZED : undefined} onChange={e => onText(e.target.value)} />
      <span className="text-muted">{unit}</span>
      {isAssumed(spec, f) && <AssumedChip bare testId={`cooling-assumed-${f}`} />}
    </label>
  )
}

/** The plant's inputs. Guided: cooling type and storage (its size when on). Expert: every field. */
export function DcCoolingPlantFields({ expert = false }: { expert?: boolean }) {
  const project = useUIStore(s => s.currentProject)
  const stored = useCoolingSpec(project)
  const readOnly = useUIStore(s => s.readOnly)
  const { save, refusal } = useSaveCooling(project ?? '')
  const [draft, setDraft] = useState<Partial<Record<CoolingField, string>>>({})
  if (!project || stored === undefined) return null
  const mode = modeOf(stored)
  const spec = stored ?? {}
  const busy = readOnly || save.isPending
  const setMode = (m: CoolingMode) => {
    if (busy || m === mode) return
    setDraft({})
    save.mutate(m === 'off' ? null : withField(spec, 'type', m))
  }
  const storageOn = (spec.storage_mwh_th ?? 0) > 0
  const setStorage = (on: 'off' | 'on') => {
    if (busy || (on === 'on') === storageOn) return
    setDraft(d => ({ ...d, storage_mwh_th: undefined }))
    save.mutate(withField(spec, 'storage_mwh_th', on === 'on' ? STORAGE_ON_DEFAULT_MWH : null))
  }
  const fields = (expert ? expertFields(spec) : GUIDED_FIELDS).filter(f => f !== 'storage_mwh_th' || storageOn)
  const parsed = Object.entries(draft).filter(([, t]) => t !== undefined)
    .map(([f, t]) => [f as CoolingField, parseField(f as CoolingField, t as string)] as const)
  const errors = parsed.flatMap(([f, r]) => ('error' in r ? [[f, r.error] as const] : []))
  const next = parsed.reduce<CoolingPlantSpec>((s, [f, r]) => ('value' in r && changes(spec, f, r.value) ? withField(s, f, r.value) : s), spec)
  const changed = parsed.some(([f, r]) => 'value' in r && changes(spec, f, r.value))
  const anyAssumed = mode !== 'off' && (isAssumed(spec, 'type') || fields.some(f => isAssumed(spec, f)))
  return (
    <div data-testid="dc-cooling-plant-fields" data-mode={mode} className="flex flex-col gap-1 text-xs">
      <div className="flex items-center gap-2">
        <span className="w-44 text-muted">{COOLING_TYPE_FIELD}</span>
        <Seg value={mode} onChange={setMode} title={COOLING_TYPE_FIELD}
          options={COOLING_MODE_OPTIONS.map(([value, label]) => ({ value, label }))} />
        {mode !== 'off' && isAssumed(spec, 'type') && <AssumedChip bare testId="cooling-assumed-type" />}
      </div>
      <p className="text-muted" data-testid="cooling-mode-hint">{COOLING_MODE_HINT[mode]}</p>
      {mode !== 'off' && (
        <div className="flex items-center gap-2">
          <span className="w-44 text-muted">{STORAGE_FIELD}</span>
          <Seg value={storageOn ? 'on' : 'off'} onChange={setStorage} title={STORAGE_FIELD}
            options={STORAGE_OPTIONS.map(([value, label]) => ({ value, label }))} />
        </div>
      )}
      {mode !== 'off' && fields.map(f => (
        <NumberField key={f} f={f} spec={spec} text={draft[f]} readOnly={readOnly}
          error={errors.some(([e]) => e === f)} onText={v => setDraft(d => ({ ...d, [f]: v }))} />
      ))}
      {anyAssumed && <AssumedOnlyKey words={DEFAULT_VALUE_KEY} testId="cooling-assumed-key" />}
      {errors.length > 0 && (
        <p role="alert" data-testid="cooling-invalid" className="text-red-600">{errors.map(([, m]) => m).join(' ')}</p>
      )}
      {mode !== 'off' && fields.length > 0 && (
        <div className="flex items-center gap-2">
          <Btn variant="primary" disabled={busy || errors.length > 0 || !changed}
            onClick={() => save.mutate(next, { onSuccess: () => setDraft({}) })}>
            Save
          </Btn>
          <span className="text-muted">Rewrites the cooling profile. Undo restores it.</span>
        </div>
      )}
      {refusal && <p role="alert" data-testid="cooling-refusal" className="text-red-600">{refusal}</p>}
    </div>
  )
}

/** The plant's results under its inputs: from the last solve, or one line before it. */
export function DcCoolingPlantResults() {
  const project = useUIStore(s => s.currentProject)
  const stored = useCoolingSpec(project)
  const q = useCoolingPlant(project, !!stored)
  // An edit that clears the solve (a plant change does) leaves no figures: the flow's stale flag tells
  // that from a project never solved (review-ux (ag)).
  const stale = useStaleRunKinds().includes('Optimisation')
  const guided = useUIStore(s => s.uiMode) !== 'expert'
  if (!stored || !q.data?.plant) return null
  const view = q.data
  if (view.run_state == null) {
    return stale
      ? <div data-testid="cooling-results-withheld"><ResultsOutOfDate /></div>
      : <p data-testid="cooling-results-before-solve" className="text-xs text-muted">{runFirst(OUT_OF_DATE_ACTION[guided ? 'guided' : 'expert'])}.</p>
  }
  const periods = Object.entries(view.plant.periods)
  const many = periods.length > 1
  const outOfDate = view.run_state === 'out_of_date'
  const step = Math.max(1, Math.ceil(view.plant.pue_hourly.length / 1500))
  const data = view.plant.snapshots
    .map((t, i) => ({ t: t.slice(0, 16).replace('T', ' '), pue: view.plant.pue_hourly[i] }))
    .filter((_r, i) => i % step === 0)
  return (
    <div data-testid="cooling-results" data-run-state={view.run_state} className="flex flex-col gap-2 text-xs">
      <p className="font-medium text-text">{FROM_LAST_SOLVE}</p>
      {outOfDate && <ResultsOutOfDate figures />}
      {view.run_state === 'not_compared' && (
        <p data-testid="cooling-results-not-checked" className="text-muted">{uncheckedKindsSentence(['Optimisation'])}</p>
      )}
      {periods.map(([label, p]) => (
        <div key={label} data-testid={`cooling-tiles-${label}`} className="grid grid-cols-3 gap-2">
          <StatCard eyebrow={many ? `Annual PUE · ${label}` : 'Annual PUE'} value={<span data-testid="cooling-tile-pue">{fmtPue(p.pue)}</span>} />
          {showsWater(p) && <>
            <StatCard eyebrow="Water use (WUE)" unit="L/kWh" value={<span data-testid="cooling-tile-wue">{fmtWue(p.wue_l_per_kwh)}</span>} />
            <StatCard eyebrow="Water" unit="m³" value={<span data-testid="cooling-tile-water">{fmtWater(p.water_m3)}</span>} />
          </>}
        </div>
      ))}
      <ChartSourceProvider value={{ line: null, stale: outOfDate }}>
        <ChartFrame testId="cooling-pue-chart" title="Hourly PUE" hint="hours without IT load are left out">
          <ResponsiveContainer width="100%" height={CHART_HEIGHT.sm}>
            <LineChart data={data} margin={{ top: 18, right: 16, left: 0, bottom: 0 }}>
              <CartesianGrid {...CHART_GRID} />
              <XAxis dataKey="t" {...CHART_AXIS} minTickGap={40} {...timeAxis(data.length)} height={34}
                label={{ value: 'Hour', position: 'insideBottom', offset: 0, fontSize: 10.5, fill: 'var(--color-axis)' }} />
              <YAxis {...CHART_AXIS} domain={['auto', 'auto']} label={yAxisLabel('PUE')} />
              <Tooltip {...CHART_TOOLTIP} />
              <Line type="monotone" dataKey="pue" name="PUE" stroke="var(--color-series-1)" dot={false}
                isAnimationActive={false} connectNulls={false} />
            </LineChart>
          </ResponsiveContainer>
        </ChartFrame>
      </ChartSourceProvider>
    </div>
  )
}

/** Section 5's block: the inputs, then the results. */
export function DcCoolingPlantBlock({ expert = false }: { expert?: boolean }) {
  const project = useUIStore(s => s.currentProject)
  const stored = useCoolingSpec(project)
  // The section-4 link and Guided's "Open in Expert" land here, once the block is on screen.
  usePanelSectionScroll(expert ? 'campusElectrical' : 'hubDesign', stored !== undefined)
  if (!project || stored === undefined) return null
  return (
    <div data-testid="dc-cooling-plant" data-panel-section={COOLING_PANEL_SECTION}
      className={`flex flex-col gap-2 text-xs${expert ? '' : ' rounded border border-border bg-panel p-4'}`}>
      {!expert && <p className="font-medium text-text">{COOLING_TITLE}</p>}
      <DcCoolingPlantFields key={project} expert={expert} />
      <DcCoolingPlantResults />
      {!expert && (
        <button type="button" data-testid="cooling-open-expert" onClick={openCoolingPlantInExpert}
          className="self-start text-[11px] text-link underline">
          Open the cooling plant in Expert ›
        </button>
      )}
    </div>
  )
}

/** Expert's home for the plant: its own section in Campus electrical › Inputs (UX 43 point 1). */
export function DcCoolingPlantSection() {
  const project = useUIStore(s => s.currentProject)
  const stored = useCoolingSpec(project)
  if (!project || stored === undefined) return null
  return (
    <PageSection title={COOLING_TITLE} hint="Chillers, free cooling, chilled-water storage and water">
      <DcCoolingPlantBlock expert />
    </PageSection>
  )
}

