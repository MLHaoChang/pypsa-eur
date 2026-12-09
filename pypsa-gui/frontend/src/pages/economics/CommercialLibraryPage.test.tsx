import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { useUIStore } from '../../store/uiStore'
import CommercialLibraryPage from './CommercialLibraryPage'

let onOpenInputs: ((block: 'prices' | 'contracts') => void) | undefined
vi.mock('../results/investment/LibraryBrowser', () => ({
  default: (p: { onOpenInputs?: (block: 'prices' | 'contracts') => void }) => {
    onOpenInputs = p.onOpenInputs
    return <div data-testid="ic-library" />
  },
}))

afterEach(() => { cleanup(); useUIStore.setState({ activeSlidePanel: null, economicsTabRequest: null }) })

describe('CommercialLibraryPage', () => {
  it('names what the library holds and mounts the browser', () => {
    render(<CommercialLibraryPage />)
    expect(screen.getByText('Tariffs, contracts, connection agreements and price series.')).toBeTruthy()
    expect(screen.getByTestId('ic-library')).toBeTruthy()
  })

  it('links back to section 7a, Prices & tariffs, after an attach', () => {
    render(<CommercialLibraryPage />)
    onOpenInputs?.('prices')
    expect(useUIStore.getState().activeSlidePanel).toBe('economics')
    expect(useUIStore.getState().economicsTabRequest).toBe('prices')
  })

  it('lands a contract started from the library on section 7b', () => {
    render(<CommercialLibraryPage />)
    onOpenInputs?.('contracts')
    expect(useUIStore.getState().economicsTabRequest).toBe('contracts')
  })
})
