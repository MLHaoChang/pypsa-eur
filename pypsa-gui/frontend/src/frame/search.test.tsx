// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { StrictMode, useState } from 'react'
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import type { SearchHit, SearchProps } from '../ui/contracts'
import { shortcuts } from './keys'
import { Search } from './Search'
import { Shortcuts } from './Shortcuts'
import { ThemeSwitch } from './ThemeSwitch'

const HITS: SearchHit[] = [
  { id: 'v', kind: 'value', label: 'Price of energy', detail: 'Money', note: '40', guide: true },
  { id: 'off', kind: 'command', label: 'Undo', disabled: 'Nothing to undo' },
  { id: 'c', kind: 'command', label: 'Save' },
  { id: 's', kind: 'step', label: 'Place' },
]

function setup(props: Partial<SearchProps> = {}) {
  const calls = { onPick: vi.fn(), onGuide: vi.fn(), onClose: vi.fn() }
  function Held() {
    const [text, setText] = useState('')
    const hits = (props.hits ?? HITS).filter(h => h.label.toLowerCase().includes(text.toLowerCase()))
    return <Search {...calls} open {...props} hits={hits} onText={setText} text={text} />
  }
  render(<Held />)
  return calls
}
const box = () => screen.getByRole('combobox')
const active = () => document.getElementById(box().getAttribute('aria-activedescendant') ?? '')
const chosen = () => screen.queryAllByRole('option', { selected: true })

describe('Search', () => {
  it('takes the focus, groups the hits in one order and counts them once there is text', async () => {
    setup()
    expect(document.activeElement).toBe(box())
    expect(screen.getAllByRole('group').map(g => g.getAttribute('aria-label'))).toEqual(['Commands', 'Pages', 'Values'])
    expect(screen.getByRole('status').textContent).toBe('')
    await userEvent.keyboard('a')
    expect(screen.getByRole('status').textContent).toBe('2 shown')
  })

  it('says when these are only the best hits', () => {
    render(<Search hits={HITS} more onClose={() => {}} onPick={() => {}} onText={() => {}} open text="a" />)
    expect(screen.getByRole('status').textContent).toBe('The best 4 are shown. Type more to narrow it down.')
  })

  it('takes the focus from a button too, not to its close cross, and gives it back', () => {
    const opener = document.body.appendChild(document.createElement('button'))
    opener.focus()
    const { unmount } = render(<StrictMode><Search hits={HITS} onClose={() => {}} onPick={() => {}} onText={() => {}} open text="" /></StrictMode>)
    expect(document.activeElement).toBe(box())
    unmount()
    expect(document.activeElement).toBe(opener)
    opener.remove()
  })

  it('starts at the first row that can be opened, and the arrows pass over one that cannot', async () => {
    const { onPick } = setup()
    const user = userEvent.setup()
    expect(active()).toBe(screen.getByRole('option', { name: 'Save' }))
    await user.keyboard('{ArrowUp}')
    expect(chosen()).toEqual([screen.getByRole('option', { name: 'Save' })])
    await user.keyboard('{ArrowDown}{Enter}')
    expect(onPick).toHaveBeenCalledExactlyOnceWith(HITS[3])
  })

  it('a row that cannot be opened says why and does nothing', async () => {
    const { onPick } = setup()
    const row = screen.getByRole('option', { name: /Undo/ })
    expect(row.getAttribute('aria-disabled')).toBe('true')
    expect(within(row).getByText('Nothing to undo')).toBeTruthy()
    await userEvent.click(row)
    expect(onPick).not.toHaveBeenCalled()
  })

  it('typing starts again at the first hit', async () => {
    setup()
    const user = userEvent.setup()
    await user.keyboard('{ArrowDown}{ArrowDown}')
    expect(active()?.textContent).toContain('Price of energy')
    await user.keyboard('a')
    expect(active()?.textContent).toContain('Save')
  })

  it('Shift and Enter open the explanation, where there is one', async () => {
    const { onPick, onGuide } = setup()
    const user = userEvent.setup()
    await user.keyboard('price')
    expect(screen.getByText(/for its explanation/)).toBeTruthy()
    await user.keyboard('{Shift>}{Enter}{/Shift}')
    expect(onGuide).toHaveBeenCalledExactlyOnceWith(HITS[0])
    expect(onPick).not.toHaveBeenCalled()
  })

  it('a row that cannot be opened keeps its explanation', async () => {
    const onPick = vi.fn(), onGuide = vi.fn()
    const row = { id: 'x', kind: 'value', label: 'Capacity', disabled: 'None in this project', guide: true } as const
    render(<Search hits={[row]} onClose={() => {}} onGuide={onGuide} onPick={onPick} onText={() => {}} open text="cap" />)
    expect(active()?.textContent).toContain('None in this project')
    expect(screen.queryByText(/Enter to open/)).toBeNull()
    await userEvent.keyboard('{Enter}')
    expect(onPick).not.toHaveBeenCalled()
    await userEvent.keyboard('{Shift>}{Enter}{/Shift}')
    expect(onGuide).toHaveBeenCalledExactlyOnceWith(row)
  })

  it('says when there is nothing, and Enter does nothing then', async () => {
    const { onPick } = setup()
    await userEvent.keyboard('zzz{Enter}')
    expect(screen.getByRole('status').textContent).toBe('Nothing found. Try other words.')
    expect(screen.queryByText(/to choose/)).toBeNull()
    expect(box().hasAttribute('aria-activedescendant')).toBe(false)
    expect(onPick).not.toHaveBeenCalled()
  })

  it('says so in its own words when no project fits', () => {
    render(<Search hits={[]} onClose={() => {}} onPick={() => {}} onText={() => {}} only="project" open text="zzz" />)
    expect(screen.getByRole('status').textContent).toBe('No project found.')
  })

  it('closes on Escape, also with text in it', async () => {
    const { onClose } = setup()
    await userEvent.keyboard('sa{Escape}')
    expect(onClose).toHaveBeenCalledOnce()
  })
})

describe('Shortcuts', () => {
  it('shows the whole table, by group', () => {
    render(<Shortcuts onClose={() => {}} open shortcuts={shortcuts()} />)
    expect(screen.getAllByRole('heading', { level: 3 }).map(h => h.textContent)).toEqual(['Find and ask', 'Project', 'View'])
    for (const s of shortcuts()) {
      expect(screen.getByText(s.label).nextElementSibling?.textContent).toBe(s.keys.join(''))
    }
  })
})

describe('ThemeSwitch', () => {
  it('marks the colours in use and asks for the other', async () => {
    const onTheme = vi.fn()
    render(<ThemeSwitch onTheme={onTheme} theme="light" />)
    expect((screen.getByRole('radio', { name: 'Light' }) as HTMLInputElement).checked).toBe(true)
    await userEvent.click(screen.getByRole('radio', { name: 'Dark' }))
    expect(onTheme).toHaveBeenCalledExactlyOnceWith('dark')
  })
})
