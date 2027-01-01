// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { act, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it } from 'vitest'
import { BLOCKED, useNotifyPermission } from '../components/runStatus/NotifyOptIn'
import { useUIStore } from '../store/uiStore'
import { GeneralSettings } from './GeneralSettings'

beforeEach(() => useUIStore.setState({ theme: 'light', density: 'comfortable', paletteMode: null, shortcutsOpen: false }))

describe('GeneralSettings', () => {
  it('switches the notifications, says why when the browser blocks them, and is silent where there are none', async () => {
    useNotifyPermission.setState({ permission: 'granted' })
    useUIStore.setState({ browserNotify: false })
    render(<GeneralSettings />)
    const box = screen.getByRole('checkbox', { name: 'Tell me when a calculation is done' })
    await userEvent.click(box)
    expect(useUIStore.getState().browserNotify).toBe(true)
    act(() => useNotifyPermission.setState({ permission: 'denied' }))
    expect(screen.getByText(BLOCKED)).toBeTruthy()
    await userEvent.click(box)
    expect(useUIStore.getState().browserNotify).toBe(true)
    act(() => useNotifyPermission.setState({ permission: null }))
    expect(screen.queryByRole('checkbox')).toBeNull()
  })

  it('changes the spacing', async () => {
    render(<GeneralSettings />)
    expect((screen.getByRole('radio', { name: 'Comfortable' }) as HTMLInputElement).checked).toBe(true)
    await userEvent.click(screen.getByRole('radio', { name: 'Compact' }))
    expect(useUIStore.getState().density).toBe('compact')
    expect(screen.getByText(/tables under the diagram, in Expert/)).toBeTruthy()
  })

  it('changes the colours and opens the search and the keys', async () => {
    render(<GeneralSettings />)
    await userEvent.click(screen.getByRole('radio', { name: 'Dark' }))
    expect(useUIStore.getState().theme).toBe('dark')
    await userEvent.click(screen.getByRole('button', { name: 'Search' }))
    expect(useUIStore.getState().paletteMode).toBe('all')
    await userEvent.click(screen.getByRole('button', { name: 'Keyboard shortcuts' }))
    expect(useUIStore.getState().shortcutsOpen).toBe(true)
  })
})
