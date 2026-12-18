// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT

// PRICE-TILE-1 (owner, 2026-12-13): every price tile reads "€ 413.2/MWh", never the old
// "413.2 €/MWh". A tile's figure goes through kpiFigure, which writes the price form; this
// guard fails when a renderer joins the figure and its unit by hand instead of through
// joinFigure, which would put the old space back before "/MWh" (UX 48 plan condition (e)).
import fs from 'node:fs'
import path from 'node:path'
import { createElement } from 'react'
import { cleanup, render } from '@testing-library/react'
import { afterEach, describe, expect, it } from 'vitest'
import Kpi from '../components/Kpi'

const SRC = path.resolve(__dirname, '..')

function sources(dir: string): string[] {
  return fs.readdirSync(dir, { withFileTypes: true }).flatMap(e => {
    const p = path.join(dir, e.name)
    if (e.isDirectory()) return e.name === '__fixtures__' ? [] : sources(p)
    return /\.tsx?$/.test(e.name) && !/\.test\.tsx?$/.test(e.name) ? [p] : []
  })
}

// A figure and its unit joined with a space by hand: `${parts.value} ${parts.unit}`,
// `${f.value}${f.unit ? ` ${f.unit}` : ''}` or [f.value, f.unit].join(' ').
const HAND_JOIN = [
  /\$\{(\w+)\.value\}\s*\$\{\1\.unit/,
  /\$\{(\w+)\.value\}\$\{\1\.unit \?/,
  /\[(\w+)\.value, \1\.unit\b/,
]

afterEach(cleanup)

describe('price tiles read "€ <value>/<unit>"', () => {
  it('no renderer joins a tile figure and its unit by hand', () => {
    // The files that round a figure as a tile does; format.ts defines joinFigure itself.
    const tileFiles = sources(SRC).filter(f => !f.endsWith(path.join('utils', 'format.ts')))
      .filter(f => /\bkpiFigure\(/.test(fs.readFileSync(f, 'utf8')))
    expect(tileFiles.length).toBeGreaterThan(3)
    const hits = tileFiles.flatMap(file => {
      const text = fs.readFileSync(file, 'utf8')
      return HAND_JOIN.some(re => re.test(text)) ? [path.relative(SRC, file)] : []
    })
    expect(hits).toEqual([])
  })

  it('every data-kpi-value is written by joinFigure', () => {
    const hits = sources(SRC).flatMap(file => {
      const attrs = fs.readFileSync(file, 'utf8').match(/data-kpi-value=\{[^}]*\}/g) ?? []
      return attrs.filter(a => !a.includes('joinFigure(')).map(a => `${path.relative(SRC, file)}: ${a}`)
    })
    expect(hits).toEqual([])
  })

  it('a tile given the old form shows the price form', () => {
    const { getByTestId } = render(createElement(Kpi, { testId: 'k', label: 'LCOE', value: '413.24 €/MWh' }))
    const tile = getByTestId('k')
    expect(tile.textContent).toContain('€ 413.2/MWh')
    expect(tile.textContent).not.toMatch(/\d €\//)
    expect(tile.querySelector('[data-kpi-value]')?.getAttribute('data-kpi-value')).toBe('€ 413.2/MWh')
  })
})
