// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/PyPSA/pypsa-eur>
// SPDX-License-Identifier: MIT
import { fireEvent, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { GuidedCo2 } from './GuidedCo2'
import { co2Fixture } from './fixture'

function handlers() {
  return {
    onChange: vi.fn(), onUseDefaults: vi.fn(), onBack: vi.fn(), onNext: vi.fn(), onAsk: vi.fn(),
    onGoal: vi.fn(), onYear: vi.fn(),
  }
}

function enter(label: string, value: string) {
  const field = screen.getByRole('textbox', { name: label })
  fireEvent.change(field, { target: { value } })
  fireEvent.blur(field)
  return field
}

describe('Guided CO2 and sustainability', () => {
  it('lets the user reach Next by keyboard and sends only a selected preset as one goal change', async () => {
    const user = userEvent.setup()
    const callbacks = handlers()
    const { rerender } = render(<GuidedCo2 {...callbacks} data={{ ...co2Fixture, goal: 'none' }} />)
    expect(screen.getByRole('heading', { name: 'How clean must it be?' })).toBeTruthy()
    expect((screen.getByRole('radio', { name: 'No goal' }) as HTMLInputElement).checked).toBe(true)
    const next = screen.getByRole('button', { name: 'Next: Money' })
    await user.tab()
    for (let i = 0; i < 30 && document.activeElement !== next; i++) await user.tab()
    expect(document.activeElement).toBe(next)
    await user.keyboard('{Enter}')
    expect(callbacks.onNext).toHaveBeenCalledOnce()
    await user.click(screen.getByRole('radio', { name: '80 % carbon-free' }))
    expect(callbacks.onGoal.mock.calls).toEqual([['share', 80]])
    expect(callbacks.onChange).not.toHaveBeenCalled()
    expect(callbacks.onYear).not.toHaveBeenCalled()
    expect(screen.queryByRole('textbox', { name: '2027' })).toBeNull()
    rerender(<GuidedCo2 {...callbacks} data={co2Fixture} />)
    expect((screen.getByRole('textbox', { name: '2027' }) as HTMLInputElement).value).toBe('80')
    expect((screen.getByRole('radio', { name: '80 % carbon-free' }) as HTMLInputElement).checked).toBe(true)
    await user.click(screen.getByRole('radio', { name: '100 % carbon-free' }))
    await user.click(screen.getByRole('radio', { name: 'Limit in tonnes a year' }))
    expect(callbacks.onGoal.mock.calls).toEqual([['share', 80], ['share', 100], ['tonnes']])
  })

  it('refuses a negative or excessive share and passes only the corrected year', () => {
    const callbacks = handlers()
    render(<GuidedCo2 {...callbacks} data={co2Fixture} />)
    expect(enter('2027', '-1').getAttribute('aria-invalid')).toBe('true')
    enter('2027', '101')
    expect(screen.getByRole('textbox', { name: '2027', description: /Enter a share from 0 to 100/ })).toBeTruthy()
    expect(callbacks.onYear).not.toHaveBeenCalled()
    enter('2027', '100')
    enter('2030', '0')
    expect(callbacks.onYear.mock.calls).toEqual([[2027, '100'], [2030, '0']])
    expect(callbacks.onChange).not.toHaveBeenCalled()
  })

  it('uses tonnes when the goal switches, preserves empty values and does not cap tonnes at 100', () => {
    const callbacks = handlers()
    render(<GuidedCo2 {...callbacks} data={{ ...co2Fixture, goal: 'tonnes', byYear: { 2027: '100', 2030: null } }} />)
    const scope = screen.getByRole('group', { name: 'CO2 limit in each year' })
    expect(within(scope).getByRole('textbox', { name: '2027', description: 'tonnes a year' })).toBeTruthy()
    expect((within(scope).getByRole('textbox', { name: '2027' }) as HTMLInputElement).value).toBe('100')
    expect((within(scope).getByRole('textbox', { name: '2030' }) as HTMLInputElement).value).toBe('')
    enter('2027', '-0.5')
    expect(screen.getByRole('alert').textContent).toContain('Enter zero or more tonnes.')
    expect(callbacks.onYear).not.toHaveBeenCalled()
    enter('2027', '101')
    enter('2027', '')
    enter('2030', 'no limit')
    expect(callbacks.onYear.mock.calls).toEqual([[2027, '101'], [2027, null], [2030, null]])
  })

  it('uses one annual field without inventing a year when none are given', () => {
    const callbacks = handlers()
    render(<GuidedCo2 {...callbacks} data={{ ...co2Fixture, years: [], byYear: {} }} />)
    const scope = screen.getByRole('group', { name: 'Carbon-free part of the electricity used in each year, at least' })
    expect(within(scope).getAllByRole('textbox')).toHaveLength(1)
    expect((within(scope).getByRole('textbox', { name: 'Each year' }) as HTMLInputElement).value).toBe('')
    enter('Each year', '65')
    expect(callbacks.onYear.mock.calls).toEqual([[null, '65']])
  })

  it('refuses negative grid CO2 and stores empty as null without changing the goal', () => {
    const callbacks = handlers()
    render(<GuidedCo2 {...callbacks} data={co2Fixture} />)
    enter('CO2 of grid electricity', '-1')
    expect(screen.getByRole('textbox', { name: 'CO2 of grid electricity', description: /Enter zero or more kg per MWh/ })).toBeTruthy()
    expect(callbacks.onChange).not.toHaveBeenCalled()
    enter('CO2 of grid electricity', '0')
    enter('CO2 of grid electricity', '')
    expect(callbacks.onChange.mock.calls).toEqual([['gridIntensity', '0'], ['gridIntensity', null]])
    expect(callbacks.onYear).not.toHaveBeenCalled()
    expect(callbacks.onGoal).not.toHaveBeenCalled()
  })

  it('lets a read-only reader inspect the source, fault and annual values without making changes', async () => {
    const user = userEvent.setup()
    const callbacks = handlers()
    const data = {
      ...co2Fixture, viewOnly: 'Another editor has the project.',
      main: co2Fixture.main.map(v => v.id === 'gridIntensity' ? { ...v, fault: 'Check this source.' } : v),
    }
    render(<GuidedCo2 {...callbacks} data={data} />)
    expect(screen.getByRole('alert').textContent).toContain('Check this source.')
    expect((screen.getByRole('textbox', { name: '2027' }) as HTMLInputElement).readOnly).toBe(true)
    expect((screen.getByRole('textbox', { name: 'CO2 of grid electricity' }) as HTMLInputElement).readOnly).toBe(true)
    expect(screen.queryByRole('button', { name: 'Use the defaults and go on' })).toBeNull()
    await user.click(screen.getByRole('radio', { name: 'Limit in tonnes a year' }))
    await user.click(screen.getByRole('button', { name: 'What counts as CO2 here?' }))
    await user.click(screen.getByRole('button', { name: 'Back' }))
    await user.click(screen.getByRole('button', { name: 'Next: Money' }))
    expect(callbacks.onAsk).toHaveBeenCalledWith('What counts as CO2 here?')
    expect(callbacks.onBack).toHaveBeenCalledOnce()
    expect(callbacks.onNext).toHaveBeenCalledOnce()
    expect(callbacks.onGoal).not.toHaveBeenCalled()
    expect(callbacks.onYear).not.toHaveBeenCalled()
    expect(callbacks.onChange).not.toHaveBeenCalled()
    expect(callbacks.onUseDefaults).not.toHaveBeenCalled()
  })
})
