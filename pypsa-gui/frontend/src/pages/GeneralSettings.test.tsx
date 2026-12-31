// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it } from 'vitest'
import { useUIStore } from '../store/uiStore'
import { GeneralSettings } from './GeneralSettings'

beforeEach(() => useUIStore.setState({ theme: 'light', paletteMode: null, shortcutsOpen: false }))

describe('GeneralSettings', () => {
  it('changes the colours and opens the search and the keys', async () => {
    render(<GeneralSettings />)
    await userEvent.click(screen.getByRole('radio', { name: 'Dark' }))
    expect(useUIStore.getState().theme).toBe('dark')
    await userEvent.click(screen.getByRole('button', { name: 'Find a function or a value' }))
    expect(useUIStore.getState().paletteMode).toBe('all')
    await userEvent.click(screen.getByRole('button', { name: 'Keyboard shortcuts' }))
    expect(useUIStore.getState().shortcutsOpen).toBe(true)
  })
})
