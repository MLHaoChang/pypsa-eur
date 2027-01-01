// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
// The first shared parts: each state, and each by keyboard alone.
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useState } from 'react'
import { describe, expect, it, vi } from 'vitest'
import { Dialog } from '../components/Dialog'
import { Button, IconButton, MainButton, TextLink } from './Button'
import type { FieldProps, SourceKind, StatusKind } from './contracts'
import { Field } from './Field'
import { Gallery } from './Gallery'
import { mainButtons } from './mainButtons'
import { SOURCE_WORDS, SourceMark } from './SourceMark'
import { StatusWord } from './StatusWord'
import { Why } from './Why'

const noop = () => {}
/** The text of everything that describes an element, as a screen reader joins it. */
const description = (el: Element) => (el.getAttribute('aria-describedby') ?? '').split(' ')
  .map(id => document.getElementById(id)?.textContent).join(' ')

describe('buttons', () => {
  it.each([
    ['Button', Button], ['MainButton', MainButton], ['TextLink', TextLink],
  ])('%s works with Tab, Enter and Space', async (_, Part) => {
    const onClick = vi.fn()
    render(<Part label="Go on" onClick={onClick} />)
    await userEvent.tab()
    expect(document.activeElement).toBe(screen.getByRole('button', { name: 'Go on' }))
    await userEvent.keyboard('{Enter} ')
    expect(onClick).toHaveBeenCalledTimes(2)
  })

  it('one that cannot be used stays reachable, says why and does nothing', async () => {
    const onClick = vi.fn()
    render(<MainButton disabled="Two values are missing" label="Calculate" onClick={onClick} />)
    await userEvent.tab()
    const button = screen.getByRole('button', { name: 'Calculate' })
    expect(document.activeElement).toBe(button)
    expect(button.getAttribute('aria-disabled')).toBe('true')
    expect(description(button)).toBe('Two values are missing')
    expect(screen.getByText('Two values are missing').closest('[hidden], .hidden, [aria-hidden]')).toBeNull()
    await userEvent.keyboard('{Enter} ')
    await userEvent.click(button)
    expect(onClick).not.toHaveBeenCalled()
  })

  it('one that becomes unusable and usable again keeps the keyboard focus', async () => {
    function Save() {
      const [saving, setSaving] = useState(false)
      return <><Button disabled={saving ? 'Saving' : undefined} label="Save" onClick={() => setSaving(true)} /><p onClick={() => setSaving(false)}>saved</p></>
    }
    render(<Save />)
    await userEvent.tab()
    const button = screen.getByRole('button', { name: 'Save' })
    await userEvent.keyboard('{Enter}')
    expect(description(button)).toBe('Saving')
    expect(document.activeElement).toBe(button)
    fireEvent.click(screen.getByText('saved'))
    expect(button.getAttribute('aria-disabled')).toBeNull()
    expect(document.activeElement).toBe(button)
  })

  it('one that cannot be used does not send its form', async () => {
    const onSubmit = vi.fn(e => e.preventDefault())
    render(<form onSubmit={onSubmit}><Button disabled="No name yet" label="Create" onClick={noop} type="submit" /></form>)
    await userEvent.click(screen.getByRole('button'))
    expect(onSubmit).not.toHaveBeenCalled()
  })

  it('a link with an address is a link; without use it has no address', () => {
    const { rerender } = render(<TextLink href="/projects" label="Projects" />)
    expect(screen.getByRole('link', { name: 'Projects' }).getAttribute('href')).toBe('/projects')
    rerender(<TextLink disabled="Save first" href="/projects" label="Projects" />)
    expect(screen.queryByRole('link')).toBeNull()
    expect(description(screen.getByRole('button', { name: 'Projects' }))).toBe('Save first')
  })

  it('an icon has a name', () => {
    render(<IconButton icon="close" label="Close" onClick={noop} />)
    expect(screen.getByRole('button', { name: 'Close' })).toBeTruthy()
  })

  it('counts the red buttons of a page', () => {
    const { container } = render(<><Button label="Back" onClick={noop} /><MainButton label="Next" onClick={noop} /></>)
    expect(mainButtons(container).map(b => b.textContent)).toEqual(['Next'])
  })
})

describe('SourceMark', () => {
  it.each(Object.keys(SOURCE_WORDS) as SourceKind[])('%s: names the value and opens its page', async kind => {
    const onOpen = vi.fn()
    render(<SourceMark kind={kind} of="Peak load" onOpen={onOpen} />)
    await userEvent.click(screen.getByRole('button', { name: `${SOURCE_WORDS[kind]}: where Peak load comes from` }))
    expect(onOpen).toHaveBeenCalledOnce()
  })
  it('is plain text where there is nothing to open', () => {
    render(<SourceMark kind="template" of="Peak load" />)
    expect(screen.queryByRole('button')).toBeNull()
    expect(screen.getByText('Template')).toBeTruthy()
  })
})

it.each(['passed', 'attention', 'failed', 'new', 'outOfDate', 'neutral'] as StatusKind[])('StatusWord %s has a word', kind => {
  render(<StatusWord kind={kind} word="A word" />)
  expect(screen.getByText('A word')).toBeTruthy()
})

it('Why opens, and Escape closes it and gives the focus back', async () => {
  render(<Why leftAsIs="the template value counts" of="Peak load" text="It sets the size." />)
  await userEvent.tab()
  await userEvent.keyboard('{Enter}')
  expect(screen.getByText('It sets the size.')).toBeTruthy()
  expect(screen.getByText('Left as it is: the template value counts')).toBeTruthy()
  await userEvent.keyboard('{Escape}')
  expect(screen.queryByText('It sets the size.')).toBeNull()
  expect(document.activeElement).toBe(screen.getByRole('button'))
})

it('Escape in Why leaves the dialog around it open; the next one closes the dialog', async () => {
  const onClose = vi.fn()
  render(<Dialog aria-label="Values" onClose={onClose} open><Why of="Peak load" text="It sets the size." /></Dialog>)
  await userEvent.click(screen.getByRole('button', { name: 'Why? Peak load' }))
  await userEvent.keyboard('{Escape}')
  expect(screen.queryByText('It sets the size.')).toBeNull()
  expect(onClose).not.toHaveBeenCalled()
  await userEvent.keyboard('{Escape}')
  expect(onClose).toHaveBeenCalledOnce()
})

describe('Field', () => {
  const field = (p: Partial<FieldProps> = {}) =>
    render(<Field id="f" input={{ type: 'number' }} label="Peak load" onChange={noop} value="5" {...p} />)

  it('joins label, unit, help and fault to the input', () => {
    field({ unit: 'MW', help: 'In the busiest hour', fault: 'Must be above 0' })
    const input = screen.getByLabelText('Peak load')
    expect(input.getAttribute('aria-invalid')).toBe('true')
    expect(description(input)).toBe('MW In the busiest hour Must be above 0')
    expect(screen.getByRole('alert').textContent).toBe('Must be above 0')
  })

  it('passes on what is typed and commits it once, on Enter or on leaving', async () => {
    const onChange = vi.fn(), onCommit = vi.fn()
    field({ onChange, onCommit })
    await userEvent.type(screen.getByLabelText('Peak load'), '7{Enter}')
    expect(onChange).toHaveBeenCalledWith('57')
    expect(onCommit).toHaveBeenCalledTimes(1)
    await userEvent.tab()
    expect(onCommit).toHaveBeenCalledTimes(1)
    await userEvent.type(screen.getByLabelText('Peak load'), '8')
    await userEvent.tab()
    expect(onCommit).toHaveBeenCalledTimes(2)
  })

  it('going through without typing stores nothing', async () => {
    const onCommit = vi.fn()
    field({ onCommit })
    await userEvent.tab()
    await userEvent.tab()
    expect(onCommit).not.toHaveBeenCalled()
  })

  it('a choice that cannot be taken says why in its text', () => {
    field({ input: { type: 'select', options: [{ id: 'a', label: 'One' }, { id: 'b', label: 'Two', disabled: 'needs a grid' }] }, value: 'a' })
    expect(screen.getByRole<HTMLOptionElement>('option', { name: 'Two: needs a grid' }).disabled).toBe(true)
  })

  it('shows an empty value as empty and marks it as needed', () => {
    field({ value: null, needed: true })
    expect(screen.getByLabelText<HTMLInputElement>('Peak load').value).toBe('')
    expect(screen.getByLabelText('Peak load').getAttribute('aria-required')).toBe('true')
    expect(screen.getByText('needed')).toBeTruthy()
  })

  it('a choice without a value, or with an unknown one, never shows the first option', () => {
    const input = { type: 'select' as const, options: [{ id: 'a', label: 'One' }, { id: 'b', label: 'Two' }] }
    const { unmount } = field({ input, value: null })
    expect(screen.getByRole<HTMLSelectElement>('combobox').selectedOptions[0].textContent).toBe('Choose')
    unmount()
    field({ input, value: 'old' })
    expect(screen.getByRole<HTMLSelectElement>('combobox').selectedOptions[0].textContent).toBe('Not in the list any more. Choose again.')
    cleanup()
    field({ input: { type: 'yesNo' }, value: 'old', readOnly: 'View only' })
    expect(screen.getByLabelText<HTMLInputElement>('Peak load').value).toBe('Not in the list any more')
  })

  it('a choice is stored at once, and leaving the field does not store it again', async () => {
    const onChange = vi.fn(), onCommit = vi.fn()
    field({ input: { type: 'yesNo' }, value: 'no', onChange, onCommit })
    await userEvent.selectOptions(screen.getByRole('combobox'), 'yes')
    expect(onChange).toHaveBeenCalledWith('yes')
    await userEvent.tab()
    expect(onCommit.mock.calls).toEqual([['yes']])
  })

  it('stores the typed value, not the one before it', async () => {
    const onCommit = vi.fn()
    function Page() {
      const [value, setValue] = useState('5')
      return <Field id="peak" input={{ type: 'number' }} label="Peak load" onChange={setValue} onCommit={onCommit} value={value} />
    }
    render(<Page />)
    await userEvent.type(screen.getByLabelText('Peak load'), '7{Enter}8')
    await userEvent.tab()
    expect(onCommit.mock.calls).toEqual([['57'], ['578']])
  })

  it('read only: the reason is there, nothing can be changed or undone', async () => {
    const onChange = vi.fn(), onCommit = vi.fn()
    field({ readOnly: 'Someone else is editing', onChange, onCommit, onReset: noop })
    const input = screen.getByLabelText('Peak load')
    expect(description(input)).toBe('Someone else is editing')
    await userEvent.type(input, '7{Enter}')
    await userEvent.tab()
    expect(onChange).not.toHaveBeenCalled()
    expect(onCommit).not.toHaveBeenCalled()
    expect(screen.queryByRole('button')).toBeNull()
  })

  it.each([
    ['choice', { type: 'select' as const, options: [{ id: 'a', label: 'One' }, { id: 'b', label: 'Two' }] }, 'b', 'Two'],
    ['yes or no', { type: 'yesNo' as const }, 'no', 'no'],
  ])('read only: a %s is reached by keyboard, shows its word and cannot be changed', async (_, input, value, word) => {
    const onChange = vi.fn(), onCommit = vi.fn()
    field({ input, value, readOnly: 'Someone else is editing', onChange, onCommit })
    await userEvent.tab()
    const box = screen.getByLabelText<HTMLInputElement>('Peak load')
    expect(document.activeElement).toBe(box)
    expect(box.value).toBe(word)
    expect(description(box)).toBe('Someone else is editing')
    await userEvent.keyboard('{ArrowUp}x{Enter}')
    await userEvent.tab()
    expect(onChange).not.toHaveBeenCalled()
    expect(onCommit).not.toHaveBeenCalled()
  })

  it('a read-only value has one text colour, the grey one', () => {
    field({ readOnly: 'View only' })
    const classes = screen.getByLabelText('Peak load').className.split(' ')
    expect(classes).toContain('text-ink-600')
    expect(classes).not.toContain('text-text')
  })

  it('an own value can be undone', async () => {
    const onReset = vi.fn()
    field({ source: { kind: 'yours', onOpen: noop }, onReset })
    await userEvent.click(screen.getByRole('button', { name: 'Undo your value for Peak load' }))
    expect(onReset).toHaveBeenCalledOnce()
  })

  it('the source and the undo work by keyboard', async () => {
    const onOpen = vi.fn(), onReset = vi.fn()
    field({ source: { kind: 'yours', onOpen }, onReset })
    await userEvent.tab()
    await userEvent.tab()
    await userEvent.keyboard('{Enter}')
    await userEvent.tab()
    await userEvent.keyboard('{Enter}')
    expect(onOpen).toHaveBeenCalledOnce()
    expect(onReset).toHaveBeenCalledOnce()
  })

  it('undo with the mouse after typing does not store the typed value first', async () => {
    const onCommit = vi.fn(), onReset = vi.fn()
    field({ source: { kind: 'yours', onOpen: noop }, onCommit, onReset })
    await userEvent.type(screen.getByLabelText('Peak load'), '7')
    await userEvent.click(screen.getByRole('button', { name: /^Undo/ }))
    await userEvent.tab()
    expect(onReset).toHaveBeenCalledOnce()
    expect(onCommit).not.toHaveBeenCalled()
  })
})

it('everything that takes the focus shows it', () => {
  const { container } = render(<Gallery mode="guided" />)
  const all = [...container.querySelectorAll('a[href], button, input, select, textarea, [tabindex]')]
  const shows = (el: Element) => el.classList.contains('ui-focus') || !!el.closest('label.ui-focus-inside')
  expect(all.length).toBeGreaterThan(20)
  expect(all.filter(el => !shows(el)).map(el => el.outerHTML)).toEqual([])
})
