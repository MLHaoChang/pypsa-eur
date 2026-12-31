// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/PyPSA/pypsa-eur>
// SPDX-License-Identifier: MIT
import { useId, useLayoutEffect, useRef, useState, type ComponentType } from 'react'
import type { ProjectInfo } from '../../../api/types'
import { freeName, nameProblem } from '../../../components/workbook/workbookWords'
import { startNewText as text } from '../../../texts/pages/startNew'
import { Button, MainButton } from '../../../ui/Button'
import { Dialog } from '../../../ui/Dialog'
import { Field } from '../../../ui/Field'
import { Heading } from '../../../ui/Heading'
import type { FailedProps, LoadingProps } from '../../../ui/contracts'
import { TEMPLATES } from '../../../layout/NewProjectWizard'
import { exampleRequest, type TemplateId, type SiteKind } from './kinds'
import { HowToBegin, WhatToPlan, type StartWays } from './StartChoices'
import { OwnSite } from './OwnSite'
import { useStartCreation } from './useStartCreation'

type CreateChoice = 'blank' | 'own' | TemplateId
type View = 'kind' | 'begin' | 'create'

export interface StartNewProps extends StartWays {
  projects: readonly ProjectInfo[]
  disabled?: string
  /** Enable only when the approved base supports the reserved blank operation. */
  blankAvailable?: boolean
  onOpened: (id: string) => void
  onBack?: () => void
  // Foundation connects the shared states when both packages are available.
  Failed: ComponentType<FailedProps>
  Loading: ComponentType<LoadingProps>
}

export function StartNew({ projects, disabled, blankAvailable, onOpened, onBack, Failed, Loading, ...ways }: StartNewProps) {
  const headingId = useId()
  const nameId = useId()
  const wrapper = useRef<HTMLElement>(null)
  const [view, setView] = useState<View>('kind')
  const [picked, setPicked] = useState<SiteKind>()
  const [grid, setGrid] = useState<'yes' | 'no'>()
  const [choice, setChoice] = useState<CreateChoice>('blank')
  const [from, setFrom] = useState<'kind' | 'begin'>('kind')
  const [name, setName] = useState('')
  const [touched, setTouched] = useState(false)
  const taken = projects.map(project => project.name)
  const creation = useStartCreation({ taken, disabled, blankAvailable, onOpened })
  const title = view === 'kind' ? text.what : view === 'begin' ? text.begin : text.create
  const fault = creation.nameConflict ? text.nameTaken : touched ? nameProblem(name, taken) ?? undefined : undefined

  useLayoutEffect(() => {
    const heading = wrapper.current?.querySelector('h1')
    if (heading) {
      heading.tabIndex = -1
      heading.focus()
    }
  }, [view])

  function choose(next: CreateChoice, origin: 'kind' | 'begin') {
    const suggestion = TEMPLATES.find(template => template.id === next)?.name ?? text.baseName
    let copy = 2
    setName(taken.includes(suggestion) ? freeName(suggestion, taken, () => text.suggest(suggestion, copy++)) : suggestion)
    creation.clearNameConflict()
    setTouched(false)
    setFrom(origin)
    setChoice(next)
    setView('create')
  }

  function submit(params?: Record<string, unknown>) {
    setTouched(true)
    if (nameProblem(name, taken)) return
    if (choice === 'own' && !params) return
    if (choice === 'blank') void creation.start({ name, templateId: 'blank' })
    else if (choice === 'own') void creation.start({ name, templateId: 'eh_site', params })
    else void creation.start(exampleRequest(choice, name))
  }

  const blocked = !!(disabled || creation.stage || creation.hasCreated)
  const back = creation.stage || creation.hasCreated ? undefined : view === 'kind' ? onBack :
    () => setView(view === 'begin' ? 'kind' : from)
  const nameField = <Field id={nameId} label={text.name} input={{ type: 'text' }} value={name}
    readOnly={blocked ? (disabled ?? text.identifying) : undefined}
    fault={fault} onChange={value => { creation.clearNameConflict(); setName(value); setTouched(true) }} />

  return (
    <section ref={wrapper} aria-labelledby={headingId} className="grid gap-ui-card text-ui text-text">
      <Heading id={headingId} level={1} text={title} aside={back && <Button label={text.back} onClick={back} />} />
      {disabled ? <p role="status">{disabled}</p> : (
        <>
          {view === 'kind' && <WhatToPlan {...ways} picked={picked} onKind={kind => {
            if (kind !== picked) setGrid(undefined)
            setPicked(kind)
            setView('begin')
          }} onEmpty={blankAvailable ? () => choose('blank', 'kind') : undefined} onClassic={id => choose(id, 'kind')} />}
          {view === 'begin' && picked && <HowToBegin kind={picked} grid={grid} onGrid={setGrid}
            onDiagram={ways.onDiagram} onExample={id => choose(id, 'begin')} onBuild={() => choose('own', 'begin')} />}
          {view === 'create' && (choice === 'own'
            ? <OwnSite Failed={Failed} Loading={Loading} name={nameField} blocked={blocked} onCreate={submit} />
            : <form className="grid max-w-xl gap-ui-field-x"
                onSubmit={event => { event.preventDefault(); if (!blocked) submit() }}>
                {nameField}
                <div className="justify-self-start">
                  <MainButton type="submit" label={text.create} onClick={() => {}} disabled={blocked ? text.identifying : undefined} />
                </div>
              </form>)}
          {creation.stage && <Loading state="loading" what={creation.stage === 'opening' ? text.identifying : text.loading} />}
          {view === 'create' && creation.error && <Failed title={text.failed} cause={creation.error}
            others={[{ label: text.retry, onClick: () => {
              if (creation.hasCreated) void creation.retry()
              else wrapper.current?.querySelector('form')?.requestSubmit()
            } }]} />}
          {creation.confirming && <Dialog open title={text.dirtyTitle} onClose={creation.cancel}
            main={{ label: text.saveContinue, onClick: () => { void creation.confirm() } }}
            actions={[{ label: text.cancel, onClick: creation.cancel }]}>
            <p>{text.dirtyReason(creation.confirming)}</p>
          </Dialog>}
        </>
      )}
    </section>
  )
}
