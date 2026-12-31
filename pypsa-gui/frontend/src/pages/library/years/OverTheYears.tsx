// SPDX-License-Identifier: MIT
import { useId, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { libraryYearsText as w } from '../../../texts/pages/libraryYears'
import { Band } from '../../../ui/Band'
import { Button } from '../../../ui/Button'
import { Switch } from '../../../ui/Choice'
import { Field } from '../../../ui/Field'
import { Heading } from '../../../ui/Heading'
import { ValueOverYears } from '../../../ui/charts/years/ValueOverYears'
import type { ChartSeries, YearPoint } from '../../../ui/contracts'
import { yearsApi, yearsKey, type Quantity, type YearsAnswer, type YearSeries } from './api'
import { applyAnnualRate, axisRefusal, distinctYears, heldProjection, ordered, ownProjection, startDraft, type OwnDraft } from './projection'
import { Sources, sourceBasis } from './Sources'

type Projection = keyof typeof w.projections

export interface OverTheYearsProps {
  /** The authorized user and organization, as for the Library shelves. */
  scope: string
  entryId: string
  stageYears: readonly number[]
  today: number
  read?: typeof yearsApi.read
  /** Hands off local numbers after an explicit click. The caller owns any change. */
  onUse?: (points: readonly YearPoint[]) => void
  viewOnly?: string
}

type Drafts = Readonly<Record<string, OwnDraft>>
type ReadProps = Pick<OverTheYearsProps, 'stageYears' | 'today' | 'onUse' | 'viewOnly'>

function LeftOut({ items }: { items: YearsAnswer['left_out'] }) {
  if (!items.length) return null
  return <section className="grid gap-ui-field-x">
    <Heading level={3} text={w.leftOut} />
    <dl className="grid gap-ui-field-x">
      {items.map(({ what, why }, i) => <div key={i}><dt className="font-semibold">{what}</dt><dd>{why}</dd></div>)}
    </dl>
  </section>
}

function RateFields({ draft, unit, onChange, onRate }: {
  draft: OwnDraft
  unit: string
  onChange: (key: 'startYear' | 'startValue' | 'rate', value: string) => void
  onRate: () => void
}) {
  const id = useId()
  return <div className="grid gap-ui-field-x">
    <form className="grid items-end gap-ui-field-x sm:grid-cols-2 xl:grid-cols-4" onSubmit={event => { event.preventDefault(); onRate() }}>
      <Field id={`${id}-year`} label={w.startYear} input={{ type: 'number' }}
        value={draft.startYear} onChange={value => onChange('startYear', value)} />
      <Field id={`${id}-value`} label={w.startValue} input={{ type: 'number' }} unit={unit}
        value={draft.startValue} onChange={value => onChange('startValue', value)} />
      <Field id={`${id}-rate`} label={w.rate} input={{ type: 'number' }}
        value={draft.rate} onChange={value => onChange('rate', value)} />
      <div><Button label={w.applyRate} type="submit" onClick={() => {}} /></div>
    </form>
    {draft.fault && <p role="alert" className="text-failed">{draft.fault}</p>}
  </div>
}

function Plot({ series, points, overlays, mode, today, stageYears, heldYear, showBetween, onMove }: {
  series: YearSeries
  points: readonly YearPoint[]
  overlays: readonly ChartSeries[]
  mode: Projection
  heldYear?: number
  showBetween: boolean
  today: number
  stageYears: readonly number[]
  onMove?: (year: number, value: number) => void
}) {
  const [table, setTable] = useState(false)
  const label = mode === 'own' ? w.ownTitle : mode === 'low' ? w.low(series.label)
    : mode === 'high' ? w.high(series.label) : series.label
  const onePublished = points.filter(point => point.value != null).length === 1 &&
    points.some(point => point.kind === 'published' && point.value != null)
  const hasPublished = points.some(point => point.kind === 'published' && point.value != null)
  const heldWords = heldYear === undefined ? undefined : w.held(heldYear)
  const rangeYears = (kind: 'assumed' | 'published') => mode === 'own' || mode === 'constant' ? ''
    : distinctYears(series.points.filter(p => p.range_kind === kind && (p.low != null || p.high != null))
      .map(p => p.year)).join(', ')
  const assumedRanges = rangeYears('assumed')
  const publishedRanges = rangeYears('published')
  return <div className="grid min-w-0 gap-ui-field-x">
    <ValueOverYears label={label} unit={series.unit} points={points} others={overlays}
      stageYears={stageYears} today={today}
      table={{ open: table, onToggle: () => setTable(open => !open) }}
      empty={w.empty} onMove={onMove} onMoving={onMove} step={mode === 'own' ? 0.01 : undefined}
      heldWords={heldWords} pointsOnly={mode === 'own' ? w.ownPoints : heldWords} />
    <p>
      {[series.source, series.source_year, sourceBasis(series)].filter(part => part != null && part !== '').join(' · ')}
    </p>
    {series.capacity_basis && series.capacity_basis !== 'not_applicable' && <p>{w.capacityBasis(series.capacity_basis)}</p>}
    {series.licence && <p className="text-ui-small text-ink-600">{w.licence} · {series.licence}</p>}
    {onePublished && <p>{w.onePublished}</p>}
    {showBetween && <p>{w.between}</p>}
    {assumedRanges && <p>{w.assumedRange(assumedRanges)}</p>}
    {publishedRanges && <p>{w.publishedRange(publishedRanges)}</p>}
    {heldWords && !hasPublished && <p>{heldWords}</p>}
    {series.notes.map((note, i) => <p key={i} className="text-ui-small text-ink-600">{note}</p>)}
  </div>
}

const hasBetween = (points: readonly YearPoint[]) => points.some(p => p.kind === 'between' && p.value != null)

function chartSource(series: YearSeries): ChartSeries {
  const label = [series.label, series.source, series.source_year].filter(part => part != null && part !== '').join(' · ')
  const between = hasBetween(series.points)
  return {
    id: series.id, label: between ? w.withBetween(label) : label, form: between ? 'dashed' : undefined,
    points: series.points.map(point => ({ x: point.year, y: point.value })),
  }
}

function View({ data, stageYears, today, onUse, viewOnly, draftFor, saveDraft }: ReadProps & {
  data: YearsAnswer
  draftFor: (series: YearSeries) => OwnDraft | undefined
  saveDraft: (series: YearSeries, update: (draft: OwnDraft) => OwnDraft) => void
}) {
  const [selectedQuantity, setQuantity] = useState<Quantity>()
  const [mainId, setMain] = useState<string>()
  const [checked, setChecked] = useState<readonly string[]>([])
  const [mode, setMode] = useState<Projection>('central')
  const [sourcesOpen, setSourcesOpen] = useState(false)
  const sourcesId = useId()
  const quantities = [...new Set(data.series.map(series => series.quantity))]
  const quantity = selectedQuantity && quantities.includes(selectedQuantity) ? selectedQuantity : quantities[0]
  const sources = data.series.filter(s => s.quantity === quantity)
  const main = sources.find(s => s.id === mainId) ?? sources[0]

  if (!main) return <><p role="status">{w.empty}</p><LeftOut items={data.left_out} /></>

  const central = ordered(main.points)
  const years = distinctYears([...central.map(p => p.year), ...stageYears])
  const held = heldProjection(central, years, today)
  const projections = (Object.keys(w.projections) as Projection[]).filter(key => {
    if (key === 'low' || key === 'high') return central.some(p => p[key] != null)
    if (key === 'constant') return !!held
    if (key === 'own') return !viewOnly
    return true
  })
  const active = projections.includes(mode) ? mode : 'central'
  const draft = draftFor(main) ?? startDraft(central, stageYears, today)
  const own = active === 'own'
  const points = own ? ownProjection(central, years, draft.changes)
    : active === 'constant' && held ? held.points
    : active === 'low' || active === 'high' ? central.map(p => ({
      ...p, value: p[active] ?? null, kind: p.range_kind ?? p.kind,
    }))
    : central
  const compared = sources.filter(s => s.id !== main.id && checked.includes(s.id) && !axisRefusal(main, s))
  const overlays = compared.map(chartSource)
  const between = points.filter(point => point.kind === 'between' && point.value != null)
  const showBetween = between.length > 0 || compared.some(series => hasBetween(series.points))
  if (between.length && points.some(point => point.kind === 'published' && point.value != null)) {
    // The shared plot shows isolated overlay points as dots and leaves the main published marks intact.
    overlays.unshift({ id: 'projection:between', label: w.betweenLegend,
      points: between.flatMap(point => [{ x: point.year, y: point.value }, { x: point.year, y: null }]) })
  }
  if (own) {
    overlays.unshift({ id: 'own-projection', label: w.ownTitle, points: points.map(p => ({ x: p.year, y: p.value })) })
  } else if (active === 'constant' && held && !held.points.some(p => p.kind === 'published' && p.value != null)) {
    overlays.unshift({ id: 'held-projection', label: w.held(held.last.year), form: 'dashed',
      points: [held.last, ...held.held].map(p => ({ x: p.year, y: p.value })) })
  }
  const changes = (update: (value: OwnDraft) => OwnDraft) => saveDraft(main, update)
  const move = (year: number, value: number) => changes(old => ({ ...old, changes: { ...old.changes, [year]: value } }))
  const use = onUse && own && !draft.fault && points.some(point => point.value != null) ? () => onUse(points) : undefined

  return <>
    <div className="flex flex-wrap gap-ui-card">
      <Switch label={w.quantity} options={quantities.map(id => ({ id, label: w.quantities[id] }))}
        value={quantity} onChange={id => { setQuantity(id); setMain(undefined); setMode('central') }} />
      <Switch label={w.projection} options={projections.map(id => ({ id, label: w.projections[id] }))}
        value={active} onChange={setMode} />
    </div>
    <div className={sourcesOpen ? 'grid items-start gap-ui-card lg:grid-cols-3' : 'grid gap-ui-card'}>
      <div className="grid min-w-0 gap-ui-card lg:col-span-2">
        {own && <p className="font-semibold">{w.ownNotice}</p>}
        <Plot key={JSON.stringify([quantity, main.id, active])} series={main} points={points}
          mode={active} overlays={overlays} today={today} stageYears={stageYears} showBetween={showBetween}
          heldYear={active === 'constant' ? held?.last.year : undefined} onMove={own ? move : undefined} />
        {own && <>
          <RateFields draft={draft} unit={main.unit}
            onChange={(key, value) => changes(old => ({ ...old, [key]: value, fault: undefined }))}
            onRate={() => changes(old => applyAnnualRate(old, points.map(p => p.year)))} />
          {onUse && <div><Button label={w.use} disabled={use ? undefined : draft.fault ?? w.empty} onClick={() => use?.()} /></div>}
        </>}
        <div>
          <Button label={sourcesOpen ? w.hideSources : w.showSources} expanded={sourcesOpen} controls={sourcesId}
            onClick={() => setSourcesOpen(open => !open)} />
        </div>
      </div>
      <aside id={sourcesId} hidden={!sourcesOpen} className="min-w-0">
        <Sources key={quantity} series={sources} main={main} shown={checked}
          onMain={id => { setMain(id); setChecked(old => [...new Set([...old, main.id])]); setMode('central') }}
          onToggle={(id, enabled) => setChecked(old => enabled ? [...new Set([...old, id])] : old.filter(key => key !== id))} />
      </aside>
    </div>
    <LeftOut items={data.left_out} />
  </>
}

export function OverTheYears({ scope, entryId, stageYears, today, read = yearsApi.read, onUse, viewOnly }: OverTheYearsProps) {
  const [drafts, setDrafts] = useState<Drafts>({})
  const query = useQuery({
    queryKey: yearsKey(scope, entryId), retry: false,
    queryFn: async ({ signal }) => {
      const data = await read(entryId, signal)
      if (data.entry_id !== entryId) throw new Error(w.failed)
      return data
    },
  })
  // Keep local values by identity while the chart itself resets when the entry or quantity changes.
  const draftKey = (series: YearSeries) => JSON.stringify([scope, entryId, series.id, series.quantity, series.unit, series.money_year])
  return <section aria-label={w.title} className="mx-auto grid max-w-ui-page gap-ui-card p-ui-card text-ui text-text">
    <Heading level={2} text={w.title} />
    {viewOnly && <Band kind="viewOnly" text={viewOnly} />}
    {query.isPending ? <p role="status">{w.loading}</p> : query.isError ? (
      <div role="alert" className="grid justify-items-start gap-ui-field-x">
        <p>{w.failed}</p><Button label={w.retry} onClick={() => void query.refetch()} />
      </div>
    ) : <View key={JSON.stringify([scope, entryId])} data={query.data} stageYears={stageYears} today={today}
      viewOnly={viewOnly} onUse={viewOnly ? undefined : onUse} draftFor={series => drafts[draftKey(series)]}
      saveDraft={(series, update) => setDrafts(old => {
        const key = draftKey(series)
        return { ...old, [key]: update(old[key] ?? startDraft(ordered(series.points), stageYears, today)) }
      })} />}
  </section>
}
