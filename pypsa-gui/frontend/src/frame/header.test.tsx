// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import type { HeaderProps, SaveState } from '../ui/contracts'
import { EditLock } from './EditLock'
import { Header } from './Header'
import { OtherProject } from './OtherProject'
import { SavedState } from './SavedState'
import { UI_MODE_TITLES } from '../utils/uiMode'

const button = (name: string | RegExp) => screen.queryByRole('button', { name })

function header(props: Partial<HeaderProps> = {}) {
  const calls = { onHome: vi.fn(), onOpenProject: vi.fn(), onSearch: vi.fn(), onLibrary: vi.fn(), onSettings: vi.fn(), onMode: vi.fn(), onModeAgain: vi.fn() }
  const assistant = { label: 'Assistant', onClick: vi.fn() }
  render(<Header assistant={assistant} mode="guided" project={{ id: 'p', name: 'Port', scenario: { id: 's', name: 'With battery' } }} saved={<p>saved here</p>} {...calls} {...props} />)
  return { ...calls, assistant }
}

describe('Header', () => {
  it('leads home, to the project, the search, the library, the settings, the assistant and the other mode', async () => {
    const calls = header()
    const names = screen.getAllByRole('button').map(b => b.textContent)
    expect(names.indexOf('Search')).toBe(names.indexOf('Library') - 1)
    const user = userEvent.setup()
    await user.click(button('GridSpine, your projects')!)
    await user.click(button(/^Port.*project and scenarios.*With battery$/)!)
    await user.click(button('Search')!)
    await user.click(button('Library')!)
    await user.click(button('Settings')!)
    await user.click(button('Assistant')!)
    for (const call of [calls.onHome, calls.onOpenProject, calls.onSearch, calls.onLibrary, calls.onSettings, calls.assistant.onClick]) expect(call).toHaveBeenCalledTimes(1)
    expect((screen.getByRole('radio', { name: 'Guided' }) as HTMLInputElement).checked).toBe(true)
    await user.click(screen.getByRole('radio', { name: 'Expert' }))
    expect(calls.onMode).toHaveBeenCalledWith('expert')
    expect(screen.getByText('saved here')).toBeTruthy()
  })

  it('shows no scenario line for a network without a name, and no settings or assistant that are not there', () => {
    header({ project: { id: null, name: 'Untitled', scenario: null }, onSettings: undefined, assistant: null })
    expect(screen.queryByText('Scenarios')).toBeNull()
    expect(button('Settings')).toBeNull()
    expect(button('Assistant')).toBeNull()
  })

  it('offers the scenarios of a project that has none yet', () => {
    header({ project: { id: 'p', name: 'Port', scenario: null } })
    expect(screen.getByText('Scenarios')).toBeTruthy()
  })

  it('tells a click on the mode in use, and says what each mode is', async () => {
    const calls = header()
    const guided = screen.getByRole('radio', { name: 'Guided', description: UI_MODE_TITLES.guided })
    expect(screen.getByRole('radio', { name: 'Expert', description: UI_MODE_TITLES.expert })).toBeTruthy()
    await userEvent.click(guided)
    expect(calls.onModeAgain).toHaveBeenCalledTimes(1)
    expect(calls.onMode).not.toHaveBeenCalled()
    await userEvent.click(screen.getByRole('radio', { name: 'Expert' }))
    expect(calls.onMode).toHaveBeenCalledTimes(1)
    expect(calls.onModeAgain).toHaveBeenCalledTimes(1)
  })

  it('has only the logo without a project', () => {
    header({ project: null })
    expect(screen.getAllByRole('button')).toHaveLength(1)
  })
})

describe('SavedState', () => {
  const show = (save: SaveState | null, onSave?: () => void) => <SavedState onOpenVersions={() => {}} onSave={onSave} save={save} />

  it.each<[SaveState, RegExp, string]>([
    [{ state: 'saved' }, /^Saved, versions$/, ''],
    [{ state: 'unsaved' }, /^Not saved,/, ''],
    [{ state: 'saving' }, /^Saving,/, ''],
    [{ state: 'viewOnly' }, /^View only,/, ''],
    [{ state: 'unknown', otherProject: true }, /^Not known if saved,/, ''],
    [{ state: 'unknown', otherProject: false }, /^Not known if saved,/, 'The server does not answer. Keep this page open until it says “Saved”.'],
    [{ state: 'refused', sentence: 'The disk is full.' }, /^Not saved,/, 'The disk is full.'],
    [{ state: 'interrupted', again: true }, /^Not saved,/, 'The server did not answer. Trying again.'],
    [{ state: 'interrupted', again: false }, /^Not saved,/, 'The server did not answer.'],
  ])('%j', (save, name, fault) => {
    render(show(save))
    expect(button(name)).toBeTruthy()
    expect(screen.getByRole('status').textContent).toBe(fault)
  })

  it('has its live region before there is anything to say', () => {
    render(show(null))
    expect(screen.getByRole('status').textContent).toBe('')
    expect(button('Versions')).toBeTruthy()
  })

  it('keeps the keyboard focus when "Save" goes away', async () => {
    const onSave = vi.fn()
    const { rerender } = render(show({ state: 'unsaved' }, onSave))
    await userEvent.tab()
    await userEvent.tab()
    await userEvent.keyboard('{Enter}')
    expect(onSave).toHaveBeenCalledTimes(1)
    rerender(show({ state: 'saving' }))
    expect(document.activeElement).toBe(button(/^Saving/))
  })

  it('leaves the focus alone when it is elsewhere', () => {
    const { rerender } = render(show({ state: 'unsaved' }, () => {}))
    rerender(show({ state: 'saved' }))
    expect(document.activeElement).toBe(document.body)
  })
})

describe('EditLock', () => {
  it.each(['writable', 'solving'] as const)('says nothing when the project is %s', reason => {
    const { container } = render(<EditLock holder="a@b" owner="c@d" reason={reason} />)
    expect(container.textContent).toBe('')
  })

  it('names who is editing, and who can give the right to edit', () => {
    const { container, rerender } = render(<EditLock holder="a@b" owner="c@d" reason="locked-by-user" />)
    expect(container.textContent).toContain('a@b is currently editing this project')
    rerender(<EditLock holder={null} owner="c@d" reason="viewer" />)
    expect(container.textContent).toContain('You can look at everything, but not change it. Ask c@d for edit access.')
    rerender(<EditLock holder={null} owner={null} reason="viewer" />)
    expect(container.textContent).toContain('Ask its owner for edit access.')
    expect(button('Ask for permission')).toBeNull()
  })
})

describe('OtherProject', () => {
  const props = { here: 'X', server: 'Y', onReload: vi.fn(), onSwitch: vi.fn(), busy: false }

  it('says what is wrong and offers both ways', async () => {
    render(<OtherProject {...props} />)
    expect(screen.getByRole('alert').textContent).toContain('This tab shows X, but the app is now on Y.')
    await userEvent.click(button('Reload X')!)
    await userEvent.click(button('Switch to Y')!)
    expect(props.onReload).toHaveBeenCalledTimes(1)
    expect(props.onSwitch).toHaveBeenCalledTimes(1)
  })

  it('takes no second click while it is busy, and shows why a try failed', async () => {
    vi.clearAllMocks()
    const abort = vi.fn()
    render(<OtherProject {...props} abortAndSwitch={{ label: 'Abort and switch', onClick: abort }} busy reloadFault="No answer." switchFault="A study is running." />)
    for (const name of [/^Reload X/, /^Switch to Y/, /^Abort and switch/]) await userEvent.click(button(name)!)
    for (const call of [props.onReload, props.onSwitch, abort]) expect(call).not.toHaveBeenCalled()
    expect(screen.getByText('No answer.')).toBeTruthy()
    expect(screen.getByText('A study is running.')).toBeTruthy()
  })
})
