// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
// The page frame in its states (development only, `npm run gallery`, ?part=frame).
// ?steps=folded|none, ?assistant=open. The words and states are placeholders.
import { useState } from 'react'
import { Band } from '../ui/Band'
import { Button, MainButton } from '../ui/Button'
import type { Mode, StepGroup } from '../ui/contracts'
import { Heading } from '../ui/Heading'
import { AssistantPlace } from './AssistantPlace'
import { Frame, focusPage } from './Frame'
import { StepList } from './StepList'
import { GROUPS, STEPS, stepsFor } from './steps'

const noop = () => {}
const STATES = {
  place: { lookedAt: true, assumed: 0 },
  load: { lookedAt: true, assumed: 1 },
  connection: { lookedAt: false, assumed: 3 },
  hours: { lookedAt: false, assumed: 0, fault: 'What is wrong here' },
  money: { lookedAt: false, assumed: 0, fault: 'What is wrong here' },
}

export function FrameGallery({ mode, asked }: { mode: Mode; asked: URLSearchParams }) {
  const steps = asked.get('steps')
  const [current, setCurrent] = useState<string | null>(steps === 'folded' ? null : 'connection')
  const [open, setOpen] = useState<Record<StepGroup, boolean>>({ site: true, goals: false, calculate: false })
  const [menu, setMenu] = useState(false)
  const [assistant, setAssistant] = useState(asked.get('assistant') === 'open')
  const name = STEPS.find(s => s.id === current)?.name
  const list = (
    <StepList
      current={current}
      folded={steps === 'folded' ? { label: name ?? 'All steps', open: menu, onToggle: () => setMenu(!menu) } : undefined}
      groups={{
        site: { name: GROUPS.site, done: false, open: open.site },
        goals: { name: GROUPS.goals, done: false, open: open.goals },
        calculate: { name: GROUPS.calculate, done: true, open: open.calculate },
      }}
      onOpen={id => { setCurrent(id); setMenu(false); if (steps === 'folded') focusPage() }}
      onToggleGroup={group => setOpen({ ...open, [group]: !open[group] })}
      states={STATES}
      steps={stepsFor(mode)}
    />
  )
  return (
    <Frame
      assistant={<AssistantPlace onClose={() => setAssistant(false)} open={assistant} unavailable="Why it cannot answer now"><p className="p-4 text-ui">The talk stands here.</p></AssistantPlace>}
      bands={<Band kind="outOfDate" text="A line about the whole project" />}
      header={<header className="flex min-h-ui-row flex-none items-center justify-between border-b border-line px-5"><span className="text-ui font-semibold">Header</span>{!assistant && <Button label="Assistant" onClick={() => setAssistant(true)} />}</header>}
      mode={mode}
      statusBar={<footer className="flex-none border-t border-line px-5 py-1 text-ui-small text-ink-700">Status bar</footer>}
      steps={steps ? undefined : list}
      toolbar={<div className="flex flex-none justify-end border-b border-line px-5 py-1.5"><MainButton label="Calculate ..." onClick={noop} /></div>}
    >
      {steps === 'folded' && <div className="mb-4">{list}</div>}
      <Heading level={1} text={name ?? 'A page outside the steps'} />
      <p className="mt-3">The page.</p>
    </Frame>
  )
}
