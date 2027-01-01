// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
// Choices, cards, rows, figures, headings, bands and the dialog: each state, and each by keyboard alone.
import { useState } from 'react'
import { fireEvent, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { Band } from './Band'
import { CheckBox, Chips, SelectBox, Switch, Tabs } from './Choice'
import { ChoiceCard, ChoiceCards } from './ChoiceCard'
import { ClosedRow } from './ClosedRow'
import { Dialog } from './Dialog'
import { FigureRow } from './FigureRow'
import { Heading } from './Heading'
import { ListRow } from './ListRow'
import { Picture } from './Picture'
import { AskLinks, ExpertValues, NeededLine, StepEnd } from './StepParts'
import { ValueList } from './ValueList'

// jsdom has no CSS.escape, which user-event needs for the arrow keys; `useId` names need no escaping.
vi.stubGlobal('CSS', { escape: (text: string) => text })

const noop = () => {}
const THREE = [{ id: 'a', label: 'First' }, { id: 'b', label: 'Second' }, { id: 'c', label: 'Third' }]
const LAST_OFF = [...THREE.slice(0, 2), { id: 'c', label: 'Third', disabled: 'No price yet' }]
const description = (el: Element) => (el.getAttribute('aria-describedby') ?? '').split(' ')
  .map(id => document.getElementById(id)?.textContent).join(' ')
const checked = () => screen.getAllByRole('radio').map(r => (r as HTMLInputElement).checked)

describe('choices', () => {
  it.each([['Switch', Switch], ['Chips', Chips]])('%s is one group of radio buttons with the arrow keys', async (_, Part) => {
    function Page() {
      const [value, setValue] = useState('a')
      return <Part label="Period" onChange={setValue} options={THREE} value={value} />
    }
    render(<Page />)
    expect(screen.getByRole('radiogroup', { name: 'Period' })).toBeTruthy()
    await userEvent.tab()
    expect(document.activeElement).toBe(screen.getByRole('radio', { name: 'First' }))
    await userEvent.keyboard('{ArrowRight}')
    expect(checked()).toEqual([false, true, false])
    await userEvent.click(screen.getByText('Third'))
    expect(checked()).toEqual([false, false, true])
  })

  it('two groups on one page do not share their choice', () => {
    render(<><Switch label="One" onChange={noop} options={THREE} value="a" /><Switch label="Two" onChange={noop} options={THREE} value="b" /></>)
    expect(checked()).toEqual([true, false, false, false, true, false])
  })

  it('several chips are tick boxes that add and take away', async () => {
    const onChange = vi.fn()
    render(<Chips label="Kinds" onChange={onChange} options={THREE} several values={['a']} />)
    await userEvent.click(screen.getByRole('checkbox', { name: 'Second' }))
    await userEvent.click(screen.getByRole('checkbox', { name: 'First' }))
    expect(onChange.mock.calls).toEqual([[['a', 'b']], [[]]])
  })

  it('a choice that cannot be taken says why and is not taken', async () => {
    const onChange = vi.fn()
    render(<Chips label="Kind" onChange={onChange} options={LAST_OFF} value="a" />)
    const off = screen.getByRole('radio', { name: 'Third' })
    expect(description(off)).toBe('No price yet')
    await userEvent.click(off)
    expect(onChange).not.toHaveBeenCalled()
    expect(checked()).toEqual([true, false, false])
  })

  it('a whole group that cannot be used says why once', async () => {
    const onChange = vi.fn()
    render(<Switch disabled="View only" label="Mode" onChange={onChange} options={THREE} value="a" />)
    expect(description(screen.getByRole('radiogroup'))).toBe('View only')
    await userEvent.click(screen.getByText('Second'))
    expect(onChange).not.toHaveBeenCalled()
  })

  it('tabs: arrow keys, Home and End move and pass over one that cannot be used', async () => {
    function Page() {
      const [value, setValue] = useState('a')
      return <Tabs label="Result" onChange={setValue} options={LAST_OFF} value={value}>Panel {value}</Tabs>
    }
    render(<Page />)
    const now = () => screen.getByRole('tab', { selected: true }).textContent
    await userEvent.tab()
    await userEvent.keyboard('{ArrowRight}')
    expect(now()).toBe('Second')
    expect(document.activeElement).toBe(screen.getByRole('tab', { name: 'Second' }))
    expect(screen.getByRole('tabpanel', { name: 'Second' }).textContent).toBe('Panel b')
    await userEvent.keyboard('{ArrowRight}')
    expect(now()).toBe('First')
    await userEvent.keyboard('{End}')
    expect(now()).toBe('Second')
    await userEvent.click(screen.getByRole('tab', { name: 'Third' }))
    expect(now()).toBe('Second')
    expect(description(screen.getByRole('tablist'))).toBe('Third: No price yet')
    // Alt+Left is Back in the browser.
    await userEvent.keyboard('{Alt>}{ArrowLeft}{/Alt}')
    expect(now()).toBe('Second')
  })

  it('a tick box works with Space; without use it says why', async () => {
    const onChange = vi.fn()
    const { rerender } = render(<CheckBox checked={false} detail="Once a year" label="Repeat" onChange={onChange} />)
    await userEvent.tab()
    await userEvent.keyboard(' ')
    expect(onChange).toHaveBeenCalledWith(true)
    rerender(<CheckBox checked={false} detail="Once a year" disabled="View only" label="Repeat" onChange={onChange} />)
    await userEvent.keyboard(' ')
    expect(onChange).toHaveBeenCalledOnce()
    expect(description(screen.getByRole('checkbox'))).toBe('Once a year View only')
  })

  it('a list box gives the id, and shows an empty value as empty', async () => {
    const onChange = vi.fn()
    render(<SelectBox label="Sort by" onChange={onChange} options={LAST_OFF} value={null} />)
    const box = screen.getByRole<HTMLSelectElement>('combobox', { name: 'Sort by' })
    expect(box.selectedOptions[0].text).toBe('Choose')
    await userEvent.selectOptions(box, 'b')
    expect(onChange).toHaveBeenCalledWith('b')
    expect(screen.getByRole<HTMLOptionElement>('option', { name: 'Third: No price yet' }).disabled).toBe(true)
  })

  it('a list box that is off is reached by keyboard and says its word and why', async () => {
    render(<SelectBox disabled="Nothing to sort yet" label="Sort by" onChange={noop} options={THREE} value="b" />)
    await userEvent.tab()
    const box = screen.getByLabelText<HTMLInputElement>('Sort by')
    expect(document.activeElement).toBe(box)
    expect(box.value).toBe('Second')
    expect(description(box)).toBe('Nothing to sort yet')
  })
})

describe('choice cards', () => {
  it('one of several is chosen by keyboard, and its link does not choose it', async () => {
    const onA = vi.fn(), onB = vi.fn(), onLink = vi.fn()
    render(
      <ChoiceCards label="Supply">
        <ChoiceCard onSelect={onA} selected text="From the grid" title="Grid" />
        <ChoiceCard onSelect={onB} selected={false} title="Solar"><button onClick={onLink} type="button">Prices</button></ChoiceCard>
      </ChoiceCards>,
    )
    const grid = screen.getByRole<HTMLInputElement>('radio', { name: 'Grid' })
    expect(description(grid)).toBe('From the grid')
    expect([grid, screen.getByRole<HTMLInputElement>('radio', { name: 'Solar' })].map(c => [c.checked, !!c.closest('.border-chosen')])).toEqual([[true, true], [false, false]])
    await userEvent.click(screen.getByRole('button', { name: 'Prices' }))
    expect(onLink).toHaveBeenCalledOnce()
    expect(onB).not.toHaveBeenCalled()
    await userEvent.click(screen.getByRole('radio', { name: 'Grid' }))
    await userEvent.keyboard('{ArrowDown}')
    expect(onB).toHaveBeenCalledOnce()
    expect(onA).not.toHaveBeenCalled()
  })

  it('several can be chosen as tick boxes', async () => {
    const onSelect = vi.fn()
    render(<ChoiceCards label="Supply" several><ChoiceCard onSelect={onSelect} selected title="Grid" /></ChoiceCards>)
    await userEvent.click(screen.getByRole('checkbox', { name: 'Grid' }))
    expect(onSelect).toHaveBeenCalledOnce()
  })

  it('without `selected` it is a button that starts something', async () => {
    const onSelect = vi.fn()
    render(<ChoiceCards label="Examples" starts><ChoiceCard onSelect={onSelect} title="Data centre" /></ChoiceCards>)
    expect(screen.getByRole('group', { name: 'Examples' })).toBeTruthy()
    await userEvent.tab()
    expect(document.activeElement).toBe(screen.getByRole('button', { name: 'Data centre' }))
    await userEvent.keyboard('{Enter}')
    expect(onSelect).toHaveBeenCalledOnce()
  })

  it.each([[undefined, 'button'], [false, 'checkbox']] as const)('one that cannot be used says why (selected: %s)', async (selected, role) => {
    const onSelect = vi.fn()
    render(<ChoiceCard disabled="No price yet" onSelect={onSelect} selected={selected} title="Wind" />)
    const card = screen.getByRole(role, { name: 'Wind' })
    expect(description(card)).toBe('No price yet')
    await userEvent.click(card)
    expect(onSelect).not.toHaveBeenCalled()
  })
})

describe('closed row', () => {
  it('opens by keyboard and holds its content only while open', async () => {
    function Page() {
      const [open, setOpen] = useState(false)
      return <ClosedRow assumed={2} onToggle={() => setOpen(!open)} open={open} summary="On" title="Battery">Content</ClosedRow>
    }
    render(<Page />)
    const row = within(screen.getByRole('heading', { level: 3 })).getByRole('button', { name: /Battery.*On.*2 assumed/ })
    expect(row.getAttribute('aria-expanded')).toBe('false')
    expect(screen.queryByText('Content')).toBeNull()
    await userEvent.tab()
    await userEvent.keyboard('{Enter}')
    expect(row.getAttribute('aria-expanded')).toBe('true')
    expect(document.getElementById(row.getAttribute('aria-controls')!)?.textContent).toBe('Content')
  })

  it('shows a fault while closed; without use it says why and stays closed', async () => {
    const onToggle = vi.fn()
    render(<ClosedRow assumed={0} disabled="View only" fault="One value is missing" onToggle={onToggle} open title="Battery">Content</ClosedRow>)
    const row = screen.getByRole('button', { name: 'Battery' })
    expect(description(row)).toBe('One value is missing View only')
    await userEvent.click(row)
    expect(onToggle).not.toHaveBeenCalled()
    expect(screen.queryByText('Content')).toBeNull()
  })

  it('expert values: nothing for none, and the right word for one', () => {
    const { container, rerender } = render(<ExpertValues count={0} onToggle={noop} open={false}>x</ExpertValues>)
    expect(container.textContent).toBe('')
    rerender(<ExpertValues count={1} onToggle={noop} open={false}>x</ExpertValues>)
    expect(screen.getByRole('heading', { name: '1 expert value, set for you See them' })).toBeTruthy()
    rerender(<ExpertValues assumed={2} count={3} onToggle={noop} open={false}>x</ExpertValues>)
    expect(screen.getByRole('heading', { name: '3 expert values, set for you, 2 assumed See them' })).toBeTruthy()
    rerender(<ExpertValues count={3} fault="1 value needs a correction." onToggle={noop} open={false}>x</ExpertValues>)
    expect(description(screen.getByRole('button'))).toBe('1 value needs a correction.')
  })
})

describe('values to read', () => {
  it('a missing figure says so and is never 0; an old one says it is out of date', async () => {
    const onOpen = vi.fn()
    render(<FigureRow figures={[
      { id: 'a', label: 'Cost', value: { text: '3', unit: 'M€' }, outOfDate: true, onOpen },
      { id: 'b', label: 'Share', value: { text: null, unit: '%' } },
      { id: 'c', label: 'Loss', value: { text: '2', unit: 'h' }, period: 'a year', source: { kind: 'calculated', onOpen } },
    ]} />)
    const [cost, share] = screen.getAllByRole('definition').map(d => d.textContent)
    expect(cost).toBe('3 M€Out of date')
    expect(share).toBe('not calculated')
    await userEvent.click(screen.getByRole('button', { name: 'Cost' }))
    expect(onOpen).toHaveBeenCalledOnce()
    expect(screen.getByText('a year')).toBeTruthy()
    await userEvent.click(screen.getByRole('button', { name: /Calculated.*Loss/ }))
    expect(onOpen).toHaveBeenCalledTimes(2)
  })

  it('a value to read shows its status, its source and why, and a missing one is never 0', async () => {
    const onOpen = vi.fn()
    render(<ValueList label="Site" rows={[
      { kind: 'value', id: 'a', label: 'Area', value: { text: null, unit: 'ha' }, status: { kind: 'attention', word: 'Missing' }, source: { kind: 'template', onOpen }, why: { text: 'It limits what fits.' } },
    ]} />)
    expect(screen.getByText('not calculated') && screen.getByText('Missing')).toBeTruthy()
    await userEvent.click(screen.getByRole('button', { name: /Template.*Area/ }))
    expect(onOpen).toHaveBeenCalledOnce()
    await userEvent.click(screen.getByRole('button', { name: /^Why/ }))
    expect(screen.getByText('It limits what fits.')).toBeTruthy()
  })

  it('a value the user has to enter reads "not entered"', () => {
    render(<ValueList label="Site" rows={[{ kind: 'value', id: 'a', label: 'Area', value: { text: null, missing: 'notEntered' } }]} />)
    expect(screen.getByText('not entered')).toBeTruthy()
    expect(screen.queryByText('not calculated')).toBeNull()
  })

  it('a value list holds values to read and to enter', async () => {
    const onChange = vi.fn(), onType = vi.fn()
    render(<ValueList label="Site" rows={[
      { kind: 'value', id: 'a', label: 'Area', value: { text: '4', unit: 'ha' }, assumed: 9, onChange },
      { kind: 'field', id: 'b', label: 'Load', input: { type: 'number' }, value: '1', source: { kind: 'yours', onOpen: noop }, onChange: onType },
    ]} />)
    const list = within(screen.getByRole('group', { name: 'Site' }))
    expect(list.getByText('4 ha')).toBeTruthy()
    expect(list.getByText('9 assumed')).toBeTruthy()
    await userEvent.click(list.getByRole('button', { name: 'Change Area' }))
    expect(onChange).toHaveBeenCalledOnce()
    await userEvent.type(list.getByLabelText('Load'), '2')
    expect(onType).toHaveBeenCalled()
  })

  it('a list row leads on by keyboard, marks the current one, and says why it cannot', async () => {
    const onOpen = vi.fn()
    const { rerender } = render(<ListRow current onOpen={onOpen} title="Unit 1" value={{ text: null }} />)
    await userEvent.tab()
    await userEvent.keyboard('{Enter}')
    expect(onOpen).toHaveBeenCalledOnce()
    const row = screen.getByRole('button', { name: /Unit 1.*not calculated/ })
    expect(row.getAttribute('aria-current')).toBe('true')
    rerender(<ListRow disabled="No access" onOpen={onOpen} title="Unit 1" />)
    await userEvent.keyboard('{Enter}')
    expect(onOpen).toHaveBeenCalledOnce()
    expect(description(screen.getByRole('button'))).toBe('No access')
  })
})

describe('page parts', () => {
  it.each([1, 2, 3] as const)('a heading of level %i with its reason', async level => {
    render(<Heading aside={<button type="button">Beside</button>} level={level} status={{ kind: 'new', word: 'New' }} subtitle="Below" text="Costs" why={{ text: 'It sets the price.' }} />)
    expect(screen.getByRole('heading', { level, name: 'Costs' })).toBeTruthy()
    expect(screen.getByText('Below') && screen.getByText('New') && screen.getByText('Beside')).toBeTruthy()
    await userEvent.click(screen.getByRole('button', { name: /^Why/ }))
    expect(screen.getByText('It sets the price.')).toBeTruthy()
  })

  it('a picture that is missing, or does not load, is replaced by its words', () => {
    const { rerender } = render(<Picture alt="A wind farm" badge="2030" caption="Our drawing" name="none" />)
    expect(screen.queryByRole('img')).toBeNull()
    expect(screen.getByText('A wind farm') && screen.getByText('2030') && screen.getByText('Our drawing')).toBeTruthy()
    rerender(<Picture alt="A data centre" name="data-centre" />)
    fireEvent.error(screen.getByRole('img', { name: 'A data centre' }))
    expect(screen.queryByRole('img')).toBeNull()
    expect(screen.getByText('A data centre')).toBeTruthy()
  })

  it.each(['outOfDate', 'viewOnly', 'openedFrom'] as const)('a band says it and leads on: %s', async kind => {
    const onClick = vi.fn()
    render(<Band action={{ label: 'Back', onClick }} kind={kind} main={{ label: 'Calculate again', onClick }} text="About this page" />)
    expect(screen.getByText('About this page')).toBeTruthy()
    await userEvent.click(screen.getByRole('button', { name: 'Back' }))
    await userEvent.click(screen.getByRole('button', { name: 'Calculate again' }))
    expect(onClick).toHaveBeenCalledTimes(2)
  })

  it('a dialog keeps the focus inside, closes on Escape and gives the focus back', async () => {
    function Page() {
      const [open, setOpen] = useState(false)
      return (
        <>
          <button onClick={() => setOpen(true)} type="button">Open</button>
          <Dialog actions={[{ label: 'Cancel', onClick: noop }]} main={{ label: 'Delete', onClick: noop }} onClose={() => setOpen(false)} open={open} title="Delete it?">Text</Dialog>
        </>
      )
    }
    render(<Page />)
    await userEvent.click(screen.getByRole('button', { name: 'Open' }))
    const dialog = screen.getByRole('dialog', { name: 'Delete it?' })
    for (let i = 0; i < 5; i++) {
      expect(dialog.contains(document.activeElement)).toBe(true)
      await userEvent.tab()
    }
    await userEvent.keyboard('{Escape}')
    expect(screen.queryByRole('dialog')).toBeNull()
    expect(document.activeElement).toBe(screen.getByRole('button', { name: 'Open' }))
  })

  it('a dialog that ends in a choice keeps the focus, and a click beside it closes nothing', async () => {
    const onClose = vi.fn()
    render(<><Dialog onClose={onClose} open title="Mode"><Switch label="Mode" onChange={noop} options={THREE} value="a" /></Dialog><button type="button">Behind</button></>)
    const close = screen.getByRole('button', { name: 'Close' })
    expect(document.activeElement).toBe(close)
    await userEvent.tab()
    expect(document.activeElement).toBe(screen.getByRole('radio', { name: 'First' }))
    await userEvent.tab()
    expect(document.activeElement).toBe(close)
    await userEvent.click(screen.getByRole('dialog'))
    expect(onClose).not.toHaveBeenCalled()
  })

  it('the needed line names what is missing and leads there', async () => {
    const onGo = vi.fn(), onUseDefaults = vi.fn()
    const { container, rerender } = render(<NeededLine needed={['peak load', 'area']} onGo={onGo} onUseDefaults={onUseDefaults} />)
    expect(container.textContent).toContain('2 values needed from you: peak load, area. The rest has defaults.')
    await userEvent.click(screen.getByRole('button', { name: 'area' }))
    expect(onGo).toHaveBeenCalledWith('area')
    await userEvent.click(screen.getByRole('button', { name: 'Use the defaults and go on' }))
    expect(onUseDefaults).toHaveBeenCalledOnce()
    rerender(<NeededLine needed={['a', 'b', 'c', 'd', 'e', 'f', 'g']} />)
    expect(container.textContent).toBe('7 values needed from you: a, b, c, d, e and 2 more.')
    rerender(<NeededLine needed={[]} />)
    expect(container.textContent).toBe('Nothing is needed from you here.')
    rerender(<NeededLine needed={[]} onUseDefaults={onUseDefaults} />)
    expect(container.textContent).toBe('Nothing is needed from you here. All values have defaults you can change.')
  })

  it('the step end has Back only when there is one', () => {
    const { rerender } = render(<StepEnd back={{ label: 'Back', onClick: noop }} next={{ label: 'Next: Goals', onClick: noop }} />)
    expect(screen.getAllByRole('button').map(b => b.textContent)).toEqual(['Back', 'Next: Goals'])
    rerender(<StepEnd next={{ label: 'Next: Goals', onClick: noop }} />)
    expect(screen.getAllByRole('button').length).toBe(1)
  })

  it('a question goes to the assistant, or says why it cannot', async () => {
    const onAsk = vi.fn()
    const { rerender } = render(<AskLinks onAsk={onAsk} questions={['Why so much?']} />)
    await userEvent.click(screen.getByRole('button', { name: 'Why so much?' }))
    expect(onAsk).toHaveBeenCalledWith('Why so much?')
    rerender(<AskLinks disabled="No key yet" onAsk={onAsk} questions={['Why so much?']} />)
    await userEvent.click(screen.getByRole('button', { name: 'Why so much?' }))
    expect(onAsk).toHaveBeenCalledOnce()
    expect(description(screen.getByRole('button'))).toBe('No key yet')
  })
})
