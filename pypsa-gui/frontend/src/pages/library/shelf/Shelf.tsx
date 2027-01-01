// SPDX-License-Identifier: MIT
import { useLayoutEffect, useRef, type ComponentType } from 'react'
import { useLocation, useSearchParams } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { BriefcaseBusiness, CircuitBoard, FileText, Waves } from 'lucide-react'
import { Band } from '../../../ui/Band'
import { Button, TextLink } from '../../../ui/Button'
import { CheckBox, SelectBox } from '../../../ui/Choice'
import { ChoiceCard, ChoiceCards } from '../../../ui/ChoiceCard'
import { Heading } from '../../../ui/Heading'
import { StatusWord } from '../../../ui/StatusWord'
import type { Column, DataTableProps, EmptyProps, LoadingProps, Status } from '../../../ui/contracts'
import { libraryWords as w } from '../../../texts/pages/library'
import { libraryKeys, maxFitEntries, shelfIds, shelvesApi, type Entry, type Figure, type ShelfId, type Shelves } from '../api'
import { canonicalKind, entryFit, safeReturnPath, useLibraryStore, type LibraryProject } from '../libraryStore'

export interface LibraryRow { entry: Entry; why?: readonly string[] }

/** Components supplied by the foundation while these parts are built in parallel. */
export interface LibraryParts {
  DataTable: ComponentType<DataTableProps<LibraryRow>>
  Empty: ComponentType<EmptyProps>
  Loading: ComponentType<LoadingProps>
}

export interface LibraryPageProps {
  /** Caller-owned authenticated user and organization scope for cache and session selections. */
  scope: string
  parts: LibraryParts
  project?: LibraryProject
  read?: (signal?: AbortSignal, shelf?: ShelfId) => Promise<Shelves>
  viewOnly?: string
  onOpenEntry: (id: string) => void
  onCompare?: (ids: string[]) => void
}

export const shelfSymbols = {
  equipment: CircuitBoard, prices: BriefcaseBusiness, series: Waves, rules: FileText,
}

const figures = {
  price: (f: Figure) => /(?:^investment cost(?: per kilometre)?$|\bovernight cost\b)/i.test(f.label) || f.pack_key?.endsWith('.overnight'),
  failure: (f: Figure) => /^(failures a year|failure rate)$/i.test(f.label),
  life: (f: Figure) => /\b(?:life|lifetime)\b/i.test(f.label) || f.pack_key?.endsWith('.lifetime'),
}

function primaryFigure(entry: Entry) {
  return entry.figures.find(figures.price) ?? (entry.shelf === 'equipment' ? undefined : entry.figures[0])
}

function primarySource(entry: Entry) {
  const figure = primaryFigure(entry)
  return figure ? { source: figure.source, year: figure.source_year }
    : { source: entry.source, year: entry.source_year }
}

function valueOf(figure?: Figure) {
  return figure?.value == null ? w.unknown : [figure.value, figure.unit].filter(v => v !== '').join(' ')
}

function FigureCell({ figure }: { figure?: Figure }) {
  return (
    <>
      <span>{valueOf(figure)}</span>
      {figure && <p className="text-ui-small text-ink-600">
        {[figure.source ?? w.unknown, figure.source_year].filter(part => part != null).join(' · ')}
        {figure.money_year != null && <span> · {w.priceYear(figure.money_year)}</span>}
      </p>}
    </>
  )
}

function markOf(entry: Entry): Status {
  return { kind: entry.mark === 'assumed' || entry.mark === 'missing' ? 'attention' : 'neutral', word: w.marks[entry.mark] }
}

function voltageOf(entry: Entry) {
  return entry.voltages_kv.length ? `${entry.voltages_kv.join(' / ')} ${w.voltageUnit}` : w.unknown
}

const noSelection: string[] = []

export function LibraryEntries({ rows, scope, project, parts: { DataTable }, onCompare, onOpenEntry }:
  Pick<LibraryPageProps, 'scope' | 'project' | 'parts' | 'onCompare' | 'onOpenEntry'> & { rows: readonly LibraryRow[] }) {
  const { pathname, search } = useLocation()
  const address = pathname + search
  const area = useRef<HTMLDivElement>(null)
  const compared = useLibraryStore(state => state.scope === scope ? state.compared : noSelection)
  const store = useLibraryStore.getState()
  const restore = useRef(store.scope === scope ? { scope, focus: store.focus } : null)
  const open = (id: string) => {
    useLibraryStore.getState().remember(scope, address, id)
    onOpenEntry(id)
  }

  useLayoutEffect(() => {
    const root = area.current
    const focus = restore.current?.scope === scope ? restore.current.focus : null
    if (!root || focus?.address !== address) return
    const mode = root.closest('[data-size]')?.getAttribute('data-size') === 'expert' ? 'expert' : 'guided'
    const cards = root.querySelectorAll<HTMLElement>(`[data-library-mode="${mode}"] [data-library-entry]`)
    const target = Array.from(cards).find(card => card.dataset.libraryEntry === focus.id)?.querySelector('button')
    if (target) {
      target.focus()
      restore.current = null
      useLibraryStore.getState().clearFocus(scope)
    }
  }, [address, rows, scope])

  const columns: readonly Column<LibraryRow>[] = [
    { id: 'name', label: w.columns.name, value: ({ entry }) => entry.name,
      show: ({ entry, why }) => <div data-library-entry={entry.id}>
        <TextLink label={entry.name} onClick={() => open(entry.id)} />
        {entry.unreadable && <p>{w.unavailable}</p>}
        {why?.map((reason, i) => <p key={i}>{reason}</p>)}
      </div> },
    { id: 'kind', label: w.columns.kind, value: ({ entry }) => entry.kind },
    { id: 'voltage', label: w.columns.voltage, value: ({ entry }) => voltageOf(entry) },
    { id: 'size', label: w.columns.size, value: ({ entry }) => entry.size?.join(' ') ?? w.unknown },
    { id: 'price', label: rows.every(({ entry }) => entry.shelf === 'equipment') ? w.columns.price : w.columns.value,
      value: ({ entry }) => valueOf(primaryFigure(entry)) },
    { id: 'projection-year', label: w.columns.projectionYear, value: ({ entry }) => primaryFigure(entry)?.projection_year ?? w.unknown },
    { id: 'price-year', label: w.columns.priceYear, value: ({ entry }) => primaryFigure(entry)?.money_year ?? w.unknown },
    { id: 'failure', label: w.columns.failure, value: ({ entry }) => valueOf(entry.figures.find(figures.failure)),
      show: ({ entry }) => <FigureCell figure={entry.figures.find(figures.failure)} /> },
    { id: 'life', label: w.columns.life, value: ({ entry }) => valueOf(entry.figures.find(figures.life)),
      show: ({ entry }) => <FigureCell figure={entry.figures.find(figures.life)} /> },
    { id: 'source', label: w.columns.source, value: ({ entry }) => primarySource(entry).source ?? w.unknown },
    { id: 'source-year', label: w.columns.sourceYear, value: ({ entry }) => primarySource(entry).year ?? w.unknown },
    { id: 'mark', label: w.columns.mark, value: ({ entry }) => w.marks[entry.mark],
      show: ({ entry }) => <StatusWord {...markOf(entry)} /> },
    ...(project ? [{ id: 'fit', label: w.columns.fit, value: ({ entry }: LibraryRow) => w.fit[entryFit(entry, project)] }] : []),
  ]
  const visible = rows.map(({ entry }) => entry.id)

  return (
    <div className="flex flex-col gap-ui-card" ref={area}>
      {onCompare && compared.length >= 2 &&
        <div><Button label={w.compare(compared.length)} onClick={() => onCompare(compared)} /></div>}
      <div data-library-mode="guided" className="[[data-size=expert]_&]:hidden">
        <ChoiceCards label={w.entries} starts>
          {rows.map(({ entry, why }) => {
            const figure = primaryFigure(entry)
            const { source, year } = primarySource(entry)
            const summary = [entry.kind, entry.voltages_kv.length && voltageOf(entry), entry.size?.join(' ')].filter(Boolean).join(' · ')
            const detail = [
              valueOf(figure),
              figure?.projection_year != null && w.projectionYear(figure.projection_year),
              figure?.money_year != null && w.priceYear(figure.money_year),
            ].filter(Boolean).join(' · ')
            const Symbol = shelfSymbols[entry.shelf]
            return (
              <div key={entry.id} data-library-entry={entry.id}>
                <ChoiceCard title={entry.name} text={summary} detail={detail} status={markOf(entry)}
                  picture={<span className="flex min-h-ui-row items-center justify-center bg-panel"><Symbol aria-hidden="true" /></span>}
                  onSelect={() => open(entry.id)}>
                  <div className="text-ui-small text-ink-600">
                    <p>{[source ?? w.unknown, year].filter(part => part != null).join(' · ')}</p>
                    {entry.unreadable && <p>{w.unavailable}</p>}
                    {project && <p>{w.fit[entryFit(entry, project)]}</p>}
                    {why?.map((reason, i) => <p key={i}>{reason}</p>)}
                  </div>
                  {onCompare && <CheckBox label={w.compareEntry(entry.name)} checked={compared.includes(entry.id)}
                    onChange={() => useLibraryStore.getState().toggle(scope, entry.id)} />}
                </ChoiceCard>
              </div>
            )
          })}
        </ChoiceCards>
      </div>
      <div data-library-mode="expert" className="hidden [[data-size=expert]_&]:block">
        <DataTable label={w.entries} rows={rows} columns={columns} rowId={({ entry }) => entry.id}
          cap={rows.length} empty={{ text: w.noEntries }}
          select={onCompare ? { ids: compared.filter(id => visible.includes(id)), several: true,
            onSelect: selection => useLibraryStore.getState().select(scope, visible, selection) } : undefined} />
      </div>
    </div>
  )
}

export function FromUnitBand({ unit, onBack }: { unit: string; onBack: () => void }) {
  return <Band kind="openedFrom" text={w.fromUnit(unit)} action={{ label: w.backTo(unit), onClick: onBack }} />
}

const filters = ['kind', 'voltage', 'size', 'country', 'mark', 'sourceYear', 'projectionYear', 'priceYear'] as const
type Filter = typeof filters[number]
type Filters = Partial<Record<Filter, string>>

function filterValues(entry: Entry, filter: Filter, project?: LibraryProject): string[] {
  switch (filter) {
    case 'kind': return [canonicalKind(entry, project)]
    case 'voltage': return entry.voltages_kv.map(String)
    case 'size': return entry.size ? [entry.size.join(' ')] : []
    case 'country': return entry.country ? [entry.country] : []
    case 'mark': return [entry.mark]
    case 'sourceYear': {
      const { year } = primarySource(entry)
      return year == null ? [] : [String(year)]
    }
    case 'projectionYear': {
      const year = primaryFigure(entry)?.projection_year
      return year == null ? [] : [String(year)]
    }
    case 'priceYear': {
      const price = primaryFigure(entry)
      return price?.money_year == null ? [] : [String(price.money_year)]
    }
  }
}

export function useShelves(
  scope: string, read: LibraryPageProps['read'] = shelvesApi.read, enabled = true, shelf?: ShelfId,
) {
  return useQuery({
    queryKey: libraryKeys.shelves(scope, shelf),
    queryFn: ({ signal }) => shelf ? read(signal, shelf) : read(signal),
    enabled,
  })
}

interface ShelfProps extends Omit<LibraryPageProps, 'project'> {
  project?: Omit<LibraryProject, 'fits'> & { fits?: LibraryProject['fits'] }
  shelf: ShelfId
  unit?: { name: string; kind: string }
  onNavigate: (path: string) => void
}

export function Shelf({ shelf, unit, onNavigate, ...props }: ShelfProps) {
  const [params, setParams] = useSearchParams()
  const from = safeReturnPath(params.get('from'))
  const selected: Filters = Object.fromEntries(filters.map(filter => [filter, params.get(filter) ?? '']))
  const onlyFits = params.get('fit') === '1'
  const change = (key: string, value: string) => {
    const next = new URLSearchParams(params)
    if (value) next.set(key, value)
    else next.delete(key)
    setParams(next, { replace: true })
  }
  const { project: openProject, viewOnly, parts: { Loading, Empty } } = props
  const read = useShelves(props.scope, props.read, true, shelf)
  const counts = read.data?.counts
  const total = counts ? shelfIds.reduce((sum, id) => sum + counts[id].total, 0) : 0
  const projectId = openProject?.id ?? null
  const shouldReadFit = !!projectId && openProject?.fits === undefined && total > 0
  const fitTooLarge = shouldReadFit && total > maxFitEntries
  const fit = useQuery({
    queryKey: libraryKeys.fit(props.scope, projectId, total),
    queryFn: ({ signal }) => shelvesApi.fit(projectId ?? '', total, signal),
    enabled: shouldReadFit && !fitTooLarge,
  })
  const project = openProject && { ...openProject, fits: openProject.fits ?? fit.data ?? {} }
  const title = w.sections[shelf].title
  const entries = read.data?.entries.filter(entry => entry.shelf === shelf &&
    (!unit || !from || canonicalKind(entry, project) === unit.kind)) ?? []
  const rows = entries.filter(entry => (!onlyFits || !project || entryFit(entry, project) !== 'no') &&
    filters.every(filter => !selected[filter] || filterValues(entry, filter, project).includes(selected[filter] ?? '')))
    .map(entry => ({ entry }))
  const clear = () => {
    const next = new URLSearchParams(params)
    for (const key of [...filters, 'fit']) next.delete(key)
    setParams(next, { replace: true })
  }

  return (
    <section className="mx-auto flex max-w-ui-page flex-col gap-ui-card p-ui-card">
      {unit && from ? <FromUnitBand unit={unit.name} onBack={() => onNavigate(from)} /> :
        <div><TextLink label={w.backLibrary} onClick={() => onNavigate('/library')} /></div>}
      <Heading level={1} text={title} />
      {viewOnly && <Band kind="viewOnly" text={viewOnly} />}
      {read.isPending ? <Loading state="loading" what={w.librarySubject} /> : read.isError ?
        <Loading state="unreadable" what={w.error} onRetry={() => void read.refetch()} /> : (
          <>
            {!!read.data.unreadable && <p role="status">{w.unreadable(read.data.unreadable)}</p>}
            {shouldReadFit && fit.isFetching && <p role="status">{w.readingFit}</p>}
            {fitTooLarge ? <p role="status">{w.fitTooLarge}</p> :
              shouldReadFit && fit.isError && !fit.isFetching ? <div className="flex flex-wrap items-center gap-ui-field-x">
                <p role="status">{w.fitReadError}</p>
                <Button label={w.retry} onClick={() => { void fit.refetch() }} />
              </div> : null}
            <div className="flex flex-wrap items-start gap-ui-card" role="group" aria-label={w.filters}>
              {filters.map(filter => {
                const values = [...new Set(entries.flatMap(entry => filterValues(entry, filter, project)))]
                if (values.length === 0) return null
                const label = (id: string) => filter === 'mark' ? w.marks[id as Entry['mark']]
                  : filter === 'voltage' ? `${id} ${w.voltageUnit}` : id
                return <SelectBox key={filter} label={w.columns[filter]} value={selected[filter] ?? ''}
                  options={[{ id: '', label: w.all }, ...values.map(id => ({ id, label: label(id) }))]}
                  onChange={id => change(filter, id)} />
              })}
              <CheckBox label={w.fits} disabled={project ? undefined : w.noProject}
                checked={!!project && onlyFits} onChange={enabled => change('fit', enabled ? '1' : '')} />
            </div>
            {rows.length ? (
              <><p role="status">{w.shown(rows.length)}</p><LibraryEntries {...props} project={project} rows={rows} /></>
            ) : <Empty text={onlyFits && project ? w.noFits : entries.length ? w.noFiltered : w.noEntries}
              action={entries.length ? { label: w.showAll, onClick: clear } : undefined} />}
          </>
        )}
    </section>
  )
}
