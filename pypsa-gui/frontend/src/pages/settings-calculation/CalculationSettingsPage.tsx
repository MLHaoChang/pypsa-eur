// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { useRef, useState, type ComponentType, type ReactNode } from 'react'
import { calculation as fields } from '../../texts/fields/calculation'
import { calculationSettings as words } from '../../texts/pages/calculationSettings'
import { Band } from '../../ui/Band'
import { Button } from '../../ui/Button'
import { CheckBox } from '../../ui/Choice'
import { ChoiceCard, ChoiceCards } from '../../ui/ChoiceCard'
import { ClosedRow } from '../../ui/ClosedRow'
import type {
  Column, DataTableProps, FailedProps, FieldInput, LoadingProps, Option, SourceKind, Status, ValueRow, ViewOnlyProps,
} from '../../ui/contracts'
import { Field } from '../../ui/Field'
import { Heading } from '../../ui/Heading'
import { SOURCE_WORDS } from '../../ui/SourceMark'
import { StatusWord } from '../../ui/StatusWord'
import { ValueList } from '../../ui/ValueList'
import {
  calculationSettingsPatch, planningWayChoices, planningWayValues, readPlanningWay,
  validateCalculationSettings, windowStrategies,
  type CalculationField, type CalculationSettings, type CalculationSettingsChange, type PlanningWay,
} from './calcSettings'

type SettingsRead =
  | { state: 'loading' }
  | { state: 'unreadable'; onRetry: () => void }
  | { state: 'ready'; config: CalculationSettings }

type SettingsSave =
  | { state: 'saved'; config: CalculationSettings }
  | { state: 'refused'; sentence: string }

export type CalculationScopeRow = {
  id: string
  label: string
  method: string
  checked: boolean
  status: Status
  dependency?: string
  onChange?: (checked: boolean) => void
}

export interface CalculationSettingsPageProps {
  projectKey: string
  /** Count from the project's network years. The solver-config override is legacy. */
  stageCount: number
  read: SettingsRead
  onSave: (patch: CalculationSettingsChange) => Promise<SettingsSave>
  sources?: Partial<Record<CalculationField, Extract<SourceKind, 'template' | 'yours'>>>
  solvers?: readonly Option[]
  loadFlowBuses?: readonly Option[]
  viewOnly?: ViewOnlyProps
  /** A sentence based on the server's result freshness after it has been read. */
  outOfDate?: string
  planning?: Partial<Record<PlanningWay, { refusal?: string; minutes?: number | null; memory?: string | null }>>
  /** The existing hours basis as stated by the caller. A missing basis stays unknown. */
  hours?: { title: string; text?: string }
  mainInputs?: readonly ValueRow[]
  scopeRows?: readonly CalculationScopeRow[]
  networkReduction?: ValueRow
  parts: {
    DataTable: ComponentType<DataTableProps<CalculationScopeRow>>
    Loading: ComponentType<LoadingProps>
    Failed: ComponentType<FailedProps>
    ViewOnly: ComponentType<ViewOnlyProps>
  }
}

export function CalculationSettingsPage(props: CalculationSettingsPageProps) {
  const { read, projectKey, parts: { Loading } } = props
  return (
    <>
      <Heading level={1} text={words.title} />
      {read.state === 'ready'
        ? <SettingsForm key={projectKey} {...props} config={read.config} />
        : <Loading {...read} what={words.title} />}
    </>
  )
}

function Disclosure({ children, title, summary, fault }: {
  title: string; children: ReactNode; summary: string; fault?: string
}) {
  const [open, setOpen] = useState(false)
  return (
    <ClosedRow title={title} summary={summary} fault={fault} open={open} onToggle={() => setOpen(!open)}>
      {children}
    </ClosedRow>
  )
}

function SettingsForm(props: CalculationSettingsPageProps & { config: CalculationSettings }) {
  const { config, stageCount, onSave, viewOnly, parts: { Failed, ViewOnly }, networkReduction } = props
  const [saved, setSaved] = useState<{ before: CalculationSettings; after: CalculationSettings }>()
  const [edits, setEdits] = useState<CalculationSettingsChange>({})
  const [typed, setTyped] = useState<Partial<Record<CalculationField, string>>>({})
  const [saving, setSaving] = useState(false)
  const saveInFlight = useRef(false)
  const [refused, setRefused] = useState<string>()
  const baseline = saved?.before === config ? saved.after : config
  const draft = { ...baseline, ...edits }
  const faults = validateCalculationSettings(baseline, draft)
  const hasFault = Object.keys(faults).length > 0
  const patch = calculationSettingsPatch(baseline, draft)
  const reason = viewOnly ? words.viewOnly[viewOnly.reason] : saving ? words.saving : undefined
  const hasEdits = !!patch || hasFault

  function revert() {
    setEdits({})
    setTyped({})
    setRefused(undefined)
  }

  async function save() {
    if (reason || !patch || saveInFlight.current) return
    saveInFlight.current = true
    setSaving(true)
    setRefused(undefined)
    try {
      const result = await onSave(patch)
      if (result.state === 'saved') {
        setSaved({ before: config, after: result.config })
        revert()
      } else {
        setRefused(result.sentence)
      }
    } catch {
      setRefused(words.saveFailed)
    } finally {
      saveInFlight.current = false
      setSaving(false)
    }
  }

  function change(next: CalculationSettingsChange) {
    if (!reason && !saveInFlight.current) setEdits(current => ({ ...current, ...next }))
  }

  function source(field: CalculationField) {
    return draft[field] !== baseline[field] ? 'yours' : props.sources?.[field]
  }

  function show(field: CalculationField) {
    const value = draft[field]
    if (value === undefined || (typeof value === 'number' && !Number.isFinite(value))) return words.unknown
    if (typeof value === 'boolean') return value ? fields.on : fields.off
    if (field === 'solve_strategy' && (value === 'full' || value === 'rolling')) return fields.windowLabels[value]
    if (field === 'solver_name') return props.solvers?.find(solver => solver.id === value)?.label ?? String(value)
    return String(value)
  }

  function summary(field: keyof typeof fields.fields) {
    const spec: { label: string; unit?: string } = fields.fields[field]
    const value = show(field)
    const kind = source(field)
    return [value, value === words.unknown ? undefined : spec.unit, kind && SOURCE_WORDS[kind]]
      .filter(Boolean).join(' ')
  }

  function field(key: keyof typeof fields.fields, input: FieldInput, unavailable?: string) {
    const value = draft[key]
    const kind = source(key)
    const text = typed[key] ?? (value === undefined ? null : typeof value === 'boolean' ? (value ? 'yes' : 'no') : String(value))
    const fault = faults[key]
    return (
      <Field
        {...fields.fields[key]}
        id={`calculation-${key}`}
        input={input}
        value={text}
        source={kind ? { kind } : undefined}
        fault={fault && fields.faults[fault]}
        readOnly={reason ?? unavailable}
        onChange={raw => {
          if (reason || unavailable || saveInFlight.current) return
          setTyped(current => ({ ...current, [key]: raw }))
          change({ [key]: input.type === 'number' ? parseNumber(raw) : input.type === 'yesNo' ? raw === 'yes' : raw })
        }}
      />
    )
  }

  const ways = planningWayChoices(stageCount)
  const windows = windowStrategies(stageCount)
  const currentWay = readPlanningWay(draft)
  const waySummary = currentWay.way === 'asStored' ? storedWay(currentWay) : words.ways[currentWay.way].title
  const way = <YearsWay ways={ways} current={currentWay.way} planning={props.planning} disabled={reason}
    onSelect={chosen => change(planningWayValues(chosen))} />
  const hoursTitle = props.hours?.title ?? words.unknown
  const storedHours = !ways.length && currentWay.way === 'asStored' &&
    (currentWay.strategy !== 'rolling' || currentWay.lookAhead || currentWay.timeBase && currentWay.timeBase !== 'clustered')
  const hours = <Hours title={hoursTitle} text={props.hours?.text} stored={storedHours ? waySummary : undefined} />
  const rows = props.scopeRows ?? []
  const scope = <WhatIsCalculated rows={rows} DataTable={props.parts.DataTable} disabled={reason} />
  const numberInput = { type: 'number' } as const
  const yesNo = { type: 'yesNo' } as const
  const windowFault = faults.rolling_horizon ?? faults.rolling_overlap
  const samplingFault = faults.lf_k_periods ?? faults.lf_period_length_h
  return (
    <>
      <div role="status">{props.outOfDate && <Band kind="outOfDate" text={props.outOfDate} />}</div>
      {viewOnly && <ViewOnly {...viewOnly} />}
      <div className="hidden in-data-[size=guided]:block" data-testid="calculation-guided">
        <p className="text-ui text-ink-600">{words.guidedIntroduction}</p>
        {ways.length > 0 && <Disclosure title={words.years} summary={waySummary}>{way}</Disclosure>}
        <Disclosure title={words.hours} summary={hoursTitle}>{hours}</Disclosure>
        <Disclosure title={words.scope} summary={rows.length ? words.scopeSummary(rows.filter(row => row.checked).length, rows.length) : words.unknown}>
          {scope}
        </Disclosure>
      </div>
      <div className="space-y-4 in-data-[size=guided]:hidden" data-testid="calculation-expert">
        {!!props.mainInputs?.length && (
          <section>
            <Heading level={2} text={words.mainInputs} />
            <ValueList label={words.mainInputs} rows={props.mainInputs.map(row => ({ ...row, kind: 'value' }))} />
          </section>
        )}
        {ways.length > 0 && (
          <section>
            <Heading level={2} text={words.yearsQuestion} />
            {currentWay.way === 'asStored' && <p className="text-ui">{words.storedWay} · {waySummary}</p>}
            {way}
          </section>
        )}
        <section><Heading level={2} text={words.hoursQuestion} />{hours}</section>
        <section><Heading level={2} text={words.scope} />{scope}</section>
      </div>
      <Disclosure title={fields.rows.solver} summary={summary('solver_name')}
        fault={faults.user_objective_scale && fields.faults[faults.user_objective_scale]}>
        {field('solver_name', { type: 'select', options: props.solvers ?? [] }, props.solvers?.length ? undefined : fields.solverUnknown)}
        {field('presolve_enabled', yesNo)}
        {field('user_objective_scale', numberInput)}
        {field('auto_objective_scale', yesNo)}
      </Disclosure>
      <Disclosure title={fields.rows.accuracy} summary={summary('mip_gap')} fault={faults.mip_gap && fields.faults[faults.mip_gap]}>
        {field('mip_gap', numberInput)}
      </Disclosure>
      <Disclosure title={fields.rows.commitment} summary={summary('mip_time_limit_s')}
        fault={faults.mip_time_limit_s && fields.faults[faults.mip_time_limit_s]}>
        {field('mip_time_limit_s', numberInput)}
      </Disclosure>
      {windows.length > 0 && (
        <Disclosure title={fields.rows.windows} summary={summary('solve_strategy')} fault={windowFault && fields.faults[windowFault]}>
          {field('solve_strategy', { type: 'select', options: windows.map(id => ({ id, label: fields.windowLabels[id] })) })}
          {(draft.solve_strategy === 'rolling' || windowFault) && <>{field('rolling_horizon', numberInput)}{field('rolling_overlap', numberInput)}</>}
        </Disclosure>
      )}
      {(samplingFault || currentWay.way === 'lookAhead' ||
        (currentWay.way === 'asStored' && currentWay.strategy === 'myopic' &&
          currentWay.lookAhead && currentWay.timeBase !== 'monthly_linked')) && (
        <Disclosure title={fields.rows.sampling} summary={summary('lf_k_periods')}
          fault={samplingFault && fields.faults[samplingFault]}>
          {field('lf_k_periods', numberInput)}
          {field('lf_period_length_h', numberInput)}
          {field('lf_cluster_method', { type: 'select', options: fields.clusterOptions })}
          {field('lf_include_extreme', yesNo)}
        </Disclosure>
      )}
      <Disclosure title={fields.rows.losses} summary={summary('transmission_losses')}>
        {field('transmission_losses', yesNo)}
      </Disclosure>
      <Disclosure title={fields.rows.loadFlow} summary={summary('ac_pf_x_tol')} fault={faults.ac_pf_x_tol && fields.faults[faults.ac_pf_x_tol]}>
        {field('ac_pf_slack_bus', {
          type: 'select', options: [{ id: '', label: fields.automatic }, ...(props.loadFlowBuses ?? [])],
        }, props.loadFlowBuses ? undefined : fields.busesUnknown)}
        {field('ac_pf_x_tol', numberInput)}
      </Disclosure>
      <Disclosure title={fields.rows.network} summary={[
        networkReduction?.value.text ?? words.unknown,
        networkReduction?.value.unit,
        networkReduction?.source && SOURCE_WORDS[networkReduction.source.kind],
      ].filter(Boolean).join(' ')}>
        {networkReduction
          ? <ValueList label={fields.rows.network} rows={[{ ...networkReduction, kind: 'value' }]} />
          : <p className="text-ui">{fields.networkUnknown}</p>}
      </Disclosure>
      {refused && <Failed title={words.saveRefused} cause={refused} />}
      <div className="flex flex-wrap gap-3">
        <Button label={words.save} onClick={() => { void save() }}
          disabled={reason ?? (hasFault ? words.resolveFaults : patch ? undefined : words.noChanges)} />
        <Button label={words.revert} onClick={revert} disabled={reason ?? (hasEdits ? undefined : words.noChanges)} />
      </div>
    </>
  )
}

function parseNumber(raw: string): number {
  const text = raw.trim()
  return /^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:e[+-]?\d+)?$/i.test(text) ? Number(text) : NaN
}

function storedWay({ strategy, lookAhead, timeBase, linked }: Extract<ReturnType<typeof readPlanningWay>, { way: 'asStored' }>) {
  const label = strategy === 'full' ? words.storedFull : strategy === 'myopic' ? words.storedMyopic :
    strategy === 'rolling' ? words.storedRolling : strategy
  return [
    label ?? words.unknown,
    lookAhead === undefined ? undefined : lookAhead ? words.storedLookAhead : words.storedNoLookAhead,
    timeBase === 'monthly_linked' ? words.storedLinkedDays : timeBase,
    timeBase === 'monthly_linked' && linked !== undefined ? (linked ? words.linksOn : words.linksOff) : undefined,
  ].filter(Boolean).join(' · ')
}

function YearsWay({ ways, current, planning, disabled, onSelect }: {
  ways: readonly PlanningWay[]
  current: ReturnType<typeof readPlanningWay>['way']
  planning: CalculationSettingsPageProps['planning']
  disabled?: string
  onSelect: (way: PlanningWay) => void
}) {
  return (
    <ChoiceCards label={words.years}>
      {ways.map(way => {
        const { title, text, term } = words.ways[way]
        const estimate = planning?.[way]
        const minutes = estimate?.minutes
        const duration = minutes != null && Number.isFinite(minutes) && minutes >= 0 ? words.estimateMinutes(minutes) : undefined
        const detail = [duration, estimate?.memory].filter(Boolean).join(', ')
        return <ChoiceCard key={way} title={title} text={text} detail={detail || words.unknown}
          selected={current === way} disabled={estimate?.refusal ?? disabled}
          onSelect={() => onSelect(way)}>
          <span className="text-ui-small hidden in-data-[size=expert]:inline">{term}</span>
        </ChoiceCard>
      })}
    </ChoiceCards>
  )
}

function Hours({ title, text, stored }: { title: string; text?: string; stored?: string }) {
  return (
    <>
      {stored && <p className="text-ui">{words.storedWay} · {stored}</p>}
      <ChoiceCards label={words.hours}>
        <ChoiceCard title={title} text={text} selected disabled={words.hoursFixed} onSelect={() => {}} />
      </ChoiceCards>
    </>
  )
}

function WhatIsCalculated({ rows, DataTable, disabled }: {
  rows: readonly CalculationScopeRow[]
  DataTable: CalculationSettingsPageProps['parts']['DataTable']
  disabled?: string
}) {
  const columns: readonly Column<CalculationScopeRow>[] = [
    { id: 'calculation', label: words.scopeColumns.calculation, value: row => row.label, show: row => (
      <CheckBox label={row.label} checked={row.checked} disabled={row.dependency ?? disabled ?? (!row.onChange ? words.scopeReading : undefined)}
        onChange={checked => row.onChange?.(checked)} />
    ) },
    { id: 'method', label: words.scopeColumns.method, value: row => row.method },
    { id: 'state', label: words.scopeColumns.state, value: row => row.status.word, show: row => <StatusWord {...row.status} /> },
  ]
  return <DataTable label={words.scope} rows={rows} columns={columns} rowId={row => row.id} empty={{ text: words.scopeUnknown }} />
}
