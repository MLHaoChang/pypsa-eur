import { describe, expect, it } from 'vitest'
import { serialiseTsv } from './clipboardTsv'
import {
  combinations, fillRow, formatCell, nextName, parseCell, pasteBlock, resolve, toServerCells,
  type Cell, type Column,
} from './scenarioCells'

const number = { type: 'number' } as const
const text = { type: 'text' } as const
const boolean = { type: 'boolean' } as const
const megawatts = { type: 'number', unit: 'MW' } as const

const same: Cell = { kind: 'same' }
const value = (value: number | string | boolean): Cell => ({ kind: 'value', value })
const percent = (percent: number): Cell => ({ kind: 'percent', percent })
const amount = (amount: number): Cell => ({ kind: 'amount', amount })
const ok = (cell: Cell) => ({ ok: true, cell })
const refused = (why: string) => ({ ok: false, why })

describe('parseCell', () => {
  it.each(['', ' ', '=', 'base', 'same', ' Same '])('inherits for %j', input => {
    expect(parseCell(input, number)).toEqual(ok(same))
  })

  it.each([
    ['+20 %', percent(20)], ['-20%', percent(-20)], ['+ 20 %', percent(20)],
    ['-100%', percent(-100)], ['+5', amount(5)], ['-5', amount(-5)],
    ['5', value(5)], ['5.0', value(5)], ['1e3', value(1000)],
    ['.5', value(0.5)], ['1e-3', value(0.001)], ['value -5', value(-5)],
  ])('parses %s', (input, cell) => {
    expect(parseCell(input, number)).toEqual(ok(cell))
  })

  it('requires a sign for a percent', () => {
    expect(parseCell('20 %', number)).toEqual(refused('Write +20 % or -20 %.'))
  })

  it('refuses decimal commas and gives a concrete correction', () => {
    expect(parseCell('1,5', number)).toEqual(refused('Use a decimal point. For example, write 1.5.'))
    expect(parseCell('1,500', number)).toEqual(refused('Write 1500 or 1.5.'))
    expect(parseCell('+ 2,5 %', number)).toEqual(refused('Use a decimal point. For example, write + 2.5 %.'))
  })

  it('accepts only the exact unit on numeric inputs', () => {
    expect(parseCell('5 MW', megawatts)).toEqual(ok(value(5)))
    expect(parseCell('-5MW', megawatts)).toEqual(ok(amount(-5)))
    expect(parseCell('5 kW', megawatts)).toEqual(refused('Use MW for this column.'))
    expect(parseCell('5 mw', megawatts)).toEqual(refused('Use MW for this column.'))
    expect(parseCell('5 MW', number)).toEqual(refused('Enter a number without a unit.'))
    const rate = { type: 'number', unit: '1/h' } as const
    expect(parseCell('5 1/h', rate)).toEqual(ok(value(5)))
    expect(parseCell('-5 1/h', rate)).toEqual(ok(amount(-5)))
    expect(parseCell('1e3 1/h', rate)).toEqual(ok(value(1000)))
  })

  it.each(['NaN', 'infinity', '-Infinity', '+1e999', '+1e999 %'])('refuses non-finite number %s', input => {
    expect(parseCell(input, number)).toEqual(refused('Enter a finite number.'))
  })

  it('refuses malformed numbers and percentages below -100', () => {
    expect(parseCell('0x10', number)).toEqual(refused('Enter a number.'))
    expect(parseCell('+xx%', number)).toEqual(refused('Enter a number.'))
    expect(parseCell('-100.1 %', number)).toEqual(refused('A percent change must be at least -100 %.'))
  })

  it.each([text, boolean])('refuses adjustments on $type columns', column => {
    const message = 'Percent and amount changes require a number column.'
    expect(parseCell('+5', column)).toEqual(refused(message))
    expect(parseCell('-15 %', column)).toEqual(refused(message))
    expect(parseCell('20 %', column)).toEqual(refused(message))
  })

  it('reads literal text and accepts boolean aliases', () => {
    expect(parseCell('high price', text)).toEqual(ok(value('high price')))
    expect(parseCell('1,500', text)).toEqual(ok(value('1,500')))
    expect(parseCell('  YES ', boolean)).toEqual(ok(value(true)))
    expect(parseCell('0', boolean)).toEqual(ok(value(false)))
    expect(parseCell('maybe', boolean)).toEqual(refused('Enter true or false.'))
  })
})

describe('formatCell', () => {
  it('uses canonical text for inheritance, adjustments and ambiguous values', () => {
    expect(formatCell(same, text)).toBe('=')
    expect(formatCell(percent(20), megawatts)).toBe('+20 %')
    expect(formatCell(amount(5), megawatts)).toBe('+5')
    expect(formatCell(value(-5), megawatts)).toBe('value -5')
    expect(formatCell(value('base'), text)).toBe('"base"')
    expect(formatCell(value(false), boolean)).toBe('false')
  })

  it('round-trips 1,000 deterministic generated cells', () => {
    const strings = ['', '=', 'same', 'BASE', '-20%', '+5', '=A1', '"quote"', "'lead", ' tabs\t\n ', '@name', 'plain text']
    let seed = 4871
    for (let i = 0; i < 1000; i++) {
      seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0
      const n = ((seed % 80000) - 40000) / 400
      const cases: [Cell, Column][] = [
        [same, megawatts], [percent(n), megawatts], [amount(n), number], [value(n), number],
        [value(strings[i % strings.length]), text], [value(i % 7 < 3), boolean],
      ]
      const [cell, column] = cases[i % cases.length]
      expect(parseCell(formatCell(cell, column), column)).toEqual(ok(cell))
    }
  })

  it.each(['', 'base', 'same', '=', '+5', '-20%', ' NaN ', '\t\n', '"', '""', "'x", '=A1', '@name'])(
    'round-trips the literal text %j',
    literal => expect(parseCell(formatCell(value(literal), text), text)).toEqual(ok(value(literal))),
  )

  it.each([value(-0), amount(-0), percent(-0), value(-1e-200), value(1e200)])(
    'round-trips %j',
    cell => expect(parseCell(formatCell(cell, number), number)).toEqual(ok(cell)),
  )
})

describe('resolve', () => {
  it('applies a chained percent to its immediate parent', () => {
    const parent = resolve(percent(-20), 250)
    expect(parent).toBe(200)
    expect(resolve(percent(10), parent)).toBe(220.00000000000003) // exact backend floating-point result
  })

  it('resolves same, absolute values and signed amounts', () => {
    expect(resolve(same, false)).toBe(false)
    expect(resolve(same, null)).toBeNull()
    expect(resolve(value('text'), null)).toBe('text')
    expect(resolve(amount(-5), 250)).toBe(245)
  })

  it.each([null, '250', false, NaN, Infinity])('does not adjust invalid parent %j', parent => {
    expect(resolve(percent(10), parent)).toBeNull()
    expect(resolve(amount(10), parent)).toBeNull()
  })
})

describe('fillRow', () => {
  it.each([['-20 %, base, +20 %'], ['-20 %\tbase\t+20 %'], ['-20 %', 'base', '+20 %']])(
    'expands fill steps from %j',
    (...steps) => {
      expect(fillRow(value(250), steps)).toEqual({
        ok: true, cells: [percent(-20), value(250), percent(20)],
      })
    },
  )

  it('inherits or reports the first expanded error at its index', () => {
    expect(fillRow(same, ['=', '', 'same'])).toEqual({ ok: true, cells: [same, same, same] })
    expect(fillRow(value(true), ['false, base, 20 %'])).toEqual({
      ok: false, at: 2, why: 'Percent and amount changes require a number column.',
    })
    expect(fillRow(value(250), ['1,5'])).toEqual({
      ok: false, at: 0, why: 'Use a decimal point. For example, write 1.5.',
    })
    expect(fillRow(value(250), ['base, +1,5'])).toEqual({
      ok: false, at: 1, why: 'Use a decimal point. For example, write +1.5.',
    })
    expect(fillRow(value(250), ['1,500, base, +5'])).toEqual({
      ok: false, at: 0, why: 'Write 1500 or 1.5.',
    })
    expect(fillRow(value(250), ['1, 5'])).toEqual({ ok: true, cells: [value(1), value(5)] })
    expect(fillRow(value(250), ['base\t1,5'])).toEqual({
      ok: false, at: 1, why: 'Use a decimal point. For example, write 1.5.',
    })
  })
})

describe('combinations', () => {
  it('returns every pair in row A then row B order', () => {
    expect(combinations([same, amount(2)], [same, value(5), percent(10)], 6)).toEqual([
      { a: 0, b: 0 }, { a: 0, b: 1 }, { a: 0, b: 2 },
      { a: 1, b: 0 }, { a: 1, b: 1 }, { a: 1, b: 2 },
    ])
  })

  it('returns the count above the limit and supports empty rows', () => {
    expect(combinations([same, same], [same, same], 3)).toEqual({ tooMany: 4 })
    expect(combinations([], [same], 0)).toEqual([])
  })
})

describe('pasteBlock', () => {
  it('keeps original offsets and reports bad cells alongside valid cells', () => {
    const block = serialiseTsv([['+ 20 %', 'yes'], ['+5 MW', 'maybe'], ['1,5', '=']])
    expect(pasteBlock(block, { row: 2, col: 1 }, [text, megawatts, boolean])).toEqual({
      cells: [
        { row: 2, col: 1, cell: percent(20) }, { row: 2, col: 2, cell: value(true) },
        { row: 3, col: 1, cell: amount(5), ambiguous: true }, { row: 4, col: 2, cell: same },
      ],
      refused: [
        { row: 3, col: 2, why: 'Enter true or false.' },
        { row: 4, col: 1, why: 'Use a decimal point. For example, write 1.5.' },
      ],
    })
  })

  it.each(['=A1', '+label', '-label', '@label', '  =A1'])('handles %j as literal text', input => {
    const at = { row: 0, col: 0 }
    expect(pasteBlock(input, at, [text])).toEqual({
      cells: [{ ...at, cell: value(input.trim()) }], refused: [],
    })
    expect(pasteBlock(input, at, [number])).toEqual({
      cells: [], refused: [{ ...at, why: 'Enter a number.' }],
    })
  })

  it.each(["'base", "'same", "'90s", "'ordinary", "''"])('preserves a literal apostrophe in %j', input => {
    const at = { row: 0, col: 0 }
    expect(pasteBlock(input, at, [text])).toEqual({
      cells: [{ ...at, cell: value(input) }], refused: [],
    })
  })

  it.each(["'=A1", "'+example", "'-example", "'@example", "'+5"])('decodes a spreadsheet escape in %j', input => {
    const at = { row: 0, col: 0 }
    expect(pasteBlock(input, at, [text])).toEqual({
      cells: [{ ...at, cell: value(input.slice(1)) }], refused: [],
    })
  })

  it('supports guarded text, signed numerics and single-column blocks', () => {
    const at = { row: 0, col: 0 }
    expect(pasteBlock("'=A1", at, [text])).toEqual({
      cells: [{ ...at, cell: value('=A1') }], refused: [],
    })
    expect(pasteBlock('-5\r+5\r', at, [number])).toEqual({
      cells: [{ ...at, cell: amount(-5), ambiguous: true }, { row: 1, col: 0, cell: amount(5), ambiguous: true }], refused: [],
    })
    expect(pasteBlock('+5', at, [text])).toEqual({
      cells: [], refused: [{ ...at, why: 'Percent and amount changes require a number column.' }],
    })
  })

  it('rejects empty, ragged and overflowing pastes without partial writes', () => {
    const at = { row: 0, col: 0 }
    expect(pasteBlock('', at, [number])).toEqual({
      cells: [], refused: [{ ...at, why: 'The clipboard is empty.' }],
    })
    expect(pasteBlock('1\t2\n3', at, [number, number])).toEqual({
      cells: [], refused: [{ ...at, why: 'The clipboard rows do not all have the same number of columns.' }],
    })
    expect(pasteBlock('1\t2', at, [number])).toEqual({
      cells: [], refused: [{ ...at, why: 'Clipboard is 1 row(s) × 2 column(s); the paste target is 1 row(s) × 1 column(s).' }],
    })
    expect(pasteBlock('1', at, [])).toEqual({
      cells: [], refused: [{ ...at, why: 'There is no column at the paste target.' }],
    })
  })
})

describe('nextName', () => {
  it('trims and compares case-insensitively, picking the first unused suffix', () => {
    expect(nextName([], ' High price ')).toBe('High price')
    expect(nextName([' high PRICE '], 'High price')).toBe('High price 2')
    expect(nextName(['HIGH PRICE', 'High price 2 ', 'High price 4'], 'High price')).toBe('High price 3')
    expect(nextName(['scenario'], ' ')).toBe('Scenario 2')
  })
})

describe('editing and clipboard boundaries', () => {
  it('matches the exact backend limit and refuses overflow', () => {
    expect(resolve(percent(-90), 1)).toBe(0.1)
    expect(resolve(percent(100), 1e308)).toBeNull()
  })

  it.each(['1,500.25', '12,000,000', '1,2,3', '1,5 bad', '-110,5 %'])(
    'does not suggest an invalid replacement for %s', raw => {
      expect(parseCell(raw, number)).toEqual(refused('Enter a number.'))
    },
  )

  it('offers both valid readings of a grouping comma with the unit', () => {
    expect(parseCell('1,500 MW', megawatts)).toEqual(refused('Write 1500 MW or 1.5 MW.'))
    expect(parseCell('1500 MW', megawatts)).toEqual(ok(value(1500)))
    expect(parseCell('1.5 MW', megawatts)).toEqual(ok(value(1.5)))
  })

  it('fills inherited cells using the supplied column', () => {
    expect(fillRow(same, ['high, low'], text)).toEqual({ ok: true, cells: [value('high'), value('low')] })
    expect(fillRow(same, ['yes, no'], boolean)).toEqual({ ok: true, cells: [value(true), value(false)] })
    expect(fillRow(same, ['5 MW, 6 MW'], megawatts)).toEqual({ ok: true, cells: [value(5), value(6)] })
  })

  it('marks only ambiguous signed adjustments for block confirmation', () => {
    expect(pasteBlock('-5\t12', { row: 0, col: 0 }, [number, number])).toEqual({
      cells: [{ row: 0, col: 0, cell: amount(-5), ambiguous: true }, { row: 0, col: 1, cell: value(12) }],
      refused: [],
    })
  })

  it.each([{ row: -1, col: 0 }, { row: 1, col: 1 }])('rejects a whole block at %j', at => {
    const result = pasteBlock('5\t6', at, [number, number])
    expect(result.cells).toEqual([])
    expect(result.refused).toHaveLength(1)
    expect(result.refused[0]).toMatchObject(at)
  })
})

describe('toServerCells', () => {
  it('omits inherited rows and sends scalar operators in the server format', () => {
    const cells = toServerCells({
      base: same, price: value(0), fuel: value('gas'), enabled: value(false),
      loss: percent(-90), capacity: amount(5), ['__proto__']: value(-5),
    })
    expect(Object.prototype.hasOwnProperty.call(cells, 'base')).toBe(false)
    expect(JSON.parse(JSON.stringify(cells))).toEqual({
      price: { op: 'value', value: 0 }, fuel: { op: 'value', value: 'gas' },
      enabled: { op: 'value', value: false }, loss: { op: 'percent', value: -90 },
      capacity: { op: 'amount', value: 5 }, ['__proto__']: { op: 'value', value: -5 },
    })
  })

  it('leaves a fully inherited column empty', () => {
    expect(toServerCells({ tax: same, cost: same })).toEqual({})
  })
})
