// SPDX-License-Identifier: MIT
import { useId } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Button } from '../../../ui/Button'
import { Heading } from '../../../ui/Heading'
import { SourceMark } from '../../../ui/SourceMark'
import { StatusWord } from '../../../ui/StatusWord'
import { regionWords as w } from '../../../texts/pages/libraryRegion'
import { regionApi, type RegionalValue, type RegionRead } from './api'

const number = new Intl.NumberFormat(undefined, { maximumSignificantDigits: 21 })

function showValue(value: number, unit: string | null) {
  return [number.format(value), unit].filter(Boolean).join(' ')
}

function ValueCell({ cell, label, investment }: { cell?: RegionalValue; label: string; investment: boolean }) {
  const source = [cell?.source, cell?.source_year].filter(part => part != null).join(' · ')
  if (!cell || cell.basis === 'none' || cell.value == null) {
    return <>
      <p className="font-semibold">{w.unknown}</p>
      {cell?.why && <p className="text-ui-small text-ink-600">{cell.why}</p>}
      {source && <p className="text-ui-small text-ink-600">{source}</p>}
    </>
  }

  const gridConnection = cell.includes_grid_connection === true ? w.gridIncluded
    : cell.includes_grid_connection === false ? w.gridExcluded : w.gridUnknown
  return <div className="space-y-1">
    <div className="flex flex-wrap items-baseline gap-x-2">
      <p className="whitespace-nowrap font-semibold tabular-nums">{showValue(cell.value, cell.unit)}</p>
      {cell.assumed && <SourceMark kind="assumed" of={label} />}
    </div>
    {cell.basis === 'european' && <StatusWord word={w.european} kind="neutral" />}
    <div className="text-ui-small text-ink-600">
      {cell.source_technology && <p>{cell.source_technology}</p>}
      {investment && <p>{gridConnection}</p>}
      {cell.money_year != null && <p>{w.moneyYear(cell.money_year)}</p>}
      {cell.projection_year != null && <p>{w.projectionYear(cell.projection_year)}</p>}
      {cell.low != null && cell.high != null &&
        <p className="flex flex-wrap items-baseline gap-x-2">
          <span className="tabular-nums">{cell.range_kind === 'published' && `${w.publishedRange} · `}
            {number.format(cell.low)}–{showValue(cell.high, cell.unit)}</span>
          {cell.range_kind === 'assumed' && <SourceMark kind="assumed" of={label} />}
        </p>}
      {source && <p>{source}</p>}
      {cell.why && <p>{cell.why}</p>}
    </div>
  </div>
}

export interface RegionValuesProps {
  technology: string
  siteRegion?: string
  read?: RegionRead
}

export function RegionValues({ technology, siteRegion, read = regionApi.read }: RegionValuesProps) {
  const heading = useId()
  const comparison = useQuery({
    queryKey: ['library', 'regions', technology, read === regionApi.read ? 'library' : 'provided'],
    queryFn: ({ signal }) => read(technology, signal),
    retry: false,
  })

  return <section className="space-y-3 text-text" aria-labelledby={heading}>
    <Heading text={w.title} level={2} id={heading} />
    {comparison.isPending ? <p className="text-ui" role="status">{w.loading}</p>
      : comparison.isError ? <div className="flex flex-wrap items-center gap-3">
        <p className="text-ui text-failed" role="alert">{w.error}</p>
        <Button label={w.retry} onClick={() => { void comparison.refetch() }} />
      </div>
      : comparison.data.rows.length === 0 ? <p className="text-ui">{w.empty}</p>
      : <div className="ui-focus overflow-x-auto" tabIndex={0} role="region" aria-labelledby={heading}>
        <table className="w-full border-collapse text-left text-ui" aria-labelledby={heading}>
          <thead>
            <tr className="border-b border-line align-top">
              <th scope="col" className="px-3 py-2 font-semibold">{w.value}</th>
              {comparison.data.regions.map(region => <th key={region.id} scope="col" className="px-3 py-2 font-semibold">
                <span className="whitespace-nowrap">{region.name}</span>
                {siteRegion === region.id && <div><StatusWord word={w.siteRegion} kind="neutral" /></div>}
              </th>)}
            </tr>
          </thead>
          <tbody>
            {comparison.data.rows.map(row => {
              const values = new Map(row.values.map(cell => [cell.region, cell]))
              return <tr key={row.key} className="border-b border-line align-top">
                <th scope="row" className="px-3 py-3 font-semibold">{row.label}</th>
                {comparison.data.regions.map(region => <td key={region.id} className="px-3 py-3">
                  <ValueCell cell={values.get(region.id)} label={row.label}
                    investment={row.key.endsWith('.overnight')} />
                </td>)}
              </tr>
            })}
          </tbody>
        </table>
      </div>}
  </section>
}
