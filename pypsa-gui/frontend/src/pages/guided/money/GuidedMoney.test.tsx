// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { fireEvent, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { GuidedMoney } from './GuidedMoney'
import { exampleMoney } from './fixture'
import type { GuidedMoneyData } from './shape'

function show(overrides: Partial<GuidedMoneyData> = {}) {
  const callbacks = {
    onKeepLow: vi.fn(),
    onChange: vi.fn(),
    onInvestmentLimit: vi.fn(),
    onUseDefaults: vi.fn(),
    onBack: vi.fn(),
    onNext: vi.fn(),
    onAsk: vi.fn(),
  }
  render(<GuidedMoney data={{ ...exampleMoney, ...overrides }} {...callbacks} />)
  return callbacks
}

function field(name: string | RegExp) {
  return screen.getByRole<HTMLInputElement>('textbox', { name })
}

function enter(input: HTMLElement, value: string) {
  fireEvent.change(input, { target: { value } })
  fireEvent.keyDown(input, { key: 'Enter' })
  fireEvent.blur(input)
}

const withInterest = (value: string | null) => exampleMoney.main.map(item =>
  item.id === 'interest' ? { ...item, value } : item,
)

describe('Guided Money', () => {
  it('shows the real rate and whole yearly payment with their basis', () => {
    const callbacks = show()
    expect(screen.getByText(/Interest without inflation.*4\.90 %/)).toBeTruthy()
    expect(screen.getByText(/Yearly cost of 1 million € over 20 years.*94,393.*a year/).textContent).toContain('2025 prices')
    expect(screen.getAllByText(/for reading only/i)).toHaveLength(2)
    expect(callbacks.onChange).not.toHaveBeenCalled()
    expect(callbacks.onInvestmentLimit).not.toHaveBeenCalled()
  })

  it('shows 50,000 at zero interest', () => {
    show({ main: withInterest('0') })
    expect(screen.getByText(/Yearly cost.*50,000/)).toBeTruthy()
  })

  it('shows missing when interest is not entered', () => {
    show({ main: withInterest(null) })
    expect(screen.getByText(/Interest without inflation.*not entered/)).toBeTruthy()
    expect(screen.getByText(/Yearly cost.*not entered/)).toBeTruthy()
  })

  it('chooses one card without saving a field', async () => {
    const { onKeepLow, onChange, onInvestmentLimit } = show()
    await userEvent.click(screen.getByRole('radio', { name: 'Lifetime cost' }))
    expect(onKeepLow).toHaveBeenCalledExactlyOnceWith('lifetime')
    expect(onChange).not.toHaveBeenCalled()
    expect(onInvestmentLimit).not.toHaveBeenCalled()
  })

  it('has a keyboard-reachable Next without writing a default', async () => {
    const { onNext, onChange, onUseDefaults } = show()
    const user = userEvent.setup()
    const next = screen.getByRole('button', { name: 'Next: Check' })
    for (let i = 0; i < 24 && document.activeElement !== next; i += 1) await user.tab()
    expect(document.activeElement).toBe(next)
    await user.keyboard('{Enter}')
    expect(onNext).toHaveBeenCalledOnce()
    expect(onChange).not.toHaveBeenCalled()
    expect(onUseDefaults).not.toHaveBeenCalled()
  })

  it('counts only given years in their stated currency and money year', async () => {
    const { onInvestmentLimit } = show({
      years: [2030, 2035, 2040],
      investmentLimit: { 2030: null, 2035: 2_500_000, 2090: 99_000_000 },
      currency: 'USD',
      moneyYear: 2024,
    })
    const disclosure = screen.getByRole('button', { name: /Highest investment by year/ })
    expect(disclosure.textContent).toMatch(/1 of 3 years limited.*2\.5 million.*2024 prices/)
    await userEvent.click(disclosure)
    expect(field('2030').value).toBe('')
    expect(field('2035').value).toBe('2.5')
    expect(field('2040').value).toBe('')
    const yearDescription = field('2035').getAttribute('aria-describedby')?.split(' ') ?? []
    expect(yearDescription.map(id => document.getElementById(id)?.textContent)).toContain('million $ · 2024 prices')
    enter(field('2030'), '0')
    enter(field('2035'), 'no limit')
    expect(onInvestmentLimit.mock.calls).toEqual([[2030, 0], [2035, null]])
  })

  it('round-trips a saved fractional currency limit in plain decimal millions', async () => {
    const { onInvestmentLimit } = show({ years: [2030], investmentLimit: { 2030: 0.5 } })
    await userEvent.click(screen.getByRole('button', { name: /Highest investment by year/ }))
    const input = field('2030')
    expect(input.value).toBe('0.0000005')
    enter(input, '0.0000005')
    expect(onInvestmentLimit).not.toHaveBeenCalled()
    enter(input, '0.00000051')
    expect(onInvestmentLimit).toHaveBeenCalledExactlyOnceWith(2030, 0.51)
  })

  it('retains the money year with explicitly spelled monetary units', () => {
    show({
      currency: 'USD',
      moneyYear: 2024,
      main: exampleMoney.main.map(item =>
        ['grants', 'yearlyCostLimit'].includes(item.id) ? { ...item, unit: 'million dollars' } : item,
      ),
    })
    for (const name of [/^Grants/, /^Highest cost a year/]) {
      const ids = field(name).getAttribute('aria-describedby')?.split(' ') ?? []
      expect(ids.map(id => document.getElementById(id)?.textContent)).toContain('million dollars · 2024 prices')
    }
  })

  it('counts an explicit zero limit and refuses a negative limit', async () => {
    const { onInvestmentLimit } = show({ years: [2030, 2035], investmentLimit: { 2030: 0 } })
    const disclosure = screen.getByRole('button', { name: /Highest investment by year/ })
    expect(disclosure.textContent).toContain('1 of 2 years limited')
    await userEvent.click(disclosure)
    enter(field('2030'), '-1')
    expect(field('2030').getAttribute('aria-invalid')).toBe('true')
    expect(onInvestmentLimit).not.toHaveBeenCalled()
  })

  it('omits the investment disclosure without years', () => {
    show({ years: [] })
    expect(screen.queryByRole('button', { name: /Highest investment by year/ })).toBeNull()
  })

  it('leaves an unlimited set of years labelled no limit', () => {
    show()
    expect(screen.getByRole('button', { name: /Highest investment by year/ }).textContent).toContain('no limit in any year')
  })

  it.each([
    [/^Interest rate/, '-100'],
    [/^Interest rate/, '100.01'],
    [/^Inflation,/, '-100'],
    [/^Tax on profit/, '-1'],
    [/^Tax on profit/, '120'],
    [/^Grants/, '-1'],
    [/^Highest cost a year/, '-1'],
    [/^Highest cost a year/, '1e'],
  ])('refuses %s with %s without calling onChange', (name, value) => {
    const { onChange } = show()
    const input = field(name)
    enter(input, value)
    expect(input.getAttribute('aria-invalid')).toBe('true')
    expect(onChange).not.toHaveBeenCalled()
  })

  it('only passes the edited setting and keeps canonical null separate from zero', () => {
    const { onChange } = show()
    enter(field(/^Interest rate/), '100')
    enter(field(/^Inflation,/), '-0.1')
    enter(field(/^Tax on profit/), '100')
    enter(field(/^Grants/), '0.0')
    enter(field(/^Highest cost a year/), '25')
    enter(field(/^Highest cost a year/), '')
    expect(onChange.mock.calls).toEqual([
      ['interest', '100'], ['inflation', '-0.1'], ['tax', '100'], ['grants', '0.0'],
      ['yearlyCostLimit', '25'], ['yearlyCostLimit', null],
    ])
  })

  it('shows more groups and only lets navigation and Ask call out in view-only', async () => {
    const callbacks = show({ viewOnly: 'This project is view only.' })
    const user = userEvent.setup()
    await user.click(screen.getByRole('radio', { name: 'Lifetime cost' }))
    await user.click(screen.getByRole('button', { name: /Highest investment by year/ }))
    await user.click(screen.getByRole('button', { name: /^Loans/ }))
    expect(screen.getByRole('heading', { name: 'More' })).toBeTruthy()
    expect(screen.getByRole('button', { name: /30 expert values/ })).toBeTruthy()
    for (const input of screen.getAllByRole('textbox')) {
      expect(input.hasAttribute('readonly')).toBe(true)
      enter(input, '75')
    }
    expect(screen.queryByText('Use the defaults and go on')).toBeNull()
    await user.click(screen.getByRole('button', { name: 'Back' }))
    await user.click(screen.getByRole('button', { name: 'Next: Check' }))
    await user.click(within(screen.getByRole('group', { name: 'Ask the assistant' })).getByRole('button', { name: /money is limited/ }))
    for (const callback of [callbacks.onKeepLow, callbacks.onChange, callbacks.onInvestmentLimit, callbacks.onUseDefaults]) {
      expect(callback).not.toHaveBeenCalled()
    }
    for (const callback of [callbacks.onBack, callbacks.onNext, callbacks.onAsk]) expect(callback).toHaveBeenCalledOnce()
  })
})
