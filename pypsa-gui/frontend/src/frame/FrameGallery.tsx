// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
// The page frame in its states (development only, `npm run gallery`, ?part=frame).
// ?steps=folded|none, ?assistant=open, ?save=<state of a save>, ?other=1 (another project on the server), ?search=<text> (may be empty), ?keys=1, ?colours=1. The words and states are placeholders.
import { useState } from 'react'
import { Band } from '../ui/Band'
import { MainButton } from '../ui/Button'
import type { Mode, SaveState, SearchHit, StepGroup } from '../ui/contracts'
import { Heading } from '../ui/Heading'
import { AssistantPlace } from './AssistantPlace'
import { EditLock } from './EditLock'
import { Frame, focusPage } from './Frame'
import { Header } from './Header'
import { OtherProject } from './OtherProject'
import { shortcuts } from './keys'
import { SavedState } from './SavedState'
import { Search } from './Search'
import { Shortcuts } from './Shortcuts'
import { StepList } from './StepList'
import { GROUPS, STEPS, stepsFor } from './steps'
import { ThemeSwitch } from './ThemeSwitch'

const noop = () => {}
const STATES = {
  place: { lookedAt: true, assumed: 0 },
  load: { lookedAt: true, assumed: 1 },
  connection: { lookedAt: false, assumed: 3 },
  hours: { lookedAt: false, assumed: 0, fault: 'What is wrong here' },
  money: { lookedAt: false, assumed: 0, fault: 'What is wrong here' },
}

const SAVES: Record<SaveState['state'], SaveState> = {
  saved: { state: 'saved' },
  unsaved: { state: 'unsaved' },
  saving: { state: 'saving' },
  refused: { state: 'refused', sentence: 'The reason the server gives, in one sentence.' },
  interrupted: { state: 'interrupted', again: true },
  unknown: { state: 'unknown', otherProject: false },
  viewOnly: { state: 'viewOnly' },
}

const HITS: SearchHit[] = [
  { id: 'a', kind: 'command', label: 'A command', detail: 'What it does', note: 'Ctrl K' },
  { id: 'b', kind: 'command', label: 'A command that cannot be used', disabled: 'Why it cannot be used now' },
  ...STEPS.slice(0, 3).map((s): SearchHit => ({ id: s.id, kind: 'step', label: s.name, detail: s.group ? GROUPS[s.group] : undefined })),
  { id: 'c', kind: 'project', label: 'A project', note: 'When it was changed' },
  { id: 'd', kind: 'value', label: 'A value', detail: 'Where it stands', note: 'Its value', guide: true },
  { id: 'e', kind: 'version', label: 'A saved version', detail: 'What it holds', note: 'When' },
]

export function FrameGallery({ mode, asked }: { mode: Mode; asked: URLSearchParams }) {
  const steps = asked.get('steps')
  const save = SAVES[asked.get('save') as SaveState['state']] ?? SAVES.saved
  const [current, setCurrent] = useState<string | null>(steps === 'folded' ? null : 'connection')
  const [open, setOpen] = useState<Record<StepGroup, boolean>>({ site: true, goals: false, calculate: false })
  const [menu, setMenu] = useState(false)
  const [assistant, setAssistant] = useState(asked.get('assistant') === 'open')
  const [search, setSearch] = useState(asked.get('search'))
  const [keys, setKeys] = useState(asked.has('keys'))
  const [theme, setTheme] = useState<'light' | 'dark'>('light')
  const text = search ?? ''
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
      bands={<>
        <EditLock holder="someone@example.org" owner={null} reason="locked-by-user" />
        <Band kind="outOfDate" text="A line about the whole project" />
      </>}
      header={<>
        <Header
          assistant={assistant ? null : { label: 'Assistant', onClick: () => setAssistant(true) }}
          mode={mode}
          onHome={noop}
          onLibrary={noop}
          onMode={noop}
          onOpenProject={noop}
          onSearch={() => setSearch('')}
          onSettings={noop}
          project={{ id: 'project', name: 'A project', scenario: { id: 'scenario', name: 'A scenario' } }}
          saved={<SavedState onOpenVersions={noop} onSave={['unsaved', 'refused', 'interrupted', 'unknown'].includes(save.state) ? noop : undefined} save={save} />}
        />
        {asked.has('other') && <OtherProject abortAndSwitch={{ label: 'Abort and switch', onClick: noop }} busy={false} here="A project" onReload={noop} onSwitch={noop} server="Another project" switchFault="Why the switch failed." />}
      </>}
      mode={mode}
      statusBar={<footer className="flex-none border-t border-line px-5 py-1 text-ui-small text-ink-700">Status bar</footer>}
      steps={steps ? undefined : list}
      toolbar={<div className="flex flex-none justify-end border-b border-line px-5 py-1.5"><MainButton label="Calculate ..." onClick={noop} /></div>}
    >
      {steps === 'folded' && <div className="mb-4">{list}</div>}
      <Heading level={1} text={name ?? 'A page outside the steps'} />
      <p className="mt-3">The page.</p>
      {asked.has('colours') && <ThemeSwitch onTheme={setTheme} theme={theme} />}
      <Search hits={HITS.filter(h => h.label.toLowerCase().includes(text.toLowerCase()))} onClose={() => setSearch(null)} onPick={() => setSearch(null)} onText={setSearch} open={search !== null} text={text} />
      <Shortcuts onClose={() => setKeys(false)} open={keys} shortcuts={shortcuts()} />
    </Frame>
  )
}
