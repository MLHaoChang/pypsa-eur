// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { useId, useState } from 'react'
import { TextLink } from '../../../ui/Button'
import { ChoiceCard, ChoiceCards } from '../../../ui/ChoiceCard'
import { ClosedRow } from '../../../ui/ClosedRow'
import { Field } from '../../../ui/Field'
import { Heading } from '../../../ui/Heading'
import { SourceMark } from '../../../ui/SourceMark'
import { AskLinks, ExpertValues, NeededLine, StepEnd } from '../../../ui/StepParts'
import { ValueList } from '../../../ui/ValueList'
import { guidedMoney as words } from '../../../texts/pages/guidedMoney'
import { SYMBOL, unitPrice } from '../../../utils/money'
import { givenLimit, limitInCurrency, limitInMillions, limitSummary, financingExamples, valueFault } from './figures'
import type { GuidedMoneyProps, Value } from './shape'

function CostSettingField({ setting, unit, readOnly, needed, onSave }: {
  setting: Value
  unit?: string
  readOnly?: string
  needed?: boolean
  onSave: (value: string | null) => void
}) {
  const id = useId()
  const [draft, setDraft] = useState<{ original: string | null; text: string; fault?: string }>()
  const edit = !readOnly && draft?.original === setting.value ? draft : undefined
  if (draft && !edit) setDraft(undefined)

  function commit(raw: string) {
    if (readOnly) return
    const text = raw.trim()
    const value = text === '' || text.toLowerCase() === 'no limit' ? null : text
    const fault = valueFault(setting.id, value, setting.input.type === 'number')
    setDraft({ original: setting.value, text: fault ? raw : value ?? '', fault })
    if (!fault) onSave(value)
  }

  return <Field
    id={id}
    label={setting.label}
    value={edit?.text ?? setting.value}
    unit={unit}
    input={setting.input}
    source={{ kind: setting.source }}
    why={setting.why ? { text: setting.why } : undefined}
    fault={edit?.fault ?? setting.fault}
    needed={needed}
    readOnly={readOnly}
    onChange={text => { if (!readOnly) setDraft({ original: setting.value, text }) }}
    onCommit={commit}
  />
}

function GuidedCostStep({
  data, onKeepLow, onChange, onInvestmentLimit, onUseDefaults, onBack, onNext, onAsk,
}: GuidedMoneyProps) {
  const [limitsOpen, setLimitsOpen] = useState(false)
  const [openGroups, setOpenGroups] = useState<Record<string, boolean>>({})
  const [expertOpen, setExpertOpen] = useState(false)
  const { viewOnly, currency, moneyYear, years, more, main } = data
  const symbol = SYMBOL[currency] ?? currency
  const priceBasis = words.moneyYear(moneyYear)
  const magnitude = `million ${symbol}`
  const yearlyUnit = `${magnitude} · ${priceBasis}`
  const extras = more.flatMap(group => group.values)
  const defaults = viewOnly ? undefined : onUseDefaults
  const needed = data.needed.map(id => [...main, ...extras].find(item => item.id === id)?.label ?? id)
  const { real, annual } = financingExamples(
    main.find(item => item.id === 'interest')?.value ?? null,
    main.find(item => item.id === 'inflation')?.value ?? null,
  )

  function unitOf(item: Value) {
    const monetarySetting = item.id === 'grants' || item.id === 'yearlyCostLimit'
    const unit = item.unit ?? (monetarySetting ? magnitude : undefined)
    const hasCurrencyUnit = unit && (monetarySetting || unit.includes(currency) || (symbol !== currency && unit.includes(symbol)))
    return hasCurrencyUnit ? `${unit} · ${priceBasis}` : unit
  }

  function field(setting: Value) {
    return <CostSettingField
      key={setting.id}
      setting={setting}
      unit={unitOf(setting)}
      readOnly={viewOnly}
      needed={data.needed.includes(setting.id) || needed.includes(setting.label)}
      onSave={value => onChange(setting.id, value)}
    />
  }

  return (
    <section aria-label={words.heading} className="space-y-5">
      <Heading level={1} text={words.heading} />
      <div className="flex flex-wrap items-center gap-x-5">
        <NeededLine needed={needed} onUseDefaults={defaults} />
        {!needed.length && defaults && <TextLink label={words.defaults} onClick={defaults} />}
      </div>
      <AskLinks questions={words.questions} onAsk={onAsk} />
      <div className="space-y-2">
        <Heading level={2} text={words.objective} />
        <ChoiceCards label={words.objective}>
          <ChoiceCard title={words.investment} text={words.investmentHelp}
            selected={data.keepLow === 'investment'} disabled={viewOnly}
            onSelect={() => { if (!viewOnly) onKeepLow('investment') }} />
          <ChoiceCard title={words.lifetime} text={words.lifetimeHelp}
            selected={data.keepLow === 'lifetime'} disabled={viewOnly}
            onSelect={() => { if (!viewOnly) onKeepLow('lifetime') }} />
        </ChoiceCards>
      </div>
      {years.length > 0 && (
        <ClosedRow title={words.yearlyLimits} summary={limitSummary(data, yearlyUnit)}
          open={limitsOpen} onToggle={() => setLimitsOpen(open => !open)}>
          {years.map(year => {
            const limit = givenLimit(data, year)
            return <CostSettingField
              key={year}
              setting={{ id: 'investmentLimit', label: String(year), value: limit === null ? null : limitInMillions(limit), input: { type: 'number' }, source: 'source' }}
              readOnly={viewOnly}
              unit={yearlyUnit}
              onSave={value => onInvestmentLimit(year, value === null ? null : limitInCurrency(value))}
            />
          })}
        </ClosedRow>
      )}
      <div>
        {main.map(setting => {
          const reading = setting.id === 'interest'
            ? `${words.annualPayment(symbol)}: ${annual === null ? words.notEntered : `${unitPrice(annual, currency)} a year · ${priceBasis}`}`
            : setting.id === 'inflation'
              ? `${words.realInterest}: ${real === null ? words.notEntered : `${real.toFixed(2)} %`}`
              : null
          return <div key={setting.id}>
            {field(setting)}
            {reading && <p className="flex flex-wrap items-baseline gap-x-3 border-b border-grid py-2 text-ui-small text-ink-600">
              <span>{reading} ({words.readOnly})</span>
              <SourceMark kind="calculated" of={reading} />
            </p>}
          </div>
        })}
      </div>
      {more.length > 0 && (
        <div className="space-y-2">
          <Heading level={2} text={words.more} />
          {more.map(group => (
            <ClosedRow key={group.id} title={group.label} summary={group.summary} assumed={group.assumed}
              fault={group.values.find(item => item.fault)?.fault} open={!!openGroups[group.id]}
              onToggle={() => setOpenGroups(current => ({ ...current, [group.id]: !current[group.id] }))}>
              {group.values.map(field)}
            </ClosedRow>
          ))}
        </div>
      )}
      <ExpertValues count={data.expertCount} open={expertOpen} onToggle={() => setExpertOpen(open => !open)}>
        <ValueList label={words.more} rows={extras.map(item => ({
          kind: 'value', id: item.id, label: item.label, value: { text: item.value, unit: unitOf(item), missing: 'notEntered' },
          source: { kind: item.source },
        }))} />
      </ExpertValues>
      <StepEnd back={{ label: words.back, onClick: onBack }} next={{ label: words.next, onClick: onNext }} />
    </section>
  )
}

export { GuidedCostStep as GuidedMoney }
