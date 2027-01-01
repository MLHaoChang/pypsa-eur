// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/PyPSA/pypsa-eur>
// SPDX-License-Identifier: MIT
import { useState } from 'react'
import { startNewText as text } from '../../../texts/pages/startNew'
import { Chips } from '../../../ui/Choice'
import { ChoiceCard, ChoiceCards } from '../../../ui/ChoiceCard'
import { ClosedRow } from '../../../ui/ClosedRow'
import { Heading } from '../../../ui/Heading'
import { classicNetworks, readyExample, siteKinds, type SiteKind, type TemplateId } from './kinds'

export interface StartWays {
  onDiagram?: (kind?: SiteKind) => void
  onWorkbook?: () => void
  onModel?: () => void
  onDescription?: () => void
  onBattery?: () => void
}

export function WhatToPlan({ picked, onKind, onEmpty, onClassic, onDiagram, onWorkbook, onModel, onDescription, onBattery }: StartWays & {
  picked?: SiteKind
  onKind: (kind: SiteKind) => void
  onEmpty?: () => void
  onClassic: (id: TemplateId) => void
}) {
  const [classic, setClassic] = useState(false)
  const ways = [
    { label: text.empty, hint: text.emptyHint, open: onEmpty },
    { label: text.diagram, hint: text.diagramHint, open: onDiagram && (() => onDiagram()) },
    { label: text.workbook, open: onWorkbook },
    { label: text.model, open: onModel },
    { label: text.description, open: onDescription },
    { label: text.battery, open: onBattery },
  ]
  return (
    <>
      <ChoiceCards label={text.what} starts>
        {siteKinds.map(({ id, title, description, example, icon: Icon }) => (
          <div aria-current={id === picked || undefined} className={id === picked ? 'rounded-ui-card ring-1 ring-chosen' : undefined} key={id}>
            <ChoiceCard title={title} text={description} detail={example ? undefined : text.noExample}
              picture={<Icon aria-hidden="true" className="m-ui-card size-ui-control text-chosen" />}
              onSelect={() => onKind(id)} />
          </div>
        ))}
      </ChoiceCards>
      <Heading text={text.other} level={2} />
      <ChoiceCards label={text.other} starts small>
        {ways.flatMap(({ label, hint, open }) => open ? [
          <ChoiceCard key={label} title={label} text={hint} onSelect={open} />,
        ] : [])}
      </ChoiceCards>
      <ClosedRow title={text.classic} open={classic} onToggle={() => setClassic(!classic)}>
        <ChoiceCards label={text.classic} starts small>
          {classicNetworks.map(template => <ChoiceCard key={template.id} title={template.name}
            text={template.description} onSelect={() => onClassic(template.id)} />)}
        </ChoiceCards>
      </ClosedRow>
    </>
  )
}

export function HowToBegin({ kind, grid, onGrid, onExample, onDiagram, onBuild }: {
  kind: SiteKind
  grid: 'yes' | 'no' | undefined
  onGrid: (grid: 'yes' | 'no') => void
  onExample: (example: TemplateId) => void
  onDiagram?: StartWays['onDiagram']
  onBuild: () => void
}) {
  const island = kind === 'island'
  const example = readyExample(kind)
  const offGrid = island && grid === 'no'
  return (
    <>
      <p className="text-ui text-ink-600">{text.kinds[kind][0]}. {text.beginHint}</p>
      {island && <div className="grid justify-items-start gap-ui-tag-y">
        <span>{text.grid}</span>
        <Chips label={text.grid} options={[{ id: 'yes', label: text.gridYes }, { id: 'no', label: text.gridNo }]}
          value={grid ?? null} onChange={onGrid} />
      </div>}
      {(!example || (island && grid === 'yes')) && <p role="status">{text.noExample}</p>}
      {offGrid && <p role="status">{text.noOffGridSite}</p>}
      <ChoiceCards label={text.begin} starts>
        {example && (!island || grid === 'no') && <ChoiceCard title={text.example}
          text={text.exampleHint} onSelect={() => onExample(example.id)} />}
        {onDiagram && <ChoiceCard title={text.diagram} text={text.diagramHint} onSelect={() => onDiagram(kind)} />}
        {!offGrid && <ChoiceCard title={text.build} text={text.buildHint} onSelect={onBuild} />}
      </ChoiceCards>
    </>
  )
}
