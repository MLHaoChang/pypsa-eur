// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
// Every shared part in every state (development only, `npm run gallery`). Add a
// new part here in the same change. The words are placeholders, no result.
import { useState, type ReactNode } from 'react'
import { Band } from './Band'
import { Button, IconButton, MainButton, TextLink } from './Button'
import { CheckBox, Chips, SelectBox, Switch, Tabs } from './Choice'
import { ChoiceCard, ChoiceCards } from './ChoiceCard'
import { ClosedRow } from './ClosedRow'
import type { FieldProps, Mode, SourceKind, StatusKind } from './contracts'
import { Dialog } from './Dialog'
import { Field } from './Field'
import { FigureRow } from './FigureRow'
import { Heading } from './Heading'
import { ListRow } from './ListRow'
import { Picture } from './Picture'
import { SOURCE_WORDS, SourceMark } from './SourceMark'
import { StatusWord } from './StatusWord'
import { AskLinks, ExpertValues, NeededLine, StepEnd } from './StepParts'
import { ValueList } from './ValueList'
import { Why } from './Why'

const noop = () => {}

function Part({ name, children }: { name: string; children: ReactNode }) {
  return (
    <section className="py-6">
      <h2 className="mb-3 text-ui-h2 font-semibold">{name}</h2>
      <div className="flex flex-wrap items-start gap-4">{children}</div>
    </section>
  )
}

function LiveField(props: Omit<FieldProps, 'onChange'>) {
  const [value, setValue] = useState(props.value)
  return <Field {...props} onChange={setValue} value={value} />
}

const THREE = [{ id: 'a', label: 'First' }, { id: 'b', label: 'Second' }, { id: 'c', label: 'Third' }]
const WITH_REASON = [...THREE.slice(0, 2), { id: 'c', label: 'Third', disabled: 'Why it cannot be used' }]

function Choices() {
  const [one, setOne] = useState('a')
  const [many, setMany] = useState<string[]>(['a'])
  const [tick, setTick] = useState(true)
  return (
    <div className="flex w-full flex-col gap-4">
      <Switch label="Switch" onChange={setOne} options={THREE} value={one} />
      <Switch disabled="Why it cannot be used" label="Switch without use" onChange={noop} options={THREE} value="a" />
      <Chips label="One chip" onChange={setOne} options={WITH_REASON} value={one} />
      <Chips label="Several chips" onChange={setMany} options={THREE} several values={many} />
      <Tabs label="Tabs" onChange={setOne} options={THREE} value={one}><p className="py-2">Panel {one}</p></Tabs>
      <Tabs disabled="Why they cannot be used" label="Tabs without use" onChange={noop} options={THREE} value="a"><p className="py-2">Panel a</p></Tabs>
      <CheckBox checked={tick} detail="One line of help" label="Tick box" onChange={setTick} />
      <CheckBox checked={false} disabled="Why it cannot be used" label="Tick box" onChange={noop} />
      <SelectBox label="List box" onChange={setOne} options={WITH_REASON} value={one} />
      <SelectBox disabled="Why it cannot be used" label="List box" onChange={noop} options={THREE} value="a" />
    </div>
  )
}

function Cards() {
  const [on, setOn] = useState<string[]>(['a'])
  const [one, setOne] = useState('a')
  const flip = (id: string) => setOn(on.includes(id) ? on.filter(x => x !== id) : [...on, id])
  const picture = <Picture alt="Words in place of the picture" name="none" />
  return (
    <div className="flex w-full flex-col gap-4">
      <ChoiceCards label="Several cards" several>
        <ChoiceCard onSelect={() => flip('a')} picture={picture} selected={on.includes('a')} text="One line of text" title="First">
          <TextLink label="A link of the card" onClick={noop} />
        </ChoiceCard>
        <ChoiceCard detail="A bold last line" onSelect={() => flip('b')} picture={picture} selected={on.includes('b')} title="Second" />
        <ChoiceCard disabled="Why it cannot be used" onSelect={noop} picture={picture} selected={false} title="Third" />
        <ChoiceCard onSelect={noop} picture={picture} selected={false} status={{ kind: 'neutral', word: 'Example' }} text="With a status word" title="Fourth" />
      </ChoiceCards>
      <ChoiceCards label="One card">
        {THREE.map(o => <ChoiceCard key={o.id} onSelect={() => setOne(o.id)} selected={one === o.id} title={o.label} />)}
      </ChoiceCards>
      <ChoiceCards label="Cards that start something" small starts>
        {THREE.map(o => <ChoiceCard key={o.id} onSelect={noop} text="One line of text" title={o.label} />)}
        <ChoiceCard disabled="Why it cannot be used" onSelect={noop} title="Fourth" />
      </ChoiceCards>
    </div>
  )
}

function Rows() {
  const [open, setOpen] = useState(true)
  return (
    <div className="w-full">
      <ClosedRow assumed={2} onToggle={noop} open={false} summary="The main value" title="Closed"><p>Content</p></ClosedRow>
      <ClosedRow onToggle={() => setOpen(!open)} open={open} summary={{ kind: 'passed', word: 'Passed' }} title="Open"><p>Content</p></ClosedRow>
      <ClosedRow fault="One value is missing" onToggle={noop} open={false} title="With a fault"><p>Content</p></ClosedRow>
      <ClosedRow disabled="Why it cannot be used" onToggle={noop} open={false} title="Without use"><p>Content</p></ClosedRow>
      <ExpertValues assumed={1} count={3} onToggle={noop} open={false}><p>Content</p></ExpertValues>
      <ListRow detail="Second line" onOpen={noop} title="Leads somewhere" value={{ text: '1', unit: 'MW' }} />
      <ListRow onOpen={noop} picture={<Picture alt="Words in place of the picture" name="data-centre" />} title="With a picture" />
      <ListRow current onOpen={noop} status={{ kind: 'new', word: 'New' }} title="The current one" />
      <ListRow disabled="Why it cannot be used" onOpen={noop} title="Without use" />
    </div>
  )
}

function OpenDialog() {
  const [open, setOpen] = useState(false)
  return (
    <>
      <Button label="Open the dialog" onClick={() => setOpen(true)} />
      <Dialog actions={[{ label: 'Cancel', onClick: () => setOpen(false) }]} main={{ label: 'Go on', onClick: () => setOpen(false) }} onClose={() => setOpen(false)} open={open} title="Dialog">
        <p>Content</p>
      </Dialog>
    </>
  )
}

const STATUS: [StatusKind, string][] = [
  ['passed', 'Passed'], ['attention', 'Attention'], ['failed', 'Failed'], ['new', 'New'], ['outOfDate', 'Out of date'], ['neutral', 'Closed'],
]

export function Gallery({ mode }: { mode: Mode }) {
  return (
    <main className="min-h-screen bg-bg px-8 text-ui text-text" data-size={mode}>
      <h1 className="pt-6 text-ui-h1 font-semibold">Shared parts</h1>
      <Part name="Button">
        <MainButton label="Main button" onClick={noop} />
        <MainButton disabled="Why it cannot be used" label="Main button" onClick={noop} />
        <Button label="Button" onClick={noop} />
        <Button disabled="Why it cannot be used" label="Button" onClick={noop} />
        <TextLink label="Link" onClick={noop} />
        <TextLink disabled="Why it cannot be used" label="Link" onClick={noop} />
        <IconButton icon="close" label="Close" onClick={noop} />
        <IconButton icon="more" label="More" onClick={noop} />
      </Part>
      <Part name="Status word">{STATUS.map(([kind, word]) => <StatusWord key={kind} kind={kind} word={word} />)}</Part>
      <Part name="Source mark">
        {(Object.keys(SOURCE_WORDS) as SourceKind[]).map(kind => <SourceMark key={kind} kind={kind} of="a value" onOpen={noop} />)}
      </Part>
      <Part name="Why">
        <Why leftAsIs="the template value counts" of="a value" onAsk={noop} text="What this value changes." />
      </Part>
      <Part name="Field">
        <div className="w-full">
          <LiveField id="g1" input={{ type: 'number' }} label="Number" source={{ kind: 'source', onOpen: noop }} unit="MW" value="1" />
          <LiveField help="One line of help" id="g2" input={{ type: 'number' }} label="Assumed value" source={{ kind: 'assumed', onOpen: noop }} unit="%" value="1" why={{ text: 'What this value changes.' }} />
          <LiveField id="g3" input={{ type: 'select', options: [{ id: 'a', label: 'First' }, { id: 'b', label: 'Second' }] }} label="Choice" onReset={noop} source={{ kind: 'yours', onOpen: noop }} value="b" />
          <LiveField id="g4" input={{ type: 'yesNo' }} label="Yes or no" source={{ kind: 'template', onOpen: noop }} value="yes" />
          <LiveField fault="Give a number above 0" id="g5" input={{ type: 'number' }} label="Wrong value" unit="MW" value="-1" />
          <LiveField id="g6" input={{ type: 'number' }} label="Missing value" needed unit="MW" value={null} />
          <LiveField id="g7" input={{ type: 'date' }} label="Date" value="2030-01-01" />
          <LiveField id="g8" input={{ type: 'number' }} label="Read only" readOnly="Why it cannot be changed" unit="MW" value="1" />
        </div>
      </Part>
      <Part name="Field in a narrow place">
        <div className="w-80">
          <LiveField id="g9" input={{ type: 'number' }} label="Number" source={{ kind: 'assumed', onOpen: noop }} unit="MW" value="1" />
        </div>
      </Part>
      <Part name="Choice"><Choices /></Part>
      <Part name="Choice card"><Cards /></Part>
      <Part name="Closed row, list row"><Rows /></Part>
      <Part name="Figure row">
        <div className="w-full">
          <FigureRow
            figures={[
              { id: 'a', label: 'A figure', value: { text: '1', unit: 'million €' }, period: 'The period', source: { kind: 'calculated', onOpen: noop } },
              { id: 'b', label: 'Out of date', value: { text: '1', unit: '%' }, outOfDate: true, onOpen: noop },
              { id: 'c', label: 'No value', value: { text: null } },
            ]}
          />
        </div>
      </Part>
      <Part name="Value list">
        <div className="w-full">
          <ValueList
            label="Values"
            rows={[
              { kind: 'value', id: 'v1', label: 'A value to read', value: { text: '1', unit: 'MW' }, assumed: 2, onChange: noop, why: { text: 'What this value changes.' } },
              { kind: 'value', id: 'v2', label: 'A missing value', value: { text: null }, source: { kind: 'template', onOpen: noop } },
              { kind: 'field', id: 'v3', label: 'A value to enter', input: { type: 'number' }, value: '1', unit: 'MW', source: { kind: 'assumed', onOpen: noop }, onChange: noop },
            ]}
          />
        </div>
      </Part>
      <Part name="Heading">
        <div className="flex w-full flex-col gap-4">
          <Heading aside={<Button label="Beside it" onClick={noop} />} level={1} subtitle="One line below" text="A question?" />
          <Heading level={2} status={{ kind: 'attention', word: 'assumed' }} subtitle="One line below" text="A section" why={{ text: 'What this changes.' }} />
          <Heading level={3} text="A small heading" />
        </div>
      </Part>
      <Part name="Picture"><div className="w-80"><Picture alt="Words in place of the picture" badge="2030" caption="A caption" name="data-centre" /></div><div className="w-80"><Picture alt="Words in place of the picture" name="none" /></div></Part>
      <Part name="Band">
        <div className="flex w-full flex-col gap-2">
          <Band kind="outOfDate" main={{ label: 'Calculate again', onClick: noop }} text="Out of date" />
          <Band action={{ label: 'Ask for permission', onClick: noop }} kind="viewOnly" text="View only" />
          <Band action={{ label: 'Back to the unit', onClick: noop }} kind="openedFrom" text="Opened from a unit" />
        </div>
      </Part>
      <Part name="Dialog"><OpenDialog /></Part>
      <Part name="Step">
        <div className="w-full">
          <NeededLine needed={['a value', 'another value']} onGo={noop} onUseDefaults={noop} />
          <NeededLine needed={[]} onUseDefaults={noop} />
          <AskLinks onAsk={noop} questions={['A question?', 'Another question?']} />
          <AskLinks disabled="Why it cannot answer" onAsk={noop} questions={['A question?']} />
          <StepEnd back={{ label: 'Back', onClick: noop }} next={{ label: 'Next: a step', onClick: noop }} />
          <StepEnd next={{ disabled: 'Why it cannot be used', label: 'Without a way back', onClick: noop }} />
        </div>
      </Part>
    </main>
  )
}
