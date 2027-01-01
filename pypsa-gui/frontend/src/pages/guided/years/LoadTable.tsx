// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/PyPSA/pypsa-eur>
// SPDX-License-Identifier: MIT
import { useId, useRef } from 'react'
import { guidedYearsText as words } from '../../../texts/pages/guidedYears'
import { yearsFields as fields } from '../../../texts/fields/years'
import { Button } from '../../../ui/Button'
import { Field } from '../../../ui/Field'
import { SourceMark } from '../../../ui/SourceMark'
import { useStepDraft } from '../shell/stepDraft'
import type { LoadGroup, YearsLoad } from './yearsLoad'
import { yearTotals } from './yearsLoad'
import { carrierSources, effectiveYears, type YearsData } from './yearsPersistence'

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

export function LoadInput({ name, field, value, readOnly, commit, assumed, compact = false, emptyAllowed = false,
  placeholder = fields.missing }: {
  name: string
  field: string
  value: string
  readOnly?: string
  commit: (value: number | null) => Promise<boolean>
  assumed?: boolean
  compact?: boolean
  emptyAllowed?: boolean
  placeholder?: string
}) {
  const id = useId()
  const sending = useRef(false)
  const [draft, setDraft] = useStepDraft<string | null>(field, null)
  const [problem, setProblem] = useStepDraft<string | undefined>(`${field}:error`, undefined)
  const [initial, setInitial] = useStepDraft<string | null>(`${field}:initial`, null)
  const shown = draft ?? value
  const fromAssumption = assumed && draft === null

  function change(raw: string) {
    if (draft === null) setInitial(value)
    setProblem(undefined)
    setDraft(raw)
  }
  function reset() {
    setDraft(null)
    setInitial(null)
  }
  function submit(raw: string) {
    if (readOnly || sending.current) return
    if (initial !== null && initial !== value) {
      setProblem(words.beforeSave)
      reset()
      return
    }
    const amount = typedNumber(raw)
    if (amount === null && !(emptyAllowed && !raw.trim())) { setProblem(words.number); return }
    sending.current = true
    void commit(amount).then(reset).finally(() => { sending.current = false })
  }

  if (!compact) return <Field id={id} label={name} input={{ type: 'number' }} value={shown} readOnly={readOnly}
    source={fromAssumption ? { kind: 'assumed' } : undefined} fault={problem} onChange={change} onCommit={submit} />

  return <div className="grid content-start gap-ui-tag-y">
    <input id={id} aria-label={name} aria-invalid={problem ? true : undefined}
      aria-describedby={problem ? `${id}-problem` : readOnly ? `${id}-read` : undefined}
      className={`ui-focus min-h-ui-control w-full min-w-20 rounded-ui border border-control px-ui-field-x text-right text-ui ${readOnly ? 'bg-panel text-ink-600' : 'bg-bg text-text'}`}
      type="text" inputMode="decimal" autoComplete="off" readOnly={!!readOnly} title={readOnly}
      placeholder={placeholder} value={shown} onChange={event => change(event.target.value)}
      onBlur={() => { if (draft !== null) submit(draft) }}
      onKeyDown={event => {
        if (event.key !== 'Enter' || draft === null) return
        event.preventDefault()
        submit(draft)
      }} />
    {problem && <span id={`${id}-problem`} role="alert" className="text-ui-small text-failed">{problem}</span>}
    {readOnly && <span id={`${id}-read`} className="sr-only">{readOnly}</span>}
    {fromAssumption && <SourceMark kind="assumed" of={name} />}
  </div>
}

function amountReadOnly(data: YearsData, group: LoadGroup, row?: string): string | undefined {
  if (!data.config.multi_investment_periods || !effectiveYears(data).length) return words.flat
  const sources = carrierSources(data, group)
  if (!sources.length || sources.some(load => load.base === null)) return words.unknownFactor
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
  const activeRows = table.rows.filter(row => row.active !== false)
  const inactiveRows = table.rows.filter(row => row.active === false)
  const sourceAmounts = new Map(data.loads.map(load => [load.id, load.base]))
  const labelUnit = (unit: string) => unit || words.noUnit
  function renderAmount(name: string, field: string, value: number | null, group: LoadGroup, year: number,
    row?: string, assumed?: boolean, hourly?: boolean) {
    const locked = activeRows.some(candidate => candidate.locked && candidate.energyType === group.energyType
      && (row ? candidate.id === row : !candidate.hourly && candidate.today !== null && candidate.today > 0))
    const reason = disabled ?? (locked ? words.lockedFactor : amountReadOnly(data, group, row))
      ?? (value === null ? words.noKnownTotal : undefined)
    return <LoadInput compact name={fields.load(name, year, labelUnit(group.unit))} field={`years.${field}.${year}`}
      value={shownLoad(value)} assumed={assumed} readOnly={reason} placeholder={hourly ? words.hourlyValues : undefined}
      commit={amount => amount === null ? Promise.resolve(false) : onCommit(group, year, amount, row)} />
  }

  return <div className="max-w-full overflow-x-auto">
    <table className="w-full text-left text-ui text-text">
      <caption className="text-left font-semibold">{words.table}</caption>
      <thead className="border-b border-line"><tr>
        <th scope="col">{words.loadColumn}</th><th scope="col">{words.today}</th>
        {table.years.map(year => <th key={year} scope="col">{year}</th>)}
      </tr></thead>
      {groups.map((group, index) => {
        const title = fields.total(groupLabel(group.energyType))
        const rows = activeRows.filter(row => row.energyType === group.energyType && row.unit === group.unit)
        const groupBasis = rows.reduce((sum, row) => sum + (sourceAmounts.get(row.id) ?? 0), 0)
        return <tbody key={JSON.stringify([group.energyType, group.unit])}>
          <tr className="border-b border-line">
            <th scope="row">
              {title}
              {group.hourly && <div className="text-ui-small text-ink-600">
                {group.hourly > 1 ? words.noncoincidentPeaks : words.highestLoad}
              </div>}
            </th>
            <td>{group.value === null ? (group.hourly ? words.hourlyValues : fields.missing) : `${shownLoad(group.value)} ${labelUnit(group.unit)}`}</td>
            {table.years.map((year, column) => <td key={year} className="px-ui-field-x py-ui-tag-y align-top">
              {renderAmount(title, `total.${JSON.stringify([group.energyType, group.unit])}`, columns[column][index].value,
                group, year, undefined, rows.some(row => row.years[year]?.assumed), !!group.hourly)}
            </td>)}
          </tr>
          {rows.map(row => <tr key={row.id} className="border-b border-line">
            <th scope="row">
              <Button label={row.id} onClick={() => onOpenLoad(row.id)} />
              <Button label={row.locked ? fields.unlock(row.id) : fields.lock(row.id)}
                onClick={() => onLock(row.id)} disabled={disabled} />
              {row.hourly && <div className="text-ui-small text-ink-600">{words.highestLoad}</div>}
            </th>
            <td>{row.today === null ? (row.hourly ? words.hourlyValues : fields.missing) : `${shownLoad(row.today)} ${labelUnit(row.unit)}`}</td>
            {table.years.map((year, column) => {
              const cell = row.years[year]
              const total = columns[column][index].value
              const base = sourceAmounts.get(row.id)
              const share = !group.hourly && base != null && groupBasis > 0 && total !== null && total > 0
                ? Math.round(100 * base / groupBasis) : null
              return <td key={year} className="px-ui-field-x py-ui-tag-y align-top">
                {renderAmount(row.id, `load.${JSON.stringify(row.id)}`, cell?.value ?? null, group, year, row.id, cell?.assumed, row.hourly)}
                {share !== null && <span className="text-ui-small text-ink-600">{words.share(share)}</span>}
              </td>
            })}
          </tr>)}
        </tbody>
      })}
      {inactiveRows.length > 0 && <tbody>
        {inactiveRows.map(row => <tr key={row.id} className="border-b border-line">
          <th scope="row"><Button label={row.id} onClick={() => onOpenLoad(row.id)} /></th>
          <td colSpan={table.years.length + 1}>{words.switchedOff}</td>
        </tr>)}
      </tbody>}
    </table>
  </div>
}
