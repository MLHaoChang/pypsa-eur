// SPDX-License-Identifier: MIT
import { useState } from 'react'
import { useQueries, useQuery } from '@tanstack/react-query'
import { Button, TextLink } from '../../../ui/Button'
import { Heading } from '../../../ui/Heading'
import { SourceMark, SOURCE_WORDS } from '../../../ui/SourceMark'
import { StatusWord } from '../../../ui/StatusWord'
import { ValueOverYears } from '../../../ui/charts/years/ValueOverYears'
import { libraryCompareWords as w } from '../../../texts/pages/libraryCompare'
import { libraryKeys, type Entry, type Figure, type ShelfId } from '../api'
import { readLibraryEntries, shelfForEntryId } from '../entryReader'
import { useLibraryStore } from '../libraryStore'
import { yearsApi, yearsKey, type YearSeries } from '../years/api'
import { compareRows, comparableYears, crossover, hasSplitInvestment } from './comparison'

export interface CompareProps {
  scope: string
  ids: readonly string[]
  onOpenEntry: (id: string) => void
  onBack: () => void
  readYears?: typeof yearsApi.read
}

interface EntryColumn {
  id: string
  entry?: Entry
  name: string
}

interface NamedSeries {
  column: EntryColumn
  series: YearSeries
}

const number = new Intl.NumberFormat(undefined, { maximumSignificantDigits: 21 })
const yearsEntry = /^(?:pack|reference|outlook):/
const costQuantities = ['investment', 'price', 'upkeep'] as const

function FigureValue({ figure, name }: { figure: Figure | null; name: string }) {
  if (!figure) return <span>{w.notGiven}</span>
  const value = figure.value
  if (value == null || (typeof value === 'number' && !Number.isFinite(value))) return <span>{w.missing}</span>
  const source = [figure.source, figure.source_year].filter(part => part != null && part !== '').join(' · ')
  return <div className="space-y-1">
    <div className="flex flex-wrap items-baseline gap-x-2">
      <p className="font-semibold tabular-nums">{typeof value === 'number' ? number.format(value) : value}{figure.unit && ` ${figure.unit}`}</p>
      {figure.assumed && <SourceMark kind="assumed" of={figure.label} />}
    </div>
    {figure.money_year != null && <p className="text-ui-small text-ink-600">{w.moneyYear(figure.money_year)}</p>}
    {figure.projection_year != null && <p className="text-ui-small text-ink-600">{w.projectionYear(figure.projection_year)}</p>}
    <details>
      <summary className="ui-focus cursor-pointer text-ui-small underline" aria-label={w.sourceFor(name)}>{w.source}</summary>
      <p className="break-words text-ui-small text-ink-600">{source || w.missing}</p>
    </details>
  </div>
}

function CompareTable({ columns, onOpenEntry, remove }: {
  columns: readonly EntryColumn[]
  onOpenEntry: CompareProps['onOpenEntry']
  remove: (id: string) => void
}) {
  const rows = compareRows(columns.map(column => column.entry))
  return <div className="ui-focus min-w-0 overflow-x-auto" role="region" aria-label={w.figures} tabIndex={0}>
    <table className={`w-full border-collapse text-left text-ui ${columns.length === 4 ? 'min-w-5xl' : ''}`}>
      <caption className="sr-only">{w.figures}</caption>
      <thead>
        <tr className="border-b border-line align-top">
          <th scope="col" className="min-w-ui-label p-ui-field-x align-bottom">{w.figure}</th>
          {columns.map(column => <th key={column.id} scope="col" className="min-w-ui-input p-ui-field-x">
            {column.entry && !column.entry.unreadable
              ? <TextLink label={column.name} onClick={() => onOpenEntry(column.id)} />
              : <p className="font-semibold">{column.name}</p>}
            {column.entry?.unreadable && <p className="text-ui-small text-ink-600">{w.unreadable}</p>}
            <div className="flex flex-wrap items-center gap-x-ui-field-x">
              {column.entry && <StatusWord kind="neutral" word={w.marks[column.entry.mark]} />}
              <TextLink label={w.remove} ariaLabel={w.removeEntry(column.entry?.name ?? column.id)} onClick={() => remove(column.id)} />
            </div>
          </th>)}
        </tr>
      </thead>
      <tbody>
        {rows.length === 0 && <tr><td className="p-ui-field-x" colSpan={columns.length + 1}>{w.noFigures}</td></tr>}
        {rows.map((row, index) => <tr key={index} className={`border-b border-line align-top ${row.state === 'different' ? 'bg-chosen-tint' : ''}`}>
          <th scope="row" className="p-ui-field-x">
            <p className="font-semibold">{row.label}</p>
            {row.state !== 'same' && <p className="text-ui-small text-ink-600">{w.rowStates[row.state]}</p>}
          </th>
          {row.figures.map((figure, i) => <td key={columns[i].id} className="p-ui-field-x">
            <FigureValue figure={figure} name={columns[i].name} />
          </td>)}
        </tr>)}
      </tbody>
    </table>
  </div>
}

function centralPoints(series: YearSeries) {
  return series.points.filter(point => Number.isSafeInteger(point.year)).map(({ year, value, kind }) => ({
    year, kind, value: value != null && Number.isFinite(value) ? value : null,
  }))
}

function overlayLabel({ column, series }: NamedSeries) {
  const label = `${column.name} · ${series.label}`
  return series.points.some(point => point.kind === 'assumed')
    ? `${label} · ${SOURCE_WORDS.assumed}` : label
}

function CompareChart({ series }: { series: readonly NamedSeries[] }) {
  const [table, setTable] = useState(false)
  const [first, ...others] = series
  const cross = crossover(first.series, others[0].series)
  const separator = first.series.unit.indexOf('/')
  const divisor = separator === -1 ? '' : first.series.unit.slice(separator + 1)
  return <div className="grid min-w-0 gap-ui-field-x">
    {cross != null && <Heading text={w.costsLess(cross, first.series.quantity, others[0].column.name, first.column.name, divisor)} level={2} />}
    {cross != null && [first, others[0]].some(item => item.series.points.some(point => point.kind === 'assumed'))
      && <p>{w.basedOnAssumptions}</p>}
    <p className="text-ui-small text-ink-600">{w.centralProjection(first.series.unit)} · {w.moneyYear(first.series.money_year!)}</p>
    <ValueOverYears label={overlayLabel(first)} unit={first.series.unit} points={centralPoints(first.series)}
      others={others.map(item => ({
        id: item.column.id, label: overlayLabel(item), points: centralPoints(item.series).map(({ year, value }) => ({ x: year, y: value })),
      }))}
      stageYears={[]} table={{ open: table, onToggle: () => setTable(!table) }} empty={w.noComparableYears} />
  </div>
}

function selectSeries(available: readonly NamedSeries[]) {
  for (const quantity of costQuantities) {
    const eligible = available.filter(item => item.series.quantity === quantity)
    for (const first of eligible) {
      const group = [first]
      for (const next of eligible) {
        if (!group.some(item => item.column.id === next.column.id)
          && comparableYears(first.series, next.series)) group.push(next)
      }
      if (group.length >= 2) return group
    }
  }
  return []
}

export function Compare({ scope, ids, onOpenEntry, onBack, readYears = yearsApi.read }: CompareProps) {
  const [removed, setRemoved] = useState<{ scope: string; ids: readonly string[] }>({ scope, ids: [] })
  const remaining = [...new Set(ids)].filter(id => removed.scope !== scope || !removed.ids.includes(id))
  const visible = remaining.slice(0, 4)
  const neededShelves = [...new Set(visible.map(shelfForEntryId)
    .filter((shelf): shelf is ShelfId => shelf !== null))]
  const catalogue = useQuery({
    queryKey: [...libraryKeys.shelves(scope), 'selected entries',
      ...neededShelves.map(shelf => libraryKeys.shelves(scope, shelf)), visible],
    queryFn: ({ signal }) => readLibraryEntries(visible, signal),
    enabled: visible.length >= 2,
    retry: false,
  })
  const columns = visible.map(id => {
    const entry = catalogue.data?.get(id)
    return { id, entry, name: entry?.name ?? w.unknownEntry }
  })
  const supported = columns.filter(({ id, entry }) => entry && !entry.unreadable && yearsEntry.test(id))
  const yearQueries = useQueries({ queries: (visible.length >= 2 ? supported : []).map(column => ({
    queryKey: yearsKey(scope, column.id),
    queryFn: ({ signal }: { signal: AbortSignal }) => readYears(column.id, signal),
    retry: false,
  })) })
  const candidates = yearQueries.flatMap(({ data }, i) => data?.entry_id === supported[i].id
    ? data.series.filter(series => centralPoints(series).some(point => point.value != null))
      .map(series => ({ column: supported[i], series }))
    : [])
  const split = columns.filter(column => hasSplitInvestment(column.entry))
  const series = selectSeries(candidates.filter(item => !split.some(column => column.id === item.column.id)))
  const remove = (id: string) => {
    useLibraryStore.getState().select(scope, [id], [])
    setRemoved(state => ({ scope, ids: [...(state.scope === scope ? state.ids : []), id] }))
  }

  return <section className="grid min-w-0 gap-ui-card text-text">
    <Heading text={w.title} level={1} aside={<Button label={w.back} onClick={onBack} />} />
    {visible.length < 2 ? <p>{w.chooseAnother}</p>
      : catalogue.isPending ? <p role="status">{w.loadEntries}</p>
      : catalogue.isError ? <div className="flex flex-wrap items-center gap-ui-field-x">
        <p role="alert">{w.entryReadError}</p>
        <Button label={w.retry} onClick={() => { void catalogue.refetch() }} />
      </div> : <>
        {remaining.length > 4 && <p>{w.firstFour}</p>}
        {split.map(column => <p key={column.id}>{w.splitInvestment(column.name)}</p>)}
        {series.length >= 2 ? <CompareChart series={series} />
          : yearQueries.some(query => query.isPending) ? <p role="status">{w.loadYears}</p>
          : yearQueries.some(query => query.isError) ? <p role="status">{w.yearsReadError}</p>
          : supported.length >= 2 ? <p>{w.noComparableYears}</p> : null}
        <CompareTable columns={columns} onOpenEntry={onOpenEntry} remove={remove} />
        <p>{w.calculation}</p>
      </>}
  </section>
}
