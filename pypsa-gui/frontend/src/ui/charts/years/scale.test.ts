// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { describe, expect, it } from 'vitest'
import { clampToLimits, nudge, snap, yearScale } from './scale'

describe('year chart geometry', () => {
  it('maps a 250-unit vertical span onto 250 units of drawing with values increasing upwards', () => {
    const scale = yearScale([2020, 2060], [0, 250], [50, 750], [20, 270])
    expect(scale.toX(2030)).toBe(225)
    expect(scale.toY(0)).toBe(270)
    expect(scale.toY(250)).toBe(20)
    // Sixty is 60 above the bottom at 210. Moving up 27 gives 87.
    expect(scale.toY(60)).toBe(210)
    expect(scale.fromY(183)).toBeCloseTo(87, 12)
    expect(snap(scale.fromY(183), 5)).toBe(85)
    expect(clampToLimits(scale.fromY(183), { max: 80 })).toBe(80)
  })

  it('rounds fractional steps without displaying floating-point noise', () => {
    expect(snap(0.27, 0.1)).toBe(0.3)
    expect(snap(-0.27, 0.1)).toBe(-0.3)
    expect(snap(0.000000003, 0.000000001)).toBe(0.000000003)
    expect(clampToLimits(-4, { min: -2 })).toBe(-2)
  })

  it('nudges by a step or ten steps from the current value', () => {
    expect(nudge(62, 'ArrowUp', 5)).toBe(67)
    expect(nudge(62, 'ArrowDown', 5, true)).toBe(12)
    expect(nudge(0.2, 'ArrowUp', 0.1)).toBe(0.3)
  })
})
