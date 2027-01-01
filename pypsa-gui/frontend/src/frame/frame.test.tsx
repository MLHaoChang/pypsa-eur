// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { useState } from 'react'
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import type { StepListProps } from '../ui/contracts'
import { AssistantPlace } from './AssistantPlace'
import { Frame } from './Frame'
import { StepList } from './StepList'
import { GROUPS, STEPS, stepOfSection, stepsFor } from './steps'

const groups = (open: Partial<Record<'site' | 'goals' | 'calculate', boolean>> = {}, done = false): StepListProps['groups'] => ({
  site: { name: GROUPS.site, done, open: open.site ?? false },
  goals: { name: GROUPS.goals, done, open: open.goals ?? false },
  calculate: { name: GROUPS.calculate, done, open: open.calculate ?? false },
})
const NEW = { lookedAt: false, assumed: 0 }
const ALL = groups({ site: true, goals: true, calculate: true })

function list(props: Partial<StepListProps> = {}) {
  const calls = { onOpen: vi.fn(), onToggleGroup: vi.fn() }
  render(<StepList current={null} groups={ALL} states={{}} steps={stepsFor('guided')} {...calls} {...props} />)
  return calls
}

describe('Frame', () => {
  it.each(['guided', 'expert'] as const)('has one main landmark and a skip link that comes first (%s)', async mode => {
    render(<Frame header={<button>Library</button>} mode={mode}><h1>Page</h1></Frame>)
    expect(screen.getAllByRole('main')).toHaveLength(1)
    await userEvent.tab()
    expect(document.activeElement?.textContent).toBe('Skip to main content')
    await userEvent.keyboard('{Enter}')
    expect(document.activeElement).toBe(screen.getByRole('main'))
  })

  it('shows the toolbar and the status bar only in Expert', () => {
    const all = (mode: 'guided' | 'expert') => <Frame header={null} mode={mode} statusBar="the status bar" toolbar="the toolbar">x</Frame>
    const { container, rerender } = render(all('guided'))
    expect(container.textContent).not.toMatch(/toolbar|status bar/)
    rerender(all('expert'))
    expect(container.textContent).toMatch(/the toolbar.*the status bar/)
  })

  it('keeps the live region of the bands while there is none', () => {
    const { rerender } = render(<Frame header={null} mode="guided">x</Frame>)
    const region = screen.getByRole('status')
    rerender(<Frame bands="Out of date" header={null} mode="guided">x</Frame>)
    expect(screen.getByRole('status')).toBe(region)
    expect(region.textContent).toBe('Out of date')
  })

  it('keeps what the user typed on a mode switch', async () => {
    const { rerender } = render(<Frame header={null} mode="guided" steps="s"><input aria-label="Load" /></Frame>)
    await userEvent.type(screen.getByLabelText('Load'), '12')
    rerender(<Frame header={null} mode="expert" steps="s" toolbar="t"><input aria-label="Load" /></Frame>)
    expect((screen.getByLabelText('Load') as HTMLInputElement).value).toBe('12')
  })
})

describe('StepList', () => {
  it.each(['guided', 'expert'] as const)('shows exactly the steps of steps.ts, in order (%s)', mode => {
    list({ steps: stepsFor(mode) })
    expect(within(screen.getByRole('navigation', { name: 'Steps' })).getAllByRole('listitem').map(li => li.textContent?.trim()))
      .toEqual(STEPS.filter(s => s.group && s.modes.includes(mode)).map(s => s.name))
  })

  it('marks the current step, says what is done, assumed or wrong, and opens a step', async () => {
    const calls = list({ current: 'load', states: { place: { ...NEW, lookedAt: true }, load: { ...NEW, assumed: 3 }, hours: { ...NEW, fault: 'A series is missing' } } })
    expect(document.querySelectorAll('[aria-current="step"]')).toHaveLength(1)
    expect(screen.getByRole('button', { name: /Years and load.*3 assumed/ }).getAttribute('aria-current')).toBe('step')
    expect(screen.getAllByRole('img', { name: 'done' })).toHaveLength(1)
    await userEvent.click(screen.getByRole('button', { name: /Hour by hour.*A series is missing/ }))
    expect(calls.onOpen).toHaveBeenCalledWith('hours')
  })

  it('says a fault in a closed group, even when the group is done', async () => {
    const calls = list({ groups: groups({}, true), states: { co2: { ...NEW, fault: 'No limit' }, money: { ...NEW, fault: 'No rate' } } })
    expect(screen.getByRole('button', { name: 'Your site done' }).getAttribute('aria-expanded')).toBe('false')
    await userEvent.click(screen.getByRole('button', { name: 'Your goals 2 to correct' }))
    expect(calls.onToggleGroup).toHaveBeenCalledWith('goals')
  })

  it('counts the steps of a closed group with more than one', () => {
    list({ groups: groups() })
    expect(screen.getAllByRole('button').map(b => b.textContent?.trim())).toEqual(['Your site 6 steps', 'Your goals 5 steps', 'Calculate'])
  })

  it('folded: opens from one button; Escape closes only the menu and gives the focus back', async () => {
    const page = vi.fn()
    function Page() {
      const [open, setOpen] = useState(false)
      return (
        <div onKeyDown={page}>
          <StepList current={null} folded={{ label: 'All steps', open, onToggle: () => setOpen(!open) }} groups={ALL} onOpen={() => {}} onToggleGroup={() => {}} states={{}} steps={STEPS} />
          <button>After</button>
          <p>No control</p>
        </div>
      )
    }
    render(<Page />)
    const button = screen.getByRole('button', { name: 'All steps' })
    expect(screen.queryByRole('navigation')).toBeNull()
    await userEvent.click(button)
    screen.getByRole('button', { name: 'Check' }).focus()
    page.mockClear()
    await userEvent.keyboard('{Escape}')
    expect(screen.queryByRole('navigation')).toBeNull()
    expect(document.activeElement).toBe(button)
    expect(page).not.toHaveBeenCalled()

    await userEvent.click(button)
    await userEvent.click(screen.getByRole('button', { name: 'After' }))
    expect(screen.queryByRole('navigation')).toBeNull()

    await userEvent.click(button)
    await userEvent.click(screen.getByText('No control'))
    expect(screen.queryByRole('navigation')).toBeNull()
  })
})

describe('AssistantPlace', () => {
  it('stays mounted while closed, and Escape in its field closes nothing', async () => {
    const close = vi.fn()
    const place = (open: boolean) => <AssistantPlace onClose={close} open={open}><input aria-label="Ask" /></AssistantPlace>
    const { rerender } = render(place(true))
    await userEvent.type(screen.getByLabelText('Ask'), 'why{Escape}')
    expect(close).not.toHaveBeenCalled()
    rerender(place(false))
    expect(screen.queryByRole('complementary')).toBeNull()
    expect((screen.getByLabelText('Ask') as HTMLInputElement).value).toBe('why')
    rerender(place(true))
    await userEvent.click(screen.getByRole('button', { name: 'Close the assistant' }))
    expect(close).toHaveBeenCalledOnce()
  })

  it('says why it cannot answer', () => {
    render(<AssistantPlace onClose={() => {}} open unavailable="No key is set">x</AssistantPlace>)
    expect(screen.getByRole('complementary', { name: 'Assistant' }).textContent).toContain('No key is set')
  })
})

describe('stepOfSection', () => {
  it('prefers the step opened last among those that share a section', () => {
    expect(stepOfSection('scenarios', null)?.id).toBe('reliability')
    expect(stepOfSection('scenarios', 'co2')?.id).toBe('co2')
    expect(stepOfSection('loads', 'co2')?.id).toBe('load')
    expect(stepOfSection('results', null)).toBeNull()
    expect(stepOfSection(null, 'co2')).toBeNull()
  })
})
