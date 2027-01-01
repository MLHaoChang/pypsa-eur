// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/PyPSA/pypsa-eur>
// SPDX-License-Identifier: MIT
import { fireEvent, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { GuidedLimits } from './GuidedLimits'
import { limitsFixture } from './fixture'

function handlers() {
  return { onChange: vi.fn(), onUseDefaults: vi.fn(), onBack: vi.fn(), onNext: vi.fn(), onAsk: vi.fn() }
}

function enter(label: string, value: string) {
  const field = screen.getByRole('textbox', { name: label })
  fireEvent.change(field, { target: { value } })
  fireEvent.keyDown(field, { key: 'Enter' })
  fireEvent.blur(field)
  return field
}

describe('Guided technical limits', () => {
  it('shows the approved defaults and sources and lets a keyboard user continue without entering a value', async () => {
    const user = userEvent.setup()
    const callbacks = handlers()
    render(<GuidedLimits {...callbacks} data={limitsFixture} />)
    expect(screen.getByRole('heading', { name: 'What must never be exceeded?' })).toBeTruthy()
    expect(screen.getByText('Nothing is needed from you here. All values have defaults you can change.')).toBeTruthy()
    const main = screen.getByRole('group', { name: 'Technical limits' })
    expect(within(main).getAllByText('Grid code')).toHaveLength(4)
    expect(within(main).getAllByText('Template')).toHaveLength(1)
    expect(within(main).queryByText('Assumed')).toBeNull()
    const next = screen.getByRole('button', { name: 'Next: CO2 and sustainability' })
    await user.tab()
    for (let i = 0; i < 30 && document.activeElement !== next; i++) await user.tab()
    expect(document.activeElement).toBe(next)
    await user.keyboard('{Enter}')
    expect(callbacks.onNext).toHaveBeenCalledOnce()
    expect(callbacks.onChange).not.toHaveBeenCalled()
    await user.click(screen.getByRole('button', { name: 'Use the defaults and go on' }))
    expect(callbacks.onUseDefaults).toHaveBeenCalledOnce()
  })

  it.each([
    ['Lowest voltage', '105', 'Lowest voltage must be below highest voltage.'],
    ['Highest voltage', '95', 'Lowest voltage must be below highest voltage.'],
    ['Power factor at the grid', '1 to 0.95', 'Enter two numbers from 0 to 1, lowest first.'],
    ['Power factor at the grid', '0.9 to 1.1', 'Enter two numbers from 0 to 1, lowest first.'],
    ['Power factor at the grid', '0.95', 'Enter two numbers from 0 to 1, lowest first.'],
  ])('refuses an invalid %s on the field just edited', (label, value, message) => {
    const callbacks = handlers()
    render(<GuidedLimits {...callbacks} data={limitsFixture} />)
    enter(label, value)
    expect(screen.getByRole('textbox', { name: label, description: new RegExp(message) })).toBeTruthy()
    expect(screen.getByRole('alert').textContent).toContain(message)
    expect(screen.getAllByRole('textbox').filter(field => field.getAttribute('aria-invalid') === 'true')).toHaveLength(1)
    expect(callbacks.onChange).not.toHaveBeenCalled()
  })

  it('commits only the edited field, once, and clears the local refusal after a correction', () => {
    const callbacks = handlers()
    render(<GuidedLimits {...callbacks} data={limitsFixture} />)
    enter('Power factor at the grid', '1 to 0.95')
    enter('Power factor at the grid', '0.9 to 1')
    expect(callbacks.onChange.mock.calls).toEqual([['powerFactor', '0.9 to 1']])
    expect(screen.queryByRole('alert')).toBeNull()
  })

  it('clears a limit with either the words no limit or an empty entry, while zero is explicit', () => {
    const callbacks = handlers()
    const data = { ...limitsFixture, main: limitsFixture.main.map(v => v.id === 'noise' ? { ...v, value: '42' } : v) }
    render(<GuidedLimits {...callbacks} data={data} />)
    enter('Noise at the fence', 'no limit')
    enter('Noise at the fence', '42')
    enter('Noise at the fence', '')
    enter('Noise at the fence', '0')
    expect(callbacks.onChange.mock.calls).toEqual([['noise', null], ['noise', '42'], ['noise', null], ['noise', '0']])
  })

  it('shows named needs and data faults without taking away Next', () => {
    const callbacks = handlers()
    const data = { ...limitsFixture, needed: ['lowestVoltage'], main: limitsFixture.main.map((v, i) => i ? v : { ...v, fault: 'Check the grid code.' }) }
    render(<GuidedLimits {...callbacks} data={data} />)
    expect(screen.getByRole('alert').textContent).toContain('Check the grid code.')
    expect(screen.getByRole('textbox', { name: 'Lowest voltage' }).getAttribute('aria-required')).toBe('true')
    expect(screen.getByText(/1 value needed from you:/).textContent).toContain('Lowest voltage')
    fireEvent.click(screen.getByRole('button', { name: 'Next: CO2 and sustainability' }))
    expect(callbacks.onNext).toHaveBeenCalledOnce()
  })

  it('keeps values and details readable without write controls in view-only mode', async () => {
    const callbacks = handlers()
    const user = userEvent.setup()
    render(<GuidedLimits {...callbacks} data={{ ...limitsFixture, viewOnly: 'Another editor has the project.' }} />)
    const voltage = screen.getByRole('textbox', { name: 'Lowest voltage' })
    expect((voltage as HTMLInputElement).readOnly).toBe(true)
    await user.click(voltage)
    await user.keyboard('4')
    expect((voltage as HTMLInputElement).value).toBe('95')
    expect(screen.queryByRole('button', { name: 'Use the defaults and go on' })).toBeNull()
    await user.click(screen.getByRole('button', { name: /Power quality/ }))
    expect((screen.getByRole('textbox', { name: 'Voltage distortion' }) as HTMLInputElement).readOnly).toBe(true)
    await user.click(screen.getByRole('button', { name: 'Explain these limits' }))
    await user.click(screen.getByRole('button', { name: 'Back' }))
    await user.click(screen.getByRole('button', { name: 'Next: CO2 and sustainability' }))
    expect(callbacks.onAsk).toHaveBeenCalledWith('Explain these limits')
    expect(callbacks.onBack).toHaveBeenCalledOnce()
    expect(callbacks.onNext).toHaveBeenCalledOnce()
    expect(callbacks.onChange).not.toHaveBeenCalled()
    expect(callbacks.onUseDefaults).not.toHaveBeenCalled()
  })
})
