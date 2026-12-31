// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
// Every shared part in every state (development only, `npm run gallery`). Add a
// new part here in the same change. The words are placeholders, no result.
import { useState, type ReactNode } from 'react'
import { Button, IconButton, MainButton, TextLink } from './Button'
import type { FieldProps, Mode, SourceKind, StatusKind } from './contracts'
import { Field } from './Field'
import { SOURCE_WORDS, SourceMark } from './SourceMark'
import { StatusWord } from './StatusWord'
import { Why } from './Why'

const noop = () => {}

function Part({ name, children }: { name: string; children: ReactNode }) {
  return (
    <section className="py-6">
      <h2 className="mb-3 text-ui-h2 font-semibold">{name}</h2>
      <div className="flex flex-wrap items-center gap-4">{children}</div>
    </section>
  )
}

function LiveField(props: Omit<FieldProps, 'onChange'>) {
  const [value, setValue] = useState(props.value)
  return <Field {...props} onChange={setValue} value={value} />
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
    </main>
  )
}
