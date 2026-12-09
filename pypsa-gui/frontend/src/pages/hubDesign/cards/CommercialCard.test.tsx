// Guided section 7: the five-block shell (commercial-finance.md §2, K1), each
// block's key parameters above the same editors Expert's Economics panel mounts.
import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { useUIStore } from '../../../store/uiStore'
import { CommercialCard } from './CommercialCard'

vi.mock('../../results/investment/TariffSection', () => ({ default: () => <div data-testid="ic-tariff" /> }))
vi.mock('../../results/investment/ContractsEditor', () => ({ default: () => <div data-testid="ic-contracts" /> }))
vi.mock('../../results/investment/FinanceInputsEditor', () => ({ default: () => <div data-testid="ic-finance-inputs" /> }))
vi.mock('../../results/investment/MarketPackCard', () => ({ default: () => <div data-testid="ic-market-pack" /> }))
vi.mock('../../commercial/ParticipantsDesigner', () => ({ default: () => <div data-testid="ic-participants" /> }))
vi.mock('../../economics/RatesForm', () => ({ default: () => <div data-testid="economics-rates" /> }))

afterEach(() => { cleanup(); useUIStore.setState({ uiMode: 'guided', activeSlidePanel: null }) })

const renderCard = () =>
  render(<QueryClientProvider client={new QueryClient()}><CommercialCard /></QueryClientProvider>)

describe('CommercialCard', () => {
  it('shows the five blocks 7a–7e in order, each with its key parameters', () => {
    renderCard()
    const heads = screen.getAllByRole('heading', { level: 3 }).map(h => h.textContent)
    expect(heads).toEqual(['7a Prices & tariffs', '7b Contracts & PPAs', '7c Markets & value streams',
      '7d Finance', '7e Parties'])
    for (const id of ['prices', 'contracts', 'markets', 'finance', 'parties']) {
      expect(within(screen.getByTestId(`commercial-block-${id}`)).getByTestId(`commercial-key-${id}`)).toBeTruthy()
    }
  })

  it.each([
    ['prices', ['ic-tariff']],
    ['contracts', ['ic-contracts']],
    ['finance', ['economics-rates', 'ic-finance-inputs']],
    ['parties', ['ic-participants']],
  ])('block %s holds its editors one click below the key parameters', (block, ids) => {
    renderCard()
    const edit = screen.getByTestId(`commercial-edit-${block}`)
    for (const id of ids) expect(edit.contains(screen.getByTestId(id))).toBe(true)
  })

  it('opens the section in Expert on the one button', () => {
    useUIStore.setState({ uiMode: 'guided' })
    renderCard()
    fireEvent.click(screen.getByTestId('section-open-expert-commercial'))
    expect(useUIStore.getState().uiMode).toBe('expert')
    expect(useUIStore.getState().activeSlidePanel).toBe('economics')
  })
})
