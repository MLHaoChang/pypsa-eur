import { act, fireEvent, render, renderHook, screen, within } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import {
  bindCarrierFilter, CarrierFilter, carrierDisplayLabel, extractCarriers,
  UNSPECIFIED_CARRIER, useCarrierFilter,
} from './CarrierFilter'

const rows: { id: string; carrier?: string | null }[] = [
  { id: 'empty', carrier: '' },
  { id: 'missing' },
  { id: 'spaces', carrier: ' \t ' },
  { id: 'null', carrier: null },
  { id: 'zinc', carrier: 'zinc' },
  { id: 'ac', carrier: 'ac' },
  { id: 'ac-padded', carrier: ' ac ' },
]
const carriers = ['ac', 'zinc', UNSPECIFIED_CARRIER]

afterEach(() => vi.restoreAllMocks())

describe('carrier names', () => {
  it('deduplicates trimmed carriers and puts Unspecified after even the last named carrier', () => {
    expect(extractCarriers(rows, row => row.carrier)).toEqual(carriers)
  })

  it('shows blanks as Unspecified, common acronyms in capitals, and words as titles', () => {
    expect(carrierDisplayLabel(' ')).toBe('Unspecified')
    expect(carrierDisplayLabel(' h2 ')).toBe('H2')
    expect(carrierDisplayLabel('district-HEAT')).toBe('District Heat')
  })
})

describe('carrier selection', () => {
  it('shows every row under All and puts absent, blank and space-only carriers only in Unspecified', () => {
    const { result } = renderHook(() => useCarrierFilter({ availableCarriers: carriers }))
    const shown = () => rows.filter(row => result.current.matchesSelected(row.carrier)).map(row => row.id)
    expect(result.current.isFiltered).toBe(false)
    expect(shown()).toEqual(rows.map(row => row.id))

    act(() => result.current.setSelectedCarrier(UNSPECIFIED_CARRIER))
    expect(result.current.isFiltered).toBe(true)
    expect(shown()).toEqual(['empty', 'missing', 'spaces', 'null'])

    act(() => result.current.setSelectedCarrier('ac'))
    expect(shown()).toEqual(['ac', 'ac-padded'])
  })

  it('restores each tab’s pick by storageKey and clearing one key leaves the other alone', () => {
    const useTab = (storageKey: string) => useCarrierFilter({ availableCarriers: carriers, storageKey })
    const flows = renderHook(() => useTab('flows:carrier'))
    const capacity = renderHook(() => useTab('capacity:carrier'))
    act(() => {
      flows.result.current.setSelectedCarrier('ac')
      capacity.result.current.setSelectedCarrier('zinc')
    })
    flows.unmount()
    capacity.unmount()

    const reopenedFlows = renderHook(() => useTab('flows:carrier'))
    const reopenedCapacity = renderHook(() => useTab('capacity:carrier'))
    expect(reopenedFlows.result.current.selectedCarrier).toBe('ac')
    expect(reopenedCapacity.result.current.selectedCarrier).toBe('zinc')
    act(() => reopenedFlows.result.current.setSelectedCarrier(null))
    expect(localStorage.getItem('flows:carrier')).toBeNull()
    expect(localStorage.getItem('capacity:carrier')).toBe('zinc')
    expect(reopenedCapacity.result.current.selectedCarrier).toBe('zinc')
  })

  it('falls back to All on a different project and removes the stale saved carrier', () => {
    localStorage.setItem('results:carrier', 'zinc')
    const { result, rerender } = renderHook(
      ({ availableCarriers }) => useCarrierFilter({ availableCarriers, storageKey: 'results:carrier' }),
      { initialProps: { availableCarriers: carriers } },
    )
    expect(result.current.selectedCarrier).toBe('zinc')
    rerender({ availableCarriers: ['ac'] })
    expect(result.current.selectedCarrier).toBeNull()
    expect(result.current.matchesSelected('ac')).toBe(true)
    expect(localStorage.getItem('results:carrier')).toBeNull()
  })

  it('keeps the stored and newly chosen carriers during loading with an empty list', () => {
    localStorage.setItem('results:carrier', 'zinc')
    const { result, rerender } = renderHook(
      ({ availableCarriers }) => useCarrierFilter({ availableCarriers, storageKey: 'results:carrier' }),
      { initialProps: { availableCarriers: [] as string[] } },
    )
    expect(result.current.selectedCarrier).toBe('zinc')
    expect(localStorage.getItem('results:carrier')).toBe('zinc')
    act(() => result.current.setSelectedCarrier('ac'))
    expect(result.current.selectedCarrier).toBe('ac')
    expect(localStorage.getItem('results:carrier')).toBe('ac')
    rerender({ availableCarriers: carriers })
    expect(result.current.selectedCarrier).toBe('ac')
  })

  it('allows choosing and clearing a filter when the browser refuses storage', () => {
    const refuse = () => { throw new DOMException('Storage disabled', 'SecurityError') }
    for (const operation of ['getItem', 'setItem', 'removeItem'] as const) {
      vi.spyOn(Storage.prototype, operation).mockImplementation(refuse)
    }
    const { result } = renderHook(() => useCarrierFilter({
      availableCarriers: carriers, storageKey: 'results:carrier',
    }))
    expect(result.current.selectedCarrier).toBeNull()
    act(() => result.current.setSelectedCarrier('zinc'))
    expect(result.current.matchesSelected('zinc')).toBe(true)
    expect(result.current.matchesSelected('ac')).toBe(false)
    act(() => result.current.setSelectedCarrier(null))
    expect(result.current.selectedCarrier).toBeNull()
  })

  it('selects the same carrier and All at the five-carrier strip limit and above it', () => {
    const compact = ['ac', 'dc', 'h2', 'zinc', UNSPECIFIED_CARRIER]
    function Filter({ availableCarriers }: { availableCarriers: string[] }) {
      const filter = useCarrierFilter({ availableCarriers })
      return (
        <>
          <CarrierFilter {...bindCarrierFilter(filter, availableCarriers)} />
          <output aria-label="Selected carrier">{filter.selectedCarrier ?? 'All'}</output>
        </>
      )
    }
    const { rerender } = render(<Filter availableCarriers={compact} />)
    const selected = screen.getByLabelText('Selected carrier')
    expect(screen.queryByRole('combobox')).toBeNull()
    expect(screen.getAllByRole('button').map(button => button.textContent))
      .toEqual(['All', 'AC', 'DC', 'H2', 'Zinc', 'Unspecified'])
    fireEvent.click(screen.getByRole('button', { name: 'H2' }))
    expect(selected.textContent).toBe('h2')
    fireEvent.click(screen.getByRole('button', { name: 'All' }))
    expect(selected.textContent).toBe('All')
    fireEvent.click(screen.getByRole('button', { name: 'H2' }))

    rerender(<Filter availableCarriers={['ac', 'dc', 'h2', 'pv', 'zinc', UNSPECIFIED_CARRIER]} />)
    const dropdown = screen.getByRole<HTMLSelectElement>('combobox')
    expect(dropdown.value).toBe('h2')
    expect(within(dropdown).getAllByRole('option').map(option => option.textContent))
      .toEqual(['All', 'AC', 'DC', 'H2', 'PV', 'Zinc', 'Unspecified'])
    fireEvent.change(dropdown, { target: { value: 'zinc' } })
    expect(selected.textContent).toBe('zinc')
    fireEvent.change(dropdown, { target: { value: within(dropdown).getByRole<HTMLOptionElement>('option', { name: 'All' }).value } })
    expect(selected.textContent).toBe('All')
  })
})
