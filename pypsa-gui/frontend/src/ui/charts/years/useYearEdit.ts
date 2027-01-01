// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { useRef, useState, type PointerEvent } from 'react'
import type { ValueOverYearsProps } from '../../contracts'
import { clampToLimits, nudge, snap, type yearScale } from './scale'

type Pointer = { id: number; target: SVGCircleElement; y: number; unitsPerPixel: number; step: number; scale: ReturnType<typeof yearScale> }
type EditOrigin = 'box' | 'chart'
type Edit = { year: number; before: number; value: number; origin: EditOrigin; pointer?: Pointer }

export function useYearEdit({ onMove, onMoving, step: increment, limits }: ValueOverYearsProps) {
  const suppliedStep = increment && Number.isFinite(increment) && increment > 0 ? increment : undefined
  const [draft, setDraft] = useState<Edit | null>(null)
  const [chartCommit, setChartCommit] = useState<{ year: number } | null>(null)
  const latest = useRef<Edit | null>(null)
  function store(edit: Edit | null) {
    latest.current = edit
    setDraft(edit)
  }
  function finish(save: boolean, restore = true) {
    const edit = latest.current
    if (!edit) return
    store(null)
    if (edit.pointer?.target.hasPointerCapture?.(edit.pointer.id)) {
      edit.pointer.target.releasePointerCapture(edit.pointer.id)
    }
    if (edit.value === edit.before) return
    if (save) {
      if (edit.origin === 'chart') setChartCommit({ year: edit.year })
      onMove?.(edit.year, edit.value)
    } else if (restore) onMoving?.(edit.year, edit.before)
  }
  function begin(year: number, before: number, origin: EditOrigin, pointer?: Pointer) {
    const edit = { year, before, value: before, origin, pointer }
    store(edit)
    return edit
  }
  function preview(edit: Edit, value: number) {
    value = clampToLimits(value, limits)
    if (Number.isFinite(value) && value !== edit.value) {
      store({ ...edit, value })
      onMoving?.(edit.year, value)
    }
  }
  function pointerDown(e: PointerEvent<SVGCircleElement>, year: number, value: number,
    scale: ReturnType<typeof yearScale>, drawingHeight: number, suggestedStep: number) {
    if (e.button !== 0 || latest.current?.pointer) return
    const rect = e.currentTarget.ownerSVGElement?.getBoundingClientRect()
    if (!rect?.height) return
    e.preventDefault()
    e.currentTarget.focus()
    e.currentTarget.setPointerCapture?.(e.pointerId)
    begin(year, value, 'chart', { id: e.pointerId, target: e.currentTarget, y: e.clientY,
      unitsPerPixel: drawingHeight / rect.height, step: suppliedStep ?? suggestedStep, scale })
  }
  function pointerMove(e: PointerEvent<SVGCircleElement>) {
    const edit = latest.current
    const pointer = edit?.pointer
    if (!edit || !pointer || pointer.id !== e.pointerId) return
    const dy = (e.clientY - pointer.y) * pointer.unitsPerPixel
    // Returning exactly to the start preserves even a value that is off the editing grid.
    const value = dy === 0 ? edit.before : snap(pointer.scale.fromY(pointer.scale.toY(edit.before) + dy), pointer.step)
    preview(edit, value)
  }
  function pointerEnd(e: PointerEvent<SVGCircleElement>, save: boolean) {
    if (latest.current?.pointer?.id !== e.pointerId) return
    if (save) pointerMove(e)
    finish(save)
  }
  function forYear(year: number, before: number, origin: EditOrigin) {
    const edit = latest.current
    return edit?.year === year && edit.origin === origin ? edit : begin(year, before, origin)
  }
  return {
    draft, chartCommit, pointerDown, pointerMove, pointerEnd,
    write(year: number, before: number, value: number) {
      preview(forYear(year, before, 'box'), value)
    },
    arrow(year: number, before: number, key: 'ArrowUp' | 'ArrowDown', shift: boolean, suggestedStep: number) {
      if (latest.current?.pointer) return
      const edit = forYear(year, before, 'chart')
      preview(edit, nudge(edit.value, key, suppliedStep ?? suggestedStep, shift))
    },
    finish,
    // The caller replaced the source; do not emit the superseded value.
    discard: () => finish(false, false),
    finishYear(year: number, save: boolean) {
      if (latest.current?.year === year && !latest.current.pointer) finish(save)
    },
  }
}
