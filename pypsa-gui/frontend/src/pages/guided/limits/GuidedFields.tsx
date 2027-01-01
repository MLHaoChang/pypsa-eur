// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { useId, useState } from 'react'
import type { ReactNode } from 'react'
import { Assumed } from '../../../ui/Assumed'
import { TextLink } from '../../../ui/Button'
import { ClosedRow } from '../../../ui/ClosedRow'
import { Field } from '../../../ui/Field'
import { Heading } from '../../../ui/Heading'
import { ValueList } from '../../../ui/ValueList'
import { AskLinks, ExpertValues, NeededLine, StepEnd } from '../../../ui/StepParts'
import { guidedLimits as words } from '../../../texts/pages/guidedLimits'
import type { GuidedLimitsData, StepActions, Value } from './shape'

type CheckValue = (value: Value, next: string | null) => string | undefined

export function numberEntered(text: string): number {
  return /^[+-]?(?:\d+(?:\.\d*)?|\.\d+)$/.test(text) ? Number(text) : NaN
}

const assumed = (values: readonly Value[]) => values.filter(value => value.source === 'assumed').length

/** Keep the typed text beside its refusal until the reader corrects it. The caller owns committed values. */
export function GuidedField({ setting, needed, viewOnly, checkValue, onChange }: {
  setting: Value
  needed?: boolean
  viewOnly?: string
  checkValue: CheckValue
  onChange: (value: string | null) => void
}) {
  const id = useId()
  const [draft, setDraft] = useState<{ saved: string | null; text: string; fault?: string }>()
  const current = !viewOnly && draft?.saved === setting.value ? draft : undefined
  if (draft && !current) setDraft(undefined)

  function commit(raw: string) {
    if (viewOnly) return
    const trimmed = raw.trim()
    const value = trimmed === '' || trimmed.toLowerCase() === 'no limit' ? null : trimmed
    const fault = checkValue(setting, value) ?? (
      setting.input.type === 'number' && value !== null && !Number.isFinite(numberEntered(value))
        ? words.number : undefined
    )
    setDraft({ saved: setting.value, text: fault ? raw : value ?? '', fault })
    if (!fault) onChange(value)
  }

  return (
    <Field
      id={id}
      label={setting.label}
      value={current?.text ?? setting.value}
      input={setting.input}
      unit={setting.unit}
      source={{ kind: setting.source }}
      needed={needed}
      why={setting.why ? { text: setting.why } : undefined}
      fault={current?.fault ?? setting.fault}
      readOnly={viewOnly}
      onChange={text => setDraft({ saved: setting.value, text })}
      onCommit={commit}
    />
  )
}

interface GuidedSettingsProps extends StepActions {
  title: string
  subtitle?: string
  label: string
  next: string
  questions: readonly string[]
  data: GuidedLimitsData
  checkValue: CheckValue
  beforeFields?: ReactNode
}

export function GuidedSettings({
  title, subtitle, label, next, questions, data, checkValue, beforeFields,
  onChange, onUseDefaults, onBack, onNext, onAsk,
}: GuidedSettingsProps) {
  const [groups, setGroups] = useState<Record<string, boolean>>({})
  const [showExpert, setShowExpert] = useState(false)
  const moreValues = data.more.flatMap(group => group.values)
  const allValues = [...data.main, ...moreValues]
  const isNeeded = (item: Value) => data.needed.includes(item.id) || data.needed.includes(item.label)
  const needed = data.needed.map(id => allValues.find(item => item.id === id)?.label ?? id)
  const defaults = data.viewOnly ? undefined : onUseDefaults
  const fields = (values: readonly Value[], name: string) => (
    <div role="group" aria-label={name}>
      {values.map(setting => (
        <GuidedField
          key={setting.id}
          setting={setting}
          needed={isNeeded(setting)}
          viewOnly={data.viewOnly}
          checkValue={checkValue}
          onChange={value => onChange(setting.id, value)}
        />
      ))}
    </div>
  )

  return (
    <section aria-label={label} className="space-y-5">
      <Heading level={1} text={title} subtitle={subtitle} />
      <div className="flex flex-wrap items-center gap-x-5">
        <NeededLine needed={needed} onUseDefaults={defaults} />
        {!needed.length && defaults && <TextLink label={words.defaults} onClick={defaults} />}
      </div>
      <AskLinks questions={questions} onAsk={onAsk} />
      {beforeFields}
      <div>
        <Assumed count={assumed(data.main)} />
        {fields(data.main, label)}
      </div>
      {data.more.length > 0 && (
        <div className="space-y-2">
          <Heading level={2} text={words.more} />
          {data.more.map(group => (
            <ClosedRow
              key={group.id}
              title={group.label}
              summary={group.summary}
              assumed={assumed(group.values)}
              fault={group.values.find(value => value.fault)?.fault}
              open={!!groups[group.id]}
              onToggle={() => setGroups(open => ({ ...open, [group.id]: !open[group.id] }))}
            >
              {fields(group.values, group.label)}
            </ClosedRow>
          ))}
        </div>
      )}
      <ExpertValues
        count={data.expertCount}
        open={showExpert}
        onToggle={() => setShowExpert(open => !open)}
      >
        {moreValues.length ? (
          <ValueList
            label={words.expertDetails}
            rows={moreValues.map(setting => ({
              kind: 'value',
              id: setting.id,
              label: setting.label,
              value: { text: setting.value, unit: setting.unit, missing: 'notEntered' },
              source: { kind: setting.source },
              why: setting.why ? { text: setting.why } : undefined,
              status: setting.fault ? { kind: 'attention', word: setting.fault } : undefined,
            }))}
          />
        ) : <p className="text-ui text-ink-600">{words.noExpertDetails}</p>}
      </ExpertValues>
      <StepEnd back={{ label: words.back, onClick: onBack }} next={{ label: next, onClick: onNext }} />
    </section>
  )
}
