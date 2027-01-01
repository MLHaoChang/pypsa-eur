import { act, fireEvent, render, renderHook, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import WindowSlider, { useWindowRange, type WindowBounds } from './WindowSlider'

describe('settling a results window', () => {
  beforeEach(() => vi.useFakeTimers())
  afterEach(() => vi.useRealTimers())

  const advance = (ms: number) => act(() => { vi.advanceTimersByTime(ms) })

  it('coalesces moves within 250 ms into the last range once', () => {
    const { result } = renderHook(useWindowRange)
    act(() => result.current.setDrag([1, 21]))
    advance(100)
    act(() => result.current.setDrag([2, 20]))
    advance(100)
    act(() => result.current.setDrag([3, 19]))
    advance(249)
    expect(result.current.range).toBeNull()
    expect(result.current.drag).toEqual([3, 19])

    advance(1)
    const finalRange = result.current.range
    expect(finalRange).toEqual([3, 19])
    expect(vi.getTimerCount()).toBe(0)
    advance(250)
    expect(result.current.range).toBe(finalRange)
  })

  it('clears immediately during a drag and the old range never comes back', () => {
    const { result } = renderHook(useWindowRange)
    act(() => result.current.setDrag([2, 18]))
    advance(250)
    expect(result.current.range).toEqual([2, 18])
    act(() => result.current.setDrag([7, 12]))
    act(() => result.current.clear())
    expect(result.current.drag).toBeNull()
    expect(result.current.range).toBeNull()
    advance(250)
    expect(result.current.range).toBeNull()
    expect(vi.getTimerCount()).toBe(0)
  })

  it('selects the whole period during a drag and never applies the old drag', () => {
    const { result } = renderHook(useWindowRange)
    act(() => result.current.setDrag([4, 7]))
    advance(100)
    act(() => result.current.whole(24))
    expect(result.current.drag).toEqual([0, 23])
    expect(result.current.range).toBeNull()
    advance(150)
    expect(result.current.range).toBeNull()
    advance(100)
    expect(result.current.range).toEqual([0, 23])
  })

  it('leaves no pending timer after unmount', () => {
    const { result, unmount } = renderHook(useWindowRange)
    act(() => result.current.setDrag([6, 11]))
    expect(vi.getTimerCount()).toBe(1)
    unmount()
    expect(vi.getTimerCount()).toBe(0)
  })
})

describe('window sliders', () => {
  const testId = 'load-window'

  it('clamps both handles to each other and counts both ends in the label', () => {
    const setDrag = vi.fn<(bounds: WindowBounds) => void>()
    const props = { testId, snapshots: 24, from: 0, to: 23, setDrag, whole: vi.fn() }
    const { rerender } = render(<WindowSlider {...props} drag={[4, 7]} />)

    fireEvent.change(screen.getByRole('slider', { name: 'Window start' }), { target: { value: '10' } })
    expect(setDrag).toHaveBeenLastCalledWith([7, 7])
    fireEvent.change(screen.getByRole('slider', { name: 'Window end' }), { target: { value: '2' } })
    expect(setDrag).toHaveBeenLastCalledWith([4, 4])
    expect(screen.getByTestId('load-window-label').textContent).toContain('(4 of 24)')

    rerender(<WindowSlider {...props} drag={[7, 7]} />)
    expect(screen.getByTestId('load-window-label').textContent).toContain('(1 of 24)')
  })

  it('offers Whole period only on a narrowed window and resets using the snapshot count', () => {
    const whole = vi.fn()
    const props = { testId, snapshots: 24, from: 0, to: 23, setDrag: vi.fn(), whole }
    const { rerender } = render(<WindowSlider {...props} drag={[0, 20]} />)
    fireEvent.click(screen.getByRole('button', { name: 'Whole period' }))
    expect(whole).toHaveBeenCalledExactlyOnceWith(24)

    rerender(<WindowSlider {...props} drag={null} />)
    expect(screen.queryByRole('button', { name: 'Whole period' })).toBeNull()
    expect(screen.getByTestId('load-window-label').textContent).toContain('(24 of 24)')
  })
})
