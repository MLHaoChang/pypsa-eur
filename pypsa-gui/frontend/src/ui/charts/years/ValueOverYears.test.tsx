// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { fireEvent, render, screen, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { ValueOverYearsProps } from '../../contracts'
import { MiniCurve } from './MiniCurve'
import { ValueOverYears } from './ValueOverYears'

const example: ValueOverYearsProps = {
  label: 'Example cost', unit: '€/unit', years: { from: 2020, to: 2060 },
  points: [
    { year: 2020, value: 72, kind: 'measured' },
    { year: 2025, value: 60, kind: 'published', low: 0, high: 250 },
    { year: 2030, value: 67, kind: 'between' },
    { year: 2035, value: null, kind: 'between' },
    { year: 2040, value: 84, kind: 'published' },
    { year: 2045, value: 84, kind: 'heldConstant' },
    { year: 2055, value: 95, kind: 'yours' },
  ],
  today: 2025, stageYears: [2040, 2055], table: { open: false, onToggle: () => {} },
  empty: 'No example values', heldWords: 'Example, held flat',
}

function renderYears(overrides: Partial<ValueOverYearsProps> = {}) {
  const onMove = vi.fn()
  const onMoving = vi.fn()
  const result = render(<ValueOverYears {...example} onMove={onMove} onMoving={onMoving}
    editableYears={[2025]} {...overrides} />)
  return { ...result, onMove, onMoving }
}

class TestPointer extends MouseEvent {
  pointerId: number
  constructor(type: string, init: PointerEventInit) {
    super(type, init)
    this.pointerId = init.pointerId ?? 0
  }
}

beforeEach(() => vi.stubGlobal('PointerEvent', TestPointer))
afterEach(() => vi.unstubAllGlobals())

function startDrag(handle: HTMLElement) {
  const plot = handle.closest('svg')!
  vi.spyOn(plot, 'getBoundingClientRect').mockReturnValue(DOMRect.fromRect({ width: 800, height: 300 }))
  fireEvent.pointerDown(handle, { pointerId: 1, clientY: 210, button: 0 })
}

describe('ValueOverYears', () => {
  it.each([
    { step: 1, expected: 87 }, { step: 5, expected: 85 }, { step: 1, limits: { max: 80 }, expected: 80 },
  ])('pulls 27 upwards and commits $expected once', ({ step, limits, expected }) => {
    const { onMove, onMoving } = renderYears({ step, limits })
    const handle = screen.getByRole('slider', { name: /2025/ })
    const box = screen.getByRole('textbox', { name: /2025/ })
    startDrag(handle)
    fireEvent.pointerMove(handle, { pointerId: 9, clientY: 173 })
    expect(onMoving).not.toHaveBeenCalled()
    fireEvent.pointerMove(handle, { pointerId: 1, clientY: 194 })
    fireEvent.pointerMove(handle, { pointerId: 1, clientY: 183 })
    expect(onMove).not.toHaveBeenCalled()
    expect(onMoving).toHaveBeenLastCalledWith(2025, expected)
    expect(handle.getAttribute('aria-valuenow')).toBe(String(expected))
    expect((box as HTMLInputElement).value).toBe(String(expected))
    fireEvent.pointerUp(handle, { pointerId: 1, clientY: 183 })
    fireEvent.lostPointerCapture(handle, { pointerId: 1 })
    expect(onMove.mock.calls).toEqual([[2025, expected]])
  })

  it('cancels a drag with Escape and restores the point and the box', () => {
    const { onMove, onMoving } = renderYears()
    const handle = screen.getByRole('slider', { name: /2025/ })
    startDrag(handle)
    fireEvent.pointerMove(handle, { pointerId: 1, clientY: 183 })
    fireEvent.keyDown(handle, { key: 'Escape' })
    fireEvent.pointerUp(handle, { pointerId: 1, clientY: 183 })
    expect(onMove).not.toHaveBeenCalled()
    expect(onMoving).toHaveBeenLastCalledWith(2025, 60)
    expect(handle.getAttribute('aria-valuenow')).toBe('60')
    expect((screen.getByRole('textbox') as HTMLInputElement).value).toBe('60')
  })

  it('previews keyboard arrows and number edits, supports Escape, then commits each accepted edit', () => {
    const { onMove } = renderYears({ step: 2 })
    const handle = screen.getByRole('slider', { name: /2025/ })
    const box = screen.getByRole('textbox') as HTMLInputElement
    expect(handle.getAttribute('tabindex')).toBe('0')
    fireEvent.keyDown(handle, { key: 'ArrowUp' })
    fireEvent.keyDown(handle, { key: 'ArrowDown', shiftKey: true })
    expect(box.value).toBe('42')
    fireEvent.keyDown(handle, { key: 'Escape' })
    expect(box.value).toBe('60')
    expect(onMove).not.toHaveBeenCalled()
    fireEvent.keyDown(handle, { key: 'ArrowUp', shiftKey: true })
    fireEvent.keyDown(handle, { key: 'Enter' })
    expect(onMove.mock.calls).toEqual([[2025, 80]])
    fireEvent.change(box, { target: { value: '74' } })
    expect(handle.getAttribute('aria-valuenow')).toBe('74')
    fireEvent.keyDown(box, { key: 'Enter' })
    fireEvent.blur(box)
    expect(onMove.mock.calls).toEqual([[2025, 80], [2025, 74]])
  })

  it('commits decimal-comma text as the same number shown by the chart', () => {
    const { container, onMove } = renderYears()
    const box = container.querySelector('input')!
    fireEvent.change(box, { target: { value: '0,28' } })
    expect(screen.getByRole('slider', { name: /2025/ }).getAttribute('aria-valuenow')).toBe('0.28')
    fireEvent.keyDown(box, { key: 'Enter' })
    expect(onMove.mock.calls).toEqual([[2025, 0.28]])
  })

  it('refuses a comma that could be either a thousands separator or a decimal mark', () => {
    const { container, onMove } = renderYears()
    const box = container.querySelector('input')!
    fireEvent.change(box, { target: { value: '1,234' } })
    fireEvent.keyDown(box, { key: 'Enter' })
    expect(box.value).toBe('1,234')
    expect(screen.getByRole('alert').textContent).toMatch(/1234.*1\.234/)
    expect(onMove).not.toHaveBeenCalled()
  })

  it('keeps a value beyond the limit and its reason after leaving the box', () => {
    const { container, onMove } = renderYears({ limits: { max: 250 } })
    const box = container.querySelector('input')!
    fireEvent.change(box, { target: { value: '300' } })
    fireEvent.blur(box)
    expect(box.value).toBe('300')
    const reason = screen.getByRole('alert')
    expect(reason.textContent).toContain('At most 250 €/unit.')
    expect(box.getAttribute('aria-describedby')).toBe(reason.id)
    expect(box.getAttribute('aria-invalid')).toBe('true')
    expect(onMove).not.toHaveBeenCalled()
    fireEvent.keyDown(box, { key: 'Escape' })
    expect(box.value).toBe('60')
    expect(screen.queryByRole('alert')).toBeNull()
  })

  it('replaces stale invalid box text with a valid same-year chart edit', () => {
    const onMove = vi.fn()
    const view = { ...example, step: 1, onMove, editableYears: [2025] }
    const { rerender } = render(<ValueOverYears {...view} />)
    const box = screen.getByRole('textbox', { name: /2025/ }) as HTMLInputElement
    fireEvent.change(box, { target: { value: '1,234' } })
    fireEvent.blur(box)
    expect(box.value).toBe('1,234')
    const handle = screen.getByRole('slider', { name: /2025/ })
    fireEvent.keyDown(handle, { key: 'ArrowUp' })
    expect(box.value).toBe('61')
    fireEvent.keyDown(handle, { key: 'Enter' })
    expect(onMove.mock.calls).toEqual([[2025, 61]])
    rerender(<ValueOverYears {...view} points={example.points.map(point =>
      point.year === 2025 ? { ...point, value: 61 } : point
    )} />)
    expect(box.value).toBe('61')
    expect(box.hasAttribute('aria-invalid')).toBe(false)
  })

  it('uses a text control so a mouse wheel over a focused box cannot increment or save it', () => {
    const { container, onMove, onMoving } = renderYears()
    const box = container.querySelector('input')!
    box.focus()
    fireEvent.wheel(box, { deltaY: 75 })
    expect(box.type).toBe('text')
    expect(box.inputMode).toBe('decimal')
    expect(box.value).toBe('60')
    fireEvent.blur(box)
    expect(onMove).not.toHaveBeenCalled()
    expect(onMoving).not.toHaveBeenCalled()
  })

  it('derives a default drag step from the axis and preserves fractional values', () => {
    const { onMove } = renderYears({
      points: [{ year: 2025, value: 0.3, kind: 'published', low: 0, high: 0.8 }],
    })
    const handle = screen.getByRole('slider', { name: /2025/ })
    startDrag(handle)
    // 25 of the 250 drawing units is a tenth of the 0.8 value span, or 0.08.
    fireEvent.pointerMove(handle, { pointerId: 1, clientY: 185 })
    fireEvent.pointerUp(handle, { pointerId: 1, clientY: 185 })
    expect(onMove.mock.calls).toEqual([[2025, 0.38]])
  })

  it('discards a draft when a refresh replaces the edited point with a missing value', () => {
    const onMove = vi.fn()
    const onMoving = vi.fn()
    const view = { ...example, onMove, onMoving, editableYears: [2025] }
    const { rerender } = render(<ValueOverYears {...view} />)
    const handle = screen.getByRole('slider', { name: /2025/ })
    startDrag(handle)
    fireEvent.pointerMove(handle, { pointerId: 1, clientY: 183 })
    expect(onMoving.mock.calls).toEqual([[2025, 87]])
    rerender(<ValueOverYears {...view} points={example.points.map(point =>
      point.year === 2025 ? { ...point, value: null } : point
    )} />)
    expect(screen.queryByRole('slider', { name: /2025/ })).toBeNull()
    expect(screen.queryByRole('textbox', { name: /2025/ })).toBeNull()
    fireEvent.pointerUp(handle, { pointerId: 1, clientY: 183 })
    expect(onMove).not.toHaveBeenCalled()
    expect(onMoving.mock.calls).toEqual([[2025, 87]])
  })

  it('keeps an out-of-range prefix editable until the number is complete', () => {
    const { onMove, onMoving } = renderYears({ limits: { min: 40 } })
    const box = screen.getByRole('textbox') as HTMLInputElement
    const handle = screen.getByRole('slider', { name: /2025/ })
    fireEvent.change(box, { target: { value: '1' } })
    expect(box.value).toBe('1')
    expect(box.getAttribute('aria-invalid')).toBe('true')
    expect(handle.getAttribute('aria-valuenow')).toBe('60')
    expect(onMoving).not.toHaveBeenCalled()
    fireEvent.change(box, { target: { value: '105' } })
    expect(handle.getAttribute('aria-valuenow')).toBe('105')
    fireEvent.keyDown(box, { key: 'Enter' })
    expect(onMove.mock.calls).toEqual([[2025, 105]])
  })

  it('draws only provided range intervals and advances by steps without filling their gaps', () => {
    const { container } = renderYears({
      form: 'steps',
      points: example.points.map((point, index) => index === 3 ? point : { ...point, low: 5, high: 250 }),
    })
    const path = container.querySelector('[data-year-band]')?.getAttribute('d')
    expect(path?.split('Z').filter(Boolean)).toHaveLength(2)
    expect(path).toMatch(/H.+V.+L.+V.+H/)
  })

  it('preserves the source, uses a dashed held segment and breaks the line at null', () => {
    const toggle = vi.fn()
    const { container } = renderYears({ table: { open: true, onToggle: toggle } })
    fireEvent.click(screen.getByRole('button', { name: 'Hide values' }))
    expect(toggle).toHaveBeenCalledOnce()
    const rows = within(screen.getByRole('table', { name: /Example cost/ })).getAllByRole('row')
    expect(rows.slice(1).map(row => within(row).getAllByRole('cell').map(cell => cell.textContent)))
      .toEqual([
        ['2020', '–', '72', '–', 'Measured'], ['2025', '0', '60', '250', 'Published'],
        ['2030', '–', '67', '–', 'Between published years'], ['2035', '–', '–', '–', 'Between published years'],
        ['2040', '–', '84', '–', 'Published'], ['2045', '–', '84', '–', 'Example, held flat'],
        ['2055', '–', '95', '–', 'Yours'],
      ])
    expect(container.querySelector('[data-year="2035"]')).toBeNull()
    expect(container.querySelectorAll('[data-year-line="solid"]')).toHaveLength(2)
    expect(container.querySelector('[data-year-line="held"]')?.getAttribute('stroke-dasharray')).toBeTruthy()
    expect(container.querySelector('[data-year-line="solid"]')?.hasAttribute('stroke-dasharray')).toBe(false)
    expect(container.querySelector('[data-kind="measured"]')?.getAttribute('fill'))
      .not.toBe(container.querySelector('[data-kind="published"]')?.getAttribute('fill'))
    expect(screen.getByText('Today')).toBeTruthy()
    expect(container.querySelectorAll('[data-stage-year]')).toHaveLength(2)
  })

  it('draws steps on request, and a point-only chart when no published data exists', () => {
    const { container, rerender } = renderYears({ form: 'steps' })
    const line = container.querySelector('[data-year-line="solid"]')?.getAttribute('d')
    expect(line).toMatch(/H.+V/)
    rerender(<ValueOverYears {...example} points={example.points.slice(0, 1)} pointsOnly="Example markers only" />)
    expect(container.querySelector('[data-year-line]')).toBeNull()
    expect(container.querySelector('[data-kind="measured"]')).toBeTruthy()
    expect(screen.getByText('Example markers only')).toBeTruthy()
  })

  it('refuses an out-of-axis year and removes editing in view-only mode', () => {
    const { container } = renderYears({
      years: { from: 2023, to: 2060 }, readOnly: 'Example is locked',
    })
    expect(screen.getByText(/2020.*outside/)).toBeTruthy()
    expect(container.querySelector('[data-year="2020"]')).toBeNull()
    expect(screen.getByText('Example is locked')).toBeTruthy()
    expect(screen.queryByRole('slider')).toBeNull()
    expect(screen.queryByRole('textbox')).toBeNull()
  })

  it('shows a retryable read error with retained data and names stale figures and their reason', () => {
    const onRetry = vi.fn()
    const { rerender } = renderYears({ error: 'Example could not refresh', onRetry, outOfDate: 'Example source changed' })
    expect(screen.getByText('Example could not refresh')).toBeTruthy()
    expect(screen.getByRole('slider', { name: /2025/ })).toBeTruthy()
    expect(screen.getByRole('figure', { name: /out of date.*Example source changed/i })).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: /try again/i }))
    expect(onRetry).toHaveBeenCalledOnce()
    rerender(<ValueOverYears {...example} points={[]} error="Example could not refresh" />)
    expect(screen.getByText('Example could not refresh')).toBeTruthy()
    expect(screen.queryByText(example.empty)).toBeNull()
  })

  it('renders forty years and six series in under 200 ms', () => {
    const points = Array.from({ length: 40 }, (_, index) =>
      ({ year: 2020 + index, value: index, kind: 'published' as const }))
    const others = Array.from({ length: 5 }, (_, index) => ({
      id: String(index), label: 'Example source ' + String(index),
      points: points.map(({ year, value }) => ({ x: year, y: value + index + 1 })),
    }))
    const start = performance.now()
    const { container } = render(<ValueOverYears {...example} points={points} others={others} />)
    expect(performance.now() - start).toBeLessThan(200)
    expect(container.querySelectorAll('[data-kind="published"]')).toHaveLength(40)
    expect(container.querySelectorAll('[data-source-line]')).toHaveLength(5)
  })
})

it('gives MiniCurve the supplied sentence and leaves gaps between steps', () => {
  render(<MiniCurve label="Example falls in two stages" values={[8, 6, null, 4, 1]} form="steps" />)
  const curve = screen.getByRole('img', { name: 'Example falls in two stages' })
  expect(curve.querySelector('path')?.getAttribute('d')).toMatch(/^M[^M]+H.+V.+M[^M]+H.+V/)
  expect(curve.querySelector('[tabindex]')).toBeNull()
})
