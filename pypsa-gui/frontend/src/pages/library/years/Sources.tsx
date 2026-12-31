// SPDX-License-Identifier: MIT
import { useState } from 'react'
import { libraryYearsText as w } from '../../../texts/pages/libraryYears'
import { Button } from '../../../ui/Button'
import { CheckBox, SelectBox } from '../../../ui/Choice'
import type { SourceGroup, YearSeries } from './api'
import { axisRefusal, usesCurrency } from './projection'

export function sourceBasis(series: YearSeries) {
  return series.money_year != null ? w.moneyYear(series.money_year) : usesCurrency(series) ? w.unknownMoneyYear : undefined
}

export function Sources({ series, main, shown, onMain, onToggle }: {
  series: readonly YearSeries[]
  main: YearSeries
  shown: readonly string[]
  onMain: (id: string) => void
  onToggle: (id: string, checked: boolean) => void
}) {
  const [country, setCountry] = useState('')
  const [year, setYear] = useState('')
  const countries = [...new Set(series.flatMap(s => s.country ? [s.country] : []))].sort()
  const years = [...new Set(series.flatMap(s => s.source_year == null ? [] : [String(s.source_year)]))].sort().reverse()
  const visible = series.filter(s => (!country || s.country === country) && (!year || String(s.source_year) === year))

  return <div className="grid gap-ui-card" aria-label={w.showSources} role="group">
    <div className="flex flex-wrap gap-ui-field-x">
      {countries.length > 0 && <SelectBox label={w.country} value={country} onChange={setCountry}
        options={[{ id: '', label: w.anyCountry }, ...countries.map(id => ({ id, label: id }))]} />}
      {years.length > 0 && <SelectBox label={w.sourceYear} value={year} onChange={setYear}
        options={[{ id: '', label: w.anyYear }, ...years.map(id => ({ id, label: id }))]} />}
    </div>
    {!visible.length && <p>{w.noMatches}</p>}
    {(Object.keys(w.groups) as SourceGroup[]).map(group => {
      const rows = visible.filter(s => s.group === group)
      if (!rows.length) return null
      return <fieldset key={group} className="grid gap-ui-field-x">
        <legend className="font-semibold">{w.groups[group]}</legend>
        <ul className="grid gap-ui-field-x">
          {rows.map(s => {
            const primary = s.id === main.id
            const reason = primary ? w.main : axisRefusal(main, s)
            return <li key={s.id} className="grid gap-ui-tag-y border-b border-line pb-ui-tag-y">
              <CheckBox label={s.label} checked={primary || !reason && shown.includes(s.id)} disabled={reason}
                detail={[s.source, s.country, s.source_year, s.unit, sourceBasis(s)].filter(part => part != null && part !== '').join(' · ')}
                onChange={checked => onToggle(s.id, checked)} />
              {s.licence && <p className="text-ui-small text-ink-600">{w.licence} · {s.licence}</p>}
              {s.points.some(point => point.kind === 'between' && point.value != null) &&
                <p className="text-ui-small text-ink-600">{w.sourceBetween}</p>}
              {!primary && <div><Button label={w.makeMain(s.label)} onClick={() => onMain(s.id)} /></div>}
            </li>
          })}
        </ul>
      </fieldset>
    })}
  </div>
}
