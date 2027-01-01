// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/PyPSA/pypsa-eur>
// SPDX-License-Identifier: MIT
import { useId, useMemo, useState } from 'react'
import { yearsFields as fields } from '../../../texts/fields/years'
import { guidedYearsText as words } from '../../../texts/pages/guidedYears'
import { Button, TextLink } from '../../../ui/Button'
import { ClosedRow } from '../../../ui/ClosedRow'
import { Dialog } from '../../../ui/Dialog'
import { Field } from '../../../ui/Field'
import { SourceMark } from '../../../ui/SourceMark'
import { Failed } from '../../../ui/states/Failed'
import { Loading } from '../../../ui/states/Loading'
import { blockerMessage } from '../../../utils/blockerMessage'
import { GuidedStep } from '../shell/GuidedStep'
import { useLookedAt } from '../shell/lookedAt'
import { useStepDraft } from '../shell/stepDraft'
import { LoadChart } from './LoadChart'
import { groupLabel, LoadInput, LoadTable, shownLoad } from './LoadTable'
import { useYearsData } from './useYearsData'
import { changeYears, type YearsLoadEdit, yearTotals } from './yearsLoad'
import { loadTable, type YearsData } from './yearsPersistence'

const NO_LOCKS: readonly string[] = []

export function GuidedYears({ onNext, onBack, onOpenLoad, onCalculationSettings, readOnly, scope }: {
  onNext: () => void
  onBack?: () => void
  onOpenLoad: (id: string) => void
  onCalculationSettings?: () => void
  readOnly?: string
  scope?: string
}) {
  const { project, result, busy, disabled, failure, apply } = useYearsData(readOnly)
  const data = result.data
  useLookedAt(scope ?? project ?? undefined, 'years', result.isPending ? undefined : result.isSuccess)
  const addId = useId()
  const [typedYear, setTypedYear] = useStepDraft('years.add', '')
  const [yearFault, setYearFault] = useStepDraft<string | undefined>('years.add.error', undefined)
  const [locks, setLocks] = useStepDraft('years.locks', NO_LOCKS)
  const [previousLocks, setPreviousLocks] = useStepDraft<readonly string[] | null>('years.locks.previous', null)
  const [growthOpen, setGrowthOpen] = useState(false)
  const [removal, setRemoval] = useState<{ years: readonly number[]; listed: Extract<YearsLoadEdit, { ok: false }>['removed']; before: YearsData }>()
  const table = useMemo(() => data && loadTable(data, locks), [data, locks])
  const readonlyReason = disabled ?? (busy ? words.busy : undefined)
  const years = table?.years ?? []
  const first = years[0] ?? new Date().getUTCFullYear()
  const last = years[years.length - 1] ?? first
  const planDisabled = readonlyReason ?? (data?.config.multi_investment_periods && data.config.investment_periods?.length
    ? words.overrideYears : undefined)

  function changeLocks(id: string) {
    if (readonlyReason) return
    setPreviousLocks(locks)
    setLocks(locks.includes(id) ? locks.filter(locked => locked !== id) : [...locks, id])
  }

  function propose(requested: readonly number[]) {
    if (!table || !data || planDisabled) return
    const edit = changeYears(table, requested)
    if (!edit.ok && edit.reason !== 'confirmRemoval') {
      setYearFault(edit.reason === 'lastYear' ? words.lastYear : words.year)
      return
    }
    setYearFault(undefined)
    const planned = edit.ok ? edit.table.years : requested
    if (years.some(year => !planned.includes(year))) {
      setRemoval({ years: planned, listed: edit.ok ? undefined : edit.removed, before: data })
      return
    }
    void apply({ kind: 'periods', years: planned }).then(saved => { if (saved) setTypedYear('') })
  }

  function preset(step: number) {
    if (step === 0) { propose([first]); return }
    const generated = Array.from({ length: Math.floor((last - first) / step) + 1 }, (_, index) => first + index * step)
    if (generated[generated.length - 1] !== last) generated.push(last)
    propose(generated)
  }

  function add() {
    const value = /^\d{4}$/.test(typedYear.trim()) ? Number(typedYear) : NaN
    propose([...years, value])
  }

  const action = onCalculationSettings && <TextLink label={words.settings} onClick={onCalculationSettings} />
  const calculatorLink = <p>{years.length ? words.planned(years.join(', ')) : words.noYears} {action}</p>
  const growthCarriers = data ? [...new Set(data.loads.flatMap(load => load.solverKey === null ? [] : [load.solverKey]))] : []
  const primary = table && yearTotals(table, null).find(group => group.energyType === 'electrical')
  const summary = primary && table?.years.flatMap(year => {
    const cell = yearTotals(table, year).find(group => group.energyType === primary.energyType && group.unit === primary.unit)
    if (cell?.value == null) return []
    const amount = words.loadInYear(shownLoad(cell.value), cell.unit, year)
    return [cell.hourly ? words.peakTotal(amount, cell.hourly) : amount]
  })

  return <GuidedStep title={words.title} onBack={onBack} onNext={onNext} nextDisabled={busy ? words.busy : undefined}>
    {!project && <Failed title={words.readFailed} cause={words.projectChanged} />}
    {project && !table && (result.isError
      ? <Failed title={words.readFailed} cause={blockerMessage(result.error)}
          others={[{ label: words.retry, onClick: () => { void result.refetch() } }]} />
      : <Loading state="loading" shape="form" what={words.loading} />)}
    {table && data && project && <>
      {disabled && <p role="status">{disabled}</p>}
      <section aria-label={words.years} className="grid gap-ui-field-x">
        <div className="flex flex-wrap gap-2">
          <Button label={words.five} disabled={planDisabled} onClick={() => preset(5)} />
          <Button label={words.ten} disabled={planDisabled} onClick={() => preset(10)} />
          <Button label={words.stage} disabled={planDisabled} onClick={() => preset(0)} />
          {years.map(year => <Button key={year} label={fields.remove(year)}
            disabled={planDisabled ?? (years.length === 1 ? words.lastYear : undefined)}
            onClick={() => propose(years.filter(current => current !== year))} />)}
        </div>
        {!years.length && <div><SourceMark kind="assumed" of={words.assumptionTitle} /> {first}</div>}
        <Field id={addId} label={fields.add} value={typedYear} input={{ type: 'number' }}
          fault={yearFault} readOnly={planDisabled} onChange={value => { setYearFault(undefined); setTypedYear(value) }} />
        <div><Button label={fields.addAction} disabled={planDisabled} onClick={add} /></div>
        {calculatorLink}
        {years.length > 0 && <ul className="flex flex-wrap gap-x-2">
          {years.map(year => {
            const weight = data.yearWeights?.[year]
            return <li key={year}>{weight === undefined ? words.weightUnavailable(year) : words.yearWeight(year, weight)}</li>
          })}
        </ul>}
        <p>{words.timeCost}</p>
      </section>
      {table.rows.length ? <>
        <p>{words.loadedBasis} {words.displayPrecision}</p>
        {years.length > 0 && <LoadChart table={table} />}
        <LoadTable table={table} data={data} disabled={readonlyReason} onOpenLoad={onOpenLoad}
          onLock={changeLocks}
          onCommit={(group, year, value, rowId) => apply({ kind: 'amount', group, year, value, locks, rowId })} />
        {summary?.length ? <p>{summary.join(', ')}.</p> : null}
        {previousLocks !== null && <Button label={words.undoLock} disabled={readonlyReason} onClick={() => {
          setLocks(previousLocks)
          setPreviousLocks(null)
        }} />}
      </> : <p role="status">{words.noLoads}</p>}
      <ClosedRow title={words.betweenYears} open={growthOpen} onToggle={() => setGrowthOpen(!growthOpen)}>
        <p>{words.stageOnly}</p>
        <ul>{words.methods.filter(method => method !== words.percentMethod).map(method =>
          <li key={method}>{method}. {words.unavailableMethod}</li>)}</ul>
        {growthCarriers.map(carrier => <LoadInput key={carrier} name={fields.growth(groupLabel(carrier))}
          field={`years.growth.${carrier}`} value={String(data.config.load_growth_pct_per_year?.[carrier] ?? '')}
          readOnly={readonlyReason ?? (!data.config.multi_investment_periods || !years.length ? words.flat
            : data.loads.some(load => load.solverKey === null) ? words.unknownFactor : undefined)}
          emptyAllowed commit={rate => apply({ kind: 'growth', carrier, rate })} />)}
      </ClosedRow>
    </>}
    {busy && <p role="status">{words.busy}</p>}
    {failure && <Failed title={words.saveFailed} cause={failure} />}
    {removal && <Dialog open title={words.removal} onClose={() => setRemoval(undefined)}
      actions={[{ label: words.cancel, onClick: () => setRemoval(undefined) }]}
      main={{ label: words.remove, disabled: planDisabled, onClick: () => {
        const { years: requested, before } = removal
        setRemoval(undefined)
        void apply({ kind: 'periods', years: requested }, before)
      } }}>
      <p>{words.removalImpact}</p>
      <ul>{removal.listed?.map(({ rowId, year, value }) => {
        const row = table?.rows.find(candidate => candidate.id === rowId)
        const label = row?.hourly ? words.namedHighestLoad(rowId) : rowId
        const amount = value === null ? words.hourlyValues : shownLoad(value)
        return <li key={JSON.stringify([rowId, year])}>{words.removeDetail(label, year, amount, value === null ? '' : row?.unit ?? '')}</li>
      })}</ul>
    </Dialog>}
  </GuidedStep>
}
