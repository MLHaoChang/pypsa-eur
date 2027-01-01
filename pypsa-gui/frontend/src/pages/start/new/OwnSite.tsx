// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/PyPSA/pypsa-eur>
// SPDX-License-Identifier: MIT
import { useQuery } from '@tanstack/react-query'
import { useEffect, useId, useState, type ReactNode } from 'react'
import { projectsApi } from '../../../api/projects'
import { startNewText as text } from '../../../texts/pages/startNew'
import { Button, MainButton } from '../../../ui/Button'
import { Field } from '../../../ui/Field'
import { Failed } from '../../../ui/states/Failed'
import { Loading } from '../../../ui/states/Loading'
import { blockerMessage } from '../../../utils/blockerMessage'
import {
  addStage, firstErrorField, initialDraft, removeStage, requestBody, setField, setStage,
  validate, withSiteType, type SiteForm, type SiteTypeId,
} from '../../hubDesign/genericSite'

interface OwnSiteProps {
  initialType: 'industrial' | 'other'
  name: ReactNode
  blocked: boolean
  onCreate: (params: Record<string, unknown>) => void
}

export function OwnSite(props: OwnSiteProps) {
  const query = useQuery({ queryKey: ['siteTemplateForm'], queryFn: projectsApi.getSiteTemplateForm })
  if (query.isError) return <Failed title={text.failed.settings} cause={blockerMessage(query.error)}
    others={[{ label: text.retry, onClick: () => { void query.refetch() } }]} />
  if (!query.data) return <Loading state="loading" what={text.siteSettings} shape="form" />
  return <OwnSiteForm site={query.data} {...props} />
}

function readNumber(value: string) {
  return value.trim() && /^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:e[+-]?\d+)?$/i.test(value.trim())
    ? Number(value) : NaN
}

function NumberField({ label, unit, value, fault, readOnly, onChange }: {
  label: string; unit?: string; value: number; fault?: string; readOnly?: string; onChange: (value: number) => void
}) {
  const id = useId()
  const [raw, setRaw] = useState(Number.isFinite(value) ? String(value) : '')
  useEffect(() => {
    setRaw(previous => Object.is(readNumber(previous), value) ? previous : Number.isFinite(value) ? String(value) : '')
  }, [value])
  return <Field id={id} label={label} unit={unit} input={{ type: 'number' }} value={raw}
    fault={fault} readOnly={readOnly} onChange={next => { setRaw(next); onChange(readNumber(next)) }} />
}

function OwnSiteForm({ site, initialType, name, blocked, onCreate }: OwnSiteProps & { site: SiteForm }) {
  const [draft, setDraft] = useState(() => initialDraft(site, initialType))
  const [attempted, setAttempted] = useState(false)
  const id = useId()
  const problems = validate(draft, site.bounds)
  const firstProblem = firstErrorField(problems)
  const readOnly = blocked ? text.identifying : undefined
  const value = draft.values
  return (
    <form className="grid gap-ui-field-x" onSubmit={event => {
      event.preventDefault()
      setAttempted(true)
      if (!firstProblem && !blocked) onCreate(requestBody(draft))
    }}>
      <p>{text.sitePreset[initialType]}</p>
      {name}
      <Field id={id} label={text.siteType} input={{ type: 'select', options: site.site_types }}
        value={value.site_type} readOnly={readOnly}
        onChange={type => setDraft(current => withSiteType(site, current, type as SiteTypeId))} />
      {value.stages.map((stage, index) => (
        <div key={index} className="grid gap-ui-tag-y">
          <NumberField label={text.year(index + 1)} value={stage.year} fault={attempted ? problems[`stages[${index}].year`] : undefined}
            readOnly={readOnly} onChange={next => setDraft(current => setStage(current, index, 'year', next))} />
          <NumberField label={text.load(index + 1)} unit={text.powerUnit} value={stage.peak_mw}
            fault={attempted ? problems[`stages[${index}].peak_mw`] : undefined}
            readOnly={readOnly} onChange={next => setDraft(current => setStage(current, index, 'peak_mw', next))} />
          {value.stages.length > 1 && <div className="justify-self-start">
            <Button label={text.removeStage(index + 1)} disabled={readOnly}
              onClick={() => setDraft(current => removeStage(current, index))} />
          </div>}
        </div>
      ))}
      {value.stages.length < site.bounds.max_stages && <div className="justify-self-start">
        <Button label={text.addStage} onClick={() => setDraft(current => addStage(current, site.bounds))} disabled={readOnly} />
      </div>}
      <NumberField label={text.connection} unit={text.powerUnit} value={value.connection_mw}
        fault={attempted ? problems.connection_mw : undefined} readOnly={readOnly}
        onChange={next => setDraft(current => setField(current, 'connection_mw', next))} />
      {attempted && firstProblem && <p role="status" className="text-failed">{problems[firstProblem]}</p>}
      <div className="justify-self-start"><MainButton type="submit" label={text.create} onClick={() => {}}
        disabled={readOnly} /></div>
    </form>
  )
}
