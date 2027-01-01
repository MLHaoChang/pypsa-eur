// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/PyPSA-Eur/pypsa-eur>
// SPDX-License-Identifier: MIT
import { useId, useState } from 'react'
import { resultEnergyText as words } from '../../../texts/pages/resultEnergy'
import { stateText } from '../../../texts/parts/states'
import { Band } from '../../../ui/Band'
import { TextLink } from '../../../ui/Button'
import { Switch } from '../../../ui/Choice'
import { ClosedRow } from '../../../ui/ClosedRow'
import { SourceMark } from '../../../ui/SourceMark'
import { Bars } from '../../../ui/charts/frame/Bars'
import { chartNumber, tableNumber } from '../../../ui/charts/frame/chartScale'
import type { Column } from '../../../ui/contracts'
import { Empty } from '../../../ui/states/Empty'
import { OutOfDate } from '../../../ui/states/OutOfDate'
import { DataTable } from '../../../ui/table/DataTable'
import { joinFigure } from '../../../utils/format'
import { electricityTotal, energyFigures } from './figures'
import type { EnergyFlow, EnergyRow, EnergyYear, ResultEnergyData } from './shape'

interface ResultEnergyProps {
  data: ResultEnergyData
  year: number
  onYear: (year: number) => void
  onOpenAsset: (id: string) => void
}

function gwh(value: number) {
  return joinFigure({ value: chartNumber(value), unit: 'GWh' })
}

function FlowBars({ label, flows }: { label: string; flows: readonly EnergyFlow[] }) {
  return (
    <div role="figure" aria-label={label} className="min-w-0">
      {/* The shared Bars component draws the scale; the list gives each reading a single spoken name. */}
      <div aria-hidden="true">
        <Bars label={label} empty={words.noFlows} bars={flows.map(flow => ({
          id: flow.id,
          label: flow.label,
          value: flow.gwh,
          shown: { text: chartNumber(flow.gwh), unit: 'GWh' },
          carrier: flow.carrier,
        }))} />
      </div>
      {flows.length
        ? <ul className="sr-only">{flows.map(flow => <li key={flow.id}>{words.flow(flow.label, gwh(flow.gwh))}</li>)}</ul>
        : <p className="sr-only">{words.noFlows}</p>}
      <p className="mt-2"><SourceMark kind="calculated" of={label} /></p>
    </div>
  )
}

function Energy({ energy, year }: { energy?: EnergyYear; year: number }) {
  const headingId = useId()
  const figures = energy ? energyFigures(energy) : null
  if (!energy || !figures) return (
    <section aria-labelledby={headingId} className="grid gap-2">
      <h2 id={headingId} className="text-ui-h2 font-semibold">{words.energy(year)}</h2>
      <p className="text-ui text-ink-600">{words.noEnergy}</p>
    </section>
  )

  return (
    <section aria-labelledby={headingId} className="grid gap-4">
      <div className="flex flex-wrap items-baseline gap-2">
        <h2 id={headingId} className="text-ui-h2 font-semibold">{words.energyTotal(year, gwh(figures.uses))}</h2>
        <SourceMark kind="calculated" of={words.energy(year)} />
      </div>
      <div className="grid gap-5 md:grid-cols-2">
        <FlowBars label={words.sources} flows={energy.sources} />
        <FlowBars label={words.uses} flows={energy.uses} />
      </div>
      <p className="flex flex-wrap items-baseline gap-2 text-ui">
        {words.carbonFree}
        <strong>{figures.share === null ? words.shareUnavailable : joinFigure({ value: chartNumber(Math.round(figures.share * 100)), unit: '%' })}</strong>
        <SourceMark kind="calculated" of={words.carbonFree} />
      </p>
      {figures.unaccounted && <p className="flex flex-wrap items-baseline gap-2 text-ui text-attention">
        {words.unaccounted(gwh(Math.abs(figures.difference)))}
        <SourceMark kind="calculated" of={words.energy(year)} />
      </p>}
    </section>
  )
}

type TableRow = EnergyRow & { total?: true }

function readValue(value: number | null | undefined) {
  return value == null || !Number.isFinite(value) ? null : value
}

function numberColumn(id: string, label: string, read: (row: TableRow) => number | null | undefined,
  current = false): Column<TableRow> {
  return {
    id, label, current, align: 'end',
    value: row => readValue(read(row)),
    show: row => {
      const value = readValue(read(row))
      return value === null ? null : <>{tableNumber(value)} <span className="sr-only">{row.unit}</span></>
    },
  }
}

function EquipmentTable({ label, nameLabel, rows, data, year, onOpenAsset }: {
  label: string
  nameLabel: string
  rows: TableRow[]
  data: ResultEnergyData
  year: number
  onOpenAsset: ResultEnergyProps['onOpenAsset']
}) {
  const columns: Column<TableRow>[] = [
    {
      id: 'asset', label: nameLabel, value: row => row.label,
      show: row => (
        <span className="flex flex-wrap items-baseline gap-x-2">
          {row.total || data.viewOnly
            ? <span>{row.label}</span>
            : <TextLink label={row.label} onClick={() => onOpenAsset(row.id)} />}
          <span className="text-ui-small text-ink-600">{row.unit}</span>
          <SourceMark kind={row.source} of={row.label} />
        </span>
      ),
    },
    ...(data.today ? [numberColumn('today', words.today, row => row.today)] : []),
    ...data.years.map(stage => numberColumn(String(stage), String(stage), row => row.byYear[stage], stage === year)),
  ]

  return <DataTable label={label} columns={columns} rows={rows} rowId={row => `${row.total ? 'total' : 'row'}:${row.id}`}
    rowKind={row => row.total ? 'total' : undefined} empty={{ text: words.noFlows }} />
}

function Equipment({ data, year, onOpenAsset }: Omit<ResultEnergyProps, 'onYear'>) {
  const [open, setOpen] = useState(false)
  const total = electricityTotal(data.loads, data.years)
  const loads: TableRow[] = total ? [...data.loads, { ...total, label: words.electricityTotal, total: true }] : data.loads
  const investment: TableRow = {
    id: 'investment', label: words.investment, unit: words.millionEuro, source: 'calculated',
    today: null, byYear: data.investment, isNew: false, total: true,
  }
  const added = data.equipment.filter(row => row.isNew).length

  return <ClosedRow title={words.equipmentByYear} summary={words.equipmentSummary(added, data.years.length)}
    open={open} onToggle={() => setOpen(value => !value)}>
    <div className="grid min-w-0 gap-4">
      <EquipmentTable label={words.loads} nameLabel={words.load} rows={loads} data={data}
        year={year} onOpenAsset={onOpenAsset} />
      <EquipmentTable label={words.equipment} nameLabel={words.equipment} rows={[...data.equipment, investment]}
        data={data} year={year} onOpenAsset={onOpenAsset} />
    </div>
  </ClosedRow>
}

export function ResultEnergy({ data, year, onYear, onOpenAsset }: ResultEnergyProps) {
  const years = data.years.map(stage => ({ id: String(stage), label: String(stage) }))
  const selected = data.years.includes(year) ? year : undefined

  return (
    <section aria-label={words.section} className="grid min-w-0 gap-5 text-text">
      {data.outOfDate && <OutOfDate changed={[data.outOfDate]} />}
      {data.viewOnly && <div role="status" aria-label={stateText.viewOnly}>
        <Band kind="viewOnly" text={`${stateText.viewOnly}. ${data.viewOnly}`} />
      </div>}
      {years.length === 0 ? <Empty text={words.noYears} /> : <>
        <Switch label={words.year} options={years} value={String(year)} onChange={next => onYear(Number(next))} />
        <Energy energy={selected === undefined ? undefined : data.energy[selected]} year={year} />
        <Equipment data={data} year={year} onOpenAsset={onOpenAsset} />
      </>}
    </section>
  )
}
