// The discount and inflation rates are edited under Economics (section 7);
// Solver settings shows them read-only, with a link home (design §2.2).
import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import type { SolverConfig } from '../api/types'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { useUIStore } from '../store/uiStore'
import { EconomicAssumptions } from './SolverSettings'

const wrap = (ui: React.ReactElement) => render(
  <QueryClientProvider client={new QueryClient()}>{ui}</QueryClientProvider>)
const DRAFT = { discount_rate: 0.07, inflation_rate: 0.02, default_lifetime: 25, co2_price: 0 } as unknown as SolverConfig

afterEach(() => { cleanup(); useUIStore.setState({ activeSlidePanel: null }) })

describe('Solver settings: rates', () => {
  it('shows both rates as text with no input, and no patch can be sent', () => {
    const patch = vi.fn()
    wrap(<EconomicAssumptions draft={DRAFT} patch={patch} />)
    expect(screen.getByTestId('solver-rate-discount').textContent).toContain('7')
    expect(screen.getByTestId('solver-rate-inflation').textContent).toContain('2')
    expect(screen.queryByLabelText(/Discount rate/)).toBeNull()
    expect(patch).not.toHaveBeenCalled()
  })

  it('links home: Edit in Commercial & parties opens Commercial & parties in Expert', () => {
    wrap(<EconomicAssumptions draft={DRAFT} patch={vi.fn()} />)
    fireEvent.click(screen.getAllByRole('button', { name: 'Edit in Commercial & parties' })[0])
    expect(useUIStore.getState().activeSlidePanel).toBe('economics')
    expect(useUIStore.getState().activeSection).toBe('commercial')
  })

  it('a missing rate reads "not set", never 0', () => {
    wrap(<EconomicAssumptions draft={{ ...DRAFT, discount_rate: undefined } as unknown as SolverConfig} patch={vi.fn()} />)
    expect(screen.getByTestId('solver-rate-discount').textContent).toContain('not set')
  })

  it('pays for removed CO₂ only when asked to (CO2-REMOVAL-1)', () => {
    const patch = vi.fn()
    wrap(<EconomicAssumptions draft={DRAFT} patch={patch} />)
    const box = screen.getByRole('checkbox', { name: 'Pay for removed CO₂ at this price' }) as HTMLInputElement
    expect(box.checked).toBe(false)
    fireEvent.click(box)
    expect(patch).toHaveBeenCalledWith({ co2_price_pays_removal: true })
  })

  it('is the anchor the lifetime and CO₂ links scroll to', () => {
    const { container } = wrap(<EconomicAssumptions draft={DRAFT} patch={vi.fn()} />)
    expect(container.querySelector('#solver-economic-assumptions')).toBeTruthy()
  })
})
