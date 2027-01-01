// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/PyPSA/pypsa-eur>
// SPDX-License-Identifier: MIT
import { useId } from 'react'
import { guidedYearsText as words } from '../../../texts/pages/guidedYears'
import { yearsFields as fields } from '../../../texts/fields/years'
import { Button } from '../../../ui/Button'
import { Field } from '../../../ui/Field'
import { useStepDraft } from '../shell/stepDraft'
import type { LoadGroup, YearsLoad } from './yearsLoad'
import { yearTotals } from './yearsLoad'
import { effectiveYears, type YearsData } from './yearsPersistence'

export function groupLabel(carrier: string): string {
  return words.carrier[carrier as keyof typeof words.carrier] ?? carrier
}

export function shownLoad(value: number | null): string {
  return value === null ? '' : String(Math.round(value * 10) / 10)
}

export function typedNumber(raw: string): number | null {
  const input = raw.trim()
  // A grouping comma and a decimal comma can look identical.
  if (/^[+-]?[1-9]\d*,\d{3}$/.test(input) || !/^[+-]?(?:\d+(?:[.,]\d+)?|[.,]\d+)$/.test(input)) return null
  const value = Number(input.replace(',', '.'))
  return Number.isFinite(value) ? value : null
}

export function LoadInput({ name, field, value, readOnly, commit, assumed, emptyAllowed = false }: {
  name: string
  field: string
  value: string
  readOnly?: string
  commit: (value: number | null) => Promise<boolean>
  assumed?: boolean
  emptyAllowed?: boolean
}) {
  const id = useId()
  const [draft, setDraft] = useStepDraft<string | null>(field, null)
  const [problem, setProblem] = useStepDraft<string | undefined>(`${field}:error`, undefined)
  const [initial, setInitial] = useStepDraft<string | null>(`${field}:initial`, null)
  return <Field id={id} label={name} input={{ type: 'number' }} value={draft ?? value} readOnly={readOnly}
    source={assumed && draft === null ? { kind: 'assumed' } : undefined}
    fault={problem} onChange={raw => {
      if (draft === null) setInitial(value)
      setProblem(undefined)
      setDraft(raw)
    }}
    onCommit={raw => {
      if (readOnly) return
      if (initial !== null && initial !== value) {
        setProblem(words.beforeSave)
        setDraft(null)
        setInitial(null)
        return
      }
      const amount = typedNumber(raw)
      if (amount === null && !(emptyAllowed && !raw.trim())) { setProblem(words.number); return }
      void commit(amount).then(() => { setDraft(null); setInitial(null) })
    }} />
}

function amountReadOnly(data: YearsData, group: LoadGroup, row?: string): string | undefined {
  if (!data.config.multi_investment_periods || !effectiveYears(data).length) return words.flat
  const sources = data.loads.filter(load => load.solverKey === group.energyType)
  if (!group.unit || !sources.length || sources.some(load => load.base === null || load.unit !== group.unit)
    || data.loads.some(load => load.solverKey === null)) return words.unknownFactor
  if (row !== undefined && (sources.length !== 1 || sources[0].id !== row)) return words.sharedFactor
}

export function LoadTable({ table, data, disabled, onOpenLoad, onLock, onCommit }: {
  table: YearsLoad
  data: YearsData
  disabled?: string
  onOpenLoad: (id: string) => void
  onLock: (id: string) => void
  onCommit: (group: LoadGroup, year: number, value: number, row?: string) => Promise<boolean>
}) {
  const groups = yearTotals(table, null)
  const columns = table.years.map(year => yearTotals(table, year))
  const labelUnit = (unit: string) => unit || words.noUnit
  function renderAmount(name: string, field: string, value: number | null, group: LoadGroup, year: number, row?: string, assumed?: boolean) {
    const locked = table.rows.some(candidate => candidate.locked && candidate.energyType === group.energyType
      && (row ? candidate.id === row : candidate.today !== null && candidate.today > 0))
    const reason = disabled ?? (locked ? words.lockedFactor : amountReadOnly(data, group, row))
      ?? (value === null ? words.noKnownTotal : undefined)
    return <LoadInput name={fields.load(name, year, labelUnit(group.unit))} field={`years.${field}.${year}`}
      value={shownLoad(value)} assumed={assumed} readOnly={reason}
      commit={amount => amount === null ? Promise.resolve(false) : onCommit(group, year, amount, row)} />
  }

  return <div className="max-w-full overflow-x-auto">
    <table className="w-full text-left text-ui text-text">
      <caption className="text-left font-semibold">{words.table}</caption>
      <thead><tr>
        <th scope="col">{words.loadColumn}</th><th scope="col">{words.today}</th>
        {table.years.map(year => <th key={year} scope="col">{year}</th>)}
      </tr></thead>
      {groups.map((group, index) => {
        const title = fields.total(groupLabel(group.energyType))
        const rows = table.rows.filter(row => row.energyType === group.energyType && row.unit === group.unit)
        return <tbody key={JSON.stringify([group.energyType, group.unit])}>
          <tr className="border-b border-line">
            <th scope="row">{title}</th>
            <td>{group.value === null ? fields.missing : `${shownLoad(group.value)} ${labelUnit(group.unit)}`}</td>
            {table.years.map((year, column) => <td key={year}>
              {renderAmount(title, `total.${JSON.stringify([group.energyType, group.unit])}`, columns[column][index].value, group, year, undefined, rows.some(row => row.years[year]?.assumed))}
            </td>)}
          </tr>
          {rows.map(row => <tr key={row.id} className="border-b border-line">
            <th scope="row">
              <Button label={row.id} onClick={() => onOpenLoad(row.id)} />
              <Button label={row.locked ? fields.unlock(row.id) : fields.lock(row.id)}
                onClick={() => onLock(row.id)} disabled={disabled} />
            </th>
            <td>{row.today === null ? fields.missing : `${shownLoad(row.today)} ${labelUnit(row.unit)}`}</td>
            {table.years.map((year, column) => {
              const cell = row.years[year]
              const total = columns[column][index].value
              const share = cell && cell.value !== null && total !== null && total > 0
                ? Math.round(100 * Number(shownLoad(cell.value)) / total)
                : null
              return <td key={year}>
                {renderAmount(row.id, `load.${JSON.stringify(row.id)}`, cell?.value ?? null, group, year, row.id, cell?.assumed)}
                {share !== null && <span className="text-ui-small text-ink-600">{words.share(share)}</span>}
              </td>
            })}
          </tr>)}
        </tbody>
      })}
    </table>
  </div>
}
